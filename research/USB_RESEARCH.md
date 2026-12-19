# Исследование USB-возможностей MOOER F15i (`USB_RESEARCH.md`)

> Строгий анализ всех фактов о USB-взаимодействии **MOOER F15i**, подтверждённых как статическим анализом APK **MOOER iAMP 2.0.0**, так и **прямым тестированием физического MOOER F15i (FW `V1.2.0`) под Windows**:
> - **[A]** — прямо подтверждено кодом APK и/или живым обменом с физическим MOOER F15i;
> - **[B]** — логический вывод из подтверждённых данных;
> - **[C]** — открытые вопросы для дальнейшей проверки.

---

## 1. Подтверждённый USB-протокол на физическом MOOER F15i (Windows, Phase 0) **[A]**

> **Главный результат Фазы 0**: MOOER F15i работает **напрямую по USB-C через стандартный USB HID без кастомных драйверов и без Bluetooth-адаптера**, используя **тот же самый бинарный протокол `AA 55` + `CRC-16/CCITT`**, что и BLE GATT!

### 1.1 USB-дескрипторы и интерфейсы (сняты с Windows PnP + `hidapi` + `HidP_GetCaps`)

| Параметр | Значение (подтверждено на живом F15i) |
|----------|---------------------------------------|
| **Vendor ID (`VID`)** | `0x34DB` (**Mooer Corporation**) |
| **Product ID (`PID`, Application)** | `0x000B` (`F15i`, `release_number = 200`) |
| **Product ID (`PID`, Bootloader / DFU)** | `0xF000` (зафиксировано в Windows PnP как HID `MI_00`/`MI_01` — режим загрузчика/обновления) |
| **Тип USB-устройства** | **USB Composite Device** (`USB\VID_34DB&PID_000B`) |
| **Интерфейс `MI_00` (+ audio endpoints)** | `MEDIA` (`F15i`) — **USB Audio Class** (`Headphones (F15i)` + `Omni-Directional Microphone (F15i)`) |
| **Интерфейс `MI_03`** | `HIDClass` — **HID-compliant device** (`HID\VID_34DB&PID_000B&MI_03`) — **канал управления!** |
| **HID Usage Page / Usage** | `UsagePage = 0x0001`, `Usage = 0x0000` |
| **HID Report Lengths (`HidP_GetCaps`)** | `InputReportByteLength = 65`, `OutputReportByteLength = 65`, `FeatureReportByteLength = 0` |
| **Требуется ли сторонний драйвер (WinUSB/Zadig)?** | **НЕТ!** Открывается напрямую через стандартный Windows `hid.dll` (`hidapi`). |

### 1.2 Формат инкапсуляции `AA 55` поверх USB HID (`MI_03`) **[A]**

Каждый 64-байтный HID-пакет несёт **1-байтный префикс длины полезного чанка (`chunk_len`, `1..63`)**, за которым следуют байты кадра `AA 55 ... CRC16`, дополненные нулями `0x00`:

- **TX (Windows → F15i, 65-байтный Output Report)**:
  ```
  [0x00 (Report ID)] [chunk_len (1..63)] [chunk_bytes (chunk_len B)] [0x00 padding до 65 B]
  ```
  Длинные кадры (> 63 байт) просто нарезаются на последовательные HID Output Reports по `<= 63` байт.
- **RX (F15i → Windows, 64-байтный Input Report от `hidapi`)**:
  ```
  [chunk_len (1..63)] [chunk_bytes (chunk_len B)] [0x00 padding до 64 B]
  ```
  Склейка `report[1 : 1 + report[0]]` по всем пришедшим репортам подаётся напрямую в `FrameDecoder` (тот же парсер, что и для BLE!).

### 1.3 Живые проверочные обмены (0 CRC-ошибок!) **[A]**

Проверено на реальном MOOER F15i (FW **`V1.2.0`**) через `tools/f15i_probe.py probe`:

