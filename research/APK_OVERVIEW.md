# Обзор APK MOOER iAMP 2.0.0 (`APK_OVERVIEW.md`)

> Исследование мобильного приложения **MOOER iAMP V2.0.0** для создания нативного Windows-редактора **F15i Desktop Editor**.
> Уровень достоверности фактов помечен тегами: **[A]** — прямо подтверждено кодом/манифестом APK; **[B]** — логически выведено из кода; **[C]** — гипотеза / требует проверки на физическом устройстве.

---

## 1. Паспорт APK **[A]**

| Параметр | Значение |
|----------|----------|
| Файл | `research/MOOER iAMP_V2.0.0_20261022.apk` |
| Размер (проверен, не изменён) | `359 939 447` байт (~343.3 МБ) |
| Package ID | `com.mooer.iamp` |
| Версия | `2.0.0` (`versionCode = 45`) |
| `minSdk` / `targetSdk` / `compileSdk` | `24` / `36` / `36` |
| Фреймворк | **Flutter** / **Dart 3.11.1** (AOT-компиляция `arm64-v8a` в `libapp.so`) |
| Инструменты анализа | JADX 1.5.7 (Java/DEX), собственный десериализатор Dart 3.11.1 AOT snapshot (`183 344` объекта в пуле), Capstone ARM64 дизассемблер |

---

## 2. Архитектура приложения **[A]**

Вся бизнес-логика, протокол общения с усилителем, база эффектов, работа с пресетами и UI реализованы на **Dart** в пакете `package:flutter_iamp_app/...`, скомпилированном в `lib/arm64-v8a/libapp.so`. Java/Kotlin-слой выполняет только роль оболочки Flutter-активности и стандартных плагинов.

### Ключевые Dart-зависимости **[A]**
- **GetX** (`package:get`) — маршрутизация (`GetNavigation`), DI (`Inst|find`, `Inst|isRegistered`), управление состоянием (`GetxController`, `GetIds`).
- **`flutter_blue_plus`** — единственный транспортный плагин для связи с усилителем по **BLE GATT** (`BluetoothDevice`, `BluetoothService`, `BluetoothCharacteristic`, `BmCharacteristicProperties`).
- **`sqflite`**, **`get_storage`** — локальное хранение настроек/кэша.
- **`dio`** — REST API облака MOOER Tone Cloud (загрузка/выгрузка пресетов, бэкапов, AI Tone Search, списки GNR/GIR).
- **`rxdart`** — реактивные потоки.

### Нативные библиотеки (`lib/arm64-v8a/`) **[A]**

| Библиотека | Назначение | Общается с F15i? |
|------------|------------|------------------|
| `libapp.so` | Скомпилированный Dart AOT-код `flutter_iamp_app` (весь протокол и DSP-модель) | **Да (через `flutter_blue_plus`)** |
| `libflutter.so` | Движок Flutter (Skia/Impeller, Dart VM runtime) | Нет |
| `libaudio_engine.so` | Локальный аудиомикшер стемов (miniaudio / SoundTouch) | **Нет** |
| `libhtdemucs_native.so` + ONNX Runtime | Локальное AI-разделение аудиодорожек на стемы (HTDemucs) | **Нет** |
| FFmpeg-kit (`.so`) | Декодирование/конвертация локального аудио | **Нет** |

---

## 3. Поддерживаемые серии устройств и место F15i **[A]**

В `IAMPBleConfig` (`init:iampDevieClassModelList` @`0xadabe8`, `IAMPBle.getDispatcherByDevice` @`0x6635bc`) устройства разделены на семейства:
- **Future Series** (`package:flutter_iamp_app/device/future_series/`):
  - **`f15i/`** — **MOOER F15i** (ID модели `0x39` = 57, префикс BLE-имени `F15i`).
  - **`f40i/`** — MOOER F40i (префикс `F40`).
  - **`Flex/`** — общая база протокола Future Series (`FlexBleHelper`, `FlexPresetFrame`, `FlexFxSelectLogic`, `FlexGlobalParams`, `FlexTransferPage`). Из-за дедупликации AOT-кода и общего наследования почти все BLE-команды F15i вызывают методы `FlexBleHelper`.
- **Hornet Series** (`device/hornet_series/`).
- **Shadow Series** (`device/shadow_series/`).

---

## 4. Структура модулей F15i в `libapp.so` **[A]**

