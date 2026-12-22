"""Unit and end-to-end integration tests for Phase 2 polish & Phase 3 features."""

from __future__ import annotations

import asyncio
import json
import os
import struct
import time

import pytest

from f15i_core.device import F15iDevice
from f15i_core.mock_transport import MockF15Transport
from f15i_core.presets import (
    dumps_preset_json,
    loads_preset_json,
    pack_preset_container,
    unpack_preset_container,
)
from f15i_core.protocol import (
    Cmd,
    UsbTransferMode,
    cmd_delete_gnr_gir,
    cmd_receive_file,
    cmd_receive_preset_data,
    cmd_send_preset_data,
    cmd_transfer_file,
    parse_global_params,
    parse_looper_progress,
    parse_looper_state,
    parse_tuner_params,
    parse_usb_transfer_state,
    truncate_utf8_bytes,
)


def test_utf8_truncation_preserves_multibyte_boundaries() -> None:
    # 'a中b' = 1 + 3 + 1 = 5 bytes
    assert truncate_utf8_bytes("a中b", 4) == "a中".encode("utf-8")
    assert truncate_utf8_bytes("a中b", 3) == b"a"
    # Cyrillic: 10 chars = 20 bytes exact, 11 chars = 22 bytes -> truncated to 10 chars (20 bytes)
    cyr = "ПриветМирАБ"
    cut = truncate_utf8_bytes(cyr, 20)
    assert len(cut) == 20
    assert cut.decode("utf-8") == "ПриветМирА"


def test_preset_binary_container_roundtrip_and_validation() -> None:
    frames = [b"\x01\x02\x03\x04", b"hello_mooer", bytes(range(128))]
    blob = pack_preset_container(frames)
    assert unpack_preset_container(blob) == frames

    with pytest.raises(ValueError):
        unpack_preset_container(b"\x00")
    with pytest.raises(ValueError):
        unpack_preset_container(b"\x00\x00")
    with pytest.raises(ValueError):
        unpack_preset_container(blob[:-10])


def test_phase3_command_builders_and_parsers() -> None:
    assert cmd_receive_preset_data(0) == bytes([Cmd.RECEIVE_PRESET_DATA, 0, 0])
    assert cmd_receive_preset_data(3) == bytes([Cmd.RECEIVE_PRESET_DATA, 3, 0])
    assert cmd_send_preset_data(2, b"ABC") == bytes([Cmd.SEND_PRESET_DATA, 2, 0, 3, 0]) + b"ABC"

    tf = cmd_transfer_file(2, 1, 5, 0, b"test.gnr")
    assert tf[:7] == bytes([Cmd.TRANSFER_FILE, 2, 1, 0, 5, 0, 8])
    assert tf[8:] == b"test.gnr"

    assert cmd_receive_file(1, 3, 2) == bytes([Cmd.RECEIVE_FILE, 1, 3, 0, 2])
    assert cmd_delete_gnr_gir(2, 4) == bytes([Cmd.DELETE_GNR_GIR, 2, 4, 0])

    # Tuner parser (unsigned 0..100 centered at 50, signed int8, and 16-bit variants)
    t_center = parse_tuner_params(bytes([9, 50]))
    assert t_center.note_name == "A" and t_center.cents == 0 and t_center.active is True
    t_flat = parse_tuner_params(bytes([9, 38]))
    assert t_flat.note_name == "A" and t_flat.cents == -12 and t_flat.active is True
    t_neg = parse_tuner_params(bytes([9, 256 - 12]))
    assert t_neg.note_name == "A" and t_neg.cents == -12 and t_neg.active is True
    t_u16 = parse_tuner_params(struct.pack("<Hh", 4, 7))
    assert t_u16.note_name == "E" and t_u16.cents == 7
    t_off = parse_tuner_params(bytes([0xFF, 0]))
    assert t_off.active is False and t_off.note_name == "--"

    # Looper state & progress
    ls = parse_looper_state(bytes([2, 1]))
    assert ls.state_label == "Playing" and ls.track_idx == 1
    lp = parse_looper_progress(struct.pack("<IIB", 12000, 3500, 0))
    assert lp.total_ms == 12000 and lp.current_ms == 3500 and lp.loading is False

    # USB transfer mode
    assert parse_usb_transfer_state(bytes([0])) == UsbTransferMode.ENTER_LOCK
    assert parse_usb_transfer_state(bytes([2])) == UsbTransferMode.EXIT_RESYNC


