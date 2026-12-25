#!/usr/bin/env python3
"""Single-module, single-wiring continuous sweep & per-frequency stable DS1104Z screenshot runner (V2 combined board T1-T8)."""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from bench_ctx import BenchContext
from instruments import (
    DG1022U,
    DS1104Z,
    MockDG1022U,
    MockDS1104Z,
    MockSTM32Bridge,
    STM32FilterBridge,
    discover_visa_instruments,
)
from report import write_run_reports
from tests_t1_t4 import run_filter_test, wiring_guide_filter
from tests_t5_t8 import (
    T5_GAIN_TABLE,
    run_t5,
    run_t6,
    run_t7,
    run_t8,
    wiring_guide_t5,
    wiring_guide_t6,
    wiring_guide_t7,
    wiring_guide_t8,
)

ALL_MODULES = ("t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8")


def default_out_dir(mod: str) -> Path:
    repo_root = SCRIPT_DIR.parent.parent  # analog-suite-v2/
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    return repo_root / "evidence" / f"bench-{mod}-{stamp}"


def list_hardware() -> int:
    print("=== VISA Resources ===")
    try:
        import pyvisa

        rm = pyvisa.ResourceManager()
        res = list(rm.list_resources())
        for r in res:
            print(f"  {r}")
        if not res:
            print("  (none)")
    except Exception as exc:
        print(f"  [WARN] PyVISA unavailable or failed: {exc}")

    print("\n=== Serial Ports ===")
    try:
        import serial.tools.list_ports

        ports = list(serial.tools.list_ports.comports())
        for p in ports:
            print(f"  {p.device}: {p.description} [{p.hwid}]")
        if not ports:
            print("  (none)")
    except Exception as exc:
        print(f"  [WARN] pyserial unavailable or failed: {exc}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Continuous frequency sweep & per-frequency stable DS1104Z screenshot runner for V2 T1-T8.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples (one module, one wiring, captures one stable PNG at EVERY frequency point by default):\n"
            "  python run_bench.py --list\n"
            "  python run_bench.py t1\n"
            "  python run_bench.py t2 --mcu\n"
            "  python run_bench.py t5 --t5-gain 100 --t5-coupling dc\n"
            "  python run_bench.py t6 --t6-mode cmrr --t6-pair A1_B1\n"
            "  python run_bench.py t7 --t7-band mid --t7-mode sweep\n"
            "  python run_bench.py t8 --t8-mode cmp-uni\n"
            "  python run_bench.py t7 --show-wiring --t7-band mid\n"
        ),
    )
    p.add_argument("module", nargs="?", choices=ALL_MODULES, help="Single module to run continuously (t1..t8)")
    p.add_argument("--list", action="store_true", help="List detected VISA instruments and COM serial ports, then exit")
    p.add_argument("--show-wiring", action="store_true", help="Print V2 wiring checklist for the chosen module/mode and exit")
    p.add_argument("--screenshots", choices=["all", "key", "none"], default="all", help="DS1104Z PNG screenshot policy (default: all = every frequency point)")
    p.add_argument("--shot-avg", type=int, default=8, choices=[2, 4, 8, 16, 32], help="Averaging count for stable sine screenshots (default: 8)")
    p.add_argument("--shot-settle", type=float, default=1.0, help="Minimum settle time (s) per stable screenshot (default: 1.0)")
    p.add_argument("--quick", action="store_true", help="Reduced point count for rapid checks")
    p.add_argument("--probe", type=float, default=1.0, choices=[1.0, 10.0], help="Oscilloscope probe attenuation (default: 1)")
    p.add_argument("--out", type=str, default="", help="Output directory (default: evidence/bench-<mod>-<timestamp>)")
    p.add_argument("--mock", action="store_true", help="Run with realistic offline mock instruments (no hardware needed)")

    # Instrument addresses
    p.add_argument("--dg", type=str, default=None, help="Explicit VISA address for RIGOL DG1022U")
    p.add_argument("--scope", type=str, default=None, help="Explicit VISA address for RIGOL DS1104Z")
    p.add_argument("--mcu", action="store_true", help="Enable STM32F407 serial checks (T1-T4 OUT_ADC/loopback, T8 MCU)")
    p.add_argument("--com", type=str, default=None, help="Explicit STM32 serial port (e.g. COM11)")

    # T1-T4 options
    p.add_argument("--filter-type", choices=["butterworth", "bessel"], default="butterworth", help="T1-T4 filter topology (default: butterworth)")
    p.add_argument("--vin", type=float, default=1.0, help="Default sine Vin Vpp for T1-T4 / T7 (default: 1.0)")
    p.add_argument("--bwl", choices=["OFF", "20M"], default=None, help="Override DS1104Z bandwidth limit for T1-T4")
    p.add_argument("--no-amp-sweep", action="store_true", help="Skip T1-T4 multi-amplitude linearity sweep")

    # T5 options (V2 board: x1 / x10 / x100)
    p.add_argument("--t5-gain", type=int, default=100, choices=sorted(T5_GAIN_TABLE), help="T5 gain setting (default: 100)")
    p.add_argument("--t5-coupling", choices=["dc", "ac"], default="dc", help="T5 coupling mode (default: dc)")

    # T6 options
    p.add_argument("--t6-mode", choices=["ch", "cmrr", "sumdiff"], default="cmrr", help="T6 test mode (default: cmrr)")
    p.add_argument("--t6-ch", choices=["A1", "A2", "B1", "B2"], default="A1", help="T6 single-channel target (default: A1)")
    p.add_argument("--t6-pair", type=str, default="A1_B1", help="T6 pair (CMRR: A1_B1/A1_B2; sumdiff: A1_MINUS_B2/A1_PLUS_A2)")

    # T7 options
    p.add_argument("--t7-band", choices=["low", "mid", "high"], default="mid", help="T7 capacitor band (default: mid)")
    p.add_argument("--t7-mode", choices=["sweep", "point"], default="sweep", help="T7 mode: full band sweep or single-freq capture (default: sweep)")
    p.add_argument("--t7-out", choices=["s2", "q1"], default="s2", help="T7 output tap on CH1 (default: s2)")
    p.add_argument("--t7-freq", type=float, default=None, help="Fixed frequency (Hz) for T7 point mode")

    # T8 options
    p.add_argument(
        "--t8-mode",
        choices=["int", "diff", "cmp-bip", "cmp-uni", "mcu-freq", "mcu-hyst"],
        default="int",
        help="T8 sub-test mode (default: int)",
    )
    return p


