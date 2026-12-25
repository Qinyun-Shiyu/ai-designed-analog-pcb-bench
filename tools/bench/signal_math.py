"""Signal processing, curve fitting, and theoretical models for T1-T8 bench tests."""

from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np


def snap_125(val: float) -> float:
    """Snap a positive value to the nearest RIGOL 1-2-5 sequence step."""
    val = max(float(val), 1e-12)
    exp = math.floor(math.log10(val))
    mant = val / (10.0 ** exp)
    if mant <= 1.4:
        m = 1.0
    elif mant <= 3.2:
        m = 2.0
    elif mant <= 7.0:
        m = 5.0
    else:
        m = 10.0
    return m * (10.0 ** exp)


def pick_vscale(
    expected_vpp: float,
    target_divs: float = 4.5,
    vmin: float = 0.005,
    vmax: float = 10.0,
) -> float:
    """Choose vertical V/div so the signal occupies ~target_divs on an 8-div screen."""
    raw = max(float(expected_vpp) / max(target_divs, 1.0), vmin)
    return min(vmax, max(vmin, snap_125(raw)))


def pick_tdiv(
    freq_hz: float,
    target_cycles: float = 5.0,
    tmin: float = 2e-8,
    tmax: float = 0.5,
) -> float:
    """Choose horizontal s/div so ~target_cycles fit across a 12-div DS1104Z screen."""
    raw = float(target_cycles) / (12.0 * max(float(freq_hz), 1e-3))
    return min(tmax, max(tmin, snap_125(raw)))


def wrap_deg(angle_deg: float) -> float:
    """Wrap phase angle into (-180, +180] degrees."""
    return (float(angle_deg) + 180.0) % 360.0 - 180.0


def unwrap_negative_phase_deg(phases_deg: Sequence[float]) -> List[float]:
    """Unwrap a sequence of lagging phase angles (suitable for all-pass phase sweeps)."""
    if not phases_deg:
        return []
    out = [float(phases_deg[0])]
    if out[0] > 30.0:
        out[0] -= 360.0
    for ph in phases_deg[1:]:
        p = float(ph)
        while p - out[-1] > 180.0:
            p -= 360.0
        while p - out[-1] < -180.0:
            p += 360.0
        out.append(p)
    return out


def fit_sine_harmonics(
    xinc: float,
    v: np.ndarray,
    f0: float,
    ortho_mains: bool = False,
) -> Dict[str, float]:
    """Least-squares fit of DC + f0 + 2*f0 + 3*f0 (with optional 50/100 Hz rejection)."""
    v = np.asarray(v, dtype=float)
    t = np.arange(len(v), dtype=float) * float(xinc)
    w = 2.0 * math.pi * float(f0)
    cols = [
        np.ones_like(t),
        np.cos(w * t),
        np.sin(w * t),
        np.cos(2.0 * w * t),
        np.sin(2.0 * w * t),
        np.cos(3.0 * w * t),
        np.sin(3.0 * w * t),
    ]
    if ortho_mains and f0 <= 20.0:
        w50 = 2.0 * math.pi * 50.0
        cols.extend(
            [
                np.cos(w50 * t),
                np.sin(w50 * t),
                np.cos(2.0 * w50 * t),
                np.sin(2.0 * w50 * t),
            ]
        )
    A = np.column_stack(cols)
    coef, _, _, _ = np.linalg.lstsq(A, v, rcond=None)
    dc = float(coef[0])
    a1 = 2.0 * math.hypot(float(coef[1]), float(coef[2]))
    a2 = 2.0 * math.hypot(float(coef[3]), float(coef[4]))
    a3 = 2.0 * math.hypot(float(coef[5]), float(coef[6]))
    ph1 = math.degrees(math.atan2(-float(coef[2]), float(coef[1])))
    resid = v - (A @ coef)
    resid_rms = float(np.sqrt(np.mean(resid ** 2)))
    return {
        "dc_v": round(dc, 6),
        "dc_mv": round(dc * 1000.0, 2),
        "vpp_f1": round(a1, 5),
        "phase_deg": round(ph1, 2),
        "hd2_db": round(20.0 * math.log10(max(a2, 1e-7) / max(a1, 1e-7)), 2),
        "hd3_db": round(20.0 * math.log10(max(a3, 1e-7) / max(a1, 1e-7)), 2),
        "resid_rms_mv": round(resid_rms * 1000.0, 3),
        "total_vpp": round(float(v.max() - v.min()), 4),
    }


