"""Shared execution context for V2 combined-board T1-T8 bench tests."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class BenchContext:
    dg: Any
    sc: Any
    mcu: Optional[Any]
    run_dir: Path
    screenshot_mode: str = "all"  # "all" | "key" | "none"
    shot_avg: int = 8
    shot_settle_s: float = 1.0
    quick: bool = False
    mock: bool = False
    screenshots: List[Dict[str, Any]] = field(default_factory=list)
    plots: List[Dict[str, Any]] = field(default_factory=list)
    _shot_seq: int = 0

    @property
    def shots_dir(self) -> Path:
        p = self.run_dir / "screenshots"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def plots_dir(self) -> Path:
        p = self.run_dir / "plots"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def set_mock_dut(self, **profile: Any) -> None:
        if hasattr(self.sc, "set_dut"):
            self.sc.set_dut(**profile)

    def take_stable_shot(
        self,
        stem: str,
        label: str,
        tdiv: float,
        mode: str = "aver",
        avg_count: Optional[int] = None,
        trig_source: str = "CHAN1",
        trig_level: float = 0.0,
        trig_slope: str = "POS",
        is_key: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Capture an ordered, trigger-stabilized DS1104Z PNG screenshot."""
        if self.screenshot_mode == "none":
            return None
        if self.screenshot_mode == "key" and not is_key:
            return None
        self._shot_seq += 1
        safe = "".join(c if c.isalnum() or c in ("-", "_", ".") else "_" for c in stem)
        out_path = self.shots_dir / f"{self._shot_seq:02d}_{safe}.png"
        info = self.sc.capture_stable_screenshot(
            out_path=out_path,
            tdiv=tdiv,
            mode=mode,
            avg_count=int(avg_count if avg_count is not None else self.shot_avg),
            trig_source=trig_source,
            trig_level=trig_level,
            trig_slope=trig_slope,
            settle_s=self.shot_settle_s,
        )
        rec = {
            "index": self._shot_seq,
            "label": label,
            "filename": out_path.name,
            "rel_path": f"screenshots/{out_path.name}",
            "bytes": info["bytes"],
            "sha256_12": info["sha256_12"],
            "mode": mode,
            "trigger_locked": info.get("trigger_locked", True),
        }
        self.screenshots.append(rec)
        print(f"  [SHOT {self._shot_seq:02d}] {rec['rel_path']} ({rec['bytes']} bytes, {mode}) - {label}")
        return rec

    def register_plot(self, filename: Optional[str], title: str) -> None:
        if filename:
            self.plots.append({"title": title, "rel_path": f"plots/{filename}"})

    def make_meta(self, test_id: str) -> Dict[str, Any]:
        return {
            "test_id": test_id,
            "timestamp": dt.datetime.now().isoformat(timespec="seconds"),
            "screenshot_mode": self.screenshot_mode,
            "shot_avg": self.shot_avg,
            "shot_settle_s": self.shot_settle_s,
            "quick": self.quick,
            "mock": self.mock,
            "dg_idn": getattr(self.dg, "idn", None),
            "sc_idn": getattr(self.sc, "idn", None),
            "mcu_port": getattr(self.mcu, "port", None) if self.mcu else None,
        }

    def save_json(self, filename: str, payload: Dict[str, Any]) -> Path:
        out = self.run_dir / filename
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return out
