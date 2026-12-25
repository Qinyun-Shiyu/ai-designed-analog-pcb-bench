#!/usr/bin/env python3
"""Analyze raw waveform CSV dumped by the f407-filter-test 'w' command.

Supports 1CH, 2CH_STRESS, and 2CH_SIMUL (including Ch A / Ch B gain ratio and signed phase).

Usage:
  python3 analyze_wave.py capture.log
  python3 analyze_wave.py capture.log --ref-vrms 0.3536
"""

import argparse
import cmath
import math
import re
import sys
from pathlib import Path


def parse_capture(text: str):
    blocks = []
    meta = None
    ch_a = []
    ch_b = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("# WAVE_BEGIN"):
            meta = {}
            for key, val in re.findall(r"(\w+)=([^\s]+)", line):
                meta[key] = val
            ch_a = []
            ch_b = []
            continue
        if line.startswith("# WAVE_END"):
            if meta is not None and ch_a:
                blocks.append((meta, ch_a, ch_b))
            meta = None
            continue
        if meta is not None and not line.startswith("#"):
            parts = line.split(",")
            if len(parts) >= 2:
                try:
                    ch_a.append(int(parts[1]))
                    if len(parts) >= 3:
                        ch_b.append(int(parts[2]))
                except ValueError:
                    pass
    return blocks


