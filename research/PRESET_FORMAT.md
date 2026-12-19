# Формат и хранение пресетов MOOER F15i (`PRESET_FORMAT.md`)

> Спецификация бинарного формата пресетов в протоколе (`CMD 0x22`), файлового контейнера `.preset` (`CMD 0xAB`–`0xAE`), передачи файлов GNR/GIR (`CMD 0x61`–`0x64`), облачных сущностей JSON и рекомендуемой JSON-схемы для F15i Desktop Editor.
> Источники в `libapp.so`: `F15PresetParams.parsePresetData` (@`0x84a9d0`), `splitFxParams` (@`0x84ae40`), `F15BleHelper.savePreset` (@`0x9075a8`), `FileTransferManager` (`f15_file_transfer_manager.dart` @`0x827308`, `0x83b0ec`, `0x83b288`, `0x90b7d8`, `0xac293c`, `0xac2b44`), `F15FileUtils` (`f15_file_utils.dart`), `FlexPresetFrame` (@`0x6b5fd4`), `generated/json/f15_*.g.dart`.
> Уровни достоверности: **[A]** — подтверждено кодом APK; **[B]** — логический вывод; **[C]** — требует проверки на физическом устройстве.

---

## 1. Бинарный формат пресета в оперативном обмене (`CMD 0x22`) **[A]**

Ответ усилителя на запрос `getPresetParamsById` (`CMD 0x21 [presetId]`) приходит с `CMD 0x22`. После снятия байта команды `F15PresetParams.parsePresetData` (@`0x84a9d0`) и `splitFxParams` (@`0x84ae40`) разбирают буфер так:

```text
Offset   Size        Поле
---------------------------------------------------------------------------
0        1B          presetId (1-based, 1..80; для F15i типично 1..40/80)
1..20    20B         name (UTF-8; 0x00 -> ' ', 0xFF удаляется, .trim())
21..     переменный  Блоки FX (до 20 слотов подряд):
                       [0] seq (u8, 1-based номер слота)
                       [1] fxType (u8: 0=пусто, 1..9=категория)
                       [2] byteLen (u8: длина параметров в байтах = 2*K)
                       [3 .. 3+byteLen-1] K значений uint16 LE:
                           params[0] = ON/OFF (0|1)
                           params[1] = mode (1..N или 100+slot для GNR/GIR)
                           params[2..K-1] = значения ручек эффекта
...      1B          customTable1Count (число встроенных имён таблицы 1)
         51B × C1    Записи по 51 байту (0x33):
                       [0] slotPos (1-based)
                       [1..50] 50B ASCII имя -> fx[slotPos-1]+0x1f (GNR/GIR)
...      1B          customTable2Count (число встроенных имён таблицы 2)
         51B × C2    Записи по 51 байту (0x33):
                       [0] slotPos (1-based)
                       [1..50] 50B ASCII имя -> fx[slotPos-1]+0x1b (GNR/GIR)
```

### Сохранение и переименование пресета (`CMD 0x2F`) **[A]**
- `F15BleHelper.savePreset(name, pos0based)` (@`0x9075a8`) и `F15SaveLogic._handleInputChange` (@`0x89a8e4` → `GlobalSel.limitToMaxBytes` @`0x896a44`):
  - Имя кодируется в UTF-8, обрезается строго до **20 байт** (с учётом границ UTF-8 символов в UI) и дополняется справа нулями `0x00` до длины 20 байт.
  - Отправляется кадр `[0x2F, pos0based + 1, ...20 байт имени]`.
  - В ответе `CMD 0x30 [status]` при `status == 1` усилитель подтверждает сохранение, после чего приложение переключается на сохранённый слот (`setCurrentPresetId`).

---

## 2. Бинарный контейнер локальных/облачных файлов `.preset` **[A]**

Мобильное приложение кэширует пресеты на диске по пути `<tempDir>/f15/f15_cache.preset` (`F15FileUtils.localPresetFile`), а MNRS-файлы — как `/f15/f15_cache.gnr` и `/f15/f15_cache.gir` (`F15FileUtils.localMnrsFile`).

### 2.1 Формат файла `.preset` (подтверждён по `FileTransferManager.startToTransferPreset` @`0x83b288` и `sendPresetComplete` @`0xac2b44`)
Файл `.preset` — это **контейнер сырых фреймов передачи** без JSON-обёртки:

```text
+---------------------------+
| uint16 LE: totalFrames (N)|   2 байта
+---------------------------+
| uint16 LE: len[0]         |
| uint16 LE: len[1]         |   2 * N байт (таблица длин каждого кадра)
| ...                       |
| uint16 LE: len[N-1]       |
+---------------------------+
| bytes(len[0]): frame_1    |
| bytes(len[1]): frame_2    |   Последовательность данных кадров 1..N
| ...                       |
| bytes(len[N-1]): frame_N  |
+---------------------------+
```

