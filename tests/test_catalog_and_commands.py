"""Unit tests for the 124-effect catalog, 0-based live mappings, and Phase 1 commands."""

from f15i_core.catalog import (
    BUILTIN_CATALOG,
    get_models_for_category,
    resolve_fx_model,
    total_builtin_models,
)
from f15i_core.protocol import (
    Cmd,
    cmd_fx_add,
    cmd_fx_delete,
    cmd_fx_move,
    cmd_fx_replace,
    cmd_save_preset,
    parse_global_params,
)


def test_total_builtin_models_is_124() -> None:
    assert total_builtin_models() == 124
    expected_counts = {1: 22, 2: 55, 3: 0, 4: 4, 5: 3, 6: 17, 7: 12, 8: 9, 9: 2}
    for fx_type, count in expected_counts.items():
        models = BUILTIN_CATALOG[fx_type]
        assert len(models) == count
        assert [m.mode for m in models] == list(range(count))


def test_live_hardware_preset_mappings_0_based() -> None:
    # Verified against live MOOER F15i FW V1.2.0 presets #1, #4, #28
    assert resolve_fx_model(2, 29).name == "J800"               # Preset #1 'British J800 Clean'
    assert resolve_fx_model(4, 0).name == "Red Comp"            # Preset #1 DYNA
    assert resolve_fx_model(6, 10).name == "Ana Chorus"         # Preset #1 MOD (DSP weight 2)
    assert resolve_fx_model(6, 10).dsp_weight == 2
    assert resolve_fx_model(7, 6).name == "PingPong"            # Preset #1 DELAY
    assert resolve_fx_model(8, 1).name == "Hall"                # Preset #1 REVERB

    assert resolve_fx_model(4, 2).name == "Noise Killer"        # Preset #28 'Classic Metal'
    assert resolve_fx_model(9, 1).name == "Custom EQ"           # Preset #28 EQ1
    assert resolve_fx_model(9, 0).name == "5 Bands EQ"          # Preset #28 EQ2
    assert resolve_fx_model(2, 33).name == "Powerbell DS"       # Preset #28 AMP
    assert resolve_fx_model(8, 0).name == "Room"                # Preset #28 REVERB
    assert resolve_fx_model(4, 1).name == "Yellow Comp"         # Preset #28 DYNA2


def test_mnrs_gnr_gir_and_embedded_resolution() -> None:
    gnr = {1: "JCM800 MEGADETH"}
    gir = {1: "V30 4x12"}

    m_gnr = resolve_fx_model(2, 100, gnr_names=gnr)
    assert m_gnr.name == "[GNR #1] JCM800 MEGADETH"
    assert m_gnr.dsp_weight == 2

    m_emb_amp = resolve_fx_model(2, 200)
    assert "[MNRS]" in m_emb_amp.name

    m_gir = resolve_fx_model(3, 100, gir_names=gir)
    assert m_gir.name == "[GIR #1] V30 4x12"

    amp_list = get_models_for_category(2, gnr_names=gnr)
    assert len(amp_list) == 56
    assert amp_list[-1].mode == 100


def test_special_parameter_formatters() -> None:
    eq5 = resolve_fx_model(9, 0)
    assert eq5.params[0].format_value(32) == "0.0 dB"
    assert eq5.params[0].format_value(46) == "+7.0 dB"
    assert eq5.params[0].format_value(0) == "-16.0 dB"

    eq_custom = resolve_fx_model(9, 1)
    assert eq_custom.params[12].format_value(0) == "OFF"
    assert eq_custom.params[12].format_value(80) == "80 Hz"

    poly = resolve_fx_model(6, 9)
    assert poly.params[2].format_value(120) == "0.0 st"
    assert poly.params[2].format_value(132) == "+1.2 st"


def test_fx_chain_action_and_save_preset_commands() -> None:
    assert cmd_fx_add(3, 7, 1, 4) == bytes([Cmd.SEND_FX_ACTION, 3, 1, 7, 1, 4])
    assert cmd_fx_replace(3, 2, 2, 29) == bytes([Cmd.SEND_FX_ACTION, 103, 2, 2, 2, 29])
    assert cmd_fx_delete(3, 5) == bytes([Cmd.SEND_FX_ACTION, 53, 3, 5])
    assert cmd_fx_move(3, 4, 2) == bytes([Cmd.SEND_FX_ACTION, 153, 4, 4, 2])

    save_pl = cmd_save_preset(28, "Classic Metal")
    assert len(save_pl) == 22  # CMD(1) + slot(1) + 20B name
    assert save_pl[0] == Cmd.SAVE_PRESET
    assert save_pl[1] == 28
    assert save_pl[2:] == b"Classic Metal" + bytes(7)