| Команда | HID-репортов (RX) | Результат декодирования |
|---------|-------------------|-------------------------|
| `CMD 0x01 → 0x02` (`getDeviceInfo`) | 1 (`len_byte=22`) | `Mode='A' (Application)`, `fwType=1`, **`fwVersion='V1.2.0'`**, `presets=80, GIR=10, GNR=10, drums=70, looper=10` |
| `CMD 0x91 → 0x92` (`getBatteryInfo`) | 1 (`len_byte=9`) | `level=64%`, `charging=1` |
| `CMD 0x11 → 0x12` (`getGlobalParams`) | 2 (`63 + 35`) | `91B`, `ActivePreset=28`, `BT='F15iF15i'`, `Master=60`, `BT/USB/Inst=72`, `lang=1 (EN)` |
| `CMD 0x29 → 0x2A` (`getPresetNames 1..40, 41..80`) | 13 + 13 | Все **80/80** имён пресетов (`#1 'British J800 Clean'` … `#28 'Classic Metal'` … `#80`) |
| `CMD 0x21 → 0x22` (`getPresetParamsById(28)`) | 4 | `'Classic Metal'`: 6 активных из 20 слотов (`DYNA`, `Custom EQ`, `5-Band EQ`, `AMP mode=33`, `REVERB`, `DYNA`) |
| `CMD 0x65 → 0x66` (`getCommonFileList GIR/GNR/Drum`) | 15 (`886B`) | 59-байтные записи (`[type, slot_u16, exists, flag, name_50B, size_u32]`), например GNR #1: `'JCM800 MEGADETH'` (`10240 B`) |

---

## 2. Факты из APK MOOER iAMP 2.0.0 **[A]**

### 2.1 В мобильном приложении Android USB-транспорт отсутствует
- В `AndroidManifest.xml` и `libapp.so` нет USB-разрешений и USB-плагинов — мобильное приложение работает только по **BLE GATT** (`flutter_blue_plus`).

### 2.2 Взаимодействие USB и BLE (`CMD 0x9B` и USB Audio)
1. **Команда `CMD 0x9B` (`F15Params.receive` @`0xac2668`–`0xac27f0`)**:
   - `payload[0] == 0`: усилитель вошёл в режим передачи по USB → BLE-приложение открывает блокирующий экран `/f15Transfer`.
   - `payload[0] == 1`: выход из USB-передачи без изменений.
   - `payload[0] == 2`: выход с изменениями → BLE-приложение ждёт 1 сек и делает ресинхронизацию `CMD 0x01`.
2. **USB Audio / OTG запись (`f15_mixer_view.dart`)**:
   - В микшере есть громкость `usbVol` (байт `31` GlobalParams) и переключатель `usbSwitch` (байт `30`), что соответствует интерфейсу `MI_00` (`Headphones (F15i)` / `Omni-Directional Microphone (F15i)`).

---

## 3. Проверенные особенности двустороннего обмена по USB HID **[A] / [C]**

| # | Проверка | Статус и результат |
|---|----------|--------------------|
| 1 | Запись в реальном времени `CMD 0x25` + обратное чтение `CMD 0x23` | **[A] Подтверждено**: переключение bypass слота #1 (`DYNA / Noise Killer`) `ON → OFF → ON` применяется мгновенно и подтверждается чтением `CMD 0x23` (`0` CRC-ошибок). |
| 2 | Спонтанные push-пакеты (`0x27`, `0x15`) при вращении физических ручек на F15i | **[A] Подтверждено (не приходят по умолчанию)**: за 20 с вращения органов управления на усилителе по USB HID не пришло ни одного push-пакета. Для обратной синхронизации в GUI следует использовать лёгкий фоновый polling (`CMD 0x11` / `CMD 0x21`, 1–2 раза/с) и отдельно проверить `CMD 0x43` (`ENTER_PAGE`) для тюнера (`0x45`). |
| 3 | Одновременная работа USB Audio (`MI_00`) и управления через USB HID (`MI_03`) | **[C]** Проверить при воспроизведении/записи аудио во время работы редактора. |

---

## 4. Итоговая стратегия транспорта для F15i Desktop Editor

- **Основной транспорт на Windows (подтверждён на живом железе — уровень [A])**: **`UsbHidTransport`** (`src/f15i_core/usb_hid.py`) поверх `VID=0x34DB / PID=0x000B / MI_03` через `hidapi`. Работает мгновенно на любом ПК с Windows без Bluetooth-адаптера и без установки сторонних драйверов.
- **Альтернативный беспроводной транспорт**: **`BleTransport`** (`src/f15i_core/transport.py`) поверх WinRT BLE (`bleak`) за тем же async-интерфейсом (`connect`, `disconnect`, `send_payload`, `request`).