def test_global_params_bt_rename_bpm_and_language() -> None:
    raw = bytearray(91)
    raw[7] = 0x5A
    gp = parse_global_params(bytes(raw))
    gp.bluetooth_name = "My F15i Amp"
    gp.drum_bpm = 135
    gp.language = 0
    assert gp.bluetooth_name == "My F15i Amp"
    assert gp.drum_bpm == 135
    assert gp.language == 0
    assert gp.raw[7] == 0x5A  # unrelated bytes intact


def test_device_mock_full_sync_presets_mnrs_and_tools() -> None:
    async def _run() -> None:
        events: list[tuple[str, object]] = []
        dev = F15iDevice(on_push_event=lambda k, p: events.append((k, p)))
        mock = MockF15Transport()
        snap = await dev.connect_mock(mock)

        # 1. Full sync verification (80 presets, 70 paginated drums, 10 GNR, 10 GIR, 10 Looper)
        assert snap.connected is True
        assert dev.crc_errors == 0
        assert len(snap.preset_names) == 80
        assert len(snap.gnr_files) == 10
        assert len(snap.gir_files) == 10
        assert len(snap.drum_files) == 70
        assert snap.drum_files[0].name == "Rock 01"
        assert snap.drum_files[-1].name == "Metronome 10"
        assert len(snap.looper_tracks) == 10
        assert snap.active_preset is not None and snap.active_preset.preset_id == 1

        # 2. Binary .preset export (0xAB/0xAC) and import (0xAD/0xAE)
        exp_prog: list[tuple[int, int]] = []
        blob = await dev.export_preset_binary(progress_cb=lambda c, t: exp_prog.append((c, t)))
        assert len(exp_prog) >= 2 and exp_prog[-1][0] == exp_prog[-1][1]

        await dev.select_preset(2)
        assert dev.state.active_preset is not None and dev.state.active_preset.name == "Classic Metal"

        imp_prog: list[tuple[int, int]] = []
        restored = await dev.import_preset_binary(blob, progress_cb=lambda c, t: imp_prog.append((c, t)))
        assert len(imp_prog) == len(exp_prog)
        assert restored.name == "British J800 Clean"
        assert len([s for s in restored.slots if s.fx_type != 0]) == 6

        # 3. JSON .f15preset.json export & import with strict clamping
        json_text = dev.export_preset_json()
        doc = json.loads(json_text)
        assert doc["formatVersion"] == 1 and doc["deviceModel"] == "F15i"
        # Mutate first AMP bass param to out-of-range 999 to verify clamping during JSON import!
        for blk in doc["chain"]:
            if blk["fxType"] == 2:
                blk["params"][1] = 999
        imported = await dev.import_preset_json(json.dumps(doc))
        amp_slot = next(s for s in imported.slots if s.fx_type == 2)
        assert amp_slot.knob_values[1] == 100  # strictly clamped!

        # 4. MNRS GNR 400-byte chunk upload (0x61/0x62), download (0x63/0x64), delete (0x70/0x71)
        payload_bytes = bytes((i % 251) for i in range(1537))  # 4 data chunks + 1 header frame = 5 frames
        up_prog: list[tuple[int, int]] = []
        gnr_list = await dev.upload_mnrs_file(
            2, 3, "Friedman_BE100.gnr", payload_bytes, progress_cb=lambda c, t: up_prog.append((c, t))
        )
        assert up_prog[-1] == (5, 5)
        slot3 = next(e for e in gnr_list if e.slot_id == 3)
        assert slot3.exists is True and slot3.name == "Friedman_BE100.gnr" and slot3.file_size == len(payload_bytes)

        dl_prog: list[tuple[int, int]] = []
        dl_name, dl_bytes = await dev.download_mnrs_file(2, 3, progress_cb=lambda c, t: dl_prog.append((c, t)))
        assert dl_name == "Friedman_BE100.gnr"
        assert dl_bytes == payload_bytes
        assert dl_prog[-1] == (5, 5)

        gnr_after_del = await dev.delete_mnrs_file(2, 3)
        assert next(e for e in gnr_after_del if e.slot_id == 3).exists is False

        # 5. Global Bluetooth rename + Factory EQ reset
        gp = await dev.set_global_mixer(bluetooth_name="F15i-Desk", language=0, drum_bpm=142, global_eq=[80, 70, 60, 50])
        assert gp.bluetooth_name == "F15i-Desk" and gp.language == 0 and gp.drum_bpm == 142
        gp_reset = await dev.reset_factory_eq()
        assert gp_reset.global_eq == [0, 0, 0, 0]

        # 6. Tools: Tuner (0x41 [1] -> 0x42 ACK + 0x45), Drum (0x47 -> 0x49 -> auto 0x4A ACK), Looper (0x4D..0x54), USB Lock (0x9B)
        gp_drum = await dev.set_global_mixer(drum_pattern=14, drum_vol=75, tuner_ref_hz=442, tuner_mode=2, looper_vol=65)
        assert gp_drum.drum_pattern == 14 and gp_drum.raw[42] == 14
        assert gp_drum.drum_vol == 75 and gp_drum.raw[39] == 75
        assert gp_drum.tuner_ref_hz == 442 and gp_drum.tuner_mode == 2 and gp_drum.looper_vol == 65

        tuner_ok = await dev.enter_page(2)
        assert tuner_ok is True
        await dev.switch_drum(True)
        await asyncio.sleep(0.02)  # let auto-ACK task run
        assert mock.drum_ack_count >= 1

        await dev.send_looper_action(2)  # Play
        mock.emit_push(Cmd.USB_TRANSFER_STATE, bytes([0]))
        mock.emit_push(Cmd.USB_TRANSFER_STATE, bytes([1]))

        kinds = [k for k, _ in events]
        assert "tuner" in kinds
        assert "drum" in kinds
        assert "looper_state" in kinds
        assert "looper_progress" in kinds
        assert "usb_transfer" in kinds
        assert dev.crc_errors == 0

        await dev.disconnect()

    asyncio.run(_run())


