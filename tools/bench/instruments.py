"""Hardware drivers (RIGOL DG1022U, RIGOL DS1104Z, STM32 serial) and realistic mocks."""

from __future__ import annotations

import hashlib
import math
import struct
import time
import warnings
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from signal_math import (
    allpass_stage_complex,
    differentiator_ideal,
    filter_4th_mag,
    integrator_ideal,
    snap_125,
)

warnings.filterwarnings("ignore", category=UserWarning)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
DEFAULT_DG_HINTS = ("0x0400", "0x09C4", "DG1022", "DG1G")
DEFAULT_SC_HINTS = ("0x1AB1", "0x04CE", "DS1104", "DS1Z")


def discover_visa_instruments(
    dg_resource: Optional[str] = None,
    scope_resource: Optional[str] = None,
) -> Tuple[str, str, List[str]]:
    """List NI-VISA resources and auto-match DG1022U and DS1104Z."""
    import pyvisa

    rm = pyvisa.ResourceManager()
    resources = list(rm.list_resources())
    usb_res = [r for r in resources if r.upper().startswith(("USB", "TCPIP"))]

    def _find(explicit: Optional[str], hints: Sequence[str], idn_token: str) -> Optional[str]:
        if explicit:
            return explicit
        for r in usb_res:
            ru = r.upper()
            if any(h.upper() in ru for h in hints):
                return r
        for r in usb_res:
            try:
                inst = rm.open_resource(r)
                inst.timeout = 1500
                inst.write_termination = "\n"
                inst.read_termination = "\n"
                idn = inst.query("*IDN?", delay=0.08).strip().upper()
                inst.close()
                if idn_token.upper() in idn:
                    return r
            except Exception:
                continue
        return None

    dg_addr = _find(dg_resource, DEFAULT_DG_HINTS, "DG1022")
    sc_addr = _find(scope_resource, DEFAULT_SC_HINTS, "DS1")
    if not dg_addr:
        raise RuntimeError(f"RIGOL DG1022U not found in VISA resources: {resources}")
    if not sc_addr:
        raise RuntimeError(f"RIGOL DS1104Z not found in VISA resources: {resources}")
    return dg_addr, sc_addr, resources


class DG1022U:
    """RIGOL DG1022U driver incorporating verified firmware 00.03.00.08 quirks."""

    CH2_MAX_SINE_HZ = 5_000_000.0

    def __init__(self, resource: str, timeout_ms: int = 2500):
        import pyvisa

        self.resource = resource
        self._rm = pyvisa.ResourceManager()
        self.inst = self._rm.open_resource(resource)
        self.inst.timeout = timeout_ms
        self.inst.write_termination = "\n"
        self.inst.read_termination = "\n"
        self.idn = self.query("*IDN?")

    def write(self, cmd: str, wait: float = 0.14) -> None:
        self.inst.write(cmd)
        if wait > 0:
            time.sleep(wait)

    def query(self, cmd: str, delay: float = 0.09) -> str:
        # Old DG1022U firmware requires >= 50-80 ms write-to-read delay or raises VI_ERROR_TMO
        return self.inst.query(cmd, delay=delay).strip()

    def set_load_inf(self, ch: int = 1) -> None:
        cmd = "OUTP:LOAD INF" if ch == 1 else "OUTP:LOAD:CH2 INF"
        self.write(cmd, wait=0.12)

    def set_output(self, ch: int, on: bool) -> None:
        state = "ON" if on else "OFF"
        cmd = f"OUTP {state}" if ch == 1 else f"OUTP:CH2 {state}"
        self.write(cmd, wait=0.16)

    def all_off(self) -> None:
        try:
            self.set_output(1, False)
        except Exception:
            pass
        try:
            self.set_output(2, False)
        except Exception:
            pass

    def apply_wave(
        self,
        wave: str,
        freq_hz: float,
        amp_vpp: float,
        offs_v: float = 0.0,
        ch: int = 1,
        wait: float = 0.24,
    ) -> None:
        w = wave.upper()
        if ch == 2 and w == "SIN" and freq_hz > self.CH2_MAX_SINE_HZ:
            return
        suffix = "" if ch == 1 else ":CH2"
        self.write(f"APPL:{w}{suffix} {freq_hz:g},{amp_vpp:g},{offs_v:g}", wait=wait)

    def apply_dc(self, vdc: float, ch: int = 1, wait: float = 0.35) -> None:
        suffix = "" if ch == 1 else ":CH2"
        self.write(f"APPL:DC{suffix} DEF,DEF,{vdc:g}", wait=wait)

    def apply_dual(
        self,
        wave: str,
        freq_hz: float,
        amp_vpp: float,
        offs_v: float = 0.0,
        sync_phase: bool = False,
    ) -> None:
        self.apply_wave(wave, freq_hz, amp_vpp, offs_v, ch=1, wait=0.22)
        if freq_hz <= self.CH2_MAX_SINE_HZ or wave.upper() != "SIN":
            self.apply_wave(wave, freq_hz, amp_vpp, offs_v, ch=2, wait=0.22)
            if sync_phase:
                self.write("PHAS 0", wait=0.10)
                self.write("PHAS:CH2 0", wait=0.10)
                self.write("PHAS:SYNC", wait=0.25)

    def set_freq(self, freq_hz: float, ch: int = 1, wait: float = 0.12) -> None:
        if ch == 2 and freq_hz > self.CH2_MAX_SINE_HZ:
            return
        cmd = f"FREQ {freq_hz:g}" if ch == 1 else f"FREQ:CH2 {freq_hz:g}"
        self.write(cmd, wait=wait)

    def set_freq_dual(self, freq_hz: float, sync_phase: bool = False) -> None:
        self.set_freq(freq_hz, ch=1, wait=0.12)
        if freq_hz <= self.CH2_MAX_SINE_HZ:
            self.set_freq(freq_hz, ch=2, wait=0.12)
            if sync_phase:
                self.write("PHAS:SYNC", wait=0.25)

    def set_ramp_symmetry(self, pct: float = 50.0) -> None:
        self.write(f"FUNC:RAMP:SYMM {pct:g}", wait=0.18)

    def set_square_duty(self, pct: float = 50.0, ch: int = 1) -> None:
        cmd = f"FUNC:SQU:DCYC {pct:g}" if ch == 1 else f"FUNC:SQU:DCYC:CH2 {pct:g}"
        self.write(cmd, wait=0.18)

    def verify_ch1_amplitude(self, expected_vpp: float, tol_rel: float = 0.20) -> str:
        """Read back APPL? before enabling output in high-gain modes."""
        appl = self.query("APPL?")
        if '"' in appl:
            inner = appl.split('"')[1]
            parts = inner.split(",")
            if len(parts) >= 3:
                try:
                    actual = float(parts[2])
                    if abs(actual - expected_vpp) > max(expected_vpp * tol_rel, 0.002):
                        raise RuntimeError(
                            f"Safety abort: DG1022U CH1 amplitude readback {actual} Vpp != expected {expected_vpp} Vpp ({appl})"
                        )
                except ValueError:
                    pass
        return appl

    def close(self) -> None:
        try:
            self.all_off()
        finally:
            try:
                self.inst.close()
            except Exception:
                pass


