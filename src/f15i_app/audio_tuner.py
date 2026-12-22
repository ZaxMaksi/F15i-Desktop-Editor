"""Real-time chromatic pitch detector for MOOER F15i USB Audio input (`QtMultimedia.QAudioSource`).

MOOER F15i firmware V1.2.0 does not emit unsolicited push packets (0x15/0x27/0x45) over USB HID
by default, while simultaneously exposing the guitar signal on its built-in USB Audio Class
interface (`Omni-Directional Microphone (F15i)`). This module reads 48 kHz PCM directly via
PySide6's built-in `QAudioSource` (zero extra dependencies) and runs a fast YIN pitch detector
with parabolic interpolation for sub-cent accuracy across 55 Hz .. 1350 Hz (A1 .. E6).
"""

from __future__ import annotations

from array import array
from collections import deque
import math
from typing import Sequence

from PySide6.QtCore import QIODevice, QObject, QTimer, Signal
from PySide6.QtMultimedia import QAudioDevice, QAudioFormat, QAudioSource, QMediaDevices

from f15i_core.protocol import NOTE_NAMES, TunerReading

_TARGET_RATE = 12_000.0  # 48 kHz downsampled 4x
_MIN_TAU = 9             # ~1333 Hz (E6)
_MAX_TAU = 220           # ~54.5 Hz (A1, covers drop-tuned 7-string & bass)
_WINDOW_SAMPLES = 720    # 60 ms at 12 kHz
_YIN_THRESHOLD = 0.14
_RMS_GATE = 0.0025


def detect_pitch_yin(
    samples: Sequence[float],
    sample_rate: float = _TARGET_RATE,
    *,
    rms_gate: float = _RMS_GATE,
    threshold: float = _YIN_THRESHOLD,
) -> float | None:
    """Detect fundamental frequency (Hz) from mono float samples using YIN + parabolic interpolation."""
    n = len(samples)
    if n < _MAX_TAU * 2 + 4:
        return None

    # 1. Remove DC offset & check RMS gate
    mean = sum(samples) / n
    centered = [x - mean for x in samples]
    energy = sum(x * x for x in centered)
    if (energy / n) < (rms_gate * rms_gate):
        return None

    # 2. YIN difference function d(tau) with stride-2 inner loop for speed (~2-3 ms in pure Python)
    w = min(440, n - _MAX_TAU - 2)
    max_tau = min(_MAX_TAU, n - w - 1)
    if max_tau <= _MIN_TAU:
        return None

    d = [0.0] * (max_tau + 1)
    cmnd = [1.0] * (max_tau + 1)
    running_sum = 0.0

    for tau in range(1, max_tau + 1):
        s = 0.0
        for j in range(0, w, 2):
            diff = centered[j] - centered[j + tau]
            s += diff * diff
        d[tau] = s
        running_sum += s
        cmnd[tau] = (s * tau / running_sum) if running_sum > 1e-12 else 1.0

    # 3. Absolute threshold: first local minimum below threshold
    best_tau = -1
    tau = _MIN_TAU
    while tau < max_tau:
        if cmnd[tau] < threshold:
            while tau + 1 < max_tau and cmnd[tau + 1] < cmnd[tau]:
                tau += 1
            best_tau = tau
            break
        tau += 1

    # Fallback: global minimum if still reasonably periodic
    if best_tau < 0:
        min_val = 1.0
        for t in range(_MIN_TAU, max_tau):
            if cmnd[t] < min_val:
                min_val = cmnd[t]
                best_tau = t
        if min_val > 0.25 or best_tau < _MIN_TAU:
            return None

    # 4. Exact full-resolution d(tau-1), d(tau), d(tau+1) for parabolic refinement
    def _exact_d(t: int) -> float:
        s = 0.0
        for j in range(w):
            diff = centered[j] - centered[j + t]
            s += diff * diff
        return s

    t0 = max(1, best_tau - 1)
    t2 = min(max_tau, best_tau + 1)
    y0, y1, y2 = _exact_d(t0), _exact_d(best_tau), _exact_d(t2)
    denom = y0 - 2.0 * y1 + y2
    refined_tau = float(best_tau)
    if abs(denom) > 1e-12:
        shift = 0.5 * (y0 - y2) / denom
        if -1.0 <= shift <= 1.0:
            refined_tau += shift

    if refined_tau <= 0.0:
        return None
    return sample_rate / refined_tau


