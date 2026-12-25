"""Offline automated test suite verifying every V2 single-module continuous flow & per-frequency screenshots."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import run_bench
from instruments import PNG_MAGIC


def _assert_valid_run(run_dir: Path, min_shots: int = 1) -> dict:
    jsons = list(run_dir.glob("*.json"))
    assert len(jsons) == 1, f"Expected 1 JSON in {run_dir}, got {jsons}"
    data = json.loads(jsons[0].read_text(encoding="utf-8"))
    assert (run_dir / "report.md").is_file(), f"Missing report.md in {run_dir}"
    assert (run_dir / "report.html").is_file(), f"Missing report.html in {run_dir}"
    for ck in data.get("checks", []):
        assert ck.get("pass") is True, f"Spec check failed in {run_dir.name}: {ck}"
    shots = data.get("screenshots", [])
    assert len(shots) >= min_shots, f"Expected >= {min_shots} screenshots in {run_dir.name}, got {len(shots)}"
    for idx, sh in enumerate(shots, start=1):
        assert sh["filename"].startswith(f"{idx:02d}_"), f"Unexpected shot numbering: {sh['filename']}"
        p = run_dir / sh["rel_path"]
        assert p.is_file(), f"Missing PNG {p}"
        raw = p.read_bytes()
        assert raw[:8] == PNG_MAGIC, f"Invalid PNG magic in {p}"
    return data


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="bench_verify_") as td:
        base = Path(td)

        assert run_bench.main(["t7", "--show-wiring", "--t7-band", "mid"]) == 0

        # Default --screenshots is now "all" (every frequency point gets a stable screenshot!)
        cases = [
            ("t1_mcu", ["t1", "--mock", "--quick", "--mcu"]),
            ("t1_bessel", ["t1", "--mock", "--quick", "--filter-type", "bessel"]),
            ("t2", ["t2", "--mock", "--quick"]),
            ("t3", ["t3", "--mock", "--quick"]),
            ("t4", ["t4", "--mock", "--quick", "--mcu"]),
            ("t5_dc_x100", ["t5", "--mock", "--quick", "--t5-gain", "100", "--t5-coupling", "dc"]),
            ("t5_dc_x1", ["t5", "--mock", "--quick", "--t5-gain", "1", "--t5-coupling", "dc"]),
            ("t5_ac_x10", ["t5", "--mock", "--quick", "--t5-gain", "10", "--t5-coupling", "ac"]),
            ("t6_ch_b1", ["t6", "--mock", "--quick", "--t6-mode", "ch", "--t6-ch", "B1"]),
            ("t6_cmrr", ["t6", "--mock", "--quick", "--t6-mode", "cmrr", "--t6-pair", "A1_B1"]),
            ("t6_sumdiff", ["t6", "--mock", "--quick", "--t6-mode", "sumdiff", "--t6-pair", "A1_MINUS_B2"]),
            ("t7_sweep_mid", ["t7", "--mock", "--quick", "--t7-band", "mid", "--t7-mode", "sweep"]),
            ("t7_point_low", ["t7", "--mock", "--quick", "--t7-band", "low", "--t7-mode", "point", "--t7-freq", "1000"]),
            ("t8_int", ["t8", "--mock", "--quick", "--t8-mode", "int"]),
            ("t8_diff", ["t8", "--mock", "--quick", "--t8-mode", "diff"]),
            ("t8_cmp_bip", ["t8", "--mock", "--quick", "--t8-mode", "cmp-bip"]),
            ("t8_cmp_uni", ["t8", "--mock", "--quick", "--t8-mode", "cmp-uni"]),
            ("t8_mcu_freq", ["t8", "--mock", "--quick", "--t8-mode", "mcu-freq", "--mcu"]),
            ("t8_mcu_hyst", ["t8", "--mock", "--quick", "--t8-mode", "mcu-hyst", "--mcu"]),
        ]
        for name, argv in cases:
            d = base / name
            rc = run_bench.main(argv + ["--out", str(d)])
            assert rc == 0, f"Case {name} failed with rc={rc}"
            min_shots = 0 if name in ("t8_mcu_freq", "t8_mcu_hyst") else 1
            data = _assert_valid_run(d, min_shots=min_shots)
            # Confirm every frequency sweep point produced a screenshot under default mode
            if name == "t1_bessel":
                assert len(data["screenshots"]) == len(data["fine_sweep"]) + 1
            elif name == "t6_cmrr":
                assert len(data["screenshots"]) == len(data["sweep"])
            elif name == "t7_sweep_mid":
                assert len(data["screenshots"]) == len(data["sweep"])
            elif name == "t5_dc_x100":
                assert len(data["screenshots"]) == len(data["freq_sweep"]) + 1

    print(f"ALL {len(cases)} V2 SINGLE-MODULE PER-FREQ SCREENSHOT FLOWS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