def test_live_f15i_v120_phase3_captured_packets() -> None:
    """Regression tests against exact captured wire payloads from physical MOOER F15i FW V1.2.0."""
    from f15i_core.protocol import parse_looper_file_list, parse_receive_file_data

    # Captured CMD 0x64 frame 0 for GNR #1 'JCM800 MEGADETH' (58 bytes)
    raw_0x64_f0 = bytes.fromhex(
        "02 01 00 01 15 00 32 00 4A 43 4D 38 30 30 20 4D 45 47 41 44 45 54 48"
        + " 00" * 35
    )
    chunk0 = parse_receive_file_data(raw_0x64_f0)
    assert chunk0.file_type == 2
    assert chunk0.file_idx == 1
    assert chunk0.exists is True
    assert chunk0.total_frames == 21
    assert chunk0.cur_frame == 0
    assert len(chunk0.data) == 50
    assert chunk0.data.decode("ascii").rstrip("\x00") == "JCM800 MEGADETH"

    # Captured CMD 0x54 response for [0x53, 1, 1] (28 bytes: header 01 01 + 26B record 'no record')
    raw_0x54 = bytes.fromhex(
        "01 01 00 00 00 00 00 00 6E 6F 20 72 65 63 6F 72 64 00 00 00 00 00 00 00 00 00 00 00"
    )
    tracks = parse_looper_file_list(raw_0x54)
    assert len(tracks) == 1
    assert tracks[0].slot_id == 1
    assert tracks[0].exists is False
    assert tracks[0].name == "no record"


