# Прогресс исследования MOOER iAMP 2.0.0 → F15i Desktop Editor

> Рабочий журнал исследования. Обновлено: 2026-12-19 22:45.
> **Все 7 этапов плана завершены.** Итоговые 7 документов сформированы в `research/`.

## 1. Статус плана

| # | Этап | Статус | Итоговый документ |
|---|------|--------|-------------------|
| 1 | Первичный анализ APK и окружения | ✅ сделано | [APK_OVERVIEW.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/APK_OVERVIEW.md) |
| 2 | Декомпиляция DEX, ресурсов и нативных библиотек | ✅ сделано | [APK_OVERVIEW.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/APK_OVERVIEW.md) |
| 3 | Исследование Bluetooth-протокола и пакетов | ✅ сделано | [BLUETOOTH_PROTOCOL.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/BLUETOOTH_PROTOCOL.md) |
| 4 | Эффекты, DSP и цепочка сигнала | ✅ сделано | [EFFECTS_DATABASE.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/EFFECTS_DATABASE.md) |
| 5 | Формат и хранение пресетов | ✅ сделано | [PRESET_FORMAT.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/PRESET_FORMAT.md) |
| 6 | USB-возможности и архитектура Windows-приложения | ✅ сделано | [USB_RESEARCH.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/USB_RESEARCH.md), [WINDOWS_EDITOR_ARCHITECTURE.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/WINDOWS_EDITOR_ARCHITECTURE.md) |
| 7 | Итоговые 7 документов в `research/` и проверка целостности APK | ✅ сделано | [RESEARCH_SUMMARY.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/RESEARCH_SUMMARY.md) |

## 2. Проверка целостности исходного APK

- `research/MOOER iAMP_V2.0.0_20261022.apk`: **359 939 447 байт** (не изменён).

## 3. Ключевые уточнения, сделанные на финишном этапе (2026-12-19)

- **BLE GATT (`discoverServices` @`0x66e600`)**: подтверждено, что `[x1, #0xb]` — это `properties.read` (сохраняется в `IAMPBle+0x2f`, на которую затем вызывается `setNotifyValue(true)`), а `[x1, #0x13]` — `properties.write` (`IAMPBle+0x2b`).
- **CRC-16 (`getCRC` @`0x66ba58`, `init:crcTableList` @`0x66bf68`)**: верифицирована таблица poly `0x1021` и дополнение `'0'` **слева** (`'0' + hexStr`), порядок байт — **big-endian**; проверено на Python (`getDeviceInfo(EN)` = `AA 55 02 00 01 01 31 87`).
- **Handshake (`BootInfo.parseBaseBootInfo` @`0xac97e4`)**: `lang=1` (EN) / `lang=0` (ZH) подтверждено по `LanguageManager`; в ответе `0x02` байт `p[0] == 0x41 ('A')` означает Application mode (иначе BootLoader), `p[1]` = тип прошивки, `p[2..8]` = версия, `p[9]` = число параметров `N`, далее `presetCount`, `girCount`, `gnrCount`, `drumCount`, `looperFileCount`.
- **`F15Params.receive` (@`0xac1888`)**: уточнены точные ID команд в диапазонных ветвях — `0x43` (`enterPage`), `0x45` (тюнер), `0x49` (драм-машина + ACK `[0x4A, 0x01]`), `0x4E/0x4F` и `0x51` (лупер), `0x92/0x93` (батарея), `0x97` (футсвитч), `0x9B` (USB/PC режим: `0`=вход на `/f15Transfer`, `1`=выход, `2`=выход + ресинхронизация).
- **Динамические построители FX**: `CMD 0x25` (`[25, pos+1, fxType, byteLen, u16(onOff), u16(mode), u16(params)...]`), `CMD 0x2D` (Add `0..49`, Replace `100..149`, Delete `50..99`, Move `150..200`), смена пресета через `CMD 0x13` (`GlobalParams[0]`).
- **База эффектов**: извлечены все 9 категорий, 124 встроенных модели + GNR/GIR (`mode >= 100`), шкалы, DSP-веса (`1`/`2`), а также 153 описания прототипов из `FxModelDesc` и 1 148 строк локализации (`en_US` / `zh_CN`).
- **Формат `.preset`**: полностью раскрыт бинарный контейнер `[u16(N), u16(len_0..N-1), frame_1..N]` (`CMD 0xAB`–`0xAE`) и передача GNR/GIR чанками по 400 байт (`CMD 0x61`–`0x64`).
- **USB**: подтверждено отсутствие USB в Android APK и одновременное наличие ПК/USB-режима в прошивке F15i (`CMD 0x9B` + `/f15Transfer` + `USB REC`).

## 4. Следующий шаг (уже за рамками статического анализа APK)

Начать **Фазу 0** из [WINDOWS_EDITOR_ARCHITECTURE.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/WINDOWS_EDITOR_ARCHITECTURE.md): написать компактный CLI-скрипт на Python (`bleak`) для первого живого подключения к физическому MOOER F15i под Windows (снятие GATT UUID, тест `getDeviceInfo` и чтение пресета + проверка USB VID/PID).