def test_global_params_setters_preserve_other_bytes() -> None:
    raw = bytearray(range(91))
    gp = parse_global_params(bytes(raw))
    gp.master_vol = 77
    gp.master_switch = 1
    gp.usb_vol = 65
    gp.global_eq = [10, 20, 30, 40]
    assert gp.master_vol == 77
    assert gp.master_switch == 1
    assert gp.usb_vol == 65
    assert gp.global_eq == [10, 20, 30, 40]
    assert gp.raw[7] == 7  # unrelated byte untouched


def test_device_set_fx_param_strictly_clamps_out_of_range_values() -> None:
    import asyncio
    from f15i_core.device import DeviceSnapshot, F15iDevice
    from f15i_core.protocol import FxSlot, PresetData

    sent_payloads: list[bytes] = []

    class FakeTransport:
        crc_errors = 0

        async def send_payload(self, payload: bytes) -> bytes:
            sent_payloads.append(payload)
            return payload

        async def disconnect(self) -> None:
            pass

    dev = F15iDevice()
    dev._transport = FakeTransport()  # type: ignore[assignment]
    # AMP Powerbell DS (fx_type=2, mode=33): Bass is param_idx=1, valid range 0..100
    slot = FxSlot(position=4, fx_type=2, byte_len=18, raw_params=[1, 33, 35, 55, 0, 55, 60, 100, 1])
    dev.state = DeviceSnapshot(
        connected=True,
        active_preset=PresetData(preset_id=28, name="Classic Metal", slots=[slot]),
    )

    asyncio.run(dev.set_fx_param(4, 1, 250))  # Attempt Bass = 250 (must clamp to 100!)
    assert slot.knob_values[1] == 100
    assert len(slot.raw_params) == 9  # trailing slot value preserved

    asyncio.run(dev.set_fx_param(4, 1, -25))  # Attempt Bass = -25 (must clamp to 0!)
    assert slot.knob_values[1] == 0
    assert len(sent_payloads) == 2


def test_rotary_knob_never_exceeds_spec_max_on_drag_or_set_value() -> None:
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from f15i_app.widgets import RotaryKnob
    from f15i_core.catalog import ParamSpec

    app = QApplication.instance() or QApplication(["test"])
    del app
    knob = RotaryKnob(ParamSpec("Bass", 0, 100), value=55)
    knob.set_value(150, emit=False)
    assert knob.value == 100
    assert knob._max == 100  # Must NEVER expand _max!
    knob.set_value(-40, emit=False)
    assert knob.value == 0


def test_original_vs_mooer_display_names_and_descriptions() -> None:
    # Every OD/DS (22) and AMP (55) built-in must have a unique original prototype name
    for fx_type in (1, 2):
        originals = [m.original_name for m in BUILTIN_CATALOG[fx_type]]
        assert all(originals), f"Missing original_name in category {fx_type}"
        assert len(originals) == len(set(originals)), f"Duplicate original_name in category {fx_type}"
        for model in BUILTIN_CATALOG[fx_type]:
            assert model.display_name(False) == model.name
            assert model.display_name(True) == model.original_name

    # Spot-check specific OD, AMP, DYNA, MOD, and generic FX models (aligned with docs/mooer_f15i.md)
    j800 = resolve_fx_model(2, 29)
    assert j800.display_name(False) == "J800"
    assert j800.display_name(True) == "Marshall JCM800"
    assert j800.display_description(False) == "Based on Marshall JCM800 preamp"
    assert j800.display_description(True) == "MOOER name: J800"

    blacknight_ds = resolve_fx_model(2, 34)
    assert blacknight_ds.display_name(True) == "ENGL Blackmore DS"

    falcon_od2 = resolve_fx_model(2, 45)
    assert falcon_od2.display_name(True) == "Tone King Falcon OD2"

    ts808 = resolve_fx_model(1, 3)
    assert ts808.display_name(False) == "808"
    assert ts808.display_name(True) == "IBANEZ TS808"
    assert ts808.display_description(False) == "Based on IBANEZ TS808 overdrive"
    assert ts808.display_description(True) == "MOOER name: 808"

    yellow_comp = resolve_fx_model(4, 1)
    assert yellow_comp.display_name(False) == "Yellow Comp"
    assert yellow_comp.display_name(True) == "Mooer YELLOW COMP"

    phaser = resolve_fx_model(6, 0)
    assert phaser.display_name(False) == "Phaser"
    assert phaser.display_name(True) == "MOOER Ninety Orange"

    # Generic models without a separate brand prototype fall back cleanly
    hall = resolve_fx_model(8, 1)
    assert hall.display_name(False) == "Hall"
    assert hall.display_name(True) == "Hall"
    assert hall.display_description(False) == "Larger space reverb with rich diffusion and longer decay"
    assert hall.display_description(True) == "Larger space reverb with rich diffusion and longer decay"

    # Custom GNR slot keeps its custom label in both modes
    gnr = resolve_fx_model(2, 100, gnr_names={1: "My Custom Amp"})
    assert gnr.display_name(False) == "[GNR #1] My Custom Amp"
    assert gnr.display_name(True) == "[GNR #1] My Custom Amp"