class DS1104Z:
    """RIGOL DS1104Z driver with auto-ranging, stable trigger lock, and verified PNG capture."""

    def __init__(self, resource: str, timeout_ms: int = 12000):
        import pyvisa

        self.resource = resource
        self._rm = pyvisa.ResourceManager()
        self.inst = self._rm.open_resource(resource)
        self.inst.timeout = timeout_ms
        self.inst.chunk_size = 1024 * 1024
        self.inst.write_termination = "\n"
        self.inst.read_termination = "\n"
        self.idn = self.query("*IDN?")

    def write(self, cmd: str) -> None:
        self.inst.write(cmd)

    def query(self, cmd: str) -> str:
        return self.inst.query(cmd).strip()

    def _safe_write(self, cmd: str) -> None:
        try:
            self.inst.write(cmd)
        except Exception:
            pass

    def read_ieee_block(self, cmd: str) -> bytes:
        """Read definite-length IEEE 488.2 block (#N<len><payload>) without trailing hang."""
        self.inst.read_termination = None
        try:
            self.inst.write(cmd)
            hdr = self.inst.read_bytes(2)
            if hdr[:1] != b"#":
                raise RuntimeError(f"Bad IEEE 488.2 block header for {cmd!r}: {hdr!r}")
            nd = int(hdr[1:2].decode("ascii"))
            nbytes = int(self.inst.read_bytes(nd).decode("ascii"))
            data = self.inst.read_bytes(nbytes)
            old_t = self.inst.timeout
            self.inst.timeout = 150
            try:
                self.inst.read_bytes(1)
            except Exception:
                pass
            self.inst.timeout = old_t
            return data
        finally:
            self.inst.read_termination = "\n"

    def prepare_clean_display(self, meas_items: Sequence[str] = ()) -> None:
        """Turn off persistence ghosting and configure on-screen bottom-bar readouts."""
        self._safe_write(":DISP:TYPE VECT")
        self._safe_write(":DISP:GRAD:TIME MIN")
        if meas_items:
            self._safe_write(":MEAS:CLE ALL")
            for item in meas_items[:5]:
                self._safe_write(f":MEAS:ITEM {item}")
                time.sleep(0.05)

    def setup_channel(
        self,
        ch: int,
        disp: bool = True,
        coup: str = "DC",
        probe: float = 1.0,
        bwl: str = "OFF",
        scale: Optional[float] = None,
        offs: Optional[float] = None,
    ) -> None:
        self.write(f":CHAN{ch}:DISP {'ON' if disp else 'OFF'}")
        if not disp:
            return
        self.write(f":CHAN{ch}:COUP {coup.upper()}")
        self.write(f":CHAN{ch}:PROB {probe:g}")
        self.write(f":CHAN{ch}:BWL {bwl.upper()}")
        if scale is not None:
            self.write(f":CHAN{ch}:SCAL {scale:.6e}")
        if offs is not None:
            self.write(f":CHAN{ch}:OFFS {offs:.6e}")

    def setup_trigger(
        self,
        source: str = "CHAN1",
        slope: str = "POS",
        level: float = 0.0,
        sweep: str = "AUTO",
    ) -> None:
        self.write(":TRIG:MODE EDGE")
        self.write(f":TRIG:EDGE:SOUR {source}")
        self.write(f":TRIG:EDGE:SLOP {slope}")
        self.write(f":TRIG:EDGE:LEV {level:.4f}")
        self.write(f":TRIG:SWE {sweep}")

    def set_timebase(self, tdiv: float, offs: float = 0.0) -> None:
        self.write(f":TIM:MAIN:SCAL {tdiv:.6e}")
        self.write(f":TIM:MAIN:OFFS {offs:.6e}")

    def set_acq(self, mode: str = "NORM", avg_count: int = 8) -> None:
        m = mode.upper()
        self.write(f":ACQ:TYPE {m}")
        if m == "AVER":
            self.write(f":ACQ:AVER {int(avg_count)}")

    def auto_range_channel(
        self,
        ch: int,
        init_scale: float,
        tdiv: float,
        offs: float = 0.0,
        vmin: float = 0.005,
        vmax: float = 5.0,
        max_iters: int = 3,
    ) -> float:
        """Adjust vertical V/div so the waveform sits cleanly at ~3.5-6 divisions without clipping."""
        vscale = min(vmax, max(vmin, snap_125(init_scale)))
        for _ in range(max_iters):
            self.write(f":CHAN{ch}:SCAL {vscale:.6e}")
            self.write(f":CHAN{ch}:OFFS {offs:.6e}")
            self.run_and_stop(tdiv, settle=max(0.28, min(0.80, 16.0 * tdiv)))
            _, v = self.grab_channel(ch)
            pk = float(np.max(np.abs(v - float(np.mean(v)))))
            if pk > 3.3 * vscale and vscale < vmax:
                vscale = min(vmax, snap_125(pk / 2.2))
                continue
            if pk < 1.0 * vscale and vscale > vmin:
                new_scale = max(vmin, snap_125(max(pk / 2.4, vmin)))
                if new_scale < vscale * 0.95:
                    vscale = new_scale
                    continue
            break
        return vscale

    def run_and_stop(
        self,
        tdiv: float,
        settle: Optional[float] = None,
        force_trigger: bool = False,
        low_freq_single: bool = False,
    ) -> None:
        """Acquire a fresh screenful across normal, roll (>=200 ms/div), and DC modes."""
        if low_freq_single and tdiv >= 0.02:
            if tdiv < 0.2:
                self.write(":SING")
                deadline = time.time() + max(1.8, 22.0 * tdiv)
                while time.time() < deadline:
                    if self.query(":TRIG:STAT?") == "STOP":
                        break
                    time.sleep(0.08)
                if self.query(":TRIG:STAT?") != "STOP":
                    self.write(":TFOR")
                    time.sleep(max(0.25, 14.0 * tdiv))
                    self.write(":STOP")
                    time.sleep(0.12)
            else:
                self.write(":RUN")
                time.sleep(14.0 * tdiv)
                self.write(":STOP")
                time.sleep(0.22)
            return

        self.write(":RUN")
        wait_s = settle if settle is not None else max(0.35, min(1.3, 18.0 * tdiv))
        time.sleep(wait_s)
        if force_trigger:
            self.write(":TFOR")
            time.sleep(0.28)
        self.write(":STOP")
        time.sleep(0.12)

    def grab_channel(self, ch: int, retries: int = 5) -> Tuple[float, np.ndarray]:
        """Read normalized 1200-point waveform from CHAN1..CHAN4."""
        for _ in range(retries):
            self.write(f":WAV:SOUR CHAN{ch}")
            self.write(":WAV:MODE NORM")
            self.write(":WAV:FORM BYTE")
            self.write(":WAV:STAR 1")
            self.write(":WAV:STOP 1200")
            pre = [float(x) for x in self.query(":WAV:PRE?").split(",")]
            xinc, yinc, yorig, yref = pre[4], pre[7], pre[8], pre[9]
            payload = self.read_ieee_block(":WAV:DATA?")
            if len(payload) >= 200:
                raw = np.frombuffer(payload, dtype=np.uint8)
                v = (raw.astype(float) - yorig - yref) * yinc
                return xinc, v
            self.write(":RUN")
            time.sleep(0.25)
            self.write(":TFOR")
            time.sleep(0.28)
            self.write(":STOP")
            time.sleep(0.12)
        raise RuntimeError(f"Empty waveform on CHAN{ch} after {retries} retries")

    def capture_screenshot(
        self,
        out_path: Path,
        color: bool = True,
        invert: bool = False,
        retries: int = 3,
    ) -> Dict[str, object]:
        """Capture DS1104Z display PNG via :DISP:DATA? and verify PNG magic header."""
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        c_flag = "ON" if color else "OFF"
        i_flag = "ON" if invert else "OFF"
        last_err: Optional[Exception] = None
        for _ in range(retries):
            try:
                old_t = self.inst.timeout
                self.inst.timeout = max(old_t, 20000)
                try:
                    png = self.read_ieee_block(f":DISP:DATA? {c_flag},{i_flag},PNG")
                finally:
                    self.inst.timeout = old_t
                if len(png) > 100 and png[:8] == PNG_MAGIC:
                    out_path.write_bytes(png)
                    return {
                        "path": str(out_path),
                        "filename": out_path.name,
                        "bytes": len(png),
                        "sha256_12": hashlib.sha256(png).hexdigest()[:12],
                    }
                last_err = RuntimeError(f"Invalid PNG payload ({len(png)} bytes, magic={png[:8]!r})")
            except Exception as exc:
                last_err = exc
            time.sleep(0.35)
        raise RuntimeError(f"Screenshot capture failed for {out_path.name}: {last_err}")

    def capture_stable_screenshot(
        self,
        out_path: Path,
        tdiv: float,
        mode: str = "aver",
        avg_count: int = 8,
        trig_source: str = "CHAN1",
        trig_level: float = 0.0,
        trig_slope: str = "POS",
        settle_s: float = 1.0,
    ) -> Dict[str, object]:
        """Acquire a rock-solid, ghost-free, trigger-locked frame and save PNG screenshot.

        Modes:
          - 'aver'  : Periodic sine sweep (>=50 Hz). Clears display, locks NORM edge trigger,
                      accumulates avg_count averages, verifies TD lock, freezes via :STOP, captures PNG.
          - 'single': Low-frequency (<50 Hz). Clears display, runs full-screen :SING or roll, captures PNG.
          - 'freeze': Screen already holds the desired settled/stopped waveform (e.g., step, CMRR 32x,
                      two-tone, triangle hysteresis). Waits briefly for UI flush and captures PNG.
        """
        m = mode.lower()
        if m == "freeze":
            self.write(":STOP")
            time.sleep(0.18)
            return self.capture_screenshot(out_path)

        if m == "single":
            self._safe_write(":CLE")
            self.set_acq("NORM")
            self.setup_trigger(source=trig_source, slope=trig_slope, level=trig_level, sweep="AUTO")
            self.run_and_stop(tdiv, low_freq_single=True)
            time.sleep(0.18)
            return self.capture_screenshot(out_path)

        # mode == 'aver': clear stale traces, lock trigger, accumulate clean averages, stop, capture
        self.set_acq("AVER", avg_count=avg_count)
        self.setup_trigger(source=trig_source, slope=trig_slope, level=trig_level, sweep="NORM")
        self._safe_write(":CLE")
        self.write(":RUN")

        # Wait for trigger lock (TD) first; fall back to AUTO if signal is too tiny to trigger in NORM
        lock_deadline = time.time() + max(1.8, 12.0 * tdiv)
        locked = False
        while time.time() < lock_deadline:
            st = self.query(":TRIG:STAT?")
            if st in ("TD", "STOP"):
                locked = True
                break
            time.sleep(0.08)

        if not locked:
            self.setup_trigger(source=trig_source, slope=trig_slope, level=trig_level, sweep="AUTO")
            time.sleep(max(0.5, 14.0 * tdiv))

        # Allow full avg_count sweeps + on-screen measurement counters to stabilize completely
        accum_wait = max(float(settle_s), min(3.5, avg_count * 12.0 * tdiv * 1.6 + 0.45))
        time.sleep(accum_wait)
        self.write(":STOP")
        time.sleep(0.18)
        info = self.capture_screenshot(out_path)
        info["trigger_locked"] = locked
        info["avg_count"] = avg_count
        self.set_acq("NORM")
        self.setup_trigger(source=trig_source, slope=trig_slope, level=trig_level, sweep="AUTO")
        return info

    def close(self) -> None:
        try:
            self.write(":ACQ:TYPE NORM")
            self.write(":TRIG:SWE AUTO")
            self.write(":RUN")
        except Exception:
            pass
        try:
            self.inst.close()
        except Exception:
            pass


