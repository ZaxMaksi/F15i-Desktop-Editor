# База эффектов, DSP и цепочка сигнала MOOER F15i (`EFFECTS_DATABASE.md`)

> Полный справочник всех 9 категорий эффектов, 124 встроенных моделей + динамических слотов MNRS GNR/GIR, параметров, диапазонов, ID и правил цепочки сигнала.
> Источники в `libapp.so`: `F15FxState` (`f15i/global/state/fx_state.dart` @`0x9b064c`–`0x9b70a0`, `0xac41c8`), `F15PresetParams` (`splitFxParams` @`0x84ae40`, `parseCurrentFxParams` @`0xac790c`), `FxModelDesc` (`common/fx/fx_model_desc.dart`, `ConstMap` rid=123794), `TranslationService` (`lang_en_US` rid=123795).
> Все данные имеют уровень достоверности **[A]**, если не указано иное.

---

## 1. Архитектура цепочки сигнала и кодирование слотов **[A]**

### 1.1 Структура цепочки
- Пресет содержит **свободно переупорядочиваемую** (movable) последовательность блоков FX (`List<F15FxDataParamsModel>`), поддерживается разбор до **20 слотов** (`splitFxParams` @`0x84aeb8: cmp x0, #0x14`).
- Каждый слот в протоколе (`CMD 0x22`, `0x24`, `0x25`, `0x27`) описывается полями:
  - `pos_1based` (`u8`) — позиция слота в цепочке (`1..N`).
  - `fxType` (`u8`) — категория модуля (`0` = пустой слот, `1..9` = активная категория).
  - `byteLen` (`u8`) — длина массива параметров в байтах (`2 × params.length`).
  - `params` (`uint16 LE[]`):
    - `params[0]` — **ON/OFF** (`0` = выключен, `1` = включён).
    - `params[1]` — **`mode` (ID модели)**:
      - Для встроенных моделей: **0-based индекс (`0..N-1`) в wire-протоколе** — **подтверждено на живом MOOER F15i FW `V1.2.0`!** (Например, в пресете `#28 'Classic Metal'`: `EQ mode=0` = `5 Bands EQ`, `EQ mode=1` = `Custom EQ`, `REVERB mode=0` = `Room`, `DYNA mode=2` = `Noise Killer`; в пресете `#1 'British J800 Clean'`: `DYNA mode=0` = `Red Comp`, `MOD mode=10` = `Ana Chorus`. Таблицы в разделе 4 ниже пронумерованы с `1..N` по порядковому номеру в массиве — при сопоставлении с проводом `wire_mode = table_index - 1`!)
      - Для пользовательских/заводских MNRS-файлов (`GNR` в AMP и `GIR` в CAB): **`mode >= 100` (`0x64`)**, индекс слота = `mode - 100` (`@0x9139e8`); значение **`200` (`0xC8`)** зарезервировано под встроенный в пресет MNRS-блок (подтверждено на живом пресете `#4 'Marshall Jcm800 solo'`: `AMP mode=200`, `CAB mode=200`).
    - `params[2 + k]` — значение `k`-й ручки (`k = 0, 1, ...`, соответствует аргументу `paramIndex` в `fxValueChange` @`0x796b48: add x6, x2, #2`).

### 1.2 DSP-бюджет и ограничения слотов
- У каждой модели `F15FxItemModel` поле `+0x17` хранит **DSP-вес** (`1` — стандартный; `2` — повышенный):
  - **Вес `2`**: `Ana Chorus`, `Tri Chorus`, `Crystal` (Delay), `Rainbow` (Delay), `Shimmer` (Reverb), а также все **MNRS GNR**-модели усилителей (`refreshGnrGirData` @`0xac4b64`).
  - **Вес `1`**: все остальные 119 встроенных моделей и все `GIR` кабинеты.
- Перед добавлением/заменой эффекта приложение запрашивает у усилителя актуальное состояние доступности категорий через `CMD 0x2B` → `CMD 0x2C` (`FlexFxSelectLogic.refreshData` @`0xabc780`), так как окончательный контроль DSP-ресурсов выполняет прошивка F15i.

