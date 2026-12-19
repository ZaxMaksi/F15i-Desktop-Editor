# Bluetooth-протокол MOOER F15i (`BLUETOOTH_PROTOCOL.md`)

> Полная спецификация BLE-транспорта, формата кадров, контрольной суммы CRC-16, рукопожатия и всех исходящих/входящих команд MOOER F15i.
> Все адреса указаны относительно `libapp.so` (`arm64-v8a`) версии MOOER iAMP 2.0.0.
> Уровни достоверности: **[A]** — прямо подтверждено дизассемблированным кодом; **[B]** — логический вывод; **[C]** — требует проверки на физическом устройстве.

---

## 1. BLE-транспорт и GATT **[A]**

### 1.1 Сканирование и идентификация устройства
- Используется исключительно **BLE GATT** (`flutter_blue_plus`); Bluetooth Classic (SPP/RFCOMM) не применяется.
- `IAMPBle.scanFutureSeriesDevice` (@`0x9c6624`, фильтр @`0x9c6908`):
  - Фильтрация по Service UUID при сканировании **не выполняется**.
  - Отбираются устройства, у которых `platformName.toUpperCase()` начинается с `'F40'`, `'F15I'` или `'FLE'`.
- `IAMPBle.getDispatcherByDevice` (@`0x6635bc`):
  - Имя, начинающееся с `F15i` (регистронезависимо), сопоставляется контроллеру `F15Ble` и модели `0x39` (57) из `IAMPBleConfig`.

### 1.2 Обнаружение сервисов и выбор характеристик
- В `IAMPBle.discoverServices.<anonymous closure>` (@`0x66e600`) приложение перебирает все сервисы и все характеристики устройства **без проверки UUID**, опираясь исключительно на флаги `BmCharacteristicProperties` (раскладка подтверждена по `BmCharacteristicProperties.fromMap` @`0xb9be18` и `CharacteristicProperties.toString` @`0xa2dd80`):
  - `+0x07` `broadcast`
  - `+0x0b` **`read`**
  - `+0x0f` `write_without_response`
  - `+0x13` **`write`**
  - `+0x17` `notify`
  - `+0x1b` `indicate`
- Логика выбора в `discoverServices` (@`0x66e6ac`–`0x66e770`):
  1. Если `characteristic.properties.read == true` (`[x1, #0xb]`): сохраняется в `IAMPBle+0x2f` (**RX / notifyCharacteristic**).
  2. Если `characteristic.properties.write == true` (`[x1, #0x13]`): сохраняется в `IAMPBle+0x2b` (**TX / writeCharacteristic**).
  - Так как цикл перезаписывает поля на каждом совпадении, используются **последние** подходящие характеристики (в типовой GATT-таблице вендорский сервис идёт после стандартных GAP `0x1800` / GATT `0x1801`).
- В `IAMPBle.subscribeNotify` (@`0x6645cc`):
  1. Для `IAMPBle+0x2f` вызывается `setNotifyValue(true)` и подписка на `lastValueStream` → `addDataToCache` (@`0x666720`).
  2. Выполняется `device.mtu.first` и `device.requestMtu(...)`.
- **Рекомендация для Windows (`bleak`) [B/C]**: при подключении перебрать пользовательские сервисы (исключая `0x1800`/`0x1801`/`0x180A`), выбрать характеристику с `notify` (у MOOER она обычно имеет `read | notify`) для RX и характеристику с `write` (или `write-without-response`) для TX; точные UUID зафиксировать при первом подключении физического F15i.

### 1.3 Фрагментация, очередь TX и ретраи
- **Фрагментация (`SplitWrite|splitWrite` @`0x6b0f00`)**: каждый кадр режется на чанки размером `chunkSize = min(mtuNow - 3, 256)` байт.
- **Очередь отправки (`IAMPBle._writeDataToDevice` @`0x6b0cd0`)**:
  - Кадры передаются строго последовательно (по одному).
  - **Схлопывание дубликатов**: если в очереди ≥ 2 кадра и у первых двух совпадает `frame[4]` (байт `CMD`), первый кадр отбрасывается (`queue.removeAt(0)`) — это предотвращает лаг при быстром вращении ручек (`CMD 0x25`).
  - При ошибке записи — повтор через **20 мс** (`0x4e20` мкс).