def fit_single_tone(xinc: float, v: np.ndarray, f0: float) -> Tuple[float, float, float, float]:
    """Fit DC + single tone f0 -> (vpp, phase_deg, dc_v, resid_rms_v)."""
    v = np.asarray(v, dtype=float)
    t = np.arange(len(v), dtype=float) * float(xinc)
    w = 2.0 * math.pi * float(f0)
    A = np.column_stack([np.ones_like(t), np.cos(w * t), np.sin(w * t)])
    c, _, _, _ = np.linalg.lstsq(A, v, rcond=None)
    vpp = 2.0 * math.hypot(float(c[1]), float(c[2]))
    ph = math.degrees(math.atan2(-float(c[2]), float(c[1])))
    resid = v - (A @ c)
    resid_rms = float(np.sqrt(np.mean(resid ** 2)))
    return vpp, ph, float(c[0]), resid_rms


def fit_multitone(xinc: float, v: np.ndarray, freqs: Sequence[float]) -> Dict[str, float]:
    """Simultaneous least-squares fit for DC + multiple tone frequencies."""
    v = np.asarray(v, dtype=float)
    t = np.arange(len(v), dtype=float) * float(xinc)
    cols = [np.ones_like(t)]
    for f in freqs:
        w = 2.0 * math.pi * float(f)
        cols.append(np.cos(w * t))
        cols.append(np.sin(w * t))
    A = np.column_stack(cols)
    c, _, _, _ = np.linalg.lstsq(A, v, rcond=None)
    out: Dict[str, float] = {"dc_v": float(c[0])}
    for idx, f in enumerate(freqs):
        out[str(int(f)) if float(f).is_integer() else str(f)] = 2.0 * math.hypot(
            float(c[1 + 2 * idx]), float(c[2 + 2 * idx])
        )
    return out


def compute_step_metrics(xinc: float, v: np.ndarray) -> Dict[str, Optional[float]]:
    """Compute step height, overshoot %, and 10%-90% rise time from a rising-edge trace."""
    v = np.asarray(v, dtype=float)
    n = len(v)
    if n < 20:
        return {"step_vpp": None, "overshoot_pct": None, "rise_10_90_ns": None, "xinc_ns": None}
    v_lo = float(np.median(v[: max(3, int(0.15 * n))]))
    v_hi = float(np.median(v[int(0.80 * n) :]))
    v_pk = float(np.max(v))
    step_h = v_hi - v_lo
    if step_h <= 1e-3:
        return {
            "v_lo_v": round(v_lo, 4),
            "v_hi_v": round(v_hi, 4),
            "v_pk_v": round(v_pk, 4),
            "step_vpp": round(step_h, 4),
            "overshoot_pct": None,
            "rise_10_90_ns": None,
            "xinc_ns": round(xinc * 1e9, 2),
        }
    i10 = int(np.argmax(v >= v_lo + 0.1 * step_h))
    i90 = int(np.argmax(v >= v_lo + 0.9 * step_h))
    tr_ns = max(0.0, (i90 - i10) * float(xinc) * 1e9)
    return {
        "v_lo_v": round(v_lo, 4),
        "v_hi_v": round(v_hi, 4),
        "v_pk_v": round(v_pk, 4),
        "step_vpp": round(step_h, 4),
        "overshoot_pct": round((v_pk - v_hi) / step_h * 100.0, 2),
        "rise_10_90_ns": round(tr_ns, 2),
        "rise_10_90_us": round(tr_ns / 1000.0, 3),
        "xinc_ns": round(xinc * 1e9, 2),
    }


def compute_fft_peaks(xinc: float, v: np.ndarray, top_k: int = 4) -> List[Tuple[float, float]]:
    """Return top-K (freq_hz, vpp_mv) spectral peaks of AC component."""
    v = np.asarray(v, dtype=float)
    ac = v - float(np.mean(v))
    n = len(ac)
    if n < 16:
        return []
    win = np.hanning(n)
    spec = np.abs(np.fft.rfft(ac * win)) * (2.0 / max(float(np.sum(win)), 1e-12))
    freqs = np.fft.rfftfreq(n, d=float(xinc))
    order = np.argsort(spec[1:])[::-1][:top_k] + 1
    return [(round(float(freqs[i]), 1), round(float(spec[i] * 2000.0), 2)) for i in order]