### 1.3 Независимый канал Mic/Inst **[A]**
Помимо основной гитарной цепи, F15i имеет отдельный канал **Mic / Instrument** (`F15GlobalParams.initF15MicInstList` @`0xaca820`, `F15MicInstFactoryView`), с пресетами (`Pop`, `Jazz`, `Rock`, `Funk`, `Country` и др., `CMD 0x33`/`0x34`) и фиксированным набором из 5 модулей: **`EQ → COMP → MOD → DELAY → REVERB`**.

---

## 2. Сводная таблица категорий (`fxType` 1..9) **[A]**

| `fxType` | Метод-конструктор | Категория | Встроенных моделей | Динамические слоты |
|----------|-------------------|-----------|--------------------|--------------------|
| `1` | `createOdList` @`0x9b6cec` | **OD / DS** (Overdrive / Distortion) | 22 | — |
| `2` | `createAmpList` @`0x9b65ec` | **AMP** (Preamp / Amp) | 55 | + MNRS **GNR** (`CMD 0x65 type=2`) |
| `3` | `createCabList` @`0x9b65b4` | **CAB** (Cabinet / IR) | 0 (все с устройства) | **GIR** (`CMD 0x65 type=1`) |
| `4` | `createDynaList` @`0x9b5fb0` | **DYNA** (Comp / Noise Gate) | 4 | — |
| `5` | `createFilterList` @`0x9b5a1c` | **FILTER** (Wah / Filter) | 3 | — |
| `6` | `createModList` @`0x9b4020` | **MOD** (Modulation) | 17 | — |
| `7` | `createDelayList` @`0x9b2c50` | **DELAY** | 12 | — |
| `8` | `createReverbList` @`0x9b1aa8` | **REVERB** | 9 | — |
| `9` | `createEqList` @`0x9b0808` | **EQ** | 2 | — |
| **Всего** | | **9 категорий** | **124 встроенных** | **+ GNR / GIR** |

---

## 3. Шкалы и правила кодирования параметров (`F15FxState.getParams`) **[A]**

Если не указано иное, параметр имеет шкалу **`0..100`** (101 дискретное значение, `params[2+k] = 0..100`).
Специальные шкалы (в протоколе передаётся **индекс** или **значение** в списке, сгенерированном `getParams` @`0x9b1658`):
- **EQ Gain**: `-16.0 .. +16.0 dB`, шаг `0.5 dB` (65 значений).
- **EQ Q**: `0.2 .. 10.0`, шаг `0.1`.
- **Частоты EQ/CAB** (адаптивный шаг из `getParams`: диапазоны с точками `100`, `1000`, `10000`, `20000` Гц):
  - `Band 1 Freq`: `40 .. 600 Hz`
  - `Band 2 Freq`: `200 .. 2000 Hz`
  - `Band 3 Freq`: `600 .. 7000 Hz`
  - `Band 4 Freq`: `1500 .. 20000 Hz`
  - `Low Cut` (CAB / Custom EQ): `OFF`, `20 .. 600 Hz`
  - `High Cut` (CAB / Custom EQ): `2000 .. 20000 Hz`, `OFF`
- **Reverb Pre Delay**: `0 .. 200 ms` (201 значение).
- **Delay Time**:
  - Стандартная шкала: `40 .. 2500 ms`
  - Расширенная шкала: `300 .. 4000 ms`
- **Mod Poly Shift Pitch**: `-12.0 .. +12.0`, шаг `0.1`.
- **Mod Detune Pitch**: `-100 .. +100 Cent`.

---

## 4. Полный каталог моделей и параметров **[A]**

### 4.1 Категория `1` — OD / DS (22 модели)
**Общие параметры для всех 22 моделей**: `p0 = Gain (0..100)`, `p1 = Tone (0..100)`, `p2 = Vol (0..100)`. DSP-вес = `1`.