- **Ожидание ответа (`IAMPBle.writeData` @`0x6b0a60`, таймер @`0x895704`)**:
  - Если передан `receiveCmd`, в `Map<int, BleResponseData>` сохраняется `{frame, onResult, timestampMs, retry=3}`.
  - Таймер раз в **1 с**: если ответ не пришёл за **3000 мс**, кадр повторяется (до 3 раз), после чего вызывается `onResult(false, [])`.
  - Фоновый таймер раз в **30 с** (`@0x895a04`) запрашивает заряд батареи (`CMD 0x91`).

---

## 2. Формат кадра и CRC-16 **[A]**

Подтверждено по `IAMPBle.writeData` (@`0x6b0a60`), `IAMPBle.splitCacheData` (@`0x666c90`), `getCRC` (@`0x66ba58`), `init:crcTableList` (@`0x66bf68`), `u16ToU8` (@`0x6b13ac`).

### 2.1 Структура кадра
```text
+------+------+--------+--------+--------------------------+--------+--------+
| 0xAA | 0x55 | LEN_lo | LEN_hi | PAYLOAD (LEN байт)       | CRC_hi | CRC_lo |
+------+------+--------+--------+--------------------------+--------+--------+
  [0]    [1]     [2]      [3]     [4 .. 4+LEN-1]            [N-2]    [N-1]
                                  PAYLOAD[0] = CMD
                                  PAYLOAD[1..] = DATA
```

- **Заголовок**: 2 байта `0xAA 0x55`.
- **Длина (`LEN`)**: `uint16 LE` (`[len & 0xFF, (len >> 8) & 0xFF]`), равняется длине `PAYLOAD` (включая байт `CMD`).
- **Общая длина кадра**: `total = LEN + 6` байт.
- **Приём и ресинхронизация (`splitCacheData` @`0x666c90`)**:
  - Входящие байты накапливаются в буфере (при переполнении `> 10 000` байт буфер очищается).
  - Ищется `0xAA` (за которым `0x55`), читается `LEN = b[2] | (b[3] << 8)`, проверяется наличие `LEN + 6` байт.
  - Сверяется CRC по `frame[2 : total-2]` с `frame[total-2 : total]`.
  - При совпадении вызывается `parseData(frame[4 : total-2])` → `F15Params.receive(payloadWithCmd)`.
  - Внутри `F15Params.receive` (@`0xac1888`) байт `CMD = data[0]` извлекается отдельно, а всем обработчикам передаётся `data.sublist(1)` (только `DATA` без `CMD`).
- **Кодирование чисел**: 16-битные и 32-битные поля внутри `DATA` передаются в **little-endian** (`u16ToU8`, `u8ToU32`), **кроме CRC**, которая идёт в **big-endian**.

### 2.2 Алгоритм CRC-16 (полностью верифицирован)
- **Тип**: CRC-16/CCITT (полином `0x1021`, MSB-first), `init = 0x0000`, `xorout = 0xFFFF`.
- **Область расчёта**: байты `[LEN_lo, LEN_hi, CMD, DATA...]` (т. е. `frame[2 : total-2]`, без `AA 55` и без самих 2 байт CRC).
- **Форматирование в `getCRC` (@`0x66bc14`–`0x66bd48`)**:
  1. `crc = (crc & 0xFFFF) ^ 0xFFFF`.
  2. Перевод в hex-строку и **дополнение нулями слева** (`'0' + hexStr` при `0x66bc54: stp x0, x16, [x15]`) до 4 символов.
  3. Вывод `[int(s[0:2], 16), int(s[2:4], 16)]` — **big-endian** (`CRC_hi`, `CRC_lo`).
- Все 256 значений таблицы `init:crcTableList` (@`0x66bf68`) проверены скриптом на совпадение со стандартной таблицей полинома `0x1021`.

### 2.3 Эталонная реализация на Python и контрольные кадры **[A]**
```python
def _make_crc_table(poly: int = 0x1021) -> list[int]:
    table = []
    for i in range(256):
        crc = i << 8
        for _ in range(8):
            crc = ((crc << 1) ^ poly) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
        table.append(crc)
    return table

_CRC_TABLE = _make_crc_table()

def mooer_crc16(body: bytes) -> bytes:
    crc = 0
    for b in body:
        crc = ((crc << 8) ^ _CRC_TABLE[((crc >> 8) ^ b) & 0xFF]) & 0xFFFF
    crc ^= 0xFFFF
    return bytes([(crc >> 8) & 0xFF, crc & 0xFF])  # Big-Endian

def build_frame(payload: bytes) -> bytes:
    length = len(payload)
    body = bytes([length & 0xFF, (length >> 8) & 0xFF]) + payload
    return b"\xAA\x55" + body + mooer_crc16(body)
```

