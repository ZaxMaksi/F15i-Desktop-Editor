# Архитектура Windows-приложения `F15i Desktop Editor` (`WINDOWS_EDITOR_ARCHITECTURE.md`)

> Проектирование модульного настольного редактора для **MOOER F15i** под Windows 10/11 с поддержкой BLE (готово к реализации сразу) и подключаемого USB-транспорта (после верификации дескрипторов на железе).

---

## 1. Многослойная архитектура

```mermaid
flowchart TD
    subgraph UI["GUI Layer (Desktop UI)"]
        ChainView["Signal Chain Editor (Drag & Drop, Bypass, Add/Del/Move)"]
        KnobPanel["Effect Knob Panel & Model Selector (124+ FX + GNR/GIR)"]
        MixerView["Mixer & Global Settings (BT/USB/Inst/Master, Global EQ, Rename)"]
        PresetMgr["Preset Manager (.preset / .f15preset.json, Backup/Restore)"]
        ToolsView["Tools (Tuner, Drum Machine, Looper)"]
    end

    subgraph DSP["DSP State & Domain Model"]
        StateStore["F15StateStore (DeviceInfo, GlobalParams 91B, ActivePreset, GNR/GIR Lists)"]
        FxCatalog["EffectsCatalog (JSON: 9 категорий, 124 модели, шкалы, описания)"]
        PresetCodec["PresetCodec (parse/serialize CMD 0x22 & .preset container)"]
        FileXfer["FileTransferController (0xAB-0xAE пресеты, 0x61-0x64 GNR/GIR 400B chunks)"]
    end

    subgraph Proto["Protocol Layer (AA 55 + CRC-16)"]
        Framer["FrameCodec (AA 55 | u16LE LEN | PAYLOAD | CRC16_BE poly=0x1021)"]
        Queue["TxQueue (1 кадр за раз, схлопывание дубликатов CMD, retry 20ms)"]
        ReqResp["RequestTracker (receiveCmd -> Future, timeout 3s, 3 ретрая, 30s battery)"]
        Router["CommandRouter (диспетчер RX 0x02..0xAE, включая push 0x15/0x27/0x45/0x9B)"]
    end

    subgraph Trans["Transport Layer (ITransport)"]
        BLE["BleTransport (Windows BLE GATT via bleak / WinRT)"]
        USB["UsbTransport (опционально: HID / CDC-ACM / WinUSB после теста железа)"]
        Mock["MockF15Transport (эмулятор F15i для оффлайн-разработки и автотестов)"]
    end

    Device(("MOOER F15i Hardware"))

    UI <--> DSP
    DSP <--> Proto
    Proto <--> Trans
    Trans <--> Device
```

---

## 2. Ответственность каждого слоя

### 2.1 Transport Layer (`ITransport`)
Единый асинхронный интерфейс, полностью изолирующий протокол от физического канала:
```python
class ITransport(Protocol):
    async def scan(self, timeout: float = 5.0) -> list[DeviceEndpoint]: ...
    async def connect(self, endpoint: DeviceEndpoint) -> None: ...
    async def disconnect(self) -> None: ...
    async def write_chunked(self, frame: bytes) -> None: ...
    def on_bytes_received(self, callback: Callable[[bytes], None]) -> None: ...
    @property
    def mtu(self) -> int: ...
```
- **`BleTransport` (приоритет №1, Windows 10/11)**:
  - Сканирование устройств с префиксом `F15i` (регистронезависимо).
  - Поиск вендорского GATT-сервиса (исключая `0x1800`/`0x1801`/`0x180A`): выбор характеристики с `notify` (RX) и `write` / `write-without-response` (TX). Сохранение обнаруженных UUID в диагностический лог.
  - Фрагментация `write_chunked` на чанки `min(mtu - 3, 256)` байт (как в `SplitWrite.splitWrite`).
- **`UsbTransport` (этап 2)**:
  - Подключается без изменения верхних слоёв после определения VID/PID и типа интерфейса (HID / Serial / WinUSB).
- **`MockF15Transport`**:
  - Локальный эмулятор F15i (отвечает на `0x01`, `0x11`, `0x21`, `0x25`, `0x29`, `0x2D`, `0x2F`, `0x65`, `0x91`, `0xAB`, `0xAD`), позволяющий разрабатывать и тестировать весь UI без физического усилителя!

### 2.2 Protocol Layer (`AA 55` + CRC-16)
- **`FrameCodec`**:
  - Сборка кадров `AA 55 | u16LE(len) | payload | crc16_be(body)` и потоковый парсер входящих байтов со сбросом буфера при `> 10 000` байт (полностью повторяет `IAMPBle.splitCacheData`).
- **`TxQueue` (критично для отзывчивости крутилок!)**:
  - Строго последовательная отправка кадров.
  - **Дедупликация/схлопывание**: если пользователь быстро крутит ручку, в очереди накапливается несколько `CMD 0x25` — промежуточные кадры с тем же `CMD` (и тем же `pos`) отбрасываются, отправляется только самый свежий, плюс троттлинг ~25–30 Гц.
  - Повтор при ошибке GATT write через 20 мс.
- **`RequestTracker`**:
  - Поддержка пар запрос→ответ (`0x01→0x02`, `0x11→0x12`, `0x21→0x22`, `0x23→0x24`, `0x29→0x2A`, `0x2B→0x2C`, `0x2D→0x2E`, `0x2F→0x30`, `0x61→0x62`, `0x63→0x64`, `0x65→0x66`, `0x91→0x92`, `0xAB→0xAC`, `0xAD→0xAE`), таймаут **3 с**, до **3 повторов**.
  - Периодический опрос батареи раз в 30 с (`0x91`).
  - Автоматический ACK `[0x4A, 0x01]` при получении `0x49`.
  - Обработка `0x9B` (`0` = блокировка UI «USB Transfer Active», `1` = разблокировка, `2` = разблокировка + ресинхронизация через 1 с).