| `mode` | Ключ | Название | Прототип (`FxModelDesc`) |
|--------|------|----------|--------------------------|
| 1 | `fxOdPureBooost` | Pure Boost | Based on MOOER® Pure Boost |
| 2 | `fxOdFlexBoost` | Flex Boost | Based on MOOER® Flex Boost |
| 3 | `fxOdTubeDr` | Tube DR | Based on B.K. Butler® Tubedrive |
| 4 | `fxOd808` | 808 | Based on IBANEZ® TS808 |
| 5 | `fxOdGoldClon` | Gold Clon | Based on Klon® Centaur Gold |
| 6 | `fxOdDDrive` | D-Drive | Based on Barber® Direct Drive |
| 7 | `fxOdJimmyOd` | Jimmy OD | Based on Paul Cochrane® Timmy OD |
| 8 | `fxOdFullDr` | Full DR | Based on Fulltone® Fulldrive 2 |
| 9 | `fxOdBeebeePre` | Beebee Pre | Based on Xotic® BB Preamp |
| 10 | `fxOdBeebee` | Beebee+ | Based on Xotic® BB Plus |
| 11 | `fxOdBlackRat` | Black Rat | Based on ProCo® Rat |
| 12 | `fxOdGreyFaze` | Grey Faze | Based on MOOER® Grey Faze |
| 13 | `fxOdMuffy` | Muffy | Based on EHX® Big Muff |
| 14 | `fxOdFullDs` | Full DS | Based on Fulltone® GT-500 |
| 15 | `fxOdShred` | Shred | Based on Marshall® Shred Master |
| 16 | `fxOdRiet` | Riet | Based on Suhr® Riot |
| 17 | `fxOdMtlZone` | MTL Zone | Based on BOSS® Metal Zone |
| 18 | `fxOdMtlMaster` | MTL Master | Based on Digitech® Metal Master |
| 19 | `fxOdObsessiveDist` | Obsessive Dist | Based on Fulltone® OCD |
| 20 | `fxOdOdr1` | ODR 1 | Based on NOBELS® ODR-1 Drive |
| 21 | `fxOdBeOd` | BE OD | Based on FRIEDMAN® BE-OD Distortion |
| 22 | `fxOdSolo` | Solo | Based on MOOER® Solo |

### 4.2 Категория `2` — AMP (55 встроенных моделей + MNRS GNR)
**Общие параметры для всех встроенных и GNR-моделей**: `p0 = Gain`, `p1 = Bass`, `p2 = Mid`, `p3 = Treble`, `p4 = Presence`, `p5 = Master` (все `0..100`).
DSP-вес: `1` для встроенных (1..55), **`2`** для пользовательских **MNRS GNR** (`mode = 100 + slotIdx`, `mode = 200` — встроенный слот пресета).

