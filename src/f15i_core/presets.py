"""Preset container codecs for MOOER F15i: binary `.preset` and `.f15preset.json`.

Verified against `research/PRESET_FORMAT.md`:
  - Binary `.preset` container (`CMD 0xAB`–`0xAE`):
      [uint16 LE: totalFrames (N)]
      [uint16 LE: len[0], len[1], ..., len[N-1]]
      [bytes(len[0]): frame_1, ..., bytes(len[N-1]): frame_N]
  - Human-readable `.f15preset.json` (formatVersion=1):
      JSON representation of `PresetData` for local editing, Git versioning, and sharing.
"""

from __future__ import annotations

import json
import struct
from typing import Any

from .protocol import FxSlot, PresetData


def pack_preset_container(frames: list[bytes]) -> bytes:
    """Pack raw transfer frames (1..N) into a MOOER `.preset` binary container."""
    if not frames:
        raise ValueError("Cannot pack empty preset frame list")
    if len(frames) > 0xFFFF:
        raise ValueError(f"Too many preset frames: {len(frames)}")

    out = bytearray()
    out.extend(struct.pack("<H", len(frames)))
    for fr in frames:
        if len(fr) > 0xFFFF:
            raise ValueError(f"Preset frame too large: {len(fr)}B")
        out.extend(struct.pack("<H", len(fr)))
    for fr in frames:
        out.extend(fr)
    return bytes(out)


def unpack_preset_container(container: bytes | bytearray) -> list[bytes]:
    """Unpack a MOOER `.preset` binary container into its sequence of raw transfer frames."""
    data = bytes(container)
    if len(data) < 2:
        raise ValueError("Invalid .preset file: too short for frame count")

    total_frames = struct.unpack_from("<H", data, 0)[0]
    if total_frames == 0:
        raise ValueError("Invalid .preset file: totalFrames is 0")

    header_size = 2 + total_frames * 2
    if len(data) < header_size:
        raise ValueError(
            f"Invalid .preset file: truncated length table (need {header_size}B, got {len(data)}B)"
        )

    lengths = list(struct.unpack_from(f"<{total_frames}H", data, 2))
    expected_total = header_size + sum(lengths)
    if len(data) < expected_total:
        raise ValueError(
            f"Invalid .preset file: truncated frame data (need {expected_total}B, got {len(data)}B)"
        )

    frames: list[bytes] = []
    offset = header_size
    for length in lengths:
        frames.append(data[offset : offset + length])
        offset += length
    return frames


def preset_to_json_dict(preset: PresetData, firmware_version: str = "") -> dict[str, Any]:
    """Convert `PresetData` into a `.f15preset.json`-compliant dictionary (`PRESET_FORMAT.md` §4)."""
    chain: list[dict[str, Any]] = []
    for slot in preset.slots:
        if slot.fx_type == 0:
            continue
        item: dict[str, Any] = {
            "position": slot.position,
            "fxType": slot.fx_type,
            "enabled": slot.enabled,
            "mode": slot.mode,
            "params": list(slot.knob_values),
        }
        if slot.custom_name_1:
            item["customGnrName"] = slot.custom_name_1
        if slot.custom_name_2:
            item["customGirName"] = slot.custom_name_2
        chain.append(item)

    doc: dict[str, Any] = {
        "formatVersion": 1,
        "deviceModel": "F15i",
        "presetId": preset.preset_id,
        "name": preset.name,
        "chain": chain,
    }
    if firmware_version:
        doc["firmwareVersion"] = firmware_version
    return doc


def preset_from_json_dict(doc: dict[str, Any]) -> PresetData:
    """Parse and validate a `.f15preset.json` dictionary into `PresetData`."""
    if not isinstance(doc, dict):
        raise ValueError("Preset JSON root must be an object")
    if doc.get("formatVersion") != 1:
        raise ValueError(f"Unsupported formatVersion: {doc.get('formatVersion')!r}")
    if doc.get("deviceModel") != "F15i":
        raise ValueError(f"Unsupported deviceModel: {doc.get('deviceModel')!r}")

    preset_id = int(doc.get("presetId", 1))
    if not (1 <= preset_id <= 80):
        raise ValueError(f"presetId must be 1..80, got {preset_id}")

    name = str(doc.get("name", "")).strip() or f"Preset {preset_id}"
    raw_chain = doc.get("chain")
    if not isinstance(raw_chain, list) or len(raw_chain) > 20:
        raise ValueError("chain must be a list of at most 20 FX blocks")

    slots: list[FxSlot] = []
    for idx, entry in enumerate(raw_chain, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"chain[{idx - 1}] must be an object")
        pos = int(entry.get("position", idx))
        fx_type = int(entry.get("fxType", 0))
        if not (1 <= fx_type <= 9):
            raise ValueError(f"Invalid fxType {fx_type} at position {pos}")
        enabled = bool(entry.get("enabled", True))
        mode = int(entry.get("mode", 0))
        params = [max(0, min(65535, int(v))) for v in entry.get("params", [])]
        raw_params = [1 if enabled else 0, mode, *params]
        slots.append(
            FxSlot(
                position=pos,
                fx_type=fx_type,
                byte_len=len(raw_params) * 2,
                raw_params=raw_params,
                custom_name_1=str(entry.get("customGnrName", "")),
                custom_name_2=str(entry.get("customGirName", "")),
            )
        )

    slots.sort(key=lambda s: s.position)
    return PresetData(preset_id=preset_id, name=name, slots=slots)


def dumps_preset_json(preset: PresetData, firmware_version: str = "") -> str:
    return json.dumps(preset_to_json_dict(preset, firmware_version=firmware_version), indent=2, ensure_ascii=False)


def loads_preset_json(text: str) -> PresetData:
    return preset_from_json_dict(json.loads(text))