def _wiring_for(mod: str, args: argparse.Namespace) -> str:
    if mod in ("t1", "t2", "t3", "t4"):
        return wiring_guide_filter(mod, args.mcu)
    if mod == "t5":
        return wiring_guide_t5(args.t5_gain, args.t5_coupling)
    if mod == "t6":
        return wiring_guide_t6(args.t6_mode, args.t6_ch, args.t6_pair)
    if mod == "t7":
        return wiring_guide_t7(args.t7_band, args.t7_out)
    return wiring_guide_t8(args.t8_mode)


def _run_module(mod: str, ctx: BenchContext, args: argparse.Namespace) -> Dict[str, Any]:
    if mod in ("t1", "t2", "t3", "t4"):
        return run_filter_test(
            ctx,
            mod=mod,
            filter_type=args.filter_type,
            vin_vpp=args.vin,
            probe=args.probe,
            bwl_override=args.bwl,
            with_amp_sweep=(not args.no_amp_sweep),
        )
    if mod == "t5":
        return run_t5(ctx, gain=args.t5_gain, coupling=args.t5_coupling, probe=args.probe)
    if mod == "t6":
        return run_t6(ctx, mode=args.t6_mode, channel=args.t6_ch, pair=args.t6_pair, probe=args.probe)
    if mod == "t7":
        return run_t7(
            ctx,
            band=args.t7_band,
            mode=args.t7_mode,
            out_tap=args.t7_out,
            pot_freq_hz=args.t7_freq,
            vin_vpp=args.vin,
            probe=args.probe,
        )
    if mod == "t8":
        return run_t8(ctx, mode=args.t8_mode, probe=args.probe)
    raise ValueError(f"Unsupported module {mod}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list:
        return list_hardware()

    if not args.module:
        parser.print_help()
        return 2

    mod = args.module
    if args.show_wiring:
        print(f"Wiring for {mod.upper()}:")
        print(_wiring_for(mod, args).rstrip())
        return 0

    out_dir = Path(args.out).resolve() if args.out else default_out_dir(mod)
    out_dir.mkdir(parents=True, exist_ok=True)
    need_mcu = args.mcu or (mod == "t8" and args.t8_mode in ("mcu-freq", "mcu-hyst"))

    dg: Any = None
    sc: Any = None
    mcu: Any = None
    try:
        if args.mock:
            dg = MockDG1022U()
            sc = MockDS1104Z(dg)
            mcu = MockSTM32Bridge(dg) if need_mcu else None
            print(f"[MOCK] DG={dg.idn} | SC={sc.idn}")
        else:
            dg_addr, sc_addr, _ = discover_visa_instruments(args.dg, args.scope)
            dg = DG1022U(dg_addr)
            sc = DS1104Z(sc_addr)
            print(f"[VISA] DG1022U: {dg.idn} ({dg_addr})")
            print(f"[VISA] DS1104Z: {sc.idn} ({sc_addr})")
            if need_mcu:
                mcu = STM32FilterBridge(args.com)
                print(f"[SER ] STM32:   {mcu.port} (115200 8N1)")

        dg.all_off()
        print("\n" + "=" * 76)
        print(f"Running {mod.upper()} continuously (screenshots={args.screenshots}, avg={args.shot_avg}, settle={args.shot_settle}s)")
        print("Expected wiring:")
        print(_wiring_for(mod, args).rstrip())
        print("=" * 76)

        ctx = BenchContext(
            dg=dg,
            sc=sc,
            mcu=mcu,
            run_dir=out_dir,
            screenshot_mode=args.screenshots,
            shot_avg=args.shot_avg,
            shot_settle_s=args.shot_settle,
            quick=args.quick,
            mock=args.mock,
        )
        res = _run_module(mod, ctx, args)
        json_path = ctx.save_json(f"{res['test_id'].lower()}.json", res)
        md_path, html_path = write_run_reports(out_dir, res)

        checks = res.get("checks", [])
        n_fail = sum(1 for c in checks if c.get("pass") is False)
        print(
            f"\n[DONE] {res['test_id']}: {len(checks) - n_fail}/{len(checks)} checks passed | "
            f"{len(res.get('screenshots', []))} screenshots | Output: {out_dir}"
        )
        print(f"  JSON:   {json_path}")
        print(f"  Report: {md_path} | {html_path}")
        return 0

    except KeyboardInterrupt:
        print("\n[ABORT] Interrupted by user (Ctrl+C). Turning DG1022U outputs OFF...")
        return 130
    finally:
        if dg is not None:
            dg.close()
        if sc is not None:
            sc.close()
        if mcu is not None:
            mcu.close()


if __name__ == "__main__":
    raise SystemExit(main())
