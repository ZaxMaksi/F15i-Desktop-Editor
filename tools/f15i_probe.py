"""Phase 0 verification CLI tool for MOOER F15i on Windows (USB HID + BLE GATT).

Subcommands:
  scan       Discover MOOER F15i via USB HID (0x34DB:0x000B) and BLE (F15i* / --all)
  probe      Connect to F15i (USB HID or BLE), verify handshake/CRC, read battery, global params,
             all preset names, active preset FX chain, and GIR/GNR custom file lists
  monitor    Connect and stream live push packets (knobs 0x27, global 0x15, tuner 0x45, USB 0x9B, battery 0x93)
  toggle-fx  Read active preset and toggle bypass of a slot via CMD 0x25 (with optional auto-restore)
  usb-check  Inspect Windows USB/HID/Audio/COM devices to capture F15i VID/PID and interfaces
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable

# Ensure `src/` is importable even without editable install
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from f15i_core.protocol import (  # noqa: E402
    Cmd,
    cmd_get_battery_info,
    cmd_get_common_file_list,
    cmd_get_device_info,
    cmd_get_global_params,
    cmd_get_preset_names,
    cmd_get_preset_params,
    cmd_set_fx_params,
    parse_battery,
    parse_boot_info,
    parse_common_file_list,
    parse_current_fx_params,
    parse_global_params,
    parse_preset_data,
    parse_preset_names,
)
from f15i_core.transport import BleTransport, scan_ble_devices  # noqa: E402
from f15i_core.usb_hid import (  # noqa: E402
    F15I_USB_PID,
    F15I_USB_VID,
    UsbHidTransport,
    scan_usb_devices,
)


def _hex(data: bytes) -> str:
    return data.hex(" ").upper()


def _cmd_name(cmd: int) -> str:
    try:
        return Cmd(cmd).name
    except ValueError:
        return f"UNKNOWN_0x{cmd:02X}"


async def _resolve_ble_address(address: str | None, timeout: float) -> str:
    if address:
        return address
    print(f"[BLE] Scanning for F15i devices ({timeout:.1f}s)...")
    found = await scan_ble_devices(timeout=timeout, f15i_only=True)
    if not found:
        raise RuntimeError(
            "No F15i BLE device found. Ensure F15i is powered on, Bluetooth is enabled on Windows, "
            "and F15i is not currently connected to a phone. Or connect F15i via USB-C and use --transport usb."
        )
    dev = found[0]
    print(f"[BLE] Auto-selected: {dev.name} ({dev.address}, RSSI={dev.rssi})")
    return dev.address


async def _create_transport(
    args: argparse.Namespace,
    on_frame: Callable[[int, bytes], None] | None = None,
    on_raw_tx: Callable[[bytes], None] | None = None,
    on_raw_rx: Callable[[bytes], None] | None = None,
) -> tuple[UsbHidTransport | BleTransport, str]:
    mode = getattr(args, "transport", "auto")
    usb_devs = []
    if mode in ("auto", "usb") and not getattr(args, "address", None):
        try:
            usb_devs = scan_usb_devices()
        except Exception as exc:
            if mode == "usb":
                raise RuntimeError(f"USB HID enumeration failed: {exc}") from exc

    if mode == "usb" or (mode == "auto" and usb_devs):
        tr_usb = UsbHidTransport(
            on_frame=on_frame,
            on_raw_tx=on_raw_tx,
            on_raw_rx=on_raw_rx,
        )
        label = (
            f"USB-HID ({usb_devs[0].product} VID=0x{usb_devs[0].vendor_id:04X} "
            f"PID=0x{usb_devs[0].product_id:04X} MI_{usb_devs[0].interface_number:02d})"
            if usb_devs
            else f"USB-HID (VID=0x{F15I_USB_VID:04X} PID=0x{F15I_USB_PID:04X})"
        )
        return tr_usb, label

    addr = await _resolve_ble_address(getattr(args, "address", None), getattr(args, "timeout", 6.0))
    tr_ble = BleTransport(
        address=addr,
        rx_uuid=getattr(args, "rx_uuid", None),
        tx_uuid=getattr(args, "tx_uuid", None),
        write_without_response=True if getattr(args, "wwr", False) else None,
        on_frame=on_frame,
        on_raw_tx=on_raw_tx,
        on_raw_rx=on_raw_rx,
    )
    return tr_ble, f"BLE ({addr})"


async def cmd_scan(args: argparse.Namespace) -> int:
    any_found = False

    # 1. USB HID scan
    try:
        usb_devs = scan_usb_devices()
        if usb_devs:
            any_found = True
            print(f"[USB-HID] Found {len(usb_devs)} MOOER F15i device(s):")
            for d in usb_devs:
                print(
                    f"  VID=0x{d.vendor_id:04X} PID=0x{d.product_id:04X} MI_{d.interface_number:02d} | "
                    f"{d.manufacturer} {d.product} | UsagePage=0x{d.usage_page:04X} Usage=0x{d.usage:04X}"
                )
        else:
            print(f"[USB-HID] No MOOER F15i found (VID=0x{F15I_USB_VID:04X}, PID=0x{F15I_USB_PID:04X}).")
    except Exception as exc:
        print(f"[USB-HID] Scan error: {exc}")

    # 2. BLE scan
    try:
        devices = await scan_ble_devices(timeout=args.timeout, f15i_only=not args.all)
        if devices:
            any_found = True
            print(f"[BLE] Found {len(devices)} device(s):")
            for d in devices:
                uuids = ", ".join(d.service_uuids) if d.service_uuids else "-"
                print(f"  {d.address:20s} | RSSI={str(d.rssi):>4s} | {d.name} | services=[{uuids}]")
        else:
            print("[BLE] No matching BLE devices found.")
    except Exception as exc:
        print(f"[BLE] Unavailable: {exc}")

    return 0 if any_found else 1


async def cmd_probe(args: argparse.Namespace) -> int:
    def on_tx(frame: bytes) -> None:
        if args.verbose:
            print(f"  >> TX ({len(frame)}B): {_hex(frame)}")

    def on_rx(chunk: bytes) -> None:
        if args.verbose:
            print(f"  << RX chunk ({len(chunk)}B): {_hex(chunk)}")

    tr, label = await _create_transport(args, on_raw_tx=on_tx, on_raw_rx=on_rx)
    report: dict[str, Any] = {"transport": label}

    try:
        print(f"[CONNECT] Opening {label}...")
        await tr.connect()

        if isinstance(tr, UsbHidTransport):
            di = tr.device_info
            print(
                f"[USB-HID] Connected! {di.manufacturer if di else 'MOOER'} "
                f"{di.product if di else 'F15i'} (MI_{di.interface_number:02d})"
                if di
                else "[USB-HID] Connected!"
            )
            if di:
                report["usb_hid"] = {
                    "vendor_id": f"0x{di.vendor_id:04X}",
                    "product_id": f"0x{di.product_id:04X}",
                    "interface_number": di.interface_number,
                    "manufacturer": di.manufacturer,
                    "product": di.product,
                    "usage_page": f"0x{di.usage_page:04X}",
                    "usage": f"0x{di.usage:04X}",
                }
        else:
            print(f"[BLE] Connected! MTU={tr.mtu}, chunk_size={tr.chunk_size}")
            print(f"[BLE] Selected RX(Notify): {tr.rx_uuid}")
            print(f"[BLE] Selected TX(Write):  {tr.tx_uuid} (with_response={tr.tx_with_response})")
            print("\n=== GATT Services & Characteristics ===")
            gatt_dump = []
            for ch in tr.gatt_table:
                props = ",".join(ch.properties)
                print(f"  SVC {ch.service_uuid} ({ch.service_description}) -> CHR {ch.uuid} [{props}]")
                gatt_dump.append(
                    {
                        "service_uuid": ch.service_uuid,
                        "service_description": ch.service_description,
                        "uuid": ch.uuid,
                        "handle": ch.handle,
                        "properties": ch.properties,
                    }
                )
            report["mtu"] = tr.mtu
            report["rx_uuid"] = tr.rx_uuid
            report["tx_uuid"] = tr.tx_uuid
            report["tx_with_response"] = tr.tx_with_response
            report["gatt"] = gatt_dump

        # 1. Handshake: CMD 0x01 -> 0x02
        print("\n=== 1. Handshake: getDeviceInfo (CMD 0x01 -> 0x02) ===")
        boot_raw = await tr.request(cmd_get_device_info(english=True), Cmd.DEVICE_INFO)
        boot = parse_boot_info(boot_raw)
        mode_str = "Application ('A')" if boot.is_application else f"BootLoader (0x{boot.mode_byte:02X})"
        print(f"  Mode:        {mode_str}")
        print(f"  FW Type:     {boot.firmware_type}")
        print(f"  FW Version:  {boot.firmware_version!r}")
        print(
            f"  Capacities:  presets={boot.preset_count}, GIR={boot.gir_count}, "
            f"GNR={boot.gnr_count}, drums={boot.drum_count}, looper={boot.looper_count}"
        )
        print(f"  Raw (hex):   {_hex(boot_raw)}")
        report["boot_info"] = {
            "mode_byte": boot.mode_byte,
            "is_application": boot.is_application,
            "firmware_type": boot.firmware_type,
            "firmware_version": boot.firmware_version,
            "preset_count": boot.preset_count,
            "gir_count": boot.gir_count,
            "gnr_count": boot.gnr_count,
            "drum_count": boot.drum_count,
            "looper_count": boot.looper_count,
            "raw_hex": _hex(boot_raw),
        }

        # 2. Battery: CMD 0x91 -> 0x92
        print("\n=== 2. Battery: getBatteryInfo (CMD 0x91 -> 0x92) ===")
        try:
            batt_raw = await tr.request(cmd_get_battery_info(), Cmd.BATTERY_INFO)
            batt = parse_battery(batt_raw)
            print(f"  Level={batt.level}%, Charging={batt.charging} | raw={_hex(batt_raw)}")
            report["battery"] = {"level": batt.level, "charging": batt.charging, "raw_hex": _hex(batt_raw)}
        except TimeoutError as e:
            print(f"  [WARN] {e}")

        # 3. GlobalParams: CMD 0x11 -> 0x12
        print("\n=== 3. GlobalParams: getGlobalParams (CMD 0x11 -> 0x12) ===")
        active_preset_id = 1
        try:
            glob_raw = await tr.request(cmd_get_global_params(), Cmd.GLOBAL_PARAMS)
            gp = parse_global_params(glob_raw)
            active_preset_id = gp.current_preset_id or 1
            print(f"  Length:       {len(glob_raw)} bytes")
            print(f"  ActivePreset: {gp.current_preset_id}")
            print(f"  BT Name:      {gp.bluetooth_name!r}")
            print(
                f"  Mixer Vols:   BT={gp.bluetooth_vol}(sw={gp.bluetooth_switch}), "
                f"USB={gp.usb_vol}(sw={gp.usb_switch}), "
                f"Inst={gp.instrument_vol}(sw={gp.instrument_switch}), "
                f"Master={gp.master_vol}(sw={gp.master_switch})"
            )
            print(f"  Global EQ:    {gp.global_eq}")
            print(f"  Language:     {gp.language} (1=EN, 0=ZH)")
            print(f"  Raw (hex):    {_hex(glob_raw)}")
            report["global_params"] = {
                "length": len(glob_raw),
                "current_preset_id": gp.current_preset_id,
                "bluetooth_name": gp.bluetooth_name,
                "global_eq": gp.global_eq,
                "language": gp.language,
                "raw_hex": _hex(glob_raw),
            }
        except TimeoutError as e:
            print(f"  [WARN] {e}")

        # 4. Preset Names: CMD 0x29 -> 0x2A (pages of 40, inclusive start..end)
        print("\n=== 4. Preset Names: getPresetNames (CMD 0x29 -> 0x2A) ===")
        try:
            total_presets = boot.preset_count or 80
            names: dict[int, str] = {}
            for start_id in range(1, total_presets + 1, 40):
                end_id = min(start_id + 39, total_presets)
                page_raw = await tr.request(cmd_get_preset_names(start_id, end_id), Cmd.PRESET_NAMES)
                names.update(parse_preset_names(page_raw))
            print(f"  Received {len(names)}/{total_presets} preset name(s):")
            for pid in sorted(names)[:10]:
                marker = " <-- ACTIVE" if pid == active_preset_id else ""
                print(f"    #{pid:02d}: {names[pid]!r}{marker}")
            if active_preset_id not in sorted(names)[:10] and active_preset_id in names:
                print(f"    ...")
                print(f"    #{active_preset_id:02d}: {names[active_preset_id]!r} <-- ACTIVE")
            if len(names) > 10:
                print(f"    ... (total {len(names)} presets loaded)")
            report["preset_names"] = names
        except TimeoutError as e:
            print(f"  [WARN] {e}")

        # 5. Active Preset Details: CMD 0x21 -> 0x22
        print(f"\n=== 5. Active Preset #{active_preset_id}: getPresetParamsById (CMD 0x21 -> 0x22) ===")
        try:
            preset_raw = await tr.request(cmd_get_preset_params(active_preset_id), Cmd.PRESET_PARAMS)
            preset = parse_preset_data(preset_raw)
            active_slots = [s for s in preset.slots if s.fx_type != 0]
            print(
                f"  Preset #{preset.preset_id}: {preset.name!r} "
                f"({len(active_slots)} active / {len(preset.slots)} total slots, raw {len(preset_raw)}B)"
            )
            slot_dump = []
            for s in preset.slots:
                if s.fx_type != 0:
                    state = "ON " if s.enabled else "OFF"
                    custom = (
                        f" custom=({s.custom_name_1!r}, {s.custom_name_2!r})"
                        if (s.custom_name_1 or s.custom_name_2)
                        else ""
                    )
                    print(
                        f"    Slot {s.position:02d}: {s.category_name:6s} (type={s.fx_type}) "
                        f"[{state}] mode={s.mode:3d} knobs={s.knob_values}{custom}"
                    )
                slot_dump.append(
                    {
                        "position": s.position,
                        "fx_type": s.fx_type,
                        "category": s.category_name,
                        "enabled": s.enabled,
                        "mode": s.mode,
                        "knobs": s.knob_values,
                        "custom_name_1": s.custom_name_1,
                        "custom_name_2": s.custom_name_2,
                    }
                )
            report["active_preset"] = {
                "preset_id": preset.preset_id,
                "name": preset.name,
                "slots": slot_dump,
                "raw_hex": _hex(preset_raw),
            }
        except TimeoutError as e:
            print(f"  [WARN] {e}")

        # 6. Custom GIR / GNR file lists (CMD 0x65 -> 0x66)
        for ftype, fname, max_cnt in [(1, "GIR", boot.gir_count), (2, "GNR", boot.gnr_count)]:
            if max_cnt <= 0:
                continue
            print(f"\n=== 6.{ftype}. Custom {fname} Slots (CMD 0x65 type={ftype} -> 0x66) ===")
            try:
                fl_raw = await tr.request(
                    cmd_get_common_file_list(ftype, 1, min(15, max_cnt)),
                    Cmd.COMMON_FILE_LIST,
                )
                entries = parse_common_file_list(fl_raw)[:max_cnt]
                occupied = [e for e in entries if e.exists]
                print(f"  {len(occupied)}/{max_cnt} occupied slot(s):")
                for e in occupied:
                    print(f"    Slot #{e.slot_id:02d}: {e.name!r} (flag={e.flag})")
                if not occupied:
                    print("    (all empty)")
                report[f"{fname.lower()}_slots"] = [
                    {"slot_id": e.slot_id, "exists": e.exists, "flag": e.flag, "name": e.name}
                    for e in entries
                ]
            except TimeoutError as e:
                print(f"  [WARN] {e}")

        print(f"\n[DONE] CRC errors during session: {tr.crc_errors}")
        report["crc_errors"] = tr.crc_errors

        if args.save_report:
            out_path = Path(args.save_report)
            out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[SAVED] Diagnostic report written to {out_path.resolve()}")
        return 0
    finally:
        await tr.disconnect()


async def cmd_monitor(args: argparse.Namespace) -> int:
    last_global: bytes | None = None

    def on_frame(cmd: int, body: bytes) -> None:
        nonlocal last_global
        cname = _cmd_name(cmd)
        if cmd in (Cmd.FX_PARAMS, Cmd.FX_PARAMS_PUSH):
            try:
                s = parse_current_fx_params(body)
                st = "ON" if s.enabled else "OFF"
                print(
                    f"[PUSH 0x{cmd:02X} {cname}] Slot {s.position}: {s.category_name} "
                    f"[{st}] mode={s.mode} knobs={s.knob_values}"
                )
                return
            except Exception:
                pass
        elif cmd in (Cmd.GLOBAL_PARAMS, Cmd.GLOBAL_PARAMS_PUSH):
            diffs = ""
            if last_global is not None and len(last_global) == len(body):
                changed = [
                    f"byte[{i}]: {last_global[i]}->{body[i]}"
                    for i in range(len(body))
                    if last_global[i] != body[i]
                ]
                diffs = " | DIFF: " + ", ".join(changed) if changed else " | (no byte diff)"
            last_global = body
            gp = parse_global_params(body)
            print(
                f"[PUSH 0x{cmd:02X} {cname}] len={len(body)} preset={gp.current_preset_id} "
                f"master={gp.master_vol}{diffs}"
            )
            return
        elif cmd == Cmd.USB_TRANSFER_STATE:
            state = body[0] if body else -1
            desc = {0: "ENTER USB/PC TRANSFER", 1: "EXIT (unchanged)", 2: "EXIT (modified -> resync)"}.get(
                state, f"UNKNOWN({state})"
            )
            print(f"[PUSH 0x9B USB_TRANSFER_STATE] state={state} ({desc})")
            return
        elif cmd in (Cmd.BATTERY_INFO, Cmd.BATTERY_INFO_PUSH) and len(body) >= 2:
            b = parse_battery(body)
            print(f"[PUSH 0x{cmd:02X} {cname}] level={b.level}% charging={b.charging}")
            return
        print(f"[PUSH 0x{cmd:02X} {cname}] ({len(body)}B): {_hex(body)}")

    tr, label = await _create_transport(args, on_frame=on_frame)
    try:
        await tr.connect()
        print(f"[CONNECT] Connected via {label}.")
        await tr.request(cmd_get_device_info(True), Cmd.DEVICE_INFO)
        try:
            last_global = await tr.request(cmd_get_global_params(), Cmd.GLOBAL_PARAMS)
            print(f"[MONITOR] Seeded GlobalParams baseline ({len(last_global)}B).")
        except TimeoutError:
            pass
        print("[MONITOR] Listening for live pushes (twist amp knobs, change presets). Ctrl+C to stop.")
        await asyncio.sleep(args.duration)
        return 0
    except asyncio.CancelledError:
        return 0
    finally:
        await tr.disconnect()


async def cmd_toggle_fx(args: argparse.Namespace) -> int:
    tr, label = await _create_transport(args)
    try:
        await tr.connect()
        print(f"[CONNECT] Connected via {label}.")
        await tr.request(cmd_get_device_info(True), Cmd.DEVICE_INFO)
        gp = parse_global_params(await tr.request(cmd_get_global_params(), Cmd.GLOBAL_PARAMS))
        preset = parse_preset_data(
            await tr.request(cmd_get_preset_params(gp.current_preset_id or 1), Cmd.PRESET_PARAMS)
        )

        target = next((s for s in preset.slots if s.position == args.slot), None)
        if target is None or target.fx_type == 0:
            print(f"Slot {args.slot} is empty or not found in preset #{preset.preset_id} ({preset.name!r}).")
            return 1

        orig_state = target.enabled
        new_state = not orig_state
        print(
            f"[TEST] Preset #{preset.preset_id} ({preset.name!r}), Slot {target.position} "
            f"({target.category_name}, mode={target.mode}): "
            f"{'ON' if orig_state else 'OFF'} -> {'ON' if new_state else 'OFF'}"
        )
        pl = cmd_set_fx_params(target.position, target.fx_type, new_state, target.mode, target.knob_values)
        fr = await tr.send_payload(pl)
        print(f"  Sent CMD 0x25: {_hex(fr)}")

        if args.restore:
            print(f"  Waiting {args.restore:.1f}s before restoring original state...")
            await asyncio.sleep(args.restore)
            pl_back = cmd_set_fx_params(target.position, target.fx_type, orig_state, target.mode, target.knob_values)
            fr_back = await tr.send_payload(pl_back)
            print(f"  Restored CMD 0x25: {_hex(fr_back)}")
        return 0
    finally:
        await tr.disconnect()


def cmd_usb_check(args: argparse.Namespace) -> int:
    """Query Windows PnP devices (USB, HID, Audio, Ports) to identify F15i VID/PID and interfaces."""
    ps_script = (
        "Get-PnpDevice -Status OK | "
        "Where-Object { $_.InstanceId -like 'USB*' -or $_.InstanceId -like 'HID\\VID_*' -or $_.Class -in @('Ports','MEDIA','AudioEndpoint','HIDClass','USB') } | "
        "Select-Object Class, FriendlyName, InstanceId | "
        "ConvertTo-Json -Depth 3"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        check=True,
    )
    items = json.loads(proc.stdout or "[]")
    if isinstance(items, dict):
        items = [items]

    if args.diff:
        snap_path = Path(args.diff)
        if not snap_path.exists():
            snap_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[USB] Baseline saved to {snap_path.resolve()} ({len(items)} devices).")
            print("[USB] Now plug in MOOER F15i via USB-C and run the EXACT same command again!")
            return 0
        before = json.loads(snap_path.read_text(encoding="utf-8"))
        before_ids = {d.get("InstanceId") for d in before}
        added = [d for d in items if d.get("InstanceId") not in before_ids]
        print(f"[USB] New devices detected since baseline ({len(added)}):")
        for d in added:
            print(f"  [{d.get('Class'):13s}] {d.get('FriendlyName')} | {d.get('InstanceId')}")
        if not added:
            print("  (No new USB/HID/Audio/COM devices detected.)")
        return 0

    print(f"[USB] Active USB / HID / Audio / COM devices ({len(items)} total; filtering MOOER/F15i/34DB/Audio/Ports):")
    for d in items:
        cls = d.get("Class") or ""
        name = d.get("FriendlyName") or ""
        iid = d.get("InstanceId") or ""
        if (
            args.all
            or any(k in (name + " " + iid).upper() for k in ("MOOER", "F15", "34DB", "AUDIO", "MIDI", "COM", "CDC"))
            or cls == "Ports"
        ):
            print(f"  [{cls:13s}] {name} | {iid}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="MOOER F15i Phase 0 Verification CLI (USB HID + BLE)")
    sub = p.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Discover F15i via USB HID and BLE")
    p_scan.add_argument("--timeout", type=float, default=5.0, help="BLE scan duration in seconds")
    p_scan.add_argument("--all", action="store_true", help="Show all BLE devices, not just F15i*")

    def add_conn_common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument(
            "--transport",
            "-t",
            choices=("auto", "usb", "ble"),
            default="auto",
            help="Transport to use: auto (USB HID first, then BLE), usb, or ble (default: auto)",
        )
        sp.add_argument("--address", "-a", help="BLE MAC/address (implies BLE if given)")
        sp.add_argument("--timeout", type=float, default=6.0, help="BLE auto-scan timeout in seconds")
        sp.add_argument("--rx-uuid", help="Override BLE RX Notify characteristic UUID")
        sp.add_argument("--tx-uuid", help="Override BLE TX Write characteristic UUID")
        sp.add_argument("--wwr", action="store_true", help="Force BLE write-without-response on TX")

    p_probe = sub.add_parser("probe", help="Run full read-only protocol verification over USB HID or BLE")
    add_conn_common(p_probe)
    p_probe.add_argument("--verbose", "-v", action="store_true", help="Print raw TX/RX hex frames")
    p_probe.add_argument("--save-report", "-o", help="Save JSON diagnostic report to file")

    p_mon = sub.add_parser("monitor", help="Stream live push frames & GlobalParams byte diffs")
    add_conn_common(p_mon)
    p_mon.add_argument("--duration", type=float, default=300.0, help="Monitoring duration in seconds")

    p_tog = sub.add_parser("toggle-fx", help="Live test: toggle bypass on one FX slot via CMD 0x25")
    add_conn_common(p_tog)
    p_tog.add_argument("--slot", type=int, default=1, help="1-based slot index to toggle (default: 1)")
    p_tog.add_argument(
        "--restore",
        type=float,
        default=2.0,
        help="Seconds before restoring original bypass state (0 to keep toggled)",
    )

    p_usb = sub.add_parser("usb-check", help="Inspect Windows USB/HID/Audio/COM devices (VID/PID)")
    p_usb.add_argument("--all", action="store_true", help="Show all USB/HID/Audio devices")
    p_usb.add_argument(
        "--diff",
        metavar="SNAPSHOT.json",
        help="1st run saves baseline; plug F15i USB-C; 2nd run prints newly added devices",
    )
    return p


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "usb-check":
        return cmd_usb_check(args)
    try:
        if args.command == "scan":
            return asyncio.run(cmd_scan(args))
        if args.command == "probe":
            return asyncio.run(cmd_probe(args))
        if args.command == "monitor":
            return asyncio.run(cmd_monitor(args))
        if args.command == "toggle-fx":
            return asyncio.run(cmd_toggle_fx(args))
    except KeyboardInterrupt:
        print("\nInterrupted by user.")
        return 130
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
