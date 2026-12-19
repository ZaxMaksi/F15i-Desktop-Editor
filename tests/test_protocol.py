"""Unit tests for MOOER F15i wire protocol, CRC-16, framing, parsers, and USB HID chunking."""

import struct

from f15i_core.protocol import (
    Cmd,
    FrameDecoder,
    build_frame,
    cmd_get_battery_info,
    cmd_get_device_info,
    cmd_get_global_params,
    cmd_get_preset_names,
    cmd_get_preset_params,
    cmd_set_fx_params,
    mooer_crc16,
    parse_battery,
    parse_boot_info,
    parse_common_file_list,
    parse_current_fx_params,
    parse_global_params,
    parse_preset_data,
    parse_preset_names,
)
from f15i_core.usb_hid import pack_hid_reports, unpack_hid_report


def test_reference_frames_match_verified_crc() -> None:
    assert build_frame(cmd_get_device_info(english=True)) == bytes.fromhex("AA 55 02 00 01 01 31 87")
    assert build_frame(cmd_get_device_info(english=False)) == bytes.fromhex("AA 55 02 00 01 00 21 A6")
    assert build_frame(cmd_get_global_params()) == bytes.fromhex("AA 55 01 00 11 CA DF")
    assert build_frame(cmd_get_preset_params(1)) == bytes.fromhex("AA 55 02 00 21 01 37 61")
    assert build_frame(cmd_get_battery_info()) == bytes.fromhex("AA 55 01 00 91 5B 57")


def test_live_f15i_v120_responses_decode_with_zero_crc_errors() -> None:
    # Real captured HID input reports from physical MOOER F15i (FW V1.2.0)
    raw_info = bytes.fromhex(
        "16 AA 55 10 00 02 41 01 56 31 2E 32 2E 30 00 05 50 0A 0A 46 0A CC 48" + " 00" * 41
    )
    raw_batt = bytes.fromhex("09 AA 55 03 00 92 40 01 1A 99" + " 00" * 54)

    dec = FrameDecoder()
    p1 = dec.feed(unpack_hid_report(raw_info))
    p2 = dec.feed(unpack_hid_report(raw_batt))
    assert dec.crc_errors == 0
    assert len(p1) == 1 and p1[0][0] == Cmd.DEVICE_INFO
    assert len(p2) == 1 and p2[0][0] == Cmd.BATTERY_INFO

    info = parse_boot_info(p1[0][1:])
    assert info.is_application is True
    assert info.firmware_type == 1
    assert info.firmware_version == "V1.2.0"
    assert (info.preset_count, info.gir_count, info.gnr_count, info.drum_count, info.looper_count) == (
        80,
        10,
        10,
        70,
        10,
    )

    batt = parse_battery(p2[0][1:])
    assert batt.level == 64 and batt.charging == 1


def test_crc_big_endian_and_zero_padding() -> None:
    crc = mooer_crc16(bytes([0x02, 0x00, 0x01, 0x01]))
    assert crc == bytes([0x31, 0x87])


def test_frame_decoder_fragmentation_noise_and_bad_crc() -> None:
    f1 = build_frame(cmd_get_device_info(True))
    f2 = build_frame(cmd_get_battery_info())
    corrupt = bytearray(f1)
    corrupt[-1] ^= 0xFF  # break CRC

    stream = b"\x00\x12\xAA" + bytes(corrupt) + b"\x99" + f1 + f2
    dec = FrameDecoder()
    received: list[bytes] = []
    for i in range(0, len(stream), 3):
        received.extend(dec.feed(stream[i : i + 3]))

    assert received == [cmd_get_device_info(True), cmd_get_battery_info()]
    assert dec.crc_errors == 1


def test_usb_hid_pack_and_unpack_multireport_roundtrip() -> None:
    # Build a frame larger than 63 bytes so it spans 3 HID reports (63 + 63 + remainder)
    big_payload = bytes([Cmd.SET_GLOBAL_PARAMS]) + bytes(range(140))
    frame = build_frame(big_payload)
    reports = pack_hid_reports(frame)
    assert len(reports) == 3
    assert all(len(r) == 65 and r[0] == 0x00 for r in reports)
    assert reports[0][1] == 63
    assert reports[1][1] == 63
    assert reports[2][1] == len(frame) - 126

    # Strip Report ID (as hidapi read() does on Windows) and verify round-trip decode
    dec = FrameDecoder()
    decoded: list[bytes] = []
    for rep in reports:
        decoded.extend(dec.feed(unpack_hid_report(rep[1:])))
    assert dec.crc_errors == 0
    assert decoded == [big_payload]


def test_parse_boot_info_application_and_bootloader() -> None:
    payload = bytes([0x41, 0x02]) + b"V1.2.3\x00" + bytes([5, 40, 20, 10, 40, 10])
    info = parse_boot_info(payload)
    assert info.is_application is True
    assert info.firmware_type == 2
    assert info.firmware_version == "V1.2.3"
    assert (info.preset_count, info.gir_count, info.gnr_count, info.drum_count, info.looper_count) == (
        40,
        20,
        10,
        40,
        10,
    )

    bl_payload = bytes([0x42, 0x02]) + b"BOOT\xFF\xFF\xFF" + bytes([0])
    bl = parse_boot_info(bl_payload)
    assert bl.is_application is False
    assert bl.firmware_version == "BOOT"