| `mode` | Название | Прототип (`FxModelDesc`) | `mode` | Название | Прототип (`FxModelDesc`) |
|--------|----------|--------------------------|--------|----------|--------------------------|
| 1 | 65 US DLX | Fender® 65 Deluxe Reverb | 29 | Koche OD | Koch® Powertone OD |
| 2 | 65 US TW | Fender® 65 Twin Reverb | 30 | J800 | Marshall® JCM800 |
| 3 | 59 US Bass | Fender® 59 Bassman | 31 | J900 | Marshall® JCM900 |
| 4 | US Sonic | Fender® Super Sonic | 32 | PLX 100 | Marshall® Plexi 100 |
| 5 | US Blues CL | Fender® Blues Deluxe Clean | 33 | E650 DS | ENGL® E650 Distortion |
| 6 | US Blues OD | Fender® Blues Deluxe OD | 34 | Powerbell DS | ENGL® Powerball E645 DS |
| 7 | E650 CL | ENGL® E650 Clean | 35 | Blacknight DS | ENGL® Blackmore Sig. DS |
| 8 | Powerbell CL | ENGL® Powerball E645 Clean | 36 | Mark III DS | MESA Boogie® MARK III DS |
| 9 | Blacknight CL | ENGL® Blackmore Sig. Clean | 37 | Mark V DS | MESA Boogie® MARK V DS |
| 10 | Mark III CL | MESA Boogie® MARK III Clean | 38 | Tri Rec DS | MESA Boogie® Triple Rectifier DS |
| 11 | Mark V CL | MESA Boogie® MARK V Clean | 39 | Rockvrb DS | Orange® Rockerverb DS |
| 12 | Tri Rec CL | MESA Boogie® Triple Rectifier CL | 40 | Citrus 30 | Orange® AD30 |
| 13 | Rockvrb CL | Orange® Rockerverb Clean | 41 | Citrus 50 | Orange® OR50 |
| 14 | Dr Zee 18 JR | DR.Z® Maz18 Jr | 42 | Slow 100 CR | Soldano® SLO-100 Crunch |
| 15 | Dr Zee Reck | DR.Z® Z-Wreck | 43 | Slow 100 DS | Soldano® SLO-100 Distortion |
| 16 | Jet 100H CL | Jet City® JCA100H Clean | 44 | Jet 100H OD | Jet City® JCA100H OD |
| 17 | Jazz 120 | Roland® JC-120 | 45 | PV 5050 DS | Peavey® 5150 Distortion |
| 18 | UK 30 CL | VOX® AC30 Clean | 46 | Regal Tone OD2 | Tone King® Falcon Lead |
| 19 | UK 30 OD | VOX® AC30 Overdrive | 47 | Carol OD | Two Rock® Coral OD |
| 20 | HWT 103 | Hiwatt® DR-103 | 48 | EV 5050 DS | EVH® 5150 Distortion |
| 21 | PV 5050 CL | Peavey® 5150 Clean | 49 | HT Club DS | Blackstar® HT Stage 100 DS |
| 22 | Regal Tone CL | Tone King® Falcon Rhythm | 50 | Hugen OD | Diezel® Hagen OD |
| 23 | Regal Tone OD1 | Tone King® Falcon Tweed | 51 | Hugen DS | Diezel® Hagen Distortion |
| 24 | Carol CL | Two Rock® Coral Clean | 52 | Koche DS | Koch® Powertone DS |
| 25 | Cardeff | Two Rock® Cardiff | 53 | Mvrkbass 500 | Markbass® R500 (Bass) |
| 26 | EV 5050 CL | EVH® 5150 Clean | 54 | Ampog SVT 4 | Ampeg® SVT 4 Pro (Bass) |
| 27 | HT Club CL | Blackstar® HT Stage 100 CL | 55 | Akuila 750 CL | Aguilar® DB750 Low Gain (Bass) |
| 28 | Hugen CL | Diezel® Hagen Clean | 100+ | GNR (`fxAmpGnr`) | Пользовательские/заводские MNRS-захваты с устройства |

### 4.3 Категория `3` — CAB / IR (динамический список GIR с устройства)
`createCabList` возвращает пустой список; фактический список формируется в `refreshGnrGirData` из ответа `CMD 0x65 (type=1)` (`getGirList`). DSP-вес = `1`.
**Параметры всех CAB/GIR**:
- `p0 = Level` (`0..100`)
- `p1 = Low Cut` (`OFF`, `20..600 Hz`)
- `p2 = High Cut` (`2000..20000 Hz`, `OFF`)

### 4.4 Категория `4` — DYNA (4 модели)
DSP-вес = `1`. Все параметры `0..100`.

| `mode` | Ключ | Название | Параметры (`p0, p1, ...`) | Описание |
|--------|------|----------|---------------------------|----------|
| 1 | `fxDynaRedComp` | Red Comp | `Sensitivity`, `Level` | 2-ручечный компрессор |
| 2 | `fxDynaYellowComp` | Yellow Comp | `Attack`, `Ratio`, `Threshold`, `Level` | 4-ручечный компрессор |
| 3 | `fxDynaNoiseKiller` | Noise Killer | `Threshold`, `Level` | Жёсткий шумоподавитель |
| 4 | `fxDynaIntelReducer` | Intel Reducer | `Threshold`, `Depth`, `Level` | Интеллектуальный шумоподавитель |

### 4.5 Категория `5` — FILTER (3 модели)
DSP-вес = `1`. Все параметры `0..100`.