class STM32FilterBridge:
    """Serial client for f407-filter-test firmware (115200 8N1)."""

    def __init__(self, port: Optional[str] = None, baud: int = 115200):
        import serial
        import serial.tools.list_ports

        if port is None:
            ports = list(serial.tools.list_ports.comports())
            for p in ports:
                if p.device.upper() == "COM11":
                    port = p.device
                    break
            if port is None:
                for p in ports:
                    desc = (p.description or "").upper()
                    hwid = (p.hwid or "").upper()
                    if any(k in desc for k in ("CH340", "CP210", "FTDI", "USB", "STLINK", "SERIAL")) and "BTHENUM" not in hwid:
                        port = p.device
                        break
        if not port:
            raise RuntimeError("No STM32 USB-TTL serial port found. Pass --com COMx.")
        self.port = port
        self.ser = serial.Serial(port, baud, timeout=0.15)
        time.sleep(0.15)
        self.ser.reset_input_buffer()

    def send_cmd(self, ch: str, wait_s: float = 0.55, idle_gap_s: float = 0.16) -> str:
        self.ser.reset_input_buffer()
        self.ser.write(ch.encode("ascii"))
        self.ser.flush()
        t0 = time.time()
        chunks: List[str] = []
        last_rx = t0
        while time.time() - t0 < wait_s:
            data = self.ser.read(8192)
            if data:
                chunks.append(data.decode("utf-8", errors="replace"))
                last_rx = time.time()
            elif chunks and (time.time() - last_rx > idle_gap_s):
                break
        return "".join(chunks).strip()

    @staticmethod
    def parse_csv(text: str) -> Optional[Dict[str, float]]:
        for line in text.splitlines():
            p = line.strip().split(",")
            if len(p) >= 14 and p[0].isdigit():
                return {
                    "seq": int(p[0]),
                    "en": int(p[1]),
                    "fs": int(p[2]),
                    "smp": int(p[3]),
                    "mean_code": float(p[5]),
                    "mean_v": float(p[6]),
                    "bip_est_v": float(p[7]),
                    "vpp_v": float(p[8]),
                    "rms_ac_v": float(p[9]),
                    "std_lsb": float(p[10]),
                    "clip_lo": int(p[11]),
                    "clip_hi": int(p[12]),
                }
        return None

    def capture_wave_hsi_fit(self, f_nom: float) -> Dict[str, float]:
        """Export raw ADC wave ('w') and fit fundamental accounting for HSI frequency offset."""
        self.ser.reset_input_buffer()
        self.ser.write(b"w")
        self.ser.flush()
        buf = ""
        t0 = time.time()
        while time.time() - t0 < 5.0:
            chunk = self.ser.read(16384).decode("utf-8", errors="replace")
            if chunk:
                buf += chunk
                if "# WAVE_END" in buf:
                    break
            else:
                time.sleep(0.03)
        codes: List[int] = []
        vref, fs = 3.350, 800000.0
        clip_lo, clip_hi = 0, 0
        for line in buf.splitlines():
            if line.startswith("# WAVE_BEGIN"):
                for tok in line.split():
                    if tok.startswith("vref="):
                        vref = float(tok.split("=")[1])
                    elif tok.startswith("fs_hz="):
                        fs = float(tok.split("=")[1])
            elif "," in line and not line.startswith("#"):
                p = line.strip().split(",")
                if len(p) >= 14 and p[0].isdigit():
                    clip_lo, clip_hi = int(p[11]), int(p[12])
                elif len(p) == 2 and p[0].isdigit():
                    codes.append(int(p[1]))
        arr = np.array(codes, dtype=float) * (vref / 4095.0)
        t = np.arange(len(arr), dtype=float) / fs
        f_center = float(f_nom) * 1.0021
        best_f, best_err = f_center, 1e99
        for span, nstep in [(max(800.0, f_nom * 0.01), 41), (40.0, 21)]:
            for ft in np.linspace(best_f - span, best_f + span, nstep):
                w = 2.0 * math.pi * float(ft)
                A = np.column_stack([np.ones_like(t), np.cos(w * t), np.sin(w * t)])
                coef, _, _, _ = np.linalg.lstsq(A, arr, rcond=None)
                err = float(np.mean((arr - A @ coef) ** 2))
                if err < best_err:
                    best_err, best_f = err, float(ft)
        w = 2.0 * math.pi * best_f
        A3 = np.column_stack(
            [
                np.ones_like(t),
                np.cos(w * t),
                np.sin(w * t),
                np.cos(2.0 * w * t),
                np.sin(2.0 * w * t),
                np.cos(3.0 * w * t),
                np.sin(3.0 * w * t),
            ]
        )
        coef, _, _, _ = np.linalg.lstsq(A3, arr, rcond=None)
        a1 = 2.0 * math.hypot(float(coef[1]), float(coef[2]))
        a2 = 2.0 * math.hypot(float(coef[3]), float(coef[4]))
        a3 = 2.0 * math.hypot(float(coef[5]), float(coef[6]))
        resid = arr - (A3 @ coef)
        resid_rms = float(np.sqrt(np.mean(resid ** 2)))
        sinad = 20.0 * math.log10((a1 / (2.0 * math.sqrt(2.0))) / max(resid_rms, 1e-9))
        return {
            "dc_v": round(float(coef[0]), 4),
            "vpp_f1": round(a1, 5),
            "hd2_db": round(20.0 * math.log10(max(a2, 1e-7) / max(a1, 1e-7)), 1),
            "hd3_db": round(20.0 * math.log10(max(a3, 1e-7) / max(a1, 1e-7)), 1),
            "noise_rms_mv": round(resid_rms * 1000.0, 2),
            "sinad_db": round(sinad, 1),
            "clip_lo": clip_lo,
            "clip_hi": clip_hi,
        }

    def close(self) -> None:
        try:
            self.send_cmd("d", 0.2)
        except Exception:
            pass
        try:
            self.ser.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Realistic Mock Instruments for Offline Testing (--mock)