### 2.2 Протокол скачивания пресета с F15i (`CMD 0xAB` / `0xAC`) **[A]**
1. Редактор запрашивает количество кадров: `TX: [0xAB, 0x00, 0x00]` (`frameIdx = 0`).
2. Усилитель отвечает: `RX: [0xAC, N_lo, N_hi]` (`totalFrames = N`).
3. Для `i = 1 .. N`:
   - `TX: [0xAB, i_lo, i_hi]`
   - `RX: [0xAC, i_lo, i_hi, dataLen_lo, dataLen_hi, ...frame_i_bytes]`
   - Проверка `rxFrameIdx == i` (иначе ошибка `'帧数不匹配'`).
4. По завершении `i == N` редактор собирает контейнер `[u16(N), u16(len_0)..u16(len_{N-1}), frame_1..frame_N]` и сохраняет его в `.preset`.

### 2.3 Протокол загрузки пресета на F15i (`CMD 0xAD` / `0xAE`) **[A]**
1. Редактор читает `.preset`, извлекает `N`, таблицу длин и массив `frames[1..N]`.
2. Для `i = 1 .. N`:
   - `TX: [0xAD, i_lo, i_hi, dataLen_lo, dataLen_hi, ...frames[i]]`
   - `RX: [0xAE, ackIdx_lo, ackIdx_hi]`
   - Проверка `ackIdx == i`, переход к `i + 1`.

### 2.4 Протокол передачи бинарных файлов GNR / GIR / Drum (`CMD 0x61`–`0x64`) **[A]**
- Размер чанка фиксирован в конструкторе `FileTransferManager._internal` (@`0x827318`): **`400` байт (`0x190`)**.
- **Выгрузка (`0x61` → ACK `0x62`)**:
  - `TX: [0x61, fileType (u8), fileIdx (u16 LE), totalFrames (u8), curFrame (u8), dataLen (u16 LE), ...data]`
  - `curFrame = 0`: в `data` передаётся имя файла (`CodeUnits` / ASCII).
  - `curFrame = 1 .. totalFrames-1`: чанки содержимого файла по ≤ 400 байт.
- **Скачивание (`0x63` → ответ `0x64`)**:
  - `TX: [0x63, fileType (u8), fileIdx (u16 LE), frameIdx (u8)]`
  - Проверки в `receiveComplete` (@`0xac53bc`): совпадение `fileType`, `fileIdx`, непустота файла, совпадение `frameIdx` и `dataLen`.

---

## 3. Облачные сущности MOOER Tone Cloud (из `generated/json/f15_*.g.dart`) **[A]**

В мобильном приложении JSON используется для **метаданных облака**, а сами бинарные данные пресета/бэкапа/GNR/GIR хранятся по URL (`pe_file_url`, `gnr_url`, `gir_url`):

| Сущность | Подтверждённые JSON-поля **[A]** |
|----------|----------------------------------|
| `F15BackupEntity` | `pe_file_url`, `pe_back_time` |
| `F15CloudPresetModel` | `id`, `pe_author_id`, `pe_author_name`, `pe_author_img`, `pe_title`, `pe_description`, `pe_upload_time`, `pe_preview`, `pe_cid`, `pe_download`, `pe_file_url`, `is_artists`, `gir`, `gnr`, `gnr_url`, `gir_url`, `app_version`, `firmware_version`, `pe_pid` |
| `F15PresetClassEntity` | `id`, `zh_name`, `en_name`, `style`, `nameList` |
| `F15AiPresetResultEntity` | `task_id`, `status`, `file_paths: [{file_name, file_path}]`, `message`, `isMatch` |

---

## 4. JSON-схема для F15i Desktop Editor (по подтверждённым полям протокола) **[A/B]**

Для удобного локального хранения, версионирования в Git, обмена и редактирования в Windows-редакторе рекомендуется сохранять **и** нативный бинарный `.preset` (для 100%-совместимого бэкапа через `0xAB`/`0xAD`), **и** человекочитаемый `.f15preset.json`, содержащий только подтверждённые поля протокола `CMD 0x22`:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "F15iPreset",
  "type": "object",
  "required": ["formatVersion", "deviceModel", "presetId", "name", "chain"],
  "properties": {
    "formatVersion": { "type": "integer", "const": 1 },
    "deviceModel": { "type": "string", "const": "F15i" },
    "firmwareVersion": { "type": "string" },
    "presetId": { "type": "integer", "minimum": 1, "maximum": 80 },
    "name": { "type": "string", "maxLength": 20, "description": "UTF-8, max 20 bytes" },
    "chain": {
      "type": "array",
      "maxItems": 20,
      "items": {
        "type": "object",
        "required": ["position", "fxType", "enabled", "mode", "params"],
        "properties": {
          "position": { "type": "integer", "minimum": 1, "maximum": 20 },
          "fxType": { "type": "integer", "minimum": 0, "maximum": 9 },
          "enabled": { "type": "boolean" },
          "mode": { "type": "integer", "minimum": 0, "maximum": 255 },
          "params": {
            "type": "array",
            "items": { "type": "integer", "minimum": 0, "maximum": 65535 }
          },
          "customGnrName": { "type": "string", "maxLength": 50 },
          "customGirName": { "type": "string", "maxLength": 50 }
        }
      }
    }
  }
}
```
