"""Complete MOOER F15i effects catalog: 9 categories, 124 built-in models, parameters, and scales.

Verified against MOOER iAMP 2.0.0 (`F15FxState` in `libapp.so`) and live MOOER F15i FW V1.2.0:
  - Built-in wire `mode` indices are 0-based (`0 .. N-1`).
  - Custom MNRS GNR (AMP, fx_type=2) and GIR (CAB, fx_type=3) slots use `mode = 100 + slot_idx`
    (with `mode == 200` representing a preset-embedded MNRS model).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class ParamSpec:
    """Metadata and formatting for a single FX knob parameter."""

    name: str
    min_val: int = 0
    max_val: int = 100
    unit: str = ""
    formatter: Callable[[int], str] | None = None

    def format_value(self, raw: int) -> str:
        if self.formatter is not None:
            return self.formatter(raw)
        return f"{raw} {self.unit}".strip() if self.unit else str(raw)


@dataclass(frozen=True)
class FxModelSpec:
    """One effect model within a category (`fx_type` 1..9)."""

    fx_type: int
    mode: int  # 0-based wire mode for built-ins (or >= 100 for MNRS GNR/GIR)
    name: str
    description: str
    params: tuple[ParamSpec, ...]
    dsp_weight: int = 1
    original_name: str = ""

    def display_name(self, use_original: bool = False) -> str:
        """Return either the MOOER name or the original prototype name."""
        if use_original and self.original_name:
            return self.original_name
        return self.name

    def display_description(self, use_original: bool = False) -> str:
        """Return contextual description matching the active naming mode."""
        if use_original and self.original_name and self.original_name != self.name:
            return f"MOOER name: {self.name}"
        return self.description


@dataclass(frozen=True)
class CategorySpec:
    fx_type: int
    short_name: str
    display_name: str
    color_hex: str


# ---------------------------------------------------------------------------
# Formatters for special F15i parameter scales
# ---------------------------------------------------------------------------

def _fmt_eq_gain(raw: int) -> str:
    # 0..64 -> -16.0 .. +16.0 dB (step 0.5 dB, center=32 -> 0.0 dB)
    db = (raw - 32) * 0.5
    sign = "+" if db > 0 else ""
    return f"{sign}{db:.1f} dB"


def _fmt_eq_q(raw: int) -> str:
    # 0..98 or 2..100 -> display Q cleanly
    return f"{raw / 10.0:.1f}"


def _fmt_low_cut(raw: int) -> str:
    return "OFF" if raw <= 0 else f"{raw} Hz"


def _fmt_high_cut(raw: int) -> str:
    return "OFF" if raw <= 0 or raw > 20000 else f"{raw} Hz"


def _fmt_pitch_semi(raw: int) -> str:
    # -12.0 .. +12.0 semitones (0..240 -> (raw - 120) / 10)
    semi = (raw - 120) / 10.0
    sign = "+" if semi > 0 else ""
    return f"{sign}{semi:.1f} st"


def _fmt_detune_cent(raw: int) -> str:
    # -100 .. +100 cents (0..200 -> raw - 100)
    cent = raw - 100
    sign = "+" if cent > 0 else ""
    return f"{sign}{cent} ct"


# ---------------------------------------------------------------------------
# Category palette & display names (matches MOOER iAMP F15i pedalboard color coding)
# ---------------------------------------------------------------------------

CATEGORIES: dict[int, CategorySpec] = {
    1: CategorySpec(1, "OD/DS", "OD / DS", "#D97706"),      # Amber / Orange
    2: CategorySpec(2, "AMP", "AMP", "#DC2626"),            # Crimson Red
    3: CategorySpec(3, "CAB", "CAB / IR", "#9333EA"),       # Purple
    4: CategorySpec(4, "DYNA", "DYNA", "#2563EB"),          # Blue
    5: CategorySpec(5, "FILTER", "FILTER", "#0891B2"),      # Cyan
    6: CategorySpec(6, "MOD", "MOD", "#0D9488"),            # Teal
    7: CategorySpec(7, "DELAY", "DELAY", "#16A34A"),        # Green
    8: CategorySpec(8, "REVERB", "REVERB", "#4F46E5"),      # Indigo
    9: CategorySpec(9, "EQ", "EQ", "#CA8A04"),              # Gold
}


# ---------------------------------------------------------------------------
# Reusable parameter layouts
# ---------------------------------------------------------------------------

_P_OD: tuple[ParamSpec, ...] = (
    ParamSpec("Gain"),
    ParamSpec("Tone"),
    ParamSpec("Vol"),
)

_P_AMP: tuple[ParamSpec, ...] = (
    ParamSpec("Gain"),
    ParamSpec("Bass"),
    ParamSpec("Mid"),
    ParamSpec("Treble"),
    ParamSpec("Presence"),
    ParamSpec("Master"),
)

_P_CAB: tuple[ParamSpec, ...] = (
    ParamSpec("Level"),
    ParamSpec("Low Cut", 0, 600, "Hz", _fmt_low_cut),
    ParamSpec("High Cut", 0, 20000, "Hz", _fmt_high_cut),
)

_P_DELAY_STD: tuple[ParamSpec, ...] = (
    ParamSpec("Level"),
    ParamSpec("Feedback"),
    ParamSpec("Time", 40, 2500, "ms"),
)

_P_DELAY_PITCH: tuple[ParamSpec, ...] = (
    ParamSpec("Level"),
    ParamSpec("Feedback"),
    ParamSpec("Time", 40, 2500, "ms"),
    ParamSpec("Depth"),
    ParamSpec("Rate"),
)

_P_REVERB_STD: tuple[ParamSpec, ...] = (
    ParamSpec("Pre Delay", 0, 200, "ms"),
    ParamSpec("Level"),
    ParamSpec("Decay"),
    ParamSpec("Tone"),
)

_P_EQ_5BAND: tuple[ParamSpec, ...] = (
    ParamSpec("100 Hz", 0, 64, "dB", _fmt_eq_gain),
    ParamSpec("250 Hz", 0, 64, "dB", _fmt_eq_gain),
    ParamSpec("630 Hz", 0, 64, "dB", _fmt_eq_gain),
    ParamSpec("1.6 kHz", 0, 64, "dB", _fmt_eq_gain),
    ParamSpec("4 kHz", 0, 64, "dB", _fmt_eq_gain),
    ParamSpec("Level"),
)

_P_EQ_CUSTOM: tuple[ParamSpec, ...] = (
    ParamSpec("B1 Gain", 0, 64, "dB", _fmt_eq_gain),
    ParamSpec("B1 Freq", 40, 600, "Hz"),
    ParamSpec("B1 Q", 2, 100, "", _fmt_eq_q),
    ParamSpec("B2 Gain", 0, 64, "dB", _fmt_eq_gain),
    ParamSpec("B2 Freq", 200, 2000, "Hz"),
    ParamSpec("B2 Q", 2, 100, "", _fmt_eq_q),
    ParamSpec("B3 Gain", 0, 64, "dB", _fmt_eq_gain),
    ParamSpec("B3 Freq", 600, 7000, "Hz"),
    ParamSpec("B3 Q", 2, 100, "", _fmt_eq_q),
    ParamSpec("B4 Gain", 0, 64, "dB", _fmt_eq_gain),
    ParamSpec("B4 Freq", 1500, 20000, "Hz"),
    ParamSpec("B4 Q", 2, 100, "", _fmt_eq_q),
    ParamSpec("Low Cut", 0, 600, "Hz", _fmt_low_cut),
    ParamSpec("High Cut", 0, 20000, "Hz", _fmt_high_cut),
    ParamSpec("Level"),
)


def _build_catalog() -> dict[int, list[FxModelSpec]]:
    # 1. OD / DS (22 models, 0-based wire modes 0..21)
    # Aligned with docs/mooer_f15i.md: (mooer_name, original_name, manual_desc)
    od_rows = [
        ("Pure Boost", "MOOER Pure Boost", "Based on MOOER Pure Boost"),
        ("Flex Boost", "MOOER Flex Boost", "Based on MOOER Flex Boost"),
        ("Tube DR", "B.K. Butler Tube drive", "Based on B.K. Butler Tube drive"),
        ("808", "IBANEZ TS808", "Based on IBANEZ TS808 overdrive"),
        ("Gold Clon", "Klon Centaur Gold", "Based on Klon Centaur Gold overdrive"),
        ("D-Drive", "Barber Direct Drive", "Based on Barber Direct Drive overdrive"),
        ("Jimmy OD", "Paul Cochrane Timmy OD", "Based on Paul Cochrane Timmy OD overdrive"),
        ("Full DR", "Fulltone Fulldrive 2", "Based on Fulltone Fulldrive 2 overdrive"),
        ("Beebee Pre", "Xotic BB Preamp", "Based on Xotic BB Preamp overdrive"),
        ("Beebee+", "Xotic BB Plus", "Based on Xotic BB Plus overdrive"),
        ("Black Rat", "ProCo Rat", "Based on ProCo Rat distortion"),
        ("Grey Faze", "MOOER Grey Faze", "Based on MOOER Grey Faze fuzz"),
        ("Muffy", "EHX Big Muff", "Based on EHX Big Muff fuzz"),
        ("Full DS", "Fulltone GT-500", "Based on Fulltone GT-500 distortion"),
        ("Shred", "Marshall Shred Master", "Based on Marshall Shred Master distortion"),
        ("Riet", "Suhr Riot", "Based on Suhr Riot distortion"),
        ("MTL Zone", "BOSS Metal Zone", "Based on BOSS Metal Zone distortion"),
        ("MTL Master", "Digitech Metal Master", "Based on Digitech Metal Master distortion"),
        ("Obsessive Dist", "Fulltone OCD", "Based on Fulltone OCD distortion"),
        ("ODR 1", "NOBELS ODR-1", "Based on NOBELS ODR-1 overdrive"),
        ("BE OD", "FRIEDMAN BE-OD", "Based on FRIEDMAN BE-OD distortion"),
        ("Solo", "MOOER Solo", "Based on MOOER Solo distortion"),
    ]
    od_models = [
        FxModelSpec(1, idx, name, desc, _P_OD, original_name=orig)
        for idx, (name, orig, desc) in enumerate(od_rows)
    ]

    # 2. AMP (55 built-in models, 0-based wire modes 0..54)
    # Aligned with docs/mooer_f15i.md PREAMP table: (mooer_name, original_name, manual_desc)
    amp_rows = [
        ("65 US DLX", "Fender 65 Deluxe Reverb", "Based on Fender 65 Deluxe Reverb preamp"),
        ("65 US TW", "Fender 65 Twin Reverb", "Based on Fender 65 Twin Reverb preamp"),
        ("59 US Bass", "Fender 59 Bassman", "Based on Fender 59 Bassman preamp"),
        ("US Sonic", "Fender Super Sonic", "Based on Fender Super Sonic preamp"),
        ("US Blues CL", "Fender Blues Deluxe CL", "Based on Fender Blues Deluxe preamp (CL)"),
        ("US Blues OD", "Fender Blues Deluxe OD", "Based on Fender Blues Deluxe preamp (OD)"),
        ("E650 CL", "ENGL E650 CL", "Based on ENGL E650 preamp (CL)"),
        ("Powerbell CL", "ENGL Powerball E645 CL", "Based on ENGL Powerball E645 preamp (CL)"),
        ("Blacknight CL", "ENGL Blackmore CL", "Based on ENGL Blackmore preamp (CL)"),
        ("Mark III CL", "MESA Boogie MARK III CL", "Based on MESA Boogie MARK III preamp (CL)"),
        ("Mark V CL", "MESA Boogie MARK V CL", "Based on MESA Boogie MARK V preamp (CL)"),
        ("Tri Rec CL", "MESA Boogie Triple Rectifier CL", "Based on MESA Boogie Triple Rectifier preamp (CL)"),
        ("Rockvrb CL", "Orange Rockerverb CL", "Based on Orange Rockerverb preamp (CL)"),
        ("Dr Zee 18 JR", "DR.Z Maz18 Jr", "Based on DR.Z Maz18 Jr preamp"),
        ("Dr Zee Reck", "DR.Z Z-Wreck", "Based on DR.Z Z-Wreck preamp"),
        ("Jet 100H CL", "Jet City JCA100H CL", "Based on Jet City JCA100H preamp (CL)"),
        ("Jazz 120", "Roland JC-120", "Based on Roland JC-120 preamp"),
        ("UK 30 CL", "VOX AC30 CL", "Based on VOX AC30 preamp (CL)"),
        ("UK 30 OD", "VOX AC30 OD", "Based on VOX AC30 preamp (OD)"),
        ("HWT 103", "Hiwatt DR-103", "Based on Hiwatt DR-103 preamp"),
        ("PV 5050 CL", "Peavey 5150 CL", "Based on Peavey 5150 preamp (CL)"),
        ("Regal Tone CL", "Tone King Falcon CL", "Based on Tone King Falcon preamp (CL)"),
        ("Regal Tone OD1", "Tone King Falcon OD1", "Based on Tone King Falcon preamp (OD1)"),
        ("Carol CL", "Two Rock Coral CL", "Based on Two Rock Coral preamp (CL)"),
        ("Cardeff", "Two Rock Cardiff", "Based on Two Rock Cardiff preamp"),
        ("EV 5050 CL", "EVH 5150 CL", "Based on EVH 5150 preamp (CL)"),
        ("HT Club CL", "Blackstar HT Stage 100 CL", "Based on Blackstar HT Stage 100 preamp (CL)"),
        ("Hugen CL", "Diezel Hagen CL", "Based on Diezel Hagen preamp (CL)"),
        ("Koche OD", "Koch Powertone OD", "Based on Koch Powertone preamp (OD)"),
        ("J800", "Marshall JCM800", "Based on Marshall JCM800 preamp"),
        ("J900", "Marshall JCM900", "Based on Marshall JCM900 preamp"),
        ("PLX 100", "Marshall Plexi 100", "Based on Marshall Plexi 100 preamp"),
        ("E650 DS", "ENGL E650 DS", "Based on ENGL E650 preamp (DS)"),
        ("Powerbell DS", "ENGL Powerball E645 DS", "Based on ENGL Powerball E645 preamp (DS)"),
        ("Blacknight DS", "ENGL Blackmore DS", "Based on ENGL Blackmore preamp (DS)"),
        ("Mark III DS", "MESA Boogie MARK III DS", "Based on MESA Boogie MARK III preamp (DS)"),
        ("Mark V DS", "MESA Boogie MARK V DS", "Based on MESA Boogie MARK V preamp (DS)"),
        ("Tri Rec DS", "MESA Boogie Triple Rectifier DS", "Based on MESA Boogie Triple Rectifier preamp (DS)"),
        ("Rockvrb DS", "Orange Rockerverb DS", "Based on Orange Rockerverb preamp (DS)"),
        ("Citrus 30", "Orange AD30", "Based on Orange AD30 preamp"),
        ("Citrus 50", "Orange OR50", "Based on Orange OR50 preamp"),
        ("Slow 100 CR", "Soldano SLO-100 CR", "Based on Soldano SLO-100 preamp (CR)"),
        ("Slow 100 DS", "Soldano SLO-100 DS", "Based on Soldano SLO-100 preamp (DS)"),
        ("Jet 100H OD", "Jet City JCA100H OD", "Based on Jet City JCA100H preamp (OD)"),
        ("PV 5050 DS", "Peavey 5150 DS", "Based on Peavey 5150 preamp (DS)"),
        ("Regal Tone OD2", "Tone King Falcon OD2", "Based on Tone King Falcon preamp (OD2)"),
        ("Carol OD", "Two Rock Coral OD", "Based on Two Rock Coral preamp (OD)"),
        ("EV 5050 DS", "EVH 5150 DS", "Based on EVH 5150 preamp (DS)"),
        ("HT Club DS", "Blackstar HT Stage 100 DS", "Based on Blackstar HT Stage 100 preamp (DS)"),
        ("Hugen OD", "Diezel Hagen OD", "Based on Diezel Hagen preamp (OD)"),
        ("Hugen DS", "Diezel Hagen DS", "Based on Diezel Hagen preamp (DS)"),
        ("Koche DS", "Koch Powertone DS", "Based on Koch Powertone preamp (DS)"),
        ("Mvrkbass 500", "Markbass R500", "Based on Markbass R500 preamp"),
        ("Ampog SVT 4", "Ampeg SVT 4 Pro", "Based on Ampeg SVT 4 Pro preamp"),
        ("Akuila 750 CL", "Aguilar DB750 CL", "Based on Aguilar DB750 preamp (CL)"),
    ]
    amp_models = [
        FxModelSpec(2, idx, name, desc, _P_AMP, original_name=orig)
        for idx, (name, orig, desc) in enumerate(amp_rows)
    ]

    # 3. CAB / IR (dynamic GIR slots loaded from device; built-in list is empty)
    cab_models: list[FxModelSpec] = []

    # 4. DYNA (4 models, 0-based wire modes 0..3)
    dyna_models = [
        FxModelSpec(
            4,
            0,
            "Red Comp",
            "Dual-Parameter Adjustable Compressor",
            (ParamSpec("Sensitivity"), ParamSpec("Level")),
        ),
        FxModelSpec(
            4,
            1,
            "Yellow Comp",
            "Mooer YELLOW COMP compressor (4 adjustable parameters)",
            (ParamSpec("Attack"), ParamSpec("Ratio"), ParamSpec("Threshold"), ParamSpec("Level")),
            original_name="Mooer YELLOW COMP",
        ),
        FxModelSpec(4, 2, "Noise Killer", "Noise gate", (ParamSpec("Threshold"), ParamSpec("Level"))),
        FxModelSpec(
            4,
            3,
            "Intel Reducer",
            "Intelligent noise gate (separates signal from white noise; recommended before distortion/amp sim)",
            (ParamSpec("Threshold"), ParamSpec("Depth"), ParamSpec("Level")),
        ),
    ]

    # 5. FILTER (3 models, 0-based wire modes 0..2)
    filter_models = [
        FxModelSpec(
            5,
            0,
            "Touch Wah",
            "Dynamic response auto wah with an envelope filter",
            (ParamSpec("Attack"), ParamSpec("Peak"), ParamSpec("Sensitivity"), ParamSpec("Level")),
        ),
        FxModelSpec(
            5,
            1,
            "Auto Wah",
            "Analog wah with an automatic frequency sweep function",
            (ParamSpec("Rate"), ParamSpec("Peak"), ParamSpec("Range"), ParamSpec("Level")),
        ),
        FxModelSpec(
            5,
            2,
            "Q-Filter",
            "Modulated filter effect",
            (ParamSpec("Rate"), ParamSpec("Q"), ParamSpec("Mix")),
        ),
    ]

    # 6. MOD (17 models, 0-based wire modes 0..16)
    _p_rmt = (ParamSpec("Rate"), ParamSpec("Mix"), ParamSpec("Tone"))
    _p_rld = (ParamSpec("Rate"), ParamSpec("Level"), ParamSpec("Depth"))
    _p_rmf = (ParamSpec("Rate"), ParamSpec("Mix"), ParamSpec("Feedback"))
    _p_chorus = (ParamSpec("Rate"), ParamSpec("Mix"), ParamSpec("Tone"), ParamSpec("Depth"))
    mod_models = [
        FxModelSpec(6, 0, "Phaser", "Based on MOOER Ninety Orange", _p_rld, original_name="MOOER Ninety Orange"),
        FxModelSpec(6, 1, "Step Phaser", "Square Wave Phaser Effect", _p_rld),
        FxModelSpec(6, 2, "Flanger", "Based on MOOER E-Lady", _p_rmf, original_name="MOOER E-Lady"),
        FxModelSpec(6, 3, "Jet Flanger", "Based on MOOER Jet Flanger", _p_rmf, original_name="MOOER Jet Flanger"),
        FxModelSpec(6, 4, "Tremolo", "Based on MOOER Trelicopter", _p_rmt, original_name="MOOER Trelicopter"),
        FxModelSpec(6, 5, "Stutter", "Square wave modulation for volume tremolo effects", _p_rmt),
        FxModelSpec(6, 6, "Vibrato", "Standard pitch modulation tremolo effect", _p_rmt),
        FxModelSpec(6, 7, "Rotary", "Classic rotary speaker sound simulation", _p_rmt),
        FxModelSpec(6, 8, "Ring", "Modulation effect combining signals for metallic, bell-like tones", _p_rmt),
        FxModelSpec(
            6,
            9,
            "Poly Shift",
            "Transposition effect supporting multiple notes simultaneously",
            (ParamSpec("Mix"), ParamSpec("Tone"), ParamSpec("Pitch", 0, 240, "", _fmt_pitch_semi)),
        ),
        FxModelSpec(6, 10, "Ana Chorus", "Classic, rich analog chorus sound", _p_chorus, dsp_weight=2),
        FxModelSpec(6, 11, "Tri Chorus", "Three-layer chorus effect for a fuller sound", _p_chorus, dsp_weight=2),
        FxModelSpec(
            6,
            12,
            "Lofi",
            "Lowered sample rate lo-fi tone",
            (ParamSpec("Sample"), ParamSpec("Mix"), ParamSpec("Bit")),
        ),
        FxModelSpec(
            6,
            13,
            "Slow Gear",
            "Weakens or removes the initial transient sound",
            (ParamSpec("Rise"), ParamSpec("Level")),
        ),
        FxModelSpec(
            6,
            14,
            "Panner",
            "Stereo effect moving sound across left and right channels",
            (ParamSpec("Rate"), ParamSpec("Tone"), ParamSpec("Depth"), ParamSpec("Duty")),
        ),
        FxModelSpec(
            6,
            15,
            "Detune",
            "Original pitch with slight pitch variations",
            (ParamSpec("Pitch", 0, 200, "", _fmt_detune_cent), ParamSpec("Tone"), ParamSpec("Mix")),
        ),
        FxModelSpec(
            6,
            16,
            "Octave",
            "Adds an octave above or below the dry signal",
            (
                ParamSpec("Sub"),
                ParamSpec("Sub Tone"),
                ParamSpec("Upper"),
                ParamSpec("Upper Tone"),
                ParamSpec("Dry"),
            ),
        ),
    ]

    # 7. DELAY (12 models, 0-based wire modes 0..11)
    delay_models = [
        FxModelSpec(7, 0, "Digital", "Basic digital delay with clear repetitions", _P_DELAY_STD),
        FxModelSpec(7, 1, "Analog", "Digital recreation of warm, smooth analog circuit delay", _P_DELAY_STD),
        FxModelSpec(7, 2, "Real Echo", "Echo sound of a real space", _P_DELAY_STD),
        FxModelSpec(7, 3, "Tape", "Classic tape delay simulation", _P_DELAY_STD),
        FxModelSpec(7, 4, "Mod", "Delay with added modulation effects", _P_DELAY_STD),
        FxModelSpec(7, 5, "Reverse", "Reverse playback delay effect", _P_DELAY_STD),
        FxModelSpec(7, 6, "PingPong", "Spatial left-right ping pong delay", _P_DELAY_STD),
        FxModelSpec(7, 7, "Crystal", "Delay feedback raised by five octaves", _P_DELAY_PITCH, dsp_weight=2),
        FxModelSpec(7, 8, "Rainbow", "Raises each feedback delay by a set interval", _P_DELAY_PITCH, dsp_weight=2),
        FxModelSpec(
            7,
            9,
            "Vintage Delay",
            "Lo-fi delay restoring a vintage tone",
            (
                ParamSpec("Level"),
                ParamSpec("Feedback"),
                ParamSpec("Time", 40, 2500, "ms"),
                ParamSpec("Bit"),
                ParamSpec("S-Rate"),
            ),
        ),
        FxModelSpec(
            7,
            10,
            "Galaxy Delay",
            "Delay with slow attack effect",
            (
                ParamSpec("Level"),
                ParamSpec("Feedback"),
                ParamSpec("Time", 40, 2500, "ms"),
                ParamSpec("Mod Rate"),
                ParamSpec("Mod Depth"),
                ParamSpec("Attack"),
            ),
        ),
        FxModelSpec(
            7,
            11,
            "Sweep",
            "Delay with a built-in filter",
            (
                ParamSpec("Level"),
                ParamSpec("Feedback"),
                ParamSpec("Time", 40, 2500, "ms"),
                ParamSpec("Rate"),
                ParamSpec("Range"),
            ),
        ),
    ]

    # 8. REVERB (9 models, 0-based wire modes 0..8)
    reverb_models = [
        FxModelSpec(8, 0, "Room", "Smaller space reverb", _P_REVERB_STD),
        FxModelSpec(8, 1, "Hall", "Larger space reverb with rich diffusion and longer decay", _P_REVERB_STD),
        FxModelSpec(8, 2, "Plate", "Bright metallic plate reverb", _P_REVERB_STD),
        FxModelSpec(8, 3, "Spring", "Retro spring reverb", _P_REVERB_STD),
        FxModelSpec(8, 4, "Mod", "Reverb with added chorus", _P_REVERB_STD),
        FxModelSpec(8, 5, "Shimmer", "Reverb with Shimmer effect", _P_REVERB_STD, dsp_weight=2),
        FxModelSpec(
            8,
            6,
            "Fl-Reverb",
            "Reverb with flanging effect",
            (
                ParamSpec("Pre Delay", 0, 200, "ms"),
                ParamSpec("Level"),
                ParamSpec("Decay"),
                ParamSpec("Tone"),
                ParamSpec("Rate"),
                ParamSpec("Feedback"),
                ParamSpec("Mod Delay"),
                ParamSpec("Mod Level"),
            ),
        ),
        FxModelSpec(8, 7, "Reverse Reverb", "Reverse reverb effect", _P_REVERB_STD),
        FxModelSpec(
            8,
            8,
            "Dist Reverb",
            "Reverb with added distortion",
            (
                ParamSpec("Pre Delay", 0, 200, "ms"),
                ParamSpec("Level"),
                ParamSpec("Decay"),
                ParamSpec("Tone"),
                ParamSpec("Gain"),
                ParamSpec("Dist Level"),
            ),
        ),
    ]

    # 9. EQ (2 models, 0-based wire modes 0..1)
    eq_models = [
        FxModelSpec(9, 0, "5 Bands EQ", "5-band equalizer effect for guitar", _P_EQ_5BAND),
        FxModelSpec(
            9,
            1,
            "Custom EQ",
            "4-band equalizer effect with customizable frequency points",
            _P_EQ_CUSTOM,
        ),
    ]

    return {
        1: od_models,
        2: amp_models,
        3: cab_models,
        4: dyna_models,
        5: filter_models,
        6: mod_models,
        7: delay_models,
        8: reverb_models,
        9: eq_models,
    }


BUILTIN_CATALOG: dict[int, list[FxModelSpec]] = _build_catalog()


def total_builtin_models() -> int:
    return sum(len(models) for models in BUILTIN_CATALOG.values())


def get_category(fx_type: int) -> CategorySpec:
    return CATEGORIES.get(fx_type, CategorySpec(fx_type, f"FX{fx_type}", f"Type {fx_type}", "#64748B"))


def get_models_for_category(
    fx_type: int,
    gnr_names: dict[int, str] | None = None,
    gir_names: dict[int, str] | None = None,
) -> list[FxModelSpec]:
    """Return all selectable models for `fx_type`, appending custom GNR (AMP) or GIR (CAB) slots."""
    models = list(BUILTIN_CATALOG.get(fx_type, ()))
    if fx_type == 2 and gnr_names:
        for slot_id in sorted(gnr_names):
            name = gnr_names[slot_id]
            models.append(
                FxModelSpec(
                    fx_type=2,
                    mode=100 + (slot_id - 1),
                    name=f"[GNR #{slot_id}] {name}",
                    description=f"Custom MNRS Amp capture (GNR slot #{slot_id})",
                    params=_P_AMP,
                    dsp_weight=2,
                )
            )
    elif fx_type == 3 and gir_names:
        for slot_id in sorted(gir_names):
            name = gir_names[slot_id]
            models.append(
                FxModelSpec(
                    fx_type=3,
                    mode=100 + (slot_id - 1),
                    name=f"[GIR #{slot_id}] {name}",
                    description=f"Custom Cabinet IR (GIR slot #{slot_id})",
                    params=_P_CAB,
                    dsp_weight=1,
                )
            )
    return models


def resolve_fx_model(
    fx_type: int,
    mode: int,
    custom_name: str = "",
    gnr_names: dict[int, str] | None = None,
    gir_names: dict[int, str] | None = None,
) -> FxModelSpec:
    """Resolve wire `(fx_type, mode)` to an FxModelSpec (handles built-ins, GNR/GIR >=100, and embedded 200)."""
    # 1. Custom / embedded MNRS GNR (AMP) or GIR (CAB)
    if fx_type == 2 and mode >= 100:
        if mode == 200:
            label = custom_name or "Preset MNRS Amp"
            return FxModelSpec(2, 200, f"[MNRS] {label}", "Preset-embedded MNRS Amp model", _P_AMP, dsp_weight=2)
        slot_id = (mode - 100) + 1
        label = custom_name or (gnr_names.get(slot_id) if gnr_names else None) or f"GNR Slot #{slot_id}"
        return FxModelSpec(2, mode, f"[GNR #{slot_id}] {label}", "Custom MNRS Amp capture", _P_AMP, dsp_weight=2)

    if fx_type == 3:
        if mode == 200:
            label = custom_name or "Preset MNRS Cab IR"
            return FxModelSpec(3, 200, f"[GIR] {label}", "Preset-embedded Cabinet IR", _P_CAB, dsp_weight=1)
        if mode >= 100:
            slot_id = (mode - 100) + 1
            label = custom_name or (gir_names.get(slot_id) if gir_names else None) or f"GIR Slot #{slot_id}"
            return FxModelSpec(3, mode, f"[GIR #{slot_id}] {label}", "Custom Cabinet IR", _P_CAB, dsp_weight=1)
        label = custom_name or f"Cab IR #{mode + 1}"
        return FxModelSpec(3, mode, label, "Cabinet IR", _P_CAB, dsp_weight=1)

    # 2. Built-in 0-based model lookup
    models = BUILTIN_CATALOG.get(fx_type, ())
    if 0 <= mode < len(models):
        return models[mode]

    # 3. Safe fallback for unknown/future firmware models
    cat = get_category(fx_type)
    return FxModelSpec(
        fx_type=fx_type,
        mode=mode,
        name=f"{cat.short_name} #{mode}",
        description=f"Unmapped {cat.display_name} model (mode={mode})",
        params=tuple(ParamSpec(f"Param {i + 1}") for i in range(8)),
        dsp_weight=1,
    )