# ---------------------------------------------------------------------------


def _make_mock_png(width: int = 320, height: int = 180) -> bytes:
    """Create a valid minimal RGB PNG with dark scope grid and dual-trace sine waves."""
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)
        for x in range(width):
            r, g, b = 12, 16, 24
            if x % 32 == 0 or y % 22 == 0:
                r, g, b = 36, 44, 58
            y1 = int(height * 0.5 - height * 0.28 * math.sin(2.0 * math.pi * 4.0 * x / width))
            y2 = int(height * 0.5 - height * 0.22 * math.cos(2.0 * math.pi * 4.0 * x / width))
            if abs(y - y1) <= 1:
                r, g, b = 245, 215, 45
            elif abs(y - y2) <= 1:
                r, g, b = 45, 215, 245
            raw_rows.extend((r, g, b))

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return PNG_MAGIC + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


class MockDG1022U:
    """In-memory mock of RIGOL DG1022U sharing state with MockDS1104Z."""

    CH2_MAX_SINE_HZ = 5_000_000.0

    def __init__(self) -> None:
        self.idn = "RIGOL TECHNOLOGIES,DG1022U,MOCK0001,00.03.00.08.00.01.02"
        self.ch: Dict[int, Dict[str, object]] = {
            1: {"on": False, "wave": "SIN", "freq": 1000.0, "amp": 1.0, "offs": 0.0, "duty": 50.0},
            2: {"on": False, "wave": "SIN", "freq": 1000.0, "amp": 1.0, "offs": 0.0, "duty": 50.0},
        }

    def write(self, cmd: str, wait: float = 0.0) -> None:
        pass

    def query(self, cmd: str, delay: float = 0.0) -> str:
        if cmd == "*IDN?":
            return self.idn
        if cmd == "APPL?":
            c = self.ch[1]
            return f'CH1:"{c["wave"]},{c["freq"]:.6e},{c["amp"]:.6e},{c["offs"]:.6e}"'
        return "0,No error"

    def set_load_inf(self, ch: int = 1) -> None:
        pass

    def set_output(self, ch: int, on: bool) -> None:
        self.ch[ch]["on"] = bool(on)

    def all_off(self) -> None:
        self.ch[1]["on"] = False
        self.ch[2]["on"] = False

    def apply_wave(self, wave: str, freq_hz: float, amp_vpp: float, offs_v: float = 0.0, ch: int = 1, wait: float = 0.0) -> None:
        if ch == 2 and wave.upper() == "SIN" and freq_hz > self.CH2_MAX_SINE_HZ:
            return
        self.ch[ch].update({"wave": wave.upper(), "freq": float(freq_hz), "amp": float(amp_vpp), "offs": float(offs_v)})

    def apply_dc(self, vdc: float, ch: int = 1, wait: float = 0.0) -> None:
        self.ch[ch].update({"wave": "DC", "freq": 0.0, "amp": 0.0, "offs": float(vdc)})

    def apply_dual(self, wave: str, freq_hz: float, amp_vpp: float, offs_v: float = 0.0, sync_phase: bool = False) -> None:
        self.apply_wave(wave, freq_hz, amp_vpp, offs_v, ch=1)
        self.apply_wave(wave, freq_hz, amp_vpp, offs_v, ch=2)

    def set_freq(self, freq_hz: float, ch: int = 1, wait: float = 0.0) -> None:
        if ch == 2 and freq_hz > self.CH2_MAX_SINE_HZ:
            return
        self.ch[ch]["freq"] = float(freq_hz)

    def set_freq_dual(self, freq_hz: float, sync_phase: bool = False) -> None:
        self.set_freq(freq_hz, ch=1)
        self.set_freq(freq_hz, ch=2)

    def set_ramp_symmetry(self, pct: float = 50.0) -> None:
        pass

    def set_square_duty(self, pct: float = 50.0, ch: int = 1) -> None:
        self.ch[ch]["duty"] = float(pct)

    def verify_ch1_amplitude(self, expected_vpp: float, tol_rel: float = 0.20) -> str:
        return self.query("APPL?")

    def close(self) -> None:
        self.all_off()