| Путь в `package:flutter_iamp_app/device/future_series/` | Классы и назначение |
|--------------------------------------------------------|---------------------|
| `f15i/ble/f15_ble_controller.dart`, `f15_ble_helper.dart` | `F15Ble` (инициализация соединения `connectDeviceSuccess` @`0xac169c`), `F15BleHelper` (`savePreset`, `getMicInstPresetParamsById`, `setActiveInfo`) |
| `f15i/global/f15_params_controller.dart` | `F15Params` — главный диспетчер входящих BLE-сообщений (`receive` @`0xac1888`, `enterPage` @`0xac6b18`, `parseCommonFileList` @`0xac32d4`) |
| `f15i/global/state/boot_info.dart` | `BootInfo` — разбор ответа `0x02` (`parseBaseBootInfo` @`0xac97e4`) и `0x04` (`parseFirmList` @`0xabf724`) |
| `f15i/global/state/global_params.dart` | `F15GlobalParams` — глобальные настройки, микшер, Global EQ, драм-машина, лупер, тюнер, Mic/Inst, списки пресетов/GNR/GIR (`parseGlobalParams` @`0xac7f3c`, `sendGlobalParamsToBle` @`0x7baebc`) |
| `f15i/global/state/preset_params.dart` | `F15PresetParams` — разбор пресета (`parsePresetData` @`0x84a9d0`, `splitFxParams` @`0x84ae40`), редактирование параметров/цепочки (`fxValueChange`, `fxSwitchChange`, `moveFx`, `delFx`, `updateOrAndFx`) |
| `f15i/global/state/fx_state.dart` | `F15FxState` — полная база 9 категорий эффектов (`initFxData` @`0x9b064c`, `createOdList`..`createEqList`, `refreshGnrGirData`) |
| `f15i/manager/f15_file_transfer_manager.dart` | `FileTransferManager` — блочная передача пресетов (`0xAB`/`0xAC`/`0xAD`/`0xAE`) и файлов GNR/GIR/Drum (`0x61`/`0x62`/`0x63`/`0x64`) |
| `f15i/util/f15_file_utils.dart` | `F15FileUtils` — локальный кэш `/f15/f15_cache.preset`, `/f15/f15_cache.gnr`, `/f15/f15_cache.gir` |
| `f15i/ui/home/effect/`, `fx_select/`, `mixer/`, `mic_inst/`, `save/` | UI-экраны и контроллеры (`F15EffectLogic`, `F15FxSelectLogic`, `F15MixerLogic`, `F15MicInstLogic`, `F15SaveLogic`) |
| `f15i/ui/tools/drum/`, `looper/`, `tuner/` | Инструменты: драм-машина, лупер, тюнер |
| `f15i/ui/setting/` | Настройки усилителя: Input Gain, Global Bypass, Virtual Space, Global EQ, Bluetooth Rename, Auto Shutdown, Factory Reset |
| `f15i/ui/transfer/f15_transfer_view.dart` | Экран `/f15Transfer` — блокировка приложения при подключении усилителя к ПК по USB (`CMD 0x9B`) |
| `common/fx/fx_model_desc.dart`, `langs/translation_service.dart` | База описаний прототипов (`FxModelDesc`, 153 записи EN/ZH) и таблицы локализации (`en_US`, `zh_CN` — по 1 148 ключей) |

---

## 5. Разрешения и аппаратные интерфейсы (`AndroidManifest.xml`) **[A]**

- **Bluetooth**: `BLUETOOTH`, `BLUETOOTH_ADMIN`, `BLUETOOTH_SCAN`, `BLUETOOTH_CONNECT`, `ACCESS_FINE_LOCATION` (BLE GATT через `flutter_blue_plus`). Bluetooth Classic (RFCOMM/SPP) не используется.
- **USB**: **полностью отсутствует** в манифесте и Java/Kotlin-коде (нет `android.hardware.usb.host`, нет `USB_DEVICE_ATTACHED`, нет USB-плагинов). Тем не менее наличие команды `CMD 0x9B` и экрана `/f15Transfer` с иконками ПК и USB подтверждает существование USB-режима обмена данными в прошивке самого усилителя (подробнее — в [USB_RESEARCH.md](file:///C:/Users/zmaks/Documents/F15i-Desktop-Editor/research/USB_RESEARCH.md)).