def test_cmd_set_fx_params_and_parse_current_fx_params() -> None:
    payload = cmd_set_fx_params(pos_1based=2, fx_type=1, enabled=True, mode=4, knob_values=[50, 60, 70])
    assert payload[0] == Cmd.SET_FX_PARAMS
    assert payload[1:4] == bytes([2, 1, 10])  # 5 uint16 values = 10 bytes

    slot = parse_current_fx_params(payload[1:])
    assert slot.position == 2
    assert slot.fx_type == 1
    assert slot.category_name == "OD/DS"
    assert slot.enabled is True
    assert slot.mode == 4
    assert slot.knob_values == [50, 60, 70]


def test_parse_preset_data_with_slots_and_custom_names() -> None:
    name_20b = b"Clean Deluxe".ljust(20, b"\x00")
    slot1 = bytes([1, 2, 16]) + struct.pack("<8H", 1, 100, 50, 50, 50, 50, 50, 50)
    slot2 = bytes([2, 3, 10]) + struct.pack("<5H", 1, 101, 60, 0, 10)
    empty_slots = b"".join(bytes([seq, 0, 0]) for seq in range(3, 21))
    t1 = bytes([1, 1]) + b"MyJCM800.gnr".ljust(50, b"\x00")
    t2 = bytes([1, 2]) + b"V30_4x12.gir".ljust(50, b"\x00")

    preset = parse_preset_data(bytes([5]) + name_20b + slot1 + slot2 + empty_slots + t1 + t2)
    assert preset.preset_id == 5
    assert preset.name == "Clean Deluxe"
    assert len(preset.slots) == 20
    assert preset.slots[0].category_name == "AMP"
    assert preset.slots[0].mode == 100
    assert preset.slots[0].custom_name_1 == "MyJCM800.gnr"
    assert preset.slots[1].category_name == "CAB"
    assert preset.slots[1].custom_name_2 == "V30_4x12.gir"
    assert preset.slots[2].fx_type == 0


def test_parse_preset_names_inclusive_range_and_error() -> None:
    assert cmd_get_preset_names(41, 80) == bytes([Cmd.GET_PRESET_NAMES, 41, 80])

    # Inclusive range 41..42 (2 presets)
    raw_names = bytes([41, 42]) + b"Classic Metal".ljust(20, b"\x00") + b"Bass Ampog VT".ljust(20, b"\xFF")
    assert parse_preset_names(raw_names) == {41: "Classic Metal", 42: "Bass Ampog VT"}

    # Error response [0x00] when start > end
    assert parse_preset_names(bytes([0x00])) == {}


def test_parse_common_file_list_59b_stride() -> None:
    rec1 = (
        bytes([2])
        + struct.pack("<H", 1)
        + bytes([1, 1])
        + b"JCM800 MEGADETH".ljust(50, b"\x00")
        + struct.pack("<I", 10240)
    )
    rec2 = (
        bytes([2])
        + struct.pack("<H", 2)
        + bytes([0, 0])
        + b"Empty".ljust(50, b"\x00")
        + struct.pack("<I", 0)
    )
    entries = parse_common_file_list(rec1 + rec2)
    assert len(entries) == 2
    assert (entries[0].file_type, entries[0].slot_id, entries[0].exists, entries[0].name, entries[0].file_size) == (
        2,
        1,
        True,
        "JCM800 MEGADETH",
        10240,
    )
    assert (entries[1].slot_id, entries[1].exists, entries[1].name, entries[1].file_size) == (2, False, "Empty", 0)


def test_global_params_rmw() -> None:
    raw_glob = bytearray(91)
    raw_glob[0] = 3
    raw_glob[2:6] = bytes([25, 26, 24, 25])
    raw_glob[8:28] = b"F15i-Studio".ljust(20, b"\x00")
    raw_glob[29] = 80
    raw_glob[31] = 75
    raw_glob[33] = 90
    struct.pack_into("<H", raw_glob, 40, 120)
    raw_glob[51] = 85
    raw_glob[80] = 1

    gp = parse_global_params(bytes(raw_glob))
    assert gp.current_preset_id == 3
    assert gp.bluetooth_name == "F15i-Studio"
    assert gp.drum_bpm == 120
    assert (gp.bluetooth_vol, gp.usb_vol, gp.instrument_vol, gp.master_vol) == (80, 75, 90, 85)
    gp.current_preset_id = 12
    assert gp.raw[0] == 12
    assert gp.raw[51] == 85  # untouched bytes preserved


def test_parse_battery() -> None:
    b = parse_battery(bytes([85, 1]))
    assert b.level == 85 and b.charging == 1