Эталонные кадры (вычислены по верифицированному алгоритму):

| Команда | Payload (hex) | Полный кадр (hex) |
|---------|---------------|-------------------|
| `getDeviceInfo` (English, `lang=1`) | `01 01` | `AA 55 02 00 01 01 31 87` |
| `getDeviceInfo` (中文, `lang=0`) | `01 00` | `AA 55 02 00 01 00 21 A6` |
| `getGlobalParams` | `11` | `AA 55 01 00 11 CA DF` |
| `getPresetParamsById(1)` | `21 01` | `AA 55 02 00 21 01 37 61` |
| `getBatteryInfo` | `91` | `AA 55 01 00 91 5B 57` |

> **Обновление (Фаза 0, проверено на живом F15i FW `V1.2.0` по USB HID)**:
> - `CMD 0x29` / `0x2A` принимает и возвращает **включённый диапазон `[start_1based, end_1based]`** (например, `[0x29, 1, 40]` и `[0x29, 41, 80]`; при `start > end` усилитель возвращает `[0x2A, 0x00]`).
> - `CMD 0x66` (`getCommonFileList` ответ для GIR/GNR/Drum) состоит из последовательности **59-байтных записей**: `[file_type(1B), slot_id(u16LE), exists(1B), flag(1B), name(50B UTF-8), file_size(u32LE)]`.

---

## 3. Последовательность рукопожатия и инициализации **[A]**

```mermaid
sequenceDiagram
    participant App as App / Desktop Editor
    participant Amp as MOOER F15i
    App->>Amp: BLE Connect + Discover Services (RX=read/notify, TX=write)
    App->>Amp: Enable Notify + Request MTU
    App->>Amp: CMD 0x01 [0x01, lang=1(EN)|0(ZH)] (getDeviceInfo)
    Amp-->>App: CMD 0x02 [mode, fwType, fwVer(7B), N, presetCnt, girCnt, gnrCnt, drumCnt, looperCnt]
    Note over App: mode == 0x41 ('A') -> Application; иначе BootLoader
    App->>Amp: CMD 0x03 (getFirmwareList)
    App->>Amp: CMD 0x29 [1, min(40, presetCnt)] (getPresetNames)
    App->>Amp: CMD 0x53 [1, 1] (getLooperFileList)
    App->>Amp: CMD 0x65 [1, u16(1), u16(min(15, girCnt))] (getGirList)
    App->>Amp: CMD 0x91 (getBatteryInfo)
    App->>Amp: CMD 0xA9 (getActiveInfo)
    Note over App,Amp: Далее подгружаются GNR (0x65 type=2), Drum (0x65 type=3), GlobalParams (0x11), текущий пресет (0x21)
```

### 3.1 Детальный формат ответа `CMD 0x02` (`BootInfo.parseBaseBootInfo` @`0xac97e4`)
После снятия байта `CMD=0x02` обработчик получает массив `p`:
- `p[0]` — режим работы: `0x41` (`'A'`, сравнение с Smi `0x82`) = **Application** (`应用程序`); любое иное значение (напр. `0x42` `'B'`) = **BootLoader**.
- `p[1]` — тип прошивки (`BootInfo+0x07`).
- `p[2..8]` (7 байт, `sublist(2, 9)`) — строка версии прошивки (ASCII; `0x00` → `' '`, `0xFF` удаляется, `.trim()`).
- `p[9]` — `N` (количество следующих байт возможностей устройства).
- `p[10]` (при `N > 0`) — `presetCount` (количество пресетов, до 80).
- `p[11]` (при `N > 1`) — `girCount` (количество слотов CAB/IR).
- `p[12]` (при `N > 2`) — `gnrCount` (количество слотов MNRS AMP).
- `p[13]` (при `N > 3`) — `drumCount` (количество ритмов драм-машины).
- `p[14]` (при `N > 4`) — `looperFileCount` (количество слотов лупера).