| `mode` | Ключ | Название | Параметры (`p0, p1, ...`) | Описание |
|--------|------|----------|---------------------------|----------|
| 1 | `fxGateTouchWah` | Touch Wah | `Attack`, `Peak`, `Sensitivity`, `Level` | Динамический огибающий auto-wah |
| 2 | `fxGateAutoWah` | Auto Wah | `Rate`, `Peak`, `Range`, `Level` | Модулированный auto-wah |
| 3 | `fxModQFilter` | Q-Filter | `Rate`, `Q`, `Mix` | Статический notch/wah-фильтр |

### 4.6 Категория `6` — MOD (17 моделей)

| `mode` | Ключ | Название | Вес | Параметры (`p0, p1, ...`) | Прототип / описание |
|--------|------|----------|-----|---------------------------|---------------------|
| 1 | `fxModPhaser` | Phaser | 1 | `Rate`, `Level`, `Depth` | MOOER® Ninety Orange |
| 2 | `fxModStepPhaser` | Step Phaser | 1 | `Rate`, `Level`, `Depth` | Ступенчатый фейзер |
| 3 | `fxModFlanger` | Flanger | 1 | `Rate`, `Mix`, `Feedback` | MOOER® E-Lady |
| 4 | `fxModJetFlanger` | Jet Flanger | 1 | `Rate`, `Mix`, `Feedback` | MOOER® Jet Flanger |
| 5 | `fxModTremolo` | Tremolo | 1 | `Rate`, `Mix`, `Tone` | MOOER® Trelicopter |
| 6 | `fxModStutter` | Stutter | 1 | `Rate`, `Mix`, `Tone` | Прерывистый гейт-эффект |
| 7 | `fxModVibrato` | Vibrato | 1 | `Rate`, `Mix`, `Tone` | Модуляция высоты тона |
| 8 | `fxModRotary` | Rotary | 1 | `Rate`, `Mix`, `Tone` | Вращающийся динамик Leslie |
| 9 | `fxModRing` | Ring | 1 | `Rate`, `Mix`, `Tone` | Кольцевой модулятор |
| 10 | `fxModPitchShift` | Poly Shift | 1 | `Mix`, `Tone`, `Pitch (-12.0..+12.0, шаг 0.1)` | Полифонический питч-шифтер |
| 11 | `fxModAnaChorus` | Ana Chorus | **2** | `Rate`, `Mix`, `Tone`, `Depth` | Аналоговый хорус |
| 12 | `fxModTriChorus` | Tri Chorus | **2** | `Rate`, `Mix`, `Tone`, `Depth` | Многоступенчатый хорус |
| 13 | `fxModLofi` | Lofi | 1 | `Sample`, `Mix`, `Bit` | Биткрашер / понижение частоты |
| 14 | `fxModSlowGear` | Slow Gear | 1 | `Rise`, `Level` | Автоматический swell громкости |
| 15 | `fxModPanner` | Panner | 1 | `Rate`, `Tone`, `Depth`, `Duty` | Стерео-панорамирование |
| 16 | `fxModDetune` | Detune | 1 | `Pitch (-100..+100 Cent)`, `Tone`, `Mix` | Тонкая расстройка высоты |
| 17 | `fxModOctave` | Octave | 1 | `Sub`, `Sub Tone`, `Upper`, `Upper Tone`, `Dry` | Октавер ±1 октава |

### 4.7 Категория `7` — DELAY (12 моделей)