def freq_to_tuner_reading(freq_hz: float, a4_hz: float = 440.0) -> TunerReading:
    """Convert frequency in Hz to nearest chromatic note and signed cents (-50..+50)."""
    midi_float = 69.0 + 12.0 * math.log2(freq_hz / a4_hz)
    midi_nearest = int(round(midi_float))
    cents = int(round((midi_float - midi_nearest) * 100.0))
    cents = max(-50, min(50, cents))
    note_idx = midi_nearest % 12
    octave = (midi_nearest // 12) - 1
    note_name = f"{NOTE_NAMES[note_idx]}{octave}"
    return TunerReading(
        note_index=note_idx,
        note_name=note_name,
        cents=cents,
        active=True,
    )


def find_f15i_audio_input() -> QAudioDevice | None:
    """Locate the MOOER F15i USB Audio input device if present."""
    for dev in QMediaDevices.audioInputs():
        if "F15" in dev.description().upper():
            return dev
    return None


class UsbAudioTuner(QObject):
    """Streams audio from F15i USB Audio input and emits smoothed chromatic TunerReading + Hz."""

    reading_ready = Signal(object, float)  # TunerReading, freq_hz (0.0 when silent)
    status_changed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._a4_hz: float = 440.0
        self._source: QAudioSource | None = None
        self._io: QIODevice | None = None
        self._channels: int = 2
        self._sample_format: QAudioFormat.SampleFormat = QAudioFormat.SampleFormat.Float
        self._decim: int = 4
        self._eff_rate: float = _TARGET_RATE
        self._ring: deque[float] = deque(maxlen=_WINDOW_SAMPLES)
        self._recent_freqs: deque[float] = deque(maxlen=4)
        self._silent_ticks = 0

        self._timer = QTimer(self)
        self._timer.setInterval(45)  # ~22 Hz smooth UI updates
        self._timer.timeout.connect(self._process_tick)

    @property
    def is_running(self) -> bool:
        return self._source is not None

    def set_a4_hz(self, hz: int) -> None:
        self._a4_hz = float(max(430, min(445, int(hz))))

    def start(self) -> bool:
        self.stop()
        dev = find_f15i_audio_input()
        if dev is None:
            self.status_changed.emit("USB Audio input (F15i) not found")
            return False

        fmt = dev.preferredFormat()
        rate = fmt.sampleRate() or 48000
        self._channels = max(1, fmt.channelCount())
        self._sample_format = fmt.sampleFormat()
        self._decim = max(1, round(rate / _TARGET_RATE))
        self._eff_rate = rate / self._decim

        self._ring.clear()
        self._recent_freqs.clear()
        self._silent_ticks = 0

        self._source = QAudioSource(dev, fmt, self)
        self._source.setBufferSize(8192)
        self._io = self._source.start()
        if self._io is None:
            self._source = None
            self.status_changed.emit("Could not open F15i USB Audio input")
            return False

        self._timer.start()
        self.status_changed.emit(f"USB Audio ({dev.description()})")
        return True

    def stop(self) -> None:
        self._timer.stop()
        if self._source is not None:
            try:
                self._source.stop()
            except Exception:
                pass
            self._source.deleteLater()
            self._source = None
        self._io = None
        self._ring.clear()
        self._recent_freqs.clear()

    def _drain_audio(self) -> None:
        if self._io is None:
            return
        raw = bytes(self._io.readAll())
        if not raw:
            return

        ch = self._channels
        dec = self._decim

        if self._sample_format == QAudioFormat.SampleFormat.Float:
            n_floats = len(raw) // 4
            if n_floats < ch:
                return
            arr = array("f")
            arr.frombytes(raw[: n_floats * 4])
            frames = n_floats // ch
            # Boxcar downsample + mono mix
            step = dec * ch
            for i in range(0, frames * ch - step + 1, step):
                acc = 0.0
                for k in range(0, step, ch):
                    acc += arr[i + k]
                self._ring.append(acc / dec)
        elif self._sample_format == QAudioFormat.SampleFormat.Int16:
            n_shorts = len(raw) // 2
            if n_shorts < ch:
                return
            arr_i16 = array("h")
            arr_i16.frombytes(raw[: n_shorts * 2])
            frames = n_shorts // ch
            step = dec * ch
            inv = 1.0 / (32768.0 * dec)
            for i in range(0, frames * ch - step + 1, step):
                acc = 0.0
                for k in range(0, step, ch):
                    acc += arr_i16[i + k]
                self._ring.append(acc * inv)

    def _process_tick(self) -> None:
        self._drain_audio()
        if len(self._ring) < _WINDOW_SAMPLES:
            return

        freq = detect_pitch_yin(list(self._ring), sample_rate=self._eff_rate)
        if freq is None:
            self._silent_ticks += 1
            if self._silent_ticks >= 6:
                self._recent_freqs.clear()
                self.reading_ready.emit(TunerReading(-1, "--", 0, active=False), 0.0)
            return

        self._silent_ticks = 0
        self._recent_freqs.append(freq)
        # Median smoothing over last 3-4 frames eliminates octave glitches on string attack
        ordered = sorted(self._recent_freqs)
        smooth_freq = ordered[len(ordered) // 2]
        reading = freq_to_tuner_reading(smooth_freq, a4_hz=self._a4_hz)
        self.reading_ready.emit(reading, smooth_freq)
