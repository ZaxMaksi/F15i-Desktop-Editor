# Итоговая сводка исследования MOOER iAMP 2.0.0 → F15i Desktop Editor (`RESEARCH_SUMMARY.md`)

> Краткий управленческий и технический итог реверс-инжиниринга APK **MOOER iAMP V2.0.0** (`com.mooer.iamp`, 359 939 447 байт).
> Все 7 этапов плана завершены; исходный APK не изменялся.

---

## 1. Главный вывод

**Протокол управления MOOER F15i полностью раскрыт на уровне байтов и готов к реализации настольного Windows-редактора.**

Вся логика общения с F15i находится в AOT-скомпилированном Dart-коде `libapp.so` (`Flutter / Dart 3.11.1`, `package:flutter_iamp_app/device/future_series/f15i/` и `Flex/`). Протокол **не шифруется**, не использует проприетарную обфускацию или сертификаты, а опирается на открытое кадрирование `AA 55` + стандартный `CRC-16/CCITT (0x1021)`.

---

## 2. Навигатор по итоговым документам

| Документ | Содержание |
|----------|------------|
| [APK_OVERVIEW.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/APK_OVERVIEW.md) | Паспорт APK, стек Flutter/Dart 3.11.1, карта модулей `f15i/` и `Flex/`, роль нативных библиотек (`libaudio_engine.so` и `libhtdemucs_native.so` не участвуют в протоколе) |
| [BLUETOOTH_PROTOCOL.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/BLUETOOTH_PROTOCOL.md) | BLE GATT транспорт, формат кадра `AA 55`, верифицированный CRC-16 с Python-кодом и эталонными кадрами, handshake `0x01`/`0x02`, полная таблица 30+ TX и 28+ RX команд, 91-байтная раскладка GlobalParams |
| [EFFECTS_DATABASE.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/EFFECTS_DATABASE.md) | Полная база 9 категорий (`fxType 1..9`), 124 встроенных моделей + динамических MNRS GNR/GIR (`mode >= 100`), параметры, шкалы, DSP-веса (`1`/`2`), прототипы (`Based on ...`), канал Mic/Inst |
| [PRESET_FORMAT.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/PRESET_FORMAT.md) | Бинарный формат пресета (`CMD 0x22`), файловый контейнер `.preset` (`0xAB`–`0xAE`), передача GNR/GIR чанками 400B (`0x61`–`0x64`), облачные JSON-сущности и JSON-схема для редактора |
| [USB_RESEARCH.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/USB_RESEARCH.md) | Анализ USB с разделением A/B/C: в Android APK нет USB-кода, но `CMD 0x9B` + экран `/f15Transfer` (`transferPc`/`transferUsb`) + `USB REC` в микшере доказывают наличие USB-аудио и USB-режима передачи данных с ПК в прошивке F15i |
| [WINDOWS_EDITOR_ARCHITECTURE.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/WINDOWS_EDITOR_ARCHITECTURE.md) | Слоистая архитектура Windows-редактора (`Transport` → `Protocol` → `DSP State` → `GUI`), рекомендация стека (`Python + bleak + PySide6`) и пошаговый план разработки |

---

## 3. Ключевые подтверждённые факты **[A]**

1. **Транспорт BLE**:
   - Поиск по имени, начинающемуся с `F15i` (без фильтра Service UUID).
   - Характеристики выбираются по свойствам (`properties.read` → RX/Notify, `properties.write` → TX).
   - Фрагментация по `min(mtu - 3, 256)` байт; очередь отправки по 1 кадру со схлопыванием подряд идущих одинаковых `CMD`.
2. **Кадр и CRC**:
   - `AA 55 | LEN_lo LEN_hi | CMD DATA... | CRC_hi CRC_lo`.
   - `CRC-16/CCITT`: полином `0x1021`, `init = 0x0000`, `xorout = 0xFFFF`, по байтам `[LEN_lo, LEN_hi, CMD, DATA...]`, порядок вывода — **big-endian** (с left-padding нулями до 4 hex-знаков).
   - Эталонный кадр `getDeviceInfo(EN)`: `AA 55 02 00 01 01 31 87`.
3. **Управление DSP в реальном времени**:
   - Изменение ручки или bypass: `CMD 0x25 [pos_1based, fxType, byteLen, u16(onOff), u16(mode), u16(p0), ...]`.
   - Изменение структуры цепочки (добавить/заменить/удалить/переместить): `CMD 0x2D` с роллинг-счётчиками `actionSeqId` (`0..49`, `100..149`, `50..99`, `150..200`) и подтверждением `CMD 0x2E`.
   - Переключение пресета: запись нового `currentPresetId` (`byte[0]`) в 91-байтный пакет `CMD 0x13` (`setGlobalParams`), затем чтение пресета `CMD 0x21` → `CMD 0x22`.
   - Сохранение пресета: `CMD 0x2F [pos_1based, 20B UTF-8 name padded with 0x00]` → `CMD 0x30`.
4. **База эффектов**:
   - 9 категорий (`1=OD`, `2=AMP`, `3=CAB`, `4=DYNA`, `5=FILTER`, `6=MOD`, `7=DELAY`, `8=REVERB`, `9=EQ`), **124 встроенных модели** (`mode = 1..N`) + динамические **MNRS GNR/GIR** (`mode = 100 + slotIdx`, `200` — встроенный слот).
   - Выделены тяжёлые по DSP эффекты (вес `2`): `Ana Chorus`, `Tri Chorus`, `Crystal`, `Rainbow`, `Shimmer`, все `GNR`.
5. **USB и ПК-передача**:
   - `CMD 0x9B` (`0` = ПК подключён / блокировка BLE, `1` = отключён без изменений, `2` = отключён с изменениями → ресинхронизация) доказывает поддержку USB-обмена с ПК в прошивке F15i.

---

## 4. Чек-лист первого теста на физическом MOOER F15i **[C]**

Перед началом сборки полного GUI рекомендуется выполнить короткую проверку (15–30 минут) на реальном F15i под Windows:
1. **BLE GATT UUID**: зафиксировать точные UUID вендорского сервиса и RX/TX характеристик (`bleak` scanner + GATT dump).
2. **Handshake + CRC**: отправить `AA 55 02 00 01 01 31 87`, убедиться в получении валидного ответа `0x02` с `p[0] == 0x41 ('A')` и совпадении CRC-16.
3. **Live-тест DSP**: прочитать пресет `0x21`, переключить bypass одного блока через `0x25`, проверить отклик на усилителе и входящий push `0x27` при вращении физической ручки.
4. **Проверка GlobalParams**: записать дамп 91 байта `0x12`, покрутить громкости/Global EQ/настройки на усилителе (приходящие через `0x15`) для окончательной верификации оставшихся байтов категории **[B]**.
5. **USB-дескрипторы**: подключить F15i по USB-C к Windows, снять `VID/PID` и список интерфейсов (Audio / HID / CDC / WinUSB) и проверить, принимает ли USB-интерфейс кадры `AA 55`.