def test_ui_name_mode_toggle_updates_chain_inspector_and_dialog() -> None:
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from f15i_app.main_window import MainWindow
    from f15i_app.widgets import AddFxDialog, SignalBlockCard
    from f15i_core.protocol import FxSlot, PresetData

    app = QApplication.instance() or QApplication(["test"])
    del app

    # 1. AddFxDialog naming modes (category 1 = OD/DS, index 3 = 808 / IBANEZ TS808)
    dlg_mooer = AddFxDialog({}, {}, use_original_names=False)
    assert dlg_mooer.cmb_model.itemText(3) == "808"
    dlg_mooer.cmb_model.setCurrentIndex(3)
    assert dlg_mooer.lbl_desc.text() == "Based on IBANEZ TS808 overdrive"

    dlg_orig = AddFxDialog({}, {}, use_original_names=True)
    assert dlg_orig.cmb_model.itemText(3) == "IBANEZ TS808"
    dlg_orig.cmb_model.setCurrentIndex(3)
    assert dlg_orig.lbl_desc.text() == "MOOER name: 808"

    # 2. MainWindow segmented toggle live updates chain cards & inspector
    win = MainWindow(auto_connect=False, demo_mode=False, use_original_names=False)
    try:
        preset = PresetData(
            preset_id=1,
            name="Test Rig",
            slots=[
                FxSlot(position=1, fx_type=1, byte_len=10, raw_params=[1, 3, 50, 50, 50]),    # 808 / IBANEZ TS808
                FxSlot(position=2, fx_type=2, byte_len=16, raw_params=[1, 29, 50, 50, 50, 50, 50, 50]),  # J800 / Marshall JCM800
            ],
        )
        win._on_preset_updated(preset)

        def _card_labels() -> list[str]:
            labels: list[str] = []
            for i in range(win._chain_row.count()):
                w = win._chain_row.itemAt(i).widget()
                if isinstance(w, SignalBlockCard):
                    labels.append(w._lbl_model.text())
            return labels

        assert win.use_original_names is False
        assert _card_labels() == ["808", "J800"]
        assert win._cmb_insp_model.currentText() == "808"
        assert "Based on IBANEZ TS808 overdrive" in win._lbl_insp_desc.text()

        # Switch to Original names (persist=False so we don't touch user QSettings in tests)
        win.set_use_original_names(True, persist=False)
        assert win.use_original_names is True
        assert win._btn_names_original.isChecked()
        assert not win._btn_names_mooer.isChecked()
        assert _card_labels() == ["IBANEZ TS808", "Marshall JCM800"]
        assert win._cmb_insp_model.currentText() == "IBANEZ TS808"
        assert "MOOER name: 808" in win._lbl_insp_desc.text()

        # Select AMP slot (#2) and verify inspector shows Marshall JCM800
        win._on_slot_selected(2)
        assert win._cmb_insp_model.currentText() == "Marshall JCM800"
        assert "MOOER name: J800" in win._lbl_insp_desc.text()

        # Switch back to MOOER names
        win.set_use_original_names(False, persist=False)
        assert _card_labels() == ["808", "J800"]
        assert win._cmb_insp_model.currentText() == "J800"
        assert "Based on Marshall JCM800 preamp" in win._lbl_insp_desc.text()
    finally:
        win.close()