def test_usb_audio_yin_pitch_detector_guitar_strings() -> None:
    import math
    from f15i_app.audio_tuner import detect_pitch_yin, freq_to_tuner_reading

    sr = 12_000.0
    # Synthesize guitar-like harmonic waves (fundamental + 2nd + 3rd harmonic) for all 6 standard strings
    strings = [
        (82.4069, "E2"),
        (110.0000, "A2"),
        (146.8324, "D3"),
        (195.9977, "G3"),
        (246.9417, "B3"),
        (329.6276, "E4"),
    ]
    for freq_hz, expected_note in strings:
        buf = [
            0.5 * math.sin(2.0 * math.pi * freq_hz * i / sr)
            + 0.25 * math.sin(2.0 * math.pi * 2.0 * freq_hz * i / sr)
            + 0.12 * math.sin(2.0 * math.pi * 3.0 * freq_hz * i / sr)
            for i in range(720)
        ]
        detected = detect_pitch_yin(buf, sample_rate=sr)
        assert detected is not None
        assert abs(detected - freq_hz) < 0.35, f"{expected_note}: got {detected:.2f} Hz vs {freq_hz:.2f} Hz"
        reading = freq_to_tuner_reading(detected, a4_hz=440.0)
        assert reading.note_name == expected_note
        assert abs(reading.cents) <= 2

    # Verify detuned -18 cents on A2 (110 Hz * 2^(-18/1200))
    flat_a2 = 110.0 * (2.0 ** (-18.0 / 1200.0))
    buf_flat = [0.6 * math.sin(2.0 * math.pi * flat_a2 * i / sr) for i in range(720)]
    det_flat = detect_pitch_yin(buf_flat, sample_rate=sr)
    assert det_flat is not None
    r_flat = freq_to_tuner_reading(det_flat, a4_hz=440.0)
    assert r_flat.note_name == "A2" and -20 <= r_flat.cents <= -16

    # Silence returns None
    assert detect_pitch_yin([0.0] * 720, sample_rate=sr) is None


def test_gui_headless_phase3_smoke_and_drag_drop() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QMimeData, QPointF, Qt
    from PySide6.QtGui import QDropEvent
    from PySide6.QtWidgets import QApplication

    from f15i_app.main_window import MainWindow
    from f15i_app.widgets import SLOT_MIME_TYPE, SavePresetDialog, SignalBlockCard

    app = QApplication.instance() or QApplication(["test"])
    win = MainWindow(auto_connect=False, demo_mode=False)

    try:
        # Verify all 4 tabs exist
        tab_titles = [win._tabs.tabText(i) for i in range(win._tabs.count())]
        assert tab_titles == ["Tone Editor", "Mixer & Global", "MNRS (GNR / GIR)", "Tools"]

        # Connect to MockF15Transport via AsyncDeviceBridge and process Qt events
        win.bridge.connect_mock()
        deadline = time.monotonic() + 3.0
        while not win.bridge.device.is_connected and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        # Pump a few extra cycles for queued Qt signals
        for _ in range(10):
            app.processEvents()
            time.sleep(0.005)

        assert win.bridge.device.is_connected is True
        assert win._list_presets.count() == 80
        assert win._mnrs_tab._gnr_table.rowCount() == 10
        assert win._mnrs_tab._gir_table.rowCount() == 10
        assert win._tools_tab._list_drums.count() == 70
        assert win._edt_bt_name.text() == "F15i-Studio"

        # Verify SignalBlockCard drag-and-drop emits `moved(src, dst)`
        moved_calls: list[tuple[int, int]] = []
        card = SignalBlockCard(3, "AMP", "J800", "#DC2626", True, True)
        assert card.acceptDrops() is True
        card.moved.connect(lambda a, b: moved_calls.append((a, b)))
        mime = QMimeData()
        mime.setData(SLOT_MIME_TYPE, b"1")
        drop_ev = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.MoveAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        card.dropEvent(drop_ev)
        assert moved_calls == [(1, 3)]

        # Verify SavePresetDialog UTF-8 > 20 bytes disables Save button
        dlg = SavePresetDialog(1, "ПриветМирПриветМир")  # 36 UTF-8 bytes > 20
        from PySide6.QtWidgets import QDialogButtonBox
        save_btn = dlg._buttons.button(QDialogButtonBox.StandardButton.Save)
        assert save_btn is not None and save_btn.isEnabled() is False
        dlg.edt_name.setText("ValidName")
        assert save_btn.isEnabled() is True

        # Verify Tuner gauge renders and USB transfer lock toggles cleanly
        win._tools_tab._tuner_gauge.set_reading("A", -2, True)
        win._tools_tab._tuner_gauge.grab()
        win._on_usb_transfer_lock(True)
        assert win._usb_lock_banner.isHidden() is False
        win._on_usb_transfer_lock(False)
        assert win._usb_lock_banner.isHidden() is True
    finally:
        win.close()
        app.processEvents()