| `mode` | Ключ | Название | Вес | Параметры (`p0, p1, ...`) | Описание |
|--------|------|----------|-----|---------------------------|----------|
| 1 | `fxDelayDigital` | Digital | 1 | `Level`, `Feedback`, `Time (ms)` | Цифровой дилей 80-х |
| 2 | `fxDelayAnalog` | Analog | 1 | `Level`, `Feedback`, `Time (ms)` | BBD аналоговый дилей |
| 3 | `fxDelayRealEcho` | Real Echo | 1 | `Level`, `Feedback`, `Time (ms)` | Натуральное эхо |
| 4 | `fxDelayTape` | Tape | 1 | `Level`, `Feedback`, `Time (ms)` | Ленточное эхо 70-х |
| 5 | `fxDelayMod` | Mod | 1 | `Level`, `Feedback`, `Time (ms)` | Дилей с модуляцией |
| 6 | `fxDelayReverse` | Reverse | 1 | `Level`, `Feedback`, `Time (ms)` | Реверсивный дилей |
| 7 | `fxDelayPingPong` | PingPong | 1 | `Level`, `Feedback`, `Time (ms)` | Стерео Ping-Pong дилей |
| 8 | `fxDelayCrystal` | Crystal | **2** | `Level`, `Feedback`, `Time (ms)`, `Depth`, `Rate` | Шиммер-питч дилей |
| 9 | `fxDelayRainbow` | Rainbow | **2** | `Level`, `Feedback`, `Time (ms)`, `Depth`, `Rate` | Спецэффект питч-дилей |
| 10 | `fxDelayVintageDelay` | Vintage Delay | 1 | `Level`, `Feedback`, `Time (ms)`, `Bit`, `S-Rate` | Лоу-бит дилей |
| 11 | `fxDelayGalaxyDelay` | Galaxy Delay | 1 | `Level`, `Feedback`, `Time (ms)`, `Mod Rate`, `Mod Depth`, `Attack` | Swell-дилей с модуляцией |
| 12 | `fxDelaySweep` | Sweep | 1 | `Level`, `Feedback`, `Time (ms)`, `Rate`, `Range` | Дилей с модулируемым фильтром |

### 4.8 Категория `8` — REVERB (9 моделей)
`Pre Delay` у всех моделей: `0..200 ms`, остальные параметры `0..100`.

| `mode` | Ключ | Название | Вес | Параметры (`p0, p1, ...`) | Описание |
|--------|------|----------|-----|---------------------------|----------|
| 1 | `fxReverbRoom` | Room | 1 | `Pre Delay`, `Level`, `Decay`, `Tone` | Малая комната |
| 2 | `fxReverbHall` | Hall | 1 | `Pre Delay`, `Level`, `Decay`, `Tone` | Концертный зал |
| 3 | `fxReverbPlate` | Plate | 1 | `Pre Delay`, `Level`, `Decay`, `Tone` | Студийный plate |
| 4 | `fxReverbSpring` | Spring | 1 | `Pre Delay`, `Level`, `Decay`, `Tone` | Пружинный ревербератор |
| 5 | `fxReverbMod` | Mod | 1 | `Pre Delay`, `Level`, `Decay`, `Tone` | Реверб с модуляцией |
| 6 | `fxReverbShimmer` | Shimmer | **2** | `Pre Delay`, `Level`, `Decay`, `Tone` | Шиммер-реверб |
| 7 | `fxReverbFlReverb` | Fl-Reverb | 1 | `Pre Delay`, `Level`, `Decay`, `Tone`, `Rate`, `Feedback`, `Mod Delay`, `Mod Level` | Реверб с фленджером |
| 8 | `fxReverbReverse` | Reverse Reverb | 1 | `Pre Delay`, `Level`, `Decay`, `Tone` | Обратный реверб |
| 9 | `fxReverbDistReverb` | Dist Reverb | 1 | `Pre Delay`, `Level`, `Decay`, `Tone`, `Gain`, `Dist Level` | Реверб с перегрузом |

### 4.9 Категория `9` — EQ (2 модели)
DSP-вес = `1`.

| `mode` | Ключ | Название | Параметры (`p0, p1, ...`) |
|--------|------|----------|---------------------------|
| 1 | `fxEqFiveBandsEq` | 5 Bands EQ | `100Hz (±16 dB)`, `250Hz (±16 dB)`, `630Hz (±16 dB)`, `1.6kHz (±16 dB)`, `4kHz (±16 dB)`, `Level (0..100)` |
| 2 | `fxEqCustomEq` | Custom EQ | `Band1 Gain/Freq(40..600Hz)/Q(0.2..10)`, `Band2 Gain/Freq(200..2kHz)/Q`, `Band3 Gain/Freq(600..7kHz)/Q`, `Band4 Gain/Freq(1.5k..20kHz)/Q`, `Low Cut (OFF/20..600Hz)`, `High Cut (2k..20kHz/OFF)`, `Level (0..100)` |