Если `getDeviceInfo` не получает ответа после 3 попыток, приложение разрывает BLE-соединение (`IAMPBle.disconnectDevice`).

---

## 4. Полная таблица команд (TX — от редактора к F15i) **[A]**

Общий паттерн протокола: запрос имеет нечётный `CMD`, ответ усилителя — `CMD + 1` (исключение: `0x70`/`0x71` и ACK `0x4A`).

| CMD | Метод и адрес | Payload (включая CMD) | Ожидаемый ответ | Назначение |
|-----|---------------|-----------------------|-----------------|------------|
| `0x01` | `FlexBleHelper.getDeviceInfo` @`0xab4e84` | `[01, lang]` (`1`=EN, `0`=ZH) | `0x02` | Handshake, версия прошивки и лимиты слотов |
| `0x03` | `FlexBleHelper.getFirmwareList` @`0xac0d14` | `[03]` | `0x04` | Список установленных прошивок |
| `0x11` | `FlexBleHelper.getGlobalParams` @`0x83a628` | `[11]` | `0x12` | Запрос глобальных параметров (91 байт) |
| `0x13` | `FlexBleHelper.setGlobalParams` @`0x791730` | `[13, ...91 байт GlobalParams]` | — (или `0x15`) | Запись глобальных параметров, микшера, языка, **переключение текущего пресета** (`setCurrentPresetId` @`0x84a804`) |
| `0x17` | `F15GlobalParams.getFactoryEqParams` @`0x898b40` | `[17]` | `0x18` | Запрос заводского EQ |
| `0x21` | `FlexBleHelper.getPresetParamsById` @`0x6b7a94` | `[21, presetId]` (1..40/80) | `0x22` | Полное чтение пресета (имя + цепочка FX + имена GNR/GIR) |
| `0x23` | `FlexBleHelper.getFxParamsByPosition` @`0xabc6d8` | `[23, pos_1based]` | `0x24` | Чтение параметров одного слота FX |
| `0x25` | `FlexBleHelper.setFxParamsByPosition` @`0x7871d0` | `[25, pos_1based, fxType, byteLen, u16(onOff), u16(mode), u16(p0), ...]` | — | **Реал-тайм изменение ручки (`fxValueChange` @`0x796ae0`) и вкл/выкл (`fxSwitchChange` @`0x914344`)** |
| `0x29` | `FlexBleHelper.getPresetNames` @`0xabcf14` | `[29, start_1based, end_1based]` (включительно! Напр. `1..40`, `41..80` — подтверждено на F15i V1.2.0) | `0x2A` (`[2A, start, end, 20B×N]`) | Пакетный запрос имён пресетов |
| `0x2B` | `FlexBleHelper.getFxTypeState` @`0x6ba678` | `[2B]` | `0x2C` | Запрос доступности категорий FX (лимит DSP) |
| `0x2D` | `FlexBleHelper.sendFxAction` @`0x832080` | **Add**: `[2D, seq(0..49), 1, pos+1, fxType, mode]`<br>**Replace**: `[2D, seq(100..149), 2, pos+1, fxType, mode]`<br>**Delete**: `[2D, seq(50..99), 3, pos+1]`<br>**Move**: `[2D, seq(150..200), 4, from+1, to+1]` | `0x2E` | Добавление, замена, удаление и перемещение блоков в цепочке (`updateOrAndFx` @`0x843ce4`, `delFx` @`0x9160a0`, `moveFx` @`0x9152c0`) |
| `0x2F` | `F15BleHelper.savePreset` @`0x9075a8` | `[2F, pos_1based, name_utf8_padded_20B]` | `0x30` | Сохранение текущего пресета в слот с именем (ровно 20 байт UTF-8 с добивкой `0x00`) |
| `0x31` | `FlexBleHelper.selectQuickTone` @`0x8ed2ec` | `[31, idx+1]` | — | Выбор быстрого тона |
| `0x33` | `F15BleHelper.getMicInstPresetParamsById` @`0x847bac` | `[33, id]` (0..10) | `0x34` | Запрос пресета канала Mic/Inst |
| `0x37` | `FlexBleHelper.sendReplacedStatus` @`0x6ba534` | `[37, status, fxType, mode]` | `0x38` | Уведомление об открытии/закрытии экрана замены эффекта |
| `0x3B` | `FlexBleHelper.getPresetChangeParamsById` @`0x8d9f6c` | `[3B, id]` | `0x3C` | Запрос параметров смены пресета |
| `0x47` | `F15GlobalParams.switchDrumState` @`0x92cc30` | `[47, state]` | — | Старт/стоп драм-машины |
| `0x4A` | `F15Params.receive` @`0xac1dfc` | `[4A, 01]` | — | ACK приложения на входящее событие драм-машины `0x49` |
| `0x4D` | `FlexBleHelper.sendLooperAction` @`0x8fbbf8` | `[4D, action]` | — | Управление лупером (запись/воспроизведение/стоп/удаление) |
| `0x53` | `FlexBleHelper.getLooperFileList` @`0x8fbb68` | `[53, 1, 1]` | `0x54` | Запрос списка треков лупера |
| `0x61` | `FlexBleHelper.transferFile` @`0x8c1340` | `[61, fileType, u16(fileIdx), totalFrames, curFrame, u16(dataLen), ...data]` | `0x62` | Выгрузка файла на усилитель (чанки по 400 байт; кадр 0 — имя файла) |
| `0x63` | `FlexBleHelper.receiveFile` @`0x961834` | `[63, fileType, u16(fileIdx), frameIdx]` | `0x64` | Скачивание файла с усилителя |
| `0x65` | `getGirList` / `getGnrList` / `getDrumList` | `[65, type(1=GIR|2=GNR|3=Drum), u16(start), u16(count)]` | `0x66` | Список файлов GIR, GNR или Drum |
| `0x70` | `FlexBleHelper.deleteGnrGir` @`0x8349ac` | `[70, type, u16(fileIdx)]` | `0x71` | Удаление пользовательского GNR/GIR |
| `0x91` | `FlexBleHelper.getBatteryInfo` @`0x895ae0` | `[91]` | `0x92` | Запрос заряда батареи и статуса зарядки |
| `0x95` | `FlexBleHelper.setFstConnectState` @`0xaf4114` | `[95, 0|1]` | `0x96` | Подключение/отключение беспроводного футсвитча |
| `0xA1` | `FlexBleHelper.resetToFactory` @`0x816c34` | `[A1]` | `0xA2` | Сброс к заводским настройкам |
| `0xA7` | `F15BleHelper.setActiveInfo` @`0xa97244` | `[A7, u16(len), ...data]` | `0xA8` | Запись информации активации |
| `0xA9` | `FlexBleHelper.getActiveInfo` @`0xac0c94` | `[A9]` | `0xAA` | Чтение информации активации / серийного номера |
| `0xAB` | `FlexBleHelper.receivePresetData` @`0x8c8154` | `[AB, u16(frameIdx)]` (`0` = запрос числа кадров) | `0xAC` | Скачивание бинарного `.preset` с усилителя |
| `0xAD` | `FlexBleHelper.sendPresetData` @`0x8271c8` | `[AD, u16(frameIdx), u16(dataLen), ...data]` | `0xAE` | Выгрузка бинарного `.preset` на усилитель |