def fft_radix2(x):
    n = len(x)
    if n <= 1:
        return x
    if n & (n - 1):
        out = []
        for k in range(n // 2 + 1):
            acc = 0j
            for i, v in enumerate(x):
                acc += v * cmath.exp(-2j * math.pi * k * i / n)
            out.append(acc)
        return out
    even = fft_radix2(x[0::2])
    odd = fft_radix2(x[1::2])
    out = [0j] * n
    for k in range(n // 2):
        tw = cmath.exp(-2j * math.pi * k / n) * odd[k]
        out[k] = even[k] + tw
        out[k + n // 2] = even[k] - tw
    return out


def analyze_channel(samples, fs_hz, vref):
    n = len(samples)
    scale = vref / 4095.0
    volts = [c * scale for c in samples]
    mean_v = sum(volts) / n
    bip_est_v = 0.5 * vref - mean_v
    ac = [v - mean_v for v in volts]
    vrms = math.sqrt(sum(v * v for v in ac) / n)
    vpp = max(volts) - min(volts)
    mean_c = sum(samples) / n
    std_lsb = math.sqrt(sum((c - mean_c) ** 2 for c in samples) / n)

    win = [0.5 * (1.0 - math.cos(2.0 * math.pi * i / n)) for i in range(n)]
    enbw_norm = sum(w * w for w in win)
    win_sum = sum(win)
    spec = fft_radix2([complex(ac[i] * win[i], 0.0) for i in range(n)])
    half = n // 2
    raw_mag = [abs(spec[k]) for k in range(half)]
    if half > 4:
        peak_bin = max(range(2, half - 1), key=lambda k: raw_mag[k])
        y0, y1, y2 = raw_mag[peak_bin - 1], raw_mag[peak_bin], raw_mag[peak_bin + 1]
        if y0 > 1e-12 and y1 > 1e-12 and y2 > 1e-12:
            l0, l1, l2 = math.log(y0), math.log(y1), math.log(y2)
            denom = l0 - 2.0 * l1 + l2
            delta = max(-0.5, min(0.5, 0.5 * (l0 - l2) / denom)) if abs(denom) > 1e-12 else 0.0
        else:
            delta = 0.0
        k_exact = peak_bin + delta
        peak_freq = k_exact * fs_hz / n
        lo = max(1, peak_bin - 2)
        hi = min(half - 1, peak_bin + 2)
        p_tone = sum(raw_mag[k] ** 2 for k in range(lo, hi + 1))
        peak_vrms = math.sqrt(2.0 * p_tone / (n * enbw_norm))
        peak_vpk = peak_vrms * math.sqrt(2.0)
    else:
        peak_bin, k_exact, peak_freq, peak_vpk = 0, 0.0, 0.0, 0.0

    return {
        "ac": ac,
        "win": win,
        "win_sum": win_sum,
        "mean_v": mean_v,
        "bip_est_v": bip_est_v,
        "std_lsb": std_lsb,
        "vpp": vpp,
        "vrms": vrms,
        "peak_bin": peak_bin,
        "k_exact": k_exact,
        "peak_freq": peak_freq,
        "peak_vpk": peak_vpk,
    }


def analyze_block(meta, ch_a, ch_b, ref_vrms=None):
    fs_hz = float(meta.get("fs_hz", 100000.0))
    vref = float(meta.get("vref", 3.300))
    mode = meta.get("mode", "1CH")
    n = len(ch_a)
    a = analyze_channel(ch_a, fs_hz, vref)

    print(
        f"seq={meta.get('seq', '?')} mode={mode} "
        f"fs={fs_hz:.0f} Hz smp={meta.get('smp_cyc', '?')} cyc N={n} VREF={vref:.4f} V"
    )
    print(
        f"  ChA(PA0): mean={a['mean_v']:.4f} V (BIP_est={a['bip_est_v']:+.4f} V)  "
        f"std={a['std_lsb']:.2f} LSB  Vpp={a['vpp']:.4f} V  AC_RMS={a['vrms']:.5f} V"
    )
    print(
        f"  Tone(A):  f_peak={a['peak_freq']:.1f} Hz (bin {a['peak_bin']})  "
        f"A_peak={a['peak_vpk']:.4f} Vpk ({a['peak_vpk'] * 2.0:.4f} Vpp)"
    )

    if ch_b:
        b = analyze_channel(ch_b, fs_hz, vref)
        if mode == "2CH_SIMUL":
            print(
                f"  ChB(PA1): mean={b['mean_v']:.4f} V (BIP_est={b['bip_est_v']:+.4f} V)  "
                f"std={b['std_lsb']:.2f} LSB  Vpp={b['vpp']:.4f} V  AC_RMS={b['vrms']:.5f} V"
            )
            k_ref = b["k_exact"] if b["vrms"] >= a["vrms"] else a["k_exact"]
            omega = 2.0 * math.pi * k_ref / n
            za = sum(a["ac"][i] * a["win"][i] * cmath.exp(-1j * omega * i) for i in range(n))
            zb = sum(b["ac"][i] * b["win"][i] * cmath.exp(-1j * omega * i) for i in range(n))
            amp_a = 2.0 * abs(za) / a["win_sum"]
            amp_b = 2.0 * abs(zb) / b["win_sum"]
            if amp_a > 1e-3 and amp_b > 1e-3:
                gain_db = 20.0 * math.log10(amp_a / amp_b)
                phase_deg = math.degrees(cmath.phase(za * zb.conjugate()))
                if phase_deg <= -180.0:
                    phase_deg += 360.0
                print(
                    f"  Dual(A/B): tone={k_ref * fs_hz / n:.1f} Hz  "
                    f"Gain(A/B)={gain_db:+.3f} dB  Phase(A-B)={phase_deg:+.2f} deg"
                )
        else:
            print(f"  Stress ch (PA1): mean={b['mean_v']:.4f} V")

    if ref_vrms is not None and ref_vrms > 0.0 and a["vrms"] > 0.0:
        gain_db = 20.0 * math.log10(a["vrms"] / ref_vrms)
        print(f"  Gain vs ref ({ref_vrms:.5f} Vrms): {gain_db:+.2f} dB")


def main():
    parser = argparse.ArgumentParser(description="Analyze f407-filter-test wave dumps.")
    parser.add_argument("file", type=Path, help="Captured serial log containing # WAVE_BEGIN..# WAVE_END")
    parser.add_argument("--ref-vrms", type=float, default=None, help="Passband reference Vrms for dB calculation")
    args = parser.parse_args()

    text = args.file.read_text(encoding="utf-8", errors="replace")
    blocks = parse_capture(text)
    if not blocks:
        print("No # WAVE_BEGIN .. # WAVE_END block found.", file=sys.stderr)
        sys.exit(1)
    for meta, ch_a, ch_b in blocks:
        analyze_block(meta, ch_a, ch_b, args.ref_vrms)


if __name__ == "__main__":
    main()