def interpolate_cutoff_hz(
    points: Sequence[Dict[str, float]],
    target_db: float = -3.0103,
    freq_key: str = "freq_hz",
    gain_key: str = "gain_db",
    descending: bool = True,
) -> Optional[float]:
    """Log-frequency linear interpolation of a gain crossing (e.g., -3.01 dB cutoff)."""
    for a, b in zip(points, points[1:]):
        ga = a.get(gain_key)
        gb = b.get(gain_key)
        fa = a.get(freq_key)
        fb = b.get(freq_key)
        if ga is None or gb is None or fa is None or fb is None:
            continue
        crossed = (ga >= target_db >= gb) if descending else (ga <= target_db <= gb)
        if crossed and ga != gb and fa > 0 and fb > 0:
            frac = (ga - target_db) / (ga - gb)
            return float(fa) * ((float(fb) / float(fa)) ** frac)
    return None


def butterworth_4th_mag(f_hz: float, fc_hz: float) -> float:
    return 1.0 / math.sqrt(1.0 + (float(f_hz) / float(fc_hz)) ** 8)


def butterworth_4th_db(f_hz: float, fc_hz: float) -> float:
    return -10.0 * math.log10(1.0 + (float(f_hz) / float(fc_hz)) ** 8)


def bessel_4th_complex(f_hz: float, fc_hz: float) -> complex:
    """Normalized 4th-order Bessel LPF scaled so |H(j*fc)| = 1/sqrt(2)."""
    # 4th-order Bessel polynomial B4(s) = s^4 + 10s^3 + 45s^2 + 105s + 105; -3dB at w_n = 2.113917675
    w_scale = 2.113917675
    s = 1j * (float(f_hz) / float(fc_hz)) * w_scale
    denom = s ** 4 + 10.0 * (s ** 3) + 45.0 * (s ** 2) + 105.0 * s + 105.0
    return 105.0 / denom


def bessel_4th_db(f_hz: float, fc_hz: float) -> float:
    return 20.0 * math.log10(max(abs(bessel_4th_complex(f_hz, fc_hz)), 1e-12))


def filter_4th_db(f_hz: float, fc_hz: float, filter_type: str = "butterworth") -> float:
    if filter_type.lower() == "bessel":
        return bessel_4th_db(f_hz, fc_hz)
    return butterworth_4th_db(f_hz, fc_hz)


def filter_4th_mag(f_hz: float, fc_hz: float, filter_type: str = "butterworth") -> float:
    return 10.0 ** (filter_4th_db(f_hz, fc_hz, filter_type) / 20.0)


def integrator_ideal(
    f_hz: float,
    rin_ohm: float = 10000.0,
    rbleed_ohm: float = 100000.0,
    cf_f: float = 1e-9,
) -> complex:
    """Ideal leaky inverting integrator H(jw) = -(Rbleed/Rin) / (1 + j*w*Rbleed*Cf)."""
    w = 2.0 * math.pi * float(f_hz)
    return -(rbleed_ohm / rin_ohm) / (1.0 + 1j * w * rbleed_ohm * cf_f)


def differentiator_ideal(
    f_hz: float,
    cin_f: float = 1e-9,
    rin_ohm: float = 1000.0,
    rf_ohm: float = 10000.0,
    cf_f: float = 47e-12,
) -> complex:
    """Ideal practical inverting differentiator per PLAN.md §8."""
    s = 1j * 2.0 * math.pi * float(f_hz)
    z_in = rin_ohm + 1.0 / (s * cin_f)
    z_fb = rf_ohm / (1.0 + s * rf_ohm * cf_f)
    return -z_fb / z_in


def allpass_stage_complex(f_hz: float, r_ohm: float, c_f: float) -> complex:
    """Single-stage non-inverting/inverting all-pass phase response (1 - jwRC)/(1 + jwRC)."""
    wrc = 2.0 * math.pi * float(f_hz) * float(r_ohm) * float(c_f)
    return (1.0 - 1j * wrc) / (1.0 + 1j * wrc)


def format_freq_tag(freq_hz: float) -> str:
    """Compact filename-safe frequency label (e.g. 10000 -> '10kHz', 1.6 -> '1p6Hz')."""
    f = float(freq_hz)
    if f >= 1e6:
        val = f / 1e6
        unit = "MHz"
    elif f >= 1e3:
        val = f / 1e3
        unit = "kHz"
    else:
        val = f
        unit = "Hz"
    s = f"{val:.3g}".replace(".", "p")
    return f"{s}{unit}"