### 2.3 DSP State & Domain Layer
- **`EffectsCatalog`**:
  - Декларативный файл `effects_catalog.json` (сгенерированный из данных [EFFECTS_DATABASE.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/EFFECTS_DATABASE.md)): все 9 категорий, 124 модели, точные имена параметров, шкалы (`0..100`, `-16..+16 dB`, частоты, `ms`, `Cent`), DSP-вес (`1`/`2`) и описания прототипов (`Based on ...`).
  - Динамическое дополнение категорий `AMP` (`mode >= 100`) и `CAB` (`mode >= 100`) списками GNR/GIR, полученными с усилителя (`CMD 0x65`).
- **`GlobalParams` (Read-Modify-Write)**:
  - Хранит **сырой 91-байтный буфер** последнего `CMD 0x12`/`0x15`!
  - Любая правка (смена пресета `byte[0]`, микшер `bytes[28..33, 50..51]`, Global EQ `bytes[2..5]`, имя BT `bytes[8..27]`, язык `byte[80]`) патчит только соответствующие байты и отправляет весь 91-байтный буфер через `CMD 0x13`, гарантируя сохранность всех остальных настроек.
- **`FxChainController`**:
  - Управляет роллинг-счётчиками `actionSeqId` для `CMD 0x2D`: `Add (0..49)`, `Delete (50..99)`, `Replace (100..149)`, `Move (150..200)`.
  - Синхронизирует локальную модель как при локальном редактировании, так и при входящих push-сообщениях с ручек самого усилителя (`CMD 0x15`, `0x27`).
- **`FileTransferController`**:
  - Реализует конечные автоматы для `0xAB`/`0xAC` (экспорт `.preset`), `0xAD`/`0xAE` (импорт `.preset`), `0x61`/`0x62` (загрузка GNR/GIR чанками по 400 байт), `0x63`/`0x64` (скачивание GNR/GIR) с отображением прогресса.

---

## 3. Выбор технологического стека для Windows

| Вариант | Плюсы | Минусы | Вердикт |
|---------|-------|--------|---------|
| **Python 3.11+ + `bleak` + PySide6 (Qt 6)** *(Рекомендуемый для MVP и быстрого выхода)* | `bleak` использует нативный WinRT BLE из коробки; PySide6 даёт быстрые нативные ручки/графики EQ/Drag&Drop; код протокола и CRC уже написан на Python; простая сборка в `.exe` (Nuitka / PyInstaller); `hidapi`/`pyserial` готовы для USB | Чуть больший размер дистрибутива (~40–60 МБ) | **Оптимальный выбор (быстрый старт + прототип за дни)** |
| **Tauri (Rust + Web/React/TypeScript)** | Компактный `.exe` (~10 МБ), современный UI, `btleplug` + `hidapi` в Rust | Дольше писать с нуля, сложнее отладка WinRT BLE в `btleplug` | Хорош для v2, если потребуется минимальный размер |
| **C# / .NET 8 (Avalonia UI / WPF)** | Нативный WinRT `Windows.Devices.Bluetooth` без прослоек | Тяжелее для быстрой кросс-проверки скриптов | Отличная альтернатива, если команда предпочитает C# |

---

## 4. Поэтапный план разработки (Roadmap)

1. **Фаза 0 — Верификация на физическом F15i (CLI-утилита на Python + `bleak`)**:
   - Сканирование `F15i*`, вывод всех Service/Characteristic UUID и свойств.
   - Отправка `getDeviceInfo` (`AA 55 02 00 01 01 31 87`), проверка ответа `0x02` и CRC.
   - Чтение списка пресетов (`0x29`), `GlobalParams` (`0x11`), текущего пресета (`0x21`), заряда батареи (`0x91`).
   - Тестовое переключение bypass одного эффекта (`0x25`) и снятие USB-дескрипторов Windows (`VID/PID`, интерфейсы).
2. **Фаза 1 — Ядро библиотеки (`f15i_core`) + `MockF15Transport`**:
   - `FrameCodec`, `BleTransport`, `TxQueue`, `RequestTracker`, `EffectsCatalog` (`effects_catalog.json`), `F15StateStore`, `PresetCodec`.
   - Unit-тесты на CRC, сборку/разбор кадров, `CMD 0x22`/`0x25`/`0x2D` и `.preset` контейнер.
3. **Фаза 2 — GUI MVP (PySide6)**:
   - Подключение / автопереподключение, индикатор батареи.
   - Список пресетов (переключение, переименование/сохранение `0x2F`).
   - Горизонтальная цепочка эффектов (вкл/выкл, добавление, замена, удаление, drag-and-drop перестановка `0x2D`).
   - Панель крутилок с правильными шкалами и подсказками прототипов (`Based on ...`).
4. **Фаза 3 — Расширенные функции**:
   - Микшер (`BT / USB REC / Inst / Master`), Global EQ, Bluetooth Rename.
   - Экспорт/импорт `.preset` (`0xAB`–`0xAE`) и менеджер MNRS GNR/GIR (`0x61`–`0x64`, `0x65`, `0x70`).
   - Тюнер (`0x45`), драм-машина (`0x47`/`0x49`), лупер (`0x4D`–`0x54`).
   - При подтверждении USB-протокола — добавление `UsbTransport`.