class MockDS1104Z:
    """Physics-based mock DS1104Z coupled to MockDG1022U for end-to-end offline testing."""

    def __init__(self, dg: MockDG1022U) -> None:
        self.idn = "RIGOL TECHNOLOGIES,DS1104Z,MOCK0001,00.04.03.SP1"
        self.dg = dg
        self.tdiv = 5e-4
        self.acq_mode = "NORM"
        self.ch_scale = {1: 0.5, 2: 0.5}
        self.ch_offs = {1: 0.0, 2: 0.0}
        self.dut_profile: Dict[str, object] = {"kind": "lpf", "fc": 10000.0, "filter_type": "butterworth"}
        self._rng = np.random.default_rng(20261224)
        self._png_bytes = _make_mock_png()
        self.screenshot_count = 0

    def set_dut(self, **profile: object) -> None:
        self.dut_profile = dict(profile)

    def write(self, cmd: str) -> None:
        pass

    def query(self, cmd: str) -> str:
        if cmd == "*IDN?":
            return self.idn
        if cmd == ":TRIG:STAT?":
            return "TD"
        return "0,No error"

    def prepare_clean_display(self, meas_items: Sequence[str] = ()) -> None:
        pass

    def setup_channel(self, ch: int, disp: bool = True, coup: str = "DC", probe: float = 1.0, bwl: str = "OFF", scale: Optional[float] = None, offs: Optional[float] = None) -> None:
        if scale is not None:
            self.ch_scale[ch] = float(scale)
        if offs is not None:
            self.ch_offs[ch] = float(offs)

    def setup_trigger(self, source: str = "CHAN1", slope: str = "POS", level: float = 0.0, sweep: str = "AUTO") -> None:
        pass

    def set_timebase(self, tdiv: float, offs: float = 0.0) -> None:
        self.tdiv = float(tdiv)

    def set_acq(self, mode: str = "NORM", avg_count: int = 8) -> None:
        self.acq_mode = mode.upper()

    def auto_range_channel(self, ch: int, init_scale: float, tdiv: float, offs: float = 0.0, vmin: float = 0.005, vmax: float = 5.0, max_iters: int = 3) -> float:
        vscale = min(vmax, max(vmin, snap_125(init_scale)))
        self.ch_scale[ch] = vscale
        self.ch_offs[ch] = offs
        return vscale

    def run_and_stop(self, tdiv: float, settle: Optional[float] = None, force_trigger: bool = False, low_freq_single: bool = False) -> None:
        self.tdiv = float(tdiv)

    def _source_signal(self, ch_num: int, t: np.ndarray) -> np.ndarray:
        c = self.dg.ch[ch_num]
        if not c["on"]:
            return np.zeros_like(t)
        wave = str(c["wave"])
        f = float(c["freq"])
        amp = float(c["amp"])
        offs = float(c["offs"])
        if wave == "DC":
            return np.full_like(t, offs)
        if wave == "SIN":
            return offs + 0.5 * amp * np.sin(2.0 * math.pi * f * t)
        if wave == "SQU":
            return offs + 0.5 * amp * np.where(np.sin(2.0 * math.pi * f * t) >= 0, 1.0, -1.0)
        if wave == "RAMP":
            phase = (f * t) % 1.0
            tri = np.where(phase < 0.5, 4.0 * phase - 1.0, 3.0 - 4.0 * phase)
            return offs + 0.5 * amp * tri
        return np.zeros_like(t)

    def grab_channel(self, ch: int, retries: int = 5) -> Tuple[float, np.ndarray]:
        n = 1200
        xinc = (12.0 * self.tdiv) / n
        t = np.arange(n, dtype=float) * xinc
        noise = self._rng.normal(0.0, 0.0004, size=n)
        prof = self.dut_profile
        kind = str(prof.get("kind", "lpf"))

        if ch == 2:
            if kind == "loopback":
                v_in = self._source_signal(1, t)
                return xinc, 1.65 - v_in + noise
            if bool(self.dg.ch[2]["on"]):
                return xinc, self._source_signal(2, t) + noise
            return xinc, self._source_signal(1, t) + noise

        c1 = self.dg.ch[1]
        if not c1["on"] and not (kind == "t6_sumdiff" and self.dg.ch[2]["on"]):
            return xinc, noise

        f = float(c1["freq"])
        amp = float(c1["amp"])
        offs = float(c1["offs"])
        wave = str(c1["wave"])

        if kind == "lpf":
            fc = float(prof.get("fc", 10000.0))
            ftype = str(prof.get("filter_type", "butterworth"))
            if wave == "SQU":
                ts = t - t[n // 2]
                tau = 0.35 / (2.0 * math.pi * fc)
                step = np.where(ts < 0, -0.5 * amp, 0.5 * amp * (1.0 - np.exp(-ts / tau) * (np.cos(ts / (1.8 * tau)) - 0.1 * np.sin(ts / (1.8 * tau)))))
                return xinc, step + noise
            g = filter_4th_mag(f, fc, ftype)
            return xinc, offs + 0.5 * amp * g * np.sin(2.0 * math.pi * f * t - 0.5 * (f / fc)) + noise

        if kind == "t5":
            gain = float(prof.get("gain", 10.0))
            coupling = str(prof.get("coupling", "dc"))
            bw = 5.0e6 if gain >= 100 else (12.0e6 if gain >= 10 else 25.0e6)
            if wave == "SQU":
                ts = t - t[n // 2]
                tau = 0.35 / (2.0 * math.pi * bw)
                step = np.where(ts < 0, -0.5 * amp * gain, 0.5 * amp * gain * (1.0 - np.exp(-ts / tau)))
                return xinc, step + noise
            g_hi = gain / math.sqrt(1.0 + (f / bw) ** 2)
            if coupling == "ac":
                fl = 1.592
                g_lo = 1.0 / math.sqrt(1.0 + (fl / max(f, 0.05)) ** 2)
                return xinc, 0.5 * amp * g_hi * g_lo * np.sin(2.0 * math.pi * f * t) + 0.005 + noise
            return xinc, offs * gain + 0.5 * amp * g_hi * np.sin(2.0 * math.pi * f * t) + noise

        if kind == "t6_ch":
            sign = float(prof.get("sign", 1.0))
            if wave == "DC":
                return xinc, np.full_like(t, sign * offs) + noise
            if wave == "SQU":
                ts = t - t[n // 2]
                tau = 28e-9
                step = np.where(ts < 0, -0.5 * amp * sign, 0.5 * amp * sign * (1.0 - np.exp(-ts / tau)))
                return xinc, step + noise
            g = 1.0 / math.sqrt(1.0 + (f / 5.2e6) ** 2)
            ph = 0.0 if sign > 0 else math.pi
            return xinc, 0.5 * amp * g * np.sin(2.0 * math.pi * f * t + ph) + noise

        if kind == "t6_cmrr":
            cmrr_db = 78.0 - 12.0 * max(0.0, math.log10(max(f, 10000.0) / 10000.0) / math.log10(50.0))
            atten = 10.0 ** (-cmrr_db / 20.0)
            return xinc, 0.5 * amp * atten * np.sin(2.0 * math.pi * f * t + math.pi) + noise * 0.2

        if kind == "t6_sumdiff":
            s1 = float(prof.get("s1", 1.0))
            s2 = float(prof.get("s2", -1.0))
            return xinc, s1 * self._source_signal(1, t) + s2 * self._source_signal(2, t) + noise

        if kind == "t7":
            r_pot = float(prof.get("r_pot", 10000.0))
            c_band = float(prof.get("c_band", 1e-9))
            stages = int(prof.get("stages", 2))
            h = allpass_stage_complex(f, r_pot, c_band) ** stages
            ph = math.atan2(h.imag, h.real)
            return xinc, 0.5 * amp * abs(h) * np.sin(2.0 * math.pi * f * t + ph) + noise

        if kind == "t8_int":
            if wave == "DC":
                return xinc, np.full_like(t, -10.0 * offs) + noise
            if wave == "SQU":
                tau = 100e-6
                t_per = 1.0 / max(f, 1.0)
                vpp_tri = 20.0 * (amp / 2.0) * math.tanh((t_per / 4.0) / tau)
                phase = (f * t) % 1.0
                tri = np.where(phase < 0.5, 1.0 - 4.0 * phase, 4.0 * phase - 3.0)
                return xinc, 0.5 * vpp_tri * tri + noise
            h = integrator_ideal(f)
            ph = math.atan2(h.imag, h.real)
            return xinc, 0.5 * amp * abs(h) * np.sin(2.0 * math.pi * f * t + ph) + noise

        if kind == "t8_diff":
            if wave == "RAMP":
                return xinc, 0.5 * amp * np.where(np.cos(2.0 * math.pi * f * t) >= 0, -1.0, 1.0) + noise
            h = differentiator_ideal(f)
            ph = math.atan2(h.imag, h.real)
            return xinc, 0.5 * amp * abs(h) * np.sin(2.0 * math.pi * f * t + ph) + noise

        if kind in ("t8_cmp_bip", "t8_cmp_uni"):
            is_uni = kind == "t8_cmp_uni"
            vth_up = 1.6835 if is_uni else 0.0351
            vth_dn = 1.6185 if is_uni else -0.0311
            vin = self._source_signal(1, t)
            if wave == "DC":
                out_v = 0.04 if offs > vth_up else 3.35
                return xinc, np.full_like(t, out_v) + noise
            out = np.empty_like(vin)
            state = 3.35 if vin[0] < vth_up else 0.04
            for i, xv in enumerate(vin):
                if state > 1.6 and xv >= vth_up:
                    state = 0.04
                elif state < 1.6 and xv <= vth_dn:
                    state = 3.35
                out[i] = state
            return xinc, out + noise

        return xinc, self._source_signal(1, t) + noise

    def capture_screenshot(self, out_path: Path, color: bool = True, invert: bool = False, retries: int = 3) -> Dict[str, object]:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(self._png_bytes)
        self.screenshot_count += 1
        return {
            "path": str(out_path),
            "filename": out_path.name,
            "bytes": len(self._png_bytes),
            "sha256_12": hashlib.sha256(self._png_bytes).hexdigest()[:12],
            "mock": True,
        }

    def capture_stable_screenshot(
        self,
        out_path: Path,
        tdiv: float,
        mode: str = "aver",
        avg_count: int = 8,
        trig_source: str = "CHAN1",
        trig_level: float = 0.0,
        trig_slope: str = "POS",
        settle_s: float = 1.0,
    ) -> Dict[str, object]:
        info = self.capture_screenshot(out_path)
        info["trigger_locked"] = True
        info["avg_count"] = avg_count if mode == "aver" else 1
        return info

    def close(self) -> None:
        pass


class MockSTM32Bridge:
    """Mock serial bridge for f407-filter-test firmware."""

    def __init__(self, dg: MockDG1022U) -> None:
        self.port = "MOCK_COM11"
        self.dg = dg
        self.en = 0
        self.fs = 800000

    def send_cmd(self, ch: str, wait_s: float = 0.0, idle_gap_s: float = 0.0) -> str:
        if ch == "v":
            return "# VREFINT cal: VDDA_est=3.350 V"
        if ch == "d":
            self.en = 0
            return "# EN=0"
        if ch == "e":
            self.en = 1
            return "# EN=1"
        if ch == "1":
            self.fs = 100000
            return "# fs=100kS/s"
        if ch == "2":
            self.fs = 800000
            return "# fs=800kS/s"
        if ch == "3":
            self.fs = 10000
            return "# fs=10kS/s"
        if ch == "c":
            mv = 1.675 if self.en else 0.0002
            return f"1,{self.en},{self.fs},28,1024,2048,{mv:.4f},0.000,0.002,0.0005,0.6,0,0,0"
        if ch == "l":
            return "# LOOPBACK PA0->PA4 ACTIVE"
        if ch == "t":
            f = float(self.dg.ch[1]["freq"])
            duty = 100.0 - float(self.dg.ch[1]["duty"]) if self.dg.ch[1]["wave"] == "SQU" else 50.0
            return f"# FREQ={f:.1f} Hz DUTY={duty:.2f}%"
        if ch == "y":
            return "# HYST Vth_up=1.6710 V Vth_dn=1.6160 V center=1.6435 V half_w=27.50 mV (inverting 1->0)"
        return "# OK"

    @staticmethod
    def parse_csv(text: str) -> Optional[Dict[str, float]]:
        return STM32FilterBridge.parse_csv(text)

    def capture_wave_hsi_fit(self, f_nom: float) -> Dict[str, float]:
        amp = float(self.dg.ch[1]["amp"])
        return {
            "dc_v": 1.675,
            "vpp_f1": round(amp, 5),
            "hd2_db": -62.0,
            "hd3_db": -65.0,
            "noise_rms_mv": 2.4,
            "sinad_db": 47.0,
            "clip_lo": 0,
            "clip_hi": 0,
        }

    def close(self) -> None:
        self.en = 0