---

## 5. Полная таблица входящих сообщений (RX — `F15Params.receive` @`0xac1888`) **[A]**

Все ветви дерева сравнений `F15Params.receive` проверены по точному дизассемблеру (уточнены и исправлены диапазонные ветки `0x43`, `0x45`, `0x49`, `0x4E/0x4F`, `0x51`, `0x92/0x93`, `0x97`, `0x9B`).

| CMD | Обработчик | Формат `payload` (после снятия CMD) и действие |
|-----|------------|------------------------------------------------|
| `0x02` | `BootInfo.parseBaseBootInfo` @`0xac97e4` | Ответ handshake (см. §3.1) |
| `0x04` | `BootInfo.parseFirmList` @`0xabf724` | Список прошивок |
| `0x12`, `0x15` | `F15GlobalParams.parseGlobalParams` @`0xac7f3c` | 91 байт глобальных параметров (`0x12` — ответ, `0x15` — push с усилителя). Если сменился `payload[0]` (`currentPresetId`), запрашивается `0x21` |
| `0x18` | `F15GlobalParams.parseFactoryEqParams` @`0xac7e70` | Заводской EQ |
| `0x22` | `F15PresetParams.parsePresetData` @`0x84a9d0` | `[presetId(1B), name(20B UTF-8), fxBlocks..., gnr/girNames...]` |
| `0x24`, `0x27` | `F15PresetParams.parseCurrentFxParams` @`0xac790c` | `[pos_1based, fxType, byteLen, u16(onOff), u16(mode), u16(params)...]` (`0x24` — ответ, `0x27` — push при кручении ручек на усилителе) |
| `0x2A` | `F15GlobalParams.parsePresetName` @`0xac72a0` | Пакет имён пресетов |
| `0x2C` | `FlexFxSelectLogic.refreshData` @`0xabc780` | Массив доступности категорий эффектов (DSP budget) |
| `0x2E` | `F15PresetParams.actionFxListSuccess` @`0xac6e68` | `[actionSeqId, ok(1=успех)]`. Для Add/Replace запрашивает `0x23`, для Move — `0x21`, для Delete — удаляет слот локально |
| `0x30` | `F15Params.receive` @`0xac1bc8` | `[status]`. Если `status == 1`, вызывает `setCurrentPresetId(savePos)` |
| `0x34` | (callback `getMicInstPresetParamsById`) | Параметры пресета Mic/Inst (в `receive` — no-op, обрабатывается callback'ом `BleResponseData`) |
| `0x38` | `F15Params.receive` @`0xac1c30` | Лог `'替换状态回复'` (ответ на `0x37`) |
| `0x43` | `F15Params.enterPage` @`0xac6b18` | Команда переключения экрана (напр. открытие `/f15Tools` при нажатии кнопки на усилителе) |
| `0x45` | `F15Params.receive` @`0xac1c78` | Поток данных тюнера (2 элемента: нота/отклонение в центах → `refreshGlobalTunerParams`) |
| `0x49` | `F15Params.receive` @`0xac1d10` | `[playState]` — состояние воспроизведения драм-машины → обновляет UI и отправляет ACK `[0x4A, 0x01]` |
| `0x4C` | `F15Params.receive` @`0xac1e38` | Изменение списка лупера → вызывает `getLooperFileList` (`0x53`) |
| `0x4E`, `0x4F` | `F15Params.receive` @`0xac1ea4` | `[state, trackIdx?]` — состояние и трек лупера |
| `0x51` | `F15Params.receive` @`0xac2068` | `[u32LE totalMs, u32LE curMs, loadingFlag]` (≥ 9 байт) — прогресс кольца лупера |
| `0x54` | `F15GlobalParams.receiveLooperFileList` @`0xac63ec` | Список файлов лупера |
| `0x62` | `FileTransferManager.transferComplete` @`0xac5b7c` | Подтверждение кадра загрузки файла (`0x61`) |
| `0x64` | `FileTransferManager.receiveComplete` @`0xac53bc` | Кадр скачивания файла (`0x63`) |
| `0x66`, `0x69` | `F15Params.parseCommonFileList` @`0xac32d4` | Список GIR/GNR/Drum (`0x66` — ответ на `0x65`, `0x69` — push с усилителя) |
| `0x92`, `0x93` | `F15GlobalParams.parseBattery` @`0xac31f8` | `[level, chargingState]` (`0x92` — ответ на `0x91`, `0x93` — push) |
| `0x97` | `IAMPBle.refreshFstState` @`0xab73f4` | `[connected(1=да)]` — состояние беспроводного футсвитча |
| `0x9B` | `F15Params.receive` @`0xac2668` | **Режим передачи USB/PC**: `0` = открыть экран `/f15Transfer`; `1` = закрыть `/f15Transfer`; `2` = закрыть `/f15Transfer`, подождать 1 с и заново вызвать `getDeviceInfo` (`0x01`) |
| `0xA2` | `F15Params.receive` @`0xac27f4` | `[ok]` — результат Factory Reset; если `ok == 1`, заново вызывает `getDeviceInfo` (`0x01`) |
| `0xA4`, `0xA6` | (no-op) | Зарезервированные/игнорируемые пакеты |
| `0xAA` | `FlexGlobalParams.formatActiveInfo` @`0xab71b0` | Информация активации / серийный номер |
| `0xAC` | `FileTransferManager.sendPresetComplete` @`0xac2b44` | Кадр скачивания пресета (ответ на `0xAB`) |
| `0xAE` | `FileTransferManager.receivePresetComplete` @`0xac293c` | ACK выгрузки пресета (ответ на `0xAD`) |

---

## 6. Раскладка 91-байтного пакета GlobalParams (`0x12` / `0x13` / `0x15`) **[A/B]**

Извлечено из `F15GlobalParams.parseGlobalParams` (@`0xac7f3c`), `F15GlobalParams.F15GlobalParams.` (@`0x9b7434`), `F15MixerPage.seekBarLayout` (@`0x9279d8`), `LanguageManager.updateLang` (@`0x9d9634`):

| Смещение байт | Тип | Поле `F15GlobalParams` | Назначение | Уровень |
|---------------|-----|------------------------|------------|---------|
| `0` | `u8` | `+0x27` | `currentPresetId` (1-based, 1..80; изменение в `0x13` переключает пресет) | **[A]** |
| `1` | `u8` | `+0x43` | Глобальный флаг/режим (напр. Global Bypass / Output) | **[B]** |
| `2..5` | `4×u8` | `+0x53` | 4-полосный Global EQ (инициализируется `[25, 25, 25, 25]`) | **[A]** |
| `6` | `u8` | `+0x57` | Input Gain / уровень (инициализируется `25`) | **[B]** |
| `7` | `u8` | `+0x5f` | Auto Shutdown / Virtual Space | **[B]** |
| `8..27` | `20B` | `+0x6f` | Имя Bluetooth-устройства (`0x00`→`' '`, `0xFF` удаляется, trim) | **[A]** |
| `28` | `u8` | `+0xd7` | Bluetooth Audio Mute / Switch | **[A]** |
| `29` | `u8` | `+0xcf` | `bluetoothVol` — громкость Bluetooth Audio | **[A]** |
| `30` | `u8` | `+0xe7` | USB REC Mute / Switch | **[A]** |
| `31` | `u8` | `+0xdf` | `usbVol` — громкость USB-записи (`USB REC`) | **[A]** |
| `32` | `u8` | `+0xf7` | Instrument Mute / Switch | **[A]** |
| `33` | `u8` | `+0xef` | `instrumentVol` — громкость инструмента | **[A]** |
| `34..39` | `6×u8` | `+0xff..+0x13f` | Настройки драм-машины / тюнера / Mic-Inst | **[B]** |
| `40..41` | `u16 LE` | `+0x143` | Темп драм-машины (BPM, вызывает `F15ToolsDrumLogic.refreshBpmDuration`) | **[A]** |
| `42..47` | `6×u8` | `+0x147..+0x167` | Громкость/ритм драм-машины, настройки тюнера и лупера | **[B]** |
| `48..49` | `2×u8` | `+0x4b`, `+0x67` | Системные флаги (Global Bypass / CabSim / Virtual Space) | **[B]** |
| `50` | `u8` | `+0xc7` | Master Mute / Switch | **[A]** |
| `51` | `u8` | `+0xbf` | `masterLeftVol` — общая громкость Master | **[A]** |
| `52..73` | `11×u16 LE` | `+0x113..+0x13b` | 11 параметров канала Mic/Inst / Global EQ / подсветки | **[B]** |
| `74..77` | `4×u8` | `+0x73..+0x8b` | Параметры LED-подсветки / сна (`+0x73` инит. `5`) | **[B]** |
| `78..79` | `u16 LE` | `+0x93` | 16-битный системный параметр | **[B]** |
| `80` | `u8` | `+0x9b` | **Язык устройства**: `1` = English, `0` = 简体中文 | **[A]** |
| `81..86` | `3×u16 LE` | `+0xa3..+0xb3` | Системные 16-битные параметры | **[B]** |
| `87..90` | `4×u8` | `+0x17f..+0x18b` | Дополнительные флаги/настройки F15i | **[B]** |

> **Важно для реализации [A]**: При изменении любого одного глобального поля (например, `currentPresetId` или `masterLeftVol`) приложение всегда отправляет **весь 91-байтный блок** целиком через `CMD 0x13` (`sendGlobalParamsToBle`), предварительно прочитав его из усилителя (`CMD 0x11`). Редактор обязан делать `Read-Modify-Write` на основе последнего полученного пакета `0x12`/`0x15`, чтобы не затереть неизвестные поля!
