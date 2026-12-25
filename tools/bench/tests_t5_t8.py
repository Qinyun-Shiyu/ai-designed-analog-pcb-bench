"""Automated bench sweep & per-frequency stable screenshot routines for T5-T8 (V2 combined board)."""

from __future__ import annotations

import math
import time
from typing import Any, Dict, Optional

import numpy as np

from bench_ctx import BenchContext
from report import render_logx_svg
from signal_math import (
    compute_fft_peaks,
    compute_step_metrics,
    differentiator_ideal,
    fit_multitone,
    fit_sine_harmonics,
    fit_single_tone,
    format_freq_tag,
    integrator_ideal,
    interpolate_cutoff_hz,
    pick_tdiv,
    pick_vscale,
    snap_125,
    unwrap_negative_phase_deg,
    wrap_deg,
)

# ============================================================================
# T5: Two-stage wideband preamp (V2 combined board: x1 / x10 / x100)
# ============================================================================

T5_GAIN_TABLE: Dict[int, Dict[str, Any]] = {
    1: {"vin_vpp": 1.00, "jumper": "JP502=3-5 (x1), JP503=3-5 (x1)"},
    10: {"vin_vpp": 0.25, "jumper": "JP502=3-5 (x1), JP503=1-3&2-4 (x10)"},
    100: {"vin_vpp": 0.030, "jumper": "JP502=1-3&2-4 (x10), JP503=1-3&2-4 (x10)"},
}


def wiring_guide_t5(gain: int, coupling: str) -> str:
    ginfo = T5_GAIN_TABLE[gain]
    return (
        f"  - Power:   J501 (1=+5V, 2=0V, 3=-5V)\n"
        f"  - Jumpers: JP501={'1-2 (DC)' if coupling == 'dc' else '2-3 (AC)'}; {ginfo['jumper']}\n"
        f"  - Input:   J502 (1=IN bottom, 2=0V top) <- DG1022U CH1 (DG CH2 -> DS1104Z CH2 ref)\n"
        f"  - Output:  J503 (1=OUT left, 2=0V right) -> DS1104Z CH1\n"
    )


def run_t5(
    ctx: BenchContext,
    gain: int = 100,
    coupling: str = "dc",
    probe: float = 1.0,
) -> Dict[str, Any]:
    coupling = coupling.lower()
    if gain not in T5_GAIN_TABLE:
        raise ValueError(f"Unsupported T5 gain {gain}; V2 board supports {sorted(T5_GAIN_TABLE)}")
    vin_vpp = float(T5_GAIN_TABLE[gain]["vin_vpp"])
    est_out_nom = vin_vpp * gain
    tag = f"T5_{coupling.upper()}_x{gain}"
    ctx.set_mock_dut(kind="t5", gain=gain, coupling=coupling)

    dg, sc = ctx.dg, ctx.sc
    dg.all_off()
    dg.set_load_inf(1)
    dg.set_load_inf(2)

    results: Dict[str, Any] = {
        "test_id": tag,
        "meta": ctx.make_meta(tag),
        "module": "T5",
        "gain_nom": gain,
        "coupling": coupling,
        "vin_vpp": vin_vpp,
        "static": {},
        "freq_sweep": [],
        "amp_sweep": [],
        "step_response": {},
        "dc_blocking": [],
        "hp_sweep": [],
        "summary": {},
        "checks": [],
        "screenshots": ctx.screenshots,
        "plots": ctx.plots,
    }

    bwl = "20M" if coupling == "ac" else "OFF"
    sc.prepare_clean_display(["FREQ,CHAN1", "VPP,CHAN1", "VPP,CHAN2", "VAVG,CHAN1"])
    sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl=bwl, scale=1.0, offs=0.0)
    sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl=bwl, scale=pick_vscale(vin_vpp), offs=0.0)
    sc.set_acq("NORM")
    sc.setup_trigger(source="CHAN1", slope="POS", level=0.0, sweep="AUTO")

    # 1. Static & self-oscillation safety check (catches mis-plugged jumpers)
    print(f"\n=== 1. {tag} STATIC & OSCILLATION CHECK (DG OFF, BWL={bwl}) ===")
    for vs, td, lbl in [(1.0, 5e-8, "1V/div@50ns"), (0.2, 2e-7, "200mV/div@200ns")]:
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl=bwl, scale=vs, offs=0.0)
        sc.set_timebase(td)
        sc.run_and_stop(td, settle=0.40, force_trigger=True)
        x0, v0 = sc.grab_channel(1)
        ac0 = v0 - float(np.mean(v0))
        rec = {
            "vavg_mv": round(float(np.mean(v0) * 1000.0), 2),
            "vpp_mv": round(float((v0.max() - v0.min()) * 1000.0), 2),
            "vrms_mv": round(float(np.sqrt(np.mean(ac0 ** 2)) * 1000.0), 2),
            "top_peaks_hz_mvpp": compute_fft_peaks(x0, v0, top_k=3),
        }
        results["static"][lbl] = rec
        print(f"  {lbl:16s}: Vavg={rec['vavg_mv']:+.2f} mV, Vpp={rec['vpp_mv']:.1f} mV, Vrms={rec['vrms_mv']:.2f} mV")

    st0 = results["static"]["1V/div@50ns"]
    if st0["vrms_mv"] > 1200.0 or abs(st0["vavg_mv"]) > 2500.0:
        raise RuntimeError(f"SAFETY ABORT: {tag} static saturated or oscillating with DG OFF ({st0})! Check JP502/JP503.")

    dg.apply_dual("SIN", 1000.0, vin_vpp, 0.0)
    appl = dg.verify_ch1_amplitude(vin_vpp)
    print(f"  DG CH1 safety readback before ON: {appl}")
    dg.set_output(1, True)
    dg.set_output(2, True)

    if coupling == "dc":
        freqs = [
            100, 1000, 10000, 50000, 100000, 200000, 500000, 1000000,
            1500000, 2000000, 3000000, 4000000, 5000000, 6000000, 8000000, 10000000,
        ]
        if ctx.quick:
            freqs = [100, 1000, 10000, 100000, 1000000, 3000000, 5000000, 8000000]
        key_shots = {10000, 1000000, 5000000}
        bw_est = 5.0e6 if gain >= 100 else (12.0e6 if gain >= 10 else 20.0e6)

        print(f"\n=== 2. {tag} WIDEBAND SWEEP (Vin={vin_vpp*1000:.1f} mVpp, BWL=OFF) ===")
        print(f"{'Freq(Hz)':>10s} | {'Ref_CH2':>9s} | {'Out_CH1':>8s} | {'Ratio(x)':>8s} | {'Gain_dB':>8s} | {'DC(mV)':>7s} | {'HD2/HD3':>11s}")
        print("-" * 80)
        for f in freqs:
            dg.set_freq_dual(f, sync_phase=False)
            est_out = max(est_out_nom / math.sqrt(1.0 + (f / bw_est) ** 2), 0.1)
            tdiv = pick_tdiv(f, target_cycles=5.0, tmin=2e-8, tmax=5e-3)
            sc.set_timebase(tdiv)
            sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="OFF", scale=pick_vscale(vin_vpp, vmin=0.005), offs=0.0)
            sc.setup_trigger(source="CHAN1", slope="POS", level=0.0, sweep="AUTO")
            sc.auto_range_channel(1, init_scale=pick_vscale(est_out, vmin=0.05), tdiv=tdiv, offs=0.0, vmin=0.02)
            sc.run_and_stop(tdiv)
            x1, v1 = sc.grab_channel(1)
            x2, v2 = sc.grab_channel(2)
            fit1 = fit_sine_harmonics(x1, v1, f)
            a2, _, _, _ = fit_single_tone(x2, v2, f)
            use_ch2 = (f <= 5_000_000) and (0.5 * vin_vpp <= a2 <= 1.6 * vin_vpp) and (vin_vpp >= 0.05)
            ref_v = a2 if use_ch2 else vin_vpp
            ratio = fit1["vpp_f1"] / max(ref_v, 1e-6)
            gdb = 20.0 * math.log10(max(ratio, 1e-6))
            gdb_nom = 20.0 * math.log10(max(fit1["vpp_f1"], 1e-6) / vin_vpp)
            results["freq_sweep"].append(
                {
                    **fit1,
                    "freq_hz": f,
                    "ch2_vpp": round(a2, 5),
                    "ref_used": "ch2" if use_ch2 else "nominal",
                    "gain_ratio": round(ratio, 3),
                    "gain_db": round(gdb, 3),
                    "gain_nom_db": round(gdb_nom, 3),
                }
            )
            print(
                f"{f:10d} | {a2*1000:7.2f}mV | {fit1['vpp_f1']:8.4f} | {ratio:8.2f} | "
                f"{gdb:+8.3f} | {fit1['dc_mv']:+7.2f} | {fit1['hd2_db']:+5.1f}/{fit1['hd3_db']:+5.1f}"
            )
            ctx.take_stable_shot(
                stem=f"{tag}_{format_freq_tag(f)}",
                label=f"{tag} @ {format_freq_tag(f)} (Gain {gdb:+.2f} dB)",
                tdiv=tdiv,
                mode="aver",
                trig_source="CHAN1",
                trig_level=float(fit1["dc_v"]),
                is_key=(f in key_shots),
            )

        ref_10k = next((r["gain_nom_db"] for r in results["freq_sweep"] if r["freq_hz"] == 10000), results["freq_sweep"][0]["gain_nom_db"])
        pb = [r["gain_nom_db"] for r in results["freq_sweep"] if 100 <= r["freq_hz"] <= 1_000_000]
        flat_db = (max(pb) - min(pb)) if pb else None
        bw_3db = interpolate_cutoff_hz(results["freq_sweep"], target_db=ref_10k - 3.0, gain_key="gain_nom_db", descending=True)
        results["summary"] = {
            "gain_10k_db": round(ref_10k, 3),
            "flatness_100Hz_1MHz_db": round(flat_db, 3) if flat_db is not None else None,
            "bw_3db_mhz": round(bw_3db / 1e6, 2) if bw_3db else ">10 MHz",
        }
        if flat_db is not None:
            results["checks"].append({"name": f"{tag} 100 Hz-1 MHz flatness", "measured": f"{flat_db:.3f} dB", "spec": "<= 0.20 dB", "pass": flat_db <= 0.20})
        if gain == 100:
            bw_mhz = (bw_3db / 1e6) if bw_3db else 10.0
            results["checks"].append({"name": f"{tag} -3 dB bandwidth", "measured": f"{bw_mhz:.2f} MHz" if bw_3db else ">10 MHz", "spec": ">= 3.0 MHz", "pass": bw_mhz >= 3.0})

        if not ctx.quick:
            print(f"\n=== 3. {tag} LINEARITY @ 10 kHz ===")
            for mult in (0.35, 0.70, 1.0, 1.5, 1.8):
                amp = round(min(4.0, max(0.010, vin_vpp * mult)), 4)
                if amp * gain > 5.8:
                    continue
                dg.apply_dual("SIN", 10000.0, amp, 0.0)
                dg.set_output(1, True)
                dg.set_output(2, True)
                sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="OFF", scale=pick_vscale(amp * gain), offs=0.0)
                sc.set_timebase(5e-5)
                sc.run_and_stop(5e-5)
                x1, v1 = sc.grab_channel(1)
                fit1 = fit_sine_harmonics(x1, v1, 10000.0)
                gdb = 20.0 * math.log10(max(fit1["vpp_f1"], 1e-6) / amp)
                results["amp_sweep"].append({**fit1, "vin_vpp": amp, "gain_nom_db": round(gdb, 3)})
                print(f"  Vin={amp*1000:7.1f} mVpp -> Out={fit1['vpp_f1']:.4f} Vpp ({gdb:+.2f} dB), HD2/3={fit1['hd2_db']:+.1f}/{fit1['hd3_db']:+.1f} dB")

        print(f"\n=== 4. {tag} 100 kHz STEP RESPONSE (8x AVG, BWL=OFF) ===")
        dg.apply_dual("SQU", 100000.0, vin_vpp, 0.0)
        dg.set_output(1, True)
        dg.set_output(2, True)
        sc.set_acq("AVER", avg_count=8)
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="OFF", scale=pick_vscale(est_out_nom, target_divs=3.5), offs=0.0)
        sc.set_timebase(1e-7, offs=0.0)
        sc.setup_trigger(source="CHAN1", slope="POS", level=0.0, sweep="NORM")
        sc.run_and_stop(1e-7, settle=1.0)
        xs, vs = sc.grab_channel(1)
        results["step_response"] = compute_step_metrics(xs, vs)
        print(f"  Step: {results['step_response']}")
        ctx.take_stable_shot(f"{tag}_step_100kHz", f"{tag} 100 kHz step response (8x AVG)", tdiv=1e-7, mode="freeze", is_key=True)
        sc.set_acq("NORM")

        svg_name = render_logx_svg(
            ctx.plots_dir / f"{tag}_bode.svg",
            title=f"{tag} Wideband Frequency Response",
            y_label="Gain (dB)",
            series=[{"label": tag, "color": "#2563eb", "points": [(r["freq_hz"], r["gain_nom_db"]) for r in results["freq_sweep"]]}],
            hlines=[(ref_10k - 3.0, "-3 dB", "#dc2626")],
            vlines=[(1_000_000.0, "1 MHz", "#16a34a")],
        )
        ctx.register_plot(svg_name, f"{tag} Frequency Response")

    else:
        print(f"\n=== 2. {tag} DC BLOCKING TEST (1 kHz, {vin_vpp*1000:.0f} mVpp + DC Offset) ===")
        offsets = [0.0, 0.50, -0.50, 1.00] if not ctx.quick else [0.0, 1.00]
        dc_base = None
        for offs in offsets:
            dg.apply_dual("SIN", 1000.0, vin_vpp, offs)
            dg.set_output(1, True)
            dg.set_output(2, True)
            if not ctx.mock:
                time.sleep(1.3)
            sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="20M", scale=pick_vscale(est_out_nom, target_divs=3.5), offs=0.0)
            sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="20M", scale=pick_vscale(max(vin_vpp, abs(offs)), target_divs=3.5), offs=-offs)
            sc.set_timebase(5e-4)
            sc.run_and_stop(5e-4, settle=0.45)
            x1, v1 = sc.grab_channel(1)
            x2, v2 = sc.grab_channel(2)
            fit1 = fit_sine_harmonics(x1, v1, 1000.0)
            _, _, dc2, _ = fit_single_tone(x2, v2, 1000.0)
            if dc_base is None:
                dc_base = fit1["dc_mv"]
            results["dc_blocking"].append({**fit1, "dc_set_v": offs, "ch2_dc_v": round(dc2, 4)})
            print(f"  DC_set={offs:+5.2f} V -> CH2_DC={dc2:+7.4f} V, CH1_DC={fit1['dc_mv']:+7.2f} mV, CH1_Vpp={fit1['vpp_f1']:.4f} V")
            if abs(offs - 1.0) < 1e-3:
                ctx.take_stable_shot(
                    f"{tag}_dc_block_1V",
                    f"{tag} DC blocking (+1.0 V DC offset @ 1 kHz)",
                    tdiv=5e-4,
                    mode="aver",
                    trig_source="CHAN1",
                    trig_level=float(fit1["dc_v"]),
                    is_key=True,
                )

        dc_1v = next((r for r in results["dc_blocking"] if abs(r["dc_set_v"] - 1.0) < 1e-3), None)
        if dc_1v is not None and dc_base is not None:
            drift_mv = abs(dc_1v["dc_mv"] - dc_base)
            rej_db = 20.0 * math.log10(max(1000.0 * gain, 1.0) / max(drift_mv, 0.1))
            results["checks"].append({"name": f"{tag} +1 V DC blocking", "measured": f"drift {drift_mv:.1f} mV (rej {rej_db:.1f} dB)", "spec": "rej > 50 dB", "pass": rej_db > 50.0})

        print(f"\n=== 3. {tag} HIGH-PASS CUTOFF SWEEP (0.5 Hz - 1 kHz, nominal fL = 1.592 Hz) ===")
        dg.apply_dual("SIN", 1000.0, vin_vpp, 0.0)
        if not ctx.mock:
            time.sleep(1.2)
        hp_freqs = [1000.0, 100.0, 20.0, 10.0, 5.0, 3.0, 2.0, 1.6, 1.5, 1.0, 0.5]
        if ctx.quick:
            hp_freqs = [1000.0, 20.0, 5.0, 2.0, 1.6, 1.0, 0.5]
        ref_1k_vpp: Optional[float] = None
        for f in hp_freqs:
            dg.set_freq_dual(f, sync_phase=False)
            est_g = 1.0 / math.sqrt(1.0 + (1.592 / f) ** 2)
            tdiv = min(0.5, max(5e-5, snap_125(2.5 / (12.0 * f))))
            sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="20M", scale=pick_vscale(max(est_out_nom * est_g, 0.2), target_divs=3.5), offs=0.0)
            sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="20M", scale=pick_vscale(vin_vpp, target_divs=4.0), offs=0.0)
            sc.set_timebase(tdiv)
            if not ctx.mock and f <= 2.0:
                time.sleep(0.8)
            sc.run_and_stop(tdiv, low_freq_single=(f <= 20.0))
            x1, v1 = sc.grab_channel(1)
            fit1 = fit_sine_harmonics(x1, v1, f, ortho_mains=(f <= 20.0))
            if ref_1k_vpp is None:
                ref_1k_vpp = fit1["vpp_f1"]
            rel_db = 20.0 * math.log10(max(fit1["vpp_f1"], 1e-6) / max(ref_1k_vpp, 1e-6))
            theo_db = -10.0 * math.log10(1.0 + (1.5915 / f) ** 2)
            results["hp_sweep"].append({**fit1, "freq_hz": f, "rel_1k_db": round(rel_db, 3), "theo_db": round(theo_db, 3)})
            print(f"  f={f:6.1f} Hz -> Out={fit1['vpp_f1']:.4f} Vpp, Rel={rel_db:+7.3f} dB (theo {theo_db:+7.3f} dB)")
            ctx.take_stable_shot(
                stem=f"{tag}_hp_{format_freq_tag(f)}",
                label=f"{tag} high-pass @ {format_freq_tag(f)} ({rel_db:+.2f} dB)",
                tdiv=tdiv,
                mode="aver" if f >= 50.0 else "freeze",
                trig_source="CHAN1",
                trig_level=float(fit1["dc_v"]),
                is_key=(f in (1.6, 0.5)),
            )

        fl_est = interpolate_cutoff_hz(results["hp_sweep"], target_db=-3.0103, gain_key="rel_1k_db", descending=True)
        results["summary"]["fL_hz"] = round(fl_est, 3) if fl_est else None
        if fl_est is not None:
            results["checks"].append({"name": f"{tag} AC high-pass f_L", "measured": f"{fl_est:.3f} Hz", "spec": "1.592 Hz +/- 20%", "pass": 1.25 <= fl_est <= 1.95})
        svg_name = render_logx_svg(
            ctx.plots_dir / f"{tag}_highpass.svg",
            title=f"{tag} AC-Coupled High-Pass Response",
            y_label="Relative Gain (dB)",
            series=[
                {"label": "Measured", "color": "#2563eb", "points": [(r["freq_hz"], r["rel_1k_db"]) for r in results["hp_sweep"]]},
                {"label": "Ideal 1.59 Hz", "color": "#94a3b8", "dash": "5,4", "points": [(r["freq_hz"], r["theo_db"]) for r in results["hp_sweep"]]},
            ],
            hlines=[(-3.0103, "-3.01 dB", "#dc2626")],
            vlines=[(1.592, "fL=1.59 Hz", "#16a34a")],
        )
        ctx.register_plot(svg_name, f"{tag} High-Pass Response")

    dg.all_off()
    return results


# ============================================================================
# T6: 4-Channel Buffered Precision Summer / Subtractor (A1 + A2 - B1 - B2)
# ============================================================================

def wiring_guide_t6(mode: str, ch: str, pair: str) -> str:
    base = "  - Power:  J601 (1=+5V, 2=0V, 3=-5V); Output: J606 (1=SUM left, 2=0V right) -> DS1104Z CH1\n"
    if mode == "ch":
        return base + f"  - Drive:  {ch} (top pin=signal, bottom=GND) <- DG1022U CH1 (short idle inputs 1-2); DG CH2 -> DS1104Z CH2\n"
    if mode == "cmrr":
        return base + f"  - CMRR ({pair}): parallel DG1022U CH1 into BOTH {pair.replace('_', ' & ')} inputs (short idle inputs); tap DS1104Z CH2 on board common-mode node!\n"
    return base + f"  - Dual ({pair}): DG1022U CH1 -> first input, DG1022U CH2 -> second input (short idle inputs)\n"


def run_t6(
    ctx: BenchContext,
    mode: str = "cmrr",
    channel: str = "A1",
    pair: str = "A1_B1",
    probe: float = 1.0,
) -> Dict[str, Any]:
    mode = mode.lower()
    channel = channel.upper()
    pair = pair.upper()
    dg, sc = ctx.dg, ctx.sc
    dg.all_off()
    dg.set_load_inf(1)
    dg.set_load_inf(2)

    if mode == "ch":
        sign = +1 if channel in ("A1", "A2") else -1
        tag = f"T6_ch_{channel}"
        ctx.set_mock_dut(kind="t6_ch", sign=sign)
        results: Dict[str, Any] = {
            "test_id": tag,
            "meta": ctx.make_meta(tag),
            "module": "T6",
            "mode": "channel",
            "channel": channel,
            "expected_sign": sign,
            "static": {},
            "freq_sweep": [],
            "step_response": {},
            "checks": [],
            "screenshots": ctx.screenshots,
            "plots": ctx.plots,
        }

        sc.prepare_clean_display(["FREQ,CHAN1", "VPP,CHAN1", "VPP,CHAN2", "RPH,CHAN1,CHAN2"])
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="OFF", scale=0.5, offs=0.0)
        sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="OFF", scale=0.5, offs=0.0)
        sc.set_acq("NORM")
        sc.setup_trigger(source="CHAN1", slope="POS", level=0.0, sweep="AUTO")
        sc.set_timebase(5e-8)
        sc.run_and_stop(5e-8, settle=0.40, force_trigger=True)
        _, v0 = sc.grab_channel(1)
        vrms0 = float(np.sqrt(np.mean((v0 - v0.mean()) ** 2)) * 1000.0)
        results["static"]["1V_50ns_vrms_mv"] = round(vrms0, 2)
        if vrms0 > 150.0:
            raise RuntimeError(f"SAFETY ABORT: T6 static oscillation detected (Vrms={vrms0:.1f} mV)")

        dg.apply_dual("SIN", 100.0, 1.0, 0.0, sync_phase=True)
        dg.set_output(1, True)
        dg.set_output(2, True)

        freqs = [100, 1000, 10000, 50000, 100000, 200000, 500000, 1000000, 2000000, 3000000, 5000000, 7000000, 10000000]
        if ctx.quick:
            freqs = [100, 10000, 100000, 500000, 1000000, 5000000]
        print(f"\n=== T6 SINGLE-CHANNEL SWEEP ({channel}, expected sign {sign:+d}, 1.0 Vpp, BWL=OFF) ===")
        for f in freqs:
            dg.set_freq_dual(f, sync_phase=True)
            tdiv = pick_tdiv(f, target_cycles=5.0, tmin=2e-8, tmax=5e-3)
            trig_src = "CHAN2" if f <= 5_000_000 else "CHAN1"
            sc.set_timebase(tdiv)
            sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="OFF", scale=0.2, offs=0.0)
            sc.setup_trigger(source=trig_src, slope="POS", level=0.0, sweep="AUTO")
            sc.auto_range_channel(1, init_scale=0.2, tdiv=tdiv, offs=0.0, vmin=0.05)
            sc.run_and_stop(tdiv)
            x1, v1 = sc.grab_channel(1)
            x2, v2 = sc.grab_channel(2)
            fit1 = fit_sine_harmonics(x1, v1, f)
            a2, ph2, _, _ = fit_single_tone(x2, v2, f)
            ref_v = a2 if (f <= 5_000_000 and 0.5 <= a2 <= 1.5) else 1.0
            ratio = fit1["vpp_f1"] / max(ref_v, 1e-6)
            gdb = 20.0 * math.log10(max(ratio, 1e-6))
            dph = round(wrap_deg(fit1["phase_deg"] - ph2), 2) if (f <= 5_000_000 and 0.5 <= a2 <= 1.5) else None
            results["freq_sweep"].append({**fit1, "freq_hz": f, "gain_ratio": round(ratio, 5), "gain_db": round(gdb, 3), "phase_deg": dph})
            print(f"  f={f:8d} Hz -> Out={fit1['vpp_f1']:.4f} Vpp ({gdb:+.3f} dB), ph={dph}, HD2/3={fit1['hd2_db']:+.1f}/{fit1['hd3_db']:+.1f} dB")
            ctx.take_stable_shot(
                stem=f"{tag}_{format_freq_tag(f)}",
                label=f"{tag} @ {format_freq_tag(f)} (Gain {gdb:+.2f} dB)",
                tdiv=tdiv,
                mode="aver",
                trig_source=trig_src,
                trig_level=0.0,
                is_key=(f in (10000, 500000, 5000000)),
            )

        r10k = next((r for r in results["freq_sweep"] if r["freq_hz"] == 10000), results["freq_sweep"][0])
        if r10k.get("phase_deg") is not None:
            pol_ok = (abs(r10k["phase_deg"]) < 30.0) if sign > 0 else (abs(abs(r10k["phase_deg"]) - 180.0) < 30.0)
            results["checks"].append({"name": f"T6 {channel} polarity", "measured": f"{r10k['phase_deg']:+.1f} deg", "spec": "0 deg" if sign > 0 else "+/-180 deg", "pass": pol_ok})
        results["checks"].append({"name": f"T6 {channel} 10 kHz unity gain", "measured": f"{r10k['gain_ratio']:.4f}x ({r10k['gain_db']:+.3f} dB)", "spec": "1.000 +/- 1%", "pass": abs(r10k["gain_ratio"] - 1.0) <= 0.01})

        dg.apply_dual("SQU", 100000.0, 1.0, 0.0, sync_phase=True)
        sc.set_acq("AVER", avg_count=8)
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="OFF", scale=0.2, offs=0.0)
        sc.set_timebase(5e-8, offs=0.0)
        sc.setup_trigger(source="CHAN1", slope="POS" if sign > 0 else "NEG", level=0.0, sweep="NORM")
        sc.run_and_stop(5e-8, settle=1.0)
        xs, vs = sc.grab_channel(1)
        results["step_response"] = compute_step_metrics(xs, vs if sign > 0 else -vs)
        ctx.take_stable_shot(f"{tag}_step_100kHz", f"{tag} 100 kHz step response (8x AVG)", tdiv=5e-8, mode="freeze", is_key=True)
        sc.set_acq("NORM")

        svg_name = render_logx_svg(
            ctx.plots_dir / f"{tag}_bode.svg",
            title=f"T6 Single-Channel ({channel}) Frequency Response",
            y_label="Gain (dB)",
            series=[{"label": channel, "color": "#2563eb", "points": [(r["freq_hz"], r["gain_db"]) for r in results["freq_sweep"]]}],
            hlines=[(-3.0, "-3 dB", "#dc2626")],
        )
        ctx.register_plot(svg_name, f"T6 {channel} Frequency Response")
        dg.all_off()
        return results

    if mode == "cmrr":
        tag = f"T6_CMRR_{pair}"
        ctx.set_mock_dut(kind="t6_cmrr", pair=pair)
        results = {
            "test_id": tag,
            "meta": ctx.make_meta(tag),
            "module": "T6",
            "mode": "cmrr",
            "pair": pair,
            "vin_cm_vpp": 3.0,
            "ch2_reference_source": None,
            "sweep": [],
            "summary": {},
            "checks": [],
            "screenshots": ctx.screenshots,
            "plots": ctx.plots,
        }

        sc.prepare_clean_display(["FREQ,CHAN2", "VPP,CHAN2", "VPP,CHAN1", "VRMS,CHAN1"])
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="20M", scale=0.05, offs=0.0)
        sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="20M", scale=1.0, offs=0.0)
        sc.set_acq("NORM")
        sc.setup_trigger(source="CHAN2", slope="POS", level=0.0, sweep="AUTO")

        dg.set_output(2, False)
        dg.apply_wave("SIN", 10000.0, 3.0, 0.0, ch=1)
        dg.set_output(1, True)
        sc.set_timebase(5e-5)
        sc.run_and_stop(5e-5, settle=0.40)
        x2p, v2p = sc.grab_channel(2)
        a2p, _, _, _ = fit_single_tone(x2p, v2p, 10000.0)
        use_dg_ch2 = False
        if a2p >= 1.5:
            ch2_src = "board_cm_node"
        else:
            dg.apply_wave("SIN", 10000.0, 3.0, 0.0, ch=2)
            dg.set_output(2, True)
            sc.run_and_stop(5e-5, settle=0.40)
            x2p, v2p = sc.grab_channel(2)
            a2p2, _, _, _ = fit_single_tone(x2p, v2p, 10000.0)
            if a2p2 < 1.5:
                raise RuntimeError("Scope CH2 has no CMRR reference signal. Tap CH2 onto the board common-mode node!")
            use_dg_ch2 = True
            ch2_src = "dg_ch2_ref"
        results["ch2_reference_source"] = ch2_src
        print(f"\n=== T6 TRUE SINGLE-SOURCE CMRR ({pair}, ref={ch2_src}, Vin_cm=3.0 Vpp, BWL=20M) ===")

        freqs = [100, 113, 300, 317, 1000, 3000, 10000, 30000, 100000, 200000, 300000, 500000, 1000000]
        if ctx.quick:
            freqs = [100, 1000, 10000, 100000, 300000, 500000, 1000000]
        key_shots = {100, 10000, 500000}

        for f0 in freqs:
            dg.set_freq(f0, ch=1, wait=0.14)
            if use_dg_ch2:
                dg.set_freq(f0, ch=2, wait=0.14)
            tdiv = pick_tdiv(f0, target_cycles=6.0, tmin=1e-7, tmax=5e-3)
            sc.set_timebase(tdiv)
            sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="20M", scale=1.0, offs=0.0)
            sc.setup_trigger(source="CHAN2", slope="POS", level=0.0, sweep="NORM")

            sc.set_acq("NORM")
            vscale = sc.auto_range_channel(1, init_scale=0.02, tdiv=tdiv, offs=0.0, vmin=0.002, vmax=1.0, max_iters=4)

            n_shots = 2 if ctx.quick else 4
            norm_amps, norm_dphs, refs, dcs = [], [], [], []
            for _ in range(n_shots):
                sc.run_and_stop(tdiv, settle=max(0.20, min(0.60, 15.0 * tdiv)))
                x1, v1 = sc.grab_channel(1)
                x2, v2 = sc.grab_channel(2)
                a1, ph1, dc1, _ = fit_single_tone(x1, v1, f0)
                a2, ph2, _, _ = fit_single_tone(x2, v2, f0)
                norm_amps.append(a1)
                norm_dphs.append(wrap_deg(ph1 - ph2))
                refs.append(a2)
                dcs.append(dc1 * 1000.0)

            # 32x AVER capture + freeze for clean screenshot at every frequency
            sc.set_acq("AVER", avg_count=32)
            sc.run_and_stop(tdiv, settle=max(1.0, min(3.5, 45.0 * 12.0 * tdiv)))
            xa, va = sc.grab_channel(1)
            xb, vb = sc.grab_channel(2)
            a1_avg, ph1_avg, _, res_rms = fit_single_tone(xa, va, f0)
            a2_avg, ph2_avg, _, _ = fit_single_tone(xb, vb, f0)
            dph_avg = wrap_deg(ph1_avg - ph2_avg)

            coh_r = float(np.abs(np.mean(np.exp(1j * np.deg2rad(norm_dphs)))))
            ref_vpp = float(np.median(refs))
            norm_med = float(np.median(norm_amps))
            cmrr_n = 20.0 * math.log10(max(ref_vpp, 1e-6) / max(norm_med, 1e-7))
            cmrr_a = 20.0 * math.log10(max(a2_avg, 1e-6) / max(a1_avg, 1e-7))
            row = {
                "freq_hz": f0,
                "vscale_mv": round(vscale * 1000.0, 1),
                "ref_ch2_vpp": round(ref_vpp, 4),
                "resid_norm_mvpp": round(norm_med * 1000.0, 4),
                "resid_avg32_mvpp": round(a1_avg * 1000.0, 4),
                "cmrr_norm_db": round(cmrr_n, 2),
                "cmrr_avg32_db": round(cmrr_a, 2),
                "phase_coh_r": round(coh_r, 3),
                "phase_avg_deg": round(dph_avg, 1),
                "dc_mv": round(float(np.median(dcs)), 2),
                "avg_fit_resid_mvrms": round(res_rms * 1000.0, 3),
            }
            results["sweep"].append(row)
            print(f"  f={f0:7d} Hz | Ref={ref_vpp:.3f} V | NORM={cmrr_n:6.2f} dB | AVG32={cmrr_a:6.2f} dB | CohR={coh_r:.3f}")
            ctx.take_stable_shot(
                stem=f"{tag}_{format_freq_tag(f0)}",
                label=f"{tag} 32x AVG @ {format_freq_tag(f0)} (CMRR {cmrr_a:.1f} dB)",
                tdiv=tdiv,
                mode="freeze",
                is_key=(f0 in key_shots),
            )
            sc.set_acq("NORM")

        inband = [r for r in results["sweep"] if 100 <= r["freq_hz"] <= 500_000]
        min_avg = min(inband, key=lambda x: x["cmrr_avg32_db"])
        min_norm = min(inband, key=lambda x: x["cmrr_norm_db"])
        results["summary"] = {
            "min_cmrr_norm_db": min_norm["cmrr_norm_db"],
            "min_cmrr_norm_freq_hz": min_norm["freq_hz"],
            "min_cmrr_avg32_db": min_avg["cmrr_avg32_db"],
            "min_cmrr_avg32_freq_hz": min_avg["freq_hz"],
        }
        results["checks"].append(
            {
                "name": f"T6 CMRR ({pair}, 100 Hz-500 kHz AVG32)",
                "measured": f"{min_avg['cmrr_avg32_db']:.2f} dB @ {format_freq_tag(min_avg['freq_hz'])}",
                "spec": ">= 60.0 dB",
                "pass": min_avg["cmrr_avg32_db"] >= 60.0,
            }
        )
        svg_name = render_logx_svg(
            ctx.plots_dir / f"{tag}_cmrr.svg",
            title=f"T6 True Single-Source CMRR ({pair})",
            y_label="CMRR (dB)",
            series=[
                {"label": "32x AVG", "color": "#2563eb", "points": [(r["freq_hz"], r["cmrr_avg32_db"]) for r in results["sweep"]]},
                {"label": "NORM (median)", "color": "#0ea5e9", "dash": "4,3", "points": [(r["freq_hz"], r["cmrr_norm_db"]) for r in results["sweep"]]},
            ],
            hlines=[(60.0, "Spec 60 dB", "#dc2626")],
            vlines=[(500_000.0, "500 kHz", "#16a34a")],
        )
        ctx.register_plot(svg_name, f"T6 CMRR ({pair})")
        dg.all_off()
        return results

    # mode == "sumdiff"
    sign_map = {
        "A1_MINUS_B2": (+1, -1),
        "A1_MINUS_B1": (+1, -1),
        "A2_MINUS_B1": (+1, -1),
        "A2_MINUS_B2": (+1, -1),
        "A1_PLUS_A2": (+1, +1),
        "B1_PLUS_B2": (-1, -1),
    }
    s1, s2 = sign_map.get(pair, (+1, -1))
    tag = f"T6_sumdiff_{pair}"
    ctx.set_mock_dut(kind="t6_sumdiff", s1=s1, s2=s2)
    results = {
        "test_id": tag,
        "meta": ctx.make_meta(tag),
        "module": "T6",
        "mode": "sumdiff",
        "pair": pair,
        "formula": f"({s1:+d})*CH1 + ({s2:+d})*CH2",
        "dc_algebra": [],
        "dc_ac_superposition": [],
        "two_tone": {},
        "checks": [],
        "screenshots": ctx.screenshots,
        "plots": ctx.plots,
    }
    sc.prepare_clean_display(["VPP,CHAN1", "VAVG,CHAN1", "VMAX,CHAN1", "VMIN,CHAN1"])
    sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="20M", scale=1.0, offs=0.0)
    sc.setup_channel(2, disp=False)
    sc.set_acq("NORM")
    sc.setup_trigger(source="CHAN1", slope="POS", level=0.0, sweep="AUTO")
    sc.set_timebase(2e-4)

    print(f"\n=== 1. {tag} DC ALGEBRA ({results['formula']}) ===")
    dc_cases = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, -1.0), (-1.0, 1.0), (-1.0, -1.0)]
    raw_dc = []
    for v1, v2 in dc_cases:
        dg.apply_dc(v1, ch=1)
        dg.apply_dc(v2, ch=2)
        dg.set_output(1, True)
        dg.set_output(2, True)
        sc.run_and_stop(2e-4, settle=0.30, force_trigger=True)
        _, y = sc.grab_channel(1)
        raw_dc.append((v1, v2, float(y.mean())))
    z0 = raw_dc[0][2]
    max_err_mv = 0.0
    for v1, v2, ym in raw_dc:
        ideal = s1 * v1 + s2 * v2
        meas = ym - z0
        err_mv = (meas - ideal) * 1000.0
        max_err_mv = max(max_err_mv, abs(err_mv))
        results["dc_algebra"].append({"ch1_v": v1, "ch2_v": v2, "ideal_v": ideal, "meas_cal_v": round(meas, 4), "err_mv": round(err_mv, 2)})
        print(f"  ({v1:+.1f}, {v2:+.1f}) -> ideal {ideal:+.2f} V, meas {meas:+.4f} V (err {err_mv:+.1f} mV)")
    results["checks"].append({"name": f"T6 {pair} DC algebra (scope 1V/div)", "measured": f"max err {max_err_mv:.1f} mV", "spec": "<= 80 mV (8-bit 1V/div)", "pass": max_err_mv <= 80.0})

    sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="20M", scale=0.5, offs=0.0)
    sc.set_timebase(5e-5)
    dg.apply_dc(1.0, ch=1)
    dg.apply_wave("SIN", 10000.0, 1.0, 0.0, ch=2)
    dg.set_output(1, True)
    dg.set_output(2, True)
    sc.run_and_stop(5e-5, settle=0.40, force_trigger=True)
    x1, y1 = sc.grab_channel(1)
    m = fit_multitone(x1, y1, [10000, 20000, 30000])
    results["dc_ac_superposition"].append({"ideal_dc_v": float(s1), "meas_dc_v": round(m["dc_v"] - z0, 4), "ac_10k_vpp": round(m["10000"], 4)})
    ctx.take_stable_shot(f"{tag}_dc_ac_superpos", f"{tag} +1V DC + 10kHz AC superposition", tdiv=5e-5, mode="aver", trig_source="CHAN1", trig_level=float(m["dc_v"]), is_key=True)

    dg.apply_wave("SIN", 10000.0, 1.0, 0.0, ch=1)
    dg.apply_wave("SIN", 23000.0, 1.0, 0.0, ch=2)
    sc.set_timebase(2e-4)
    sc.run_and_stop(2e-4, settle=0.50)
    x1, y1 = sc.grab_channel(1)
    m2 = fit_multitone(x1, y1, [10000, 23000, 13000, 33000, 3000, 36000])
    ref_a = 0.5 * (m2["10000"] + m2["23000"])
    imd2 = 20.0 * math.log10(max(m2["13000"], m2["33000"], 1e-7) / max(ref_a, 1e-7))
    imd3 = 20.0 * math.log10(max(m2["3000"], m2["36000"], 1e-7) / max(ref_a, 1e-7))
    results["two_tone"] = {"f1_10k_vpp": round(m2["10000"], 4), "f2_23k_vpp": round(m2["23000"], 4), "imd2_dbc": round(imd2, 1), "imd3_dbc": round(imd3, 1)}
    print(f"  Two-tone 10+23 kHz: f1={m2['10000']:.4f} Vpp, f2={m2['23000']:.4f} Vpp, IMD2={imd2:+.1f} dBc, IMD3={imd3:+.1f} dBc")
    ctx.take_stable_shot(f"{tag}_twotone_10k_23k", f"{tag} two-tone 10 kHz + 23 kHz", tdiv=2e-4, mode="freeze", is_key=True)
    dg.all_off()
    return results


# ============================================================================
# T7: Two-Stage Constant-Amplitude All-Pass Phase Shifter (V2 Scheme 2B)
# ============================================================================

T7_BANDS: Dict[str, Dict[str, Any]] = {
    "low": {
        "cap_f": 22e-9,
        "jumper": "JP703=1-2, JP704=1-2 (22 nF)",
        "sweep_freqs": [100, 200, 300, 500, 700, 1000, 1500, 2000, 3000, 5000, 7000, 10000, 20000],
        "pot_freq_hz": 1000.0,
        "mock_r_pot": 7200.0,
    },
    "mid": {
        "cap_f": 1e-9,
        "jumper": "JP703=3-4, JP704=3-4 (1 nF)",
        "sweep_freqs": [1000, 2000, 5000, 10000, 15000, 20000, 30000, 50000, 70000, 100000, 150000, 200000, 300000],
        "pot_freq_hz": 20000.0,
        "mock_r_pot": 8000.0,
    },
    "high": {
        "cap_f": 100e-12,
        "jumper": "JP703=5-6, JP704=5-6 (100 pF)",
        "sweep_freqs": [10000, 20000, 50000, 100000, 150000, 200000, 300000, 500000, 700000, 1000000, 1500000],
        "pot_freq_hz": 200000.0,
        "mock_r_pot": 8000.0,
    },
}


def wiring_guide_t7(band: str, out_tap: str) -> str:
    binfo = T7_BANDS[band]
    out_label = "J703.4 (S2, 2-stage)" if out_tap == "s2" else "J703.3 (Q1, 1-stage)"
    return (
        f"  - Power:   J701 (1=+5V, 2=0V, 3=-5V)\n"
        f"  - Jumpers: {binfo['jumper']}\n"
        f"  - Input:   J702 (1=IN top, 2=0V bottom) <- DG1022U CH1 (High-Z, DG CH2 OFF!)\n"
        f"  - Outputs: J703 (left->right: 4=S2, 3=Q1, 2=0V, 1=I) -> CH2=J703.1 (I), CH1={out_label}, GND=J703.2\n"
    )


def run_t7(
    ctx: BenchContext,
    band: str = "mid",
    mode: str = "sweep",
    out_tap: str = "s2",
    pot_freq_hz: Optional[float] = None,
    vin_vpp: float = 1.0,
    probe: float = 1.0,
) -> Dict[str, Any]:
    band = band.lower()
    mode = mode.lower()
    out_tap = out_tap.lower()
    binfo = T7_BANDS[band]
    stages = 2 if out_tap == "s2" else 1
    tag = f"T7_{band.upper()}_{out_tap.upper()}"
    ctx.set_mock_dut(kind="t7", r_pot=binfo["mock_r_pot"], c_band=binfo["cap_f"], stages=stages)

    dg, sc = ctx.dg, ctx.sc
    dg.all_off()
    dg.set_load_inf(1)
    dg.set_output(2, False)

    results: Dict[str, Any] = {
        "test_id": tag,
        "meta": ctx.make_meta(tag),
        "module": "T7",
        "band": band,
        "mode": mode,
        "out_tap": out_tap,
        "vin_vpp": vin_vpp,
        "sweep": [],
        "pot_points": [],
        "summary": {},
        "checks": [],
        "screenshots": ctx.screenshots,
        "plots": ctx.plots,
    }

    bwl = "20M" if band == "low" else "OFF"
    sc.prepare_clean_display(["FREQ,CHAN2", "VPP,CHAN2", "VPP,CHAN1", "RPH,CHAN1,CHAN2"])
    sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl=bwl, scale=pick_vscale(vin_vpp), offs=0.0)
    sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl=bwl, scale=pick_vscale(vin_vpp), offs=0.0)
    sc.set_acq("NORM")
    sc.setup_trigger(source="CHAN2", slope="POS", level=0.0, sweep="AUTO")

    def _measure_t7_point(f0: float) -> tuple[Dict[str, Any], float]:
        dg.set_freq(f0, ch=1, wait=0.14)
        tdiv = pick_tdiv(f0, target_cycles=4.0, tmin=5e-8, tmax=5e-3)
        vsc = pick_vscale(vin_vpp, target_divs=4.5)
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl=bwl, scale=vsc, offs=0.0)
        sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl=bwl, scale=vsc, offs=0.0)
        sc.set_timebase(tdiv)
        sc.run_and_stop(tdiv)
        x1, v1 = sc.grab_channel(1)
        x2, v2 = sc.grab_channel(2)
        fit1 = fit_sine_harmonics(x1, v1, f0)
        a2, ph2, _, _ = fit_single_tone(x2, v2, f0)
        if a2 < 0.25 * vin_vpp:
            raise RuntimeError(f"T7 CH2 reference (OUT_I) missing ({a2:.4f} Vpp). Connect Scope CH2 to J703.1 (OUT_I)!")
        ratio = fit1["vpp_f1"] / max(a2, 1e-6)
        gdb = 20.0 * math.log10(max(ratio, 1e-6))
        dph = wrap_deg(fit1["phase_deg"] - ph2)
        return (
            {
                "freq_hz": f0,
                "ref_i_vpp": round(a2, 5),
                "out_vpp": fit1["vpp_f1"],
                "gain_ratio": round(ratio, 5),
                "gain_db": round(gdb, 4),
                "phase_wrapped_deg": round(dph, 2),
                "hd2_db": fit1["hd2_db"],
                "hd3_db": fit1["hd3_db"],
                "dc_mv": fit1["dc_mv"],
            },
            tdiv,
        )

    if mode == "sweep":
        freqs = list(binfo["sweep_freqs"])
        if ctx.quick:
            freqs = [freqs[0], freqs[len(freqs) // 3], freqs[2 * len(freqs) // 3], freqs[-1]]
        dg.apply_wave("SIN", freqs[0], vin_vpp, 0.0, ch=1)
        dg.set_output(1, True)

        print(f"\n=== T7 ALL-PASS FREQUENCY SWEEP (band={band.upper()}, CH1={out_tap.upper()} vs CH2=I, Vin={vin_vpp:.2f} Vpp) ===")
        print(f"{'Freq(Hz)':>10s} | {'I_CH2(V)':>8s} | {'Out_CH1':>8s} | {'Gain_dB':>8s} | {'Phase(deg)':>10s} | {'HD2/HD3':>11s}")
        print("-" * 70)
        for idx, f0 in enumerate(freqs):
            row, tdiv = _measure_t7_point(f0)
            results["sweep"].append(row)
            print(f"{f0:10.0f} | {row['ref_i_vpp']:8.4f} | {row['out_vpp']:8.4f} | {row['gain_db']:+8.4f} | {row['phase_wrapped_deg']:+10.2f} | {row['hd2_db']:+5.1f}/{row['hd3_db']:+5.1f}")
            is_key = idx in (0, len(freqs) // 3, 2 * len(freqs) // 3, len(freqs) - 1)
            ctx.take_stable_shot(
                stem=f"{tag}_{format_freq_tag(f0)}",
                label=f"{tag} @ {format_freq_tag(f0)} (Gain {row['gain_db']:+.3f} dB, Ph {row['phase_wrapped_deg']:+.1f} deg)",
                tdiv=tdiv,
                mode="aver",
                trig_source="CHAN2",
                trig_level=0.0,
                is_key=is_key,
            )

        unwrapped = unwrap_negative_phase_deg([r["phase_wrapped_deg"] for r in results["sweep"]])
        for r, uph in zip(results["sweep"], unwrapped):
            r["phase_unwrapped_deg"] = round(uph, 2)

        gains = [r["gain_db"] for r in results["sweep"]]
        amp_span = max(gains) - min(gains)
        ph_span = max(unwrapped) - min(unwrapped)
        results["summary"] = {
            "gain_span_db": round(amp_span, 4),
            "gain_min_db": round(min(gains), 4),
            "gain_max_db": round(max(gains), 4),
            "phase_min_deg": round(min(unwrapped), 2),
            "phase_max_deg": round(max(unwrapped), 2),
            "phase_span_deg": round(ph_span, 2),
        }
        print(f"\n--> T7 ({band.upper()}) gain variation = {amp_span:.4f} dB | phase range = {min(unwrapped):.1f} .. {max(unwrapped):.1f} deg (span {ph_span:.1f} deg)")
        results["checks"].append({"name": f"T7 ({band.upper()}) amplitude flatness", "measured": f"{amp_span:.4f} dB", "spec": "< 0.05 dB", "pass": amp_span < 0.05})
        results["checks"].append({"name": f"T7 ({band.upper()}) phase coverage", "measured": f"{min(unwrapped):.1f} to {max(unwrapped):.1f} deg", "spec": "covers 0 to -180 deg", "pass": min(unwrapped) <= -180.0})

        g_svg = render_logx_svg(
            ctx.plots_dir / f"{tag}_gain.svg",
            title=f"T7 ({band.upper()} / {out_tap.upper()}) Constant-Amplitude Flatness",
            y_label="Gain |OUT/I| (dB)",
            series=[{"label": f"|{out_tap.upper()}/I|", "color": "#2563eb", "points": [(r["freq_hz"], r["gain_db"]) for r in results["sweep"]]}],
            hlines=[(0.05, "+0.05 dB", "#dc2626"), (-0.05, "-0.05 dB", "#dc2626")],
        )
        p_svg = render_logx_svg(
            ctx.plots_dir / f"{tag}_phase.svg",
            title=f"T7 ({band.upper()} / {out_tap.upper()}) All-Pass Phase Response",
            y_label="Phase (deg)",
            series=[{"label": f"Phase ({out_tap.upper()}-I)", "color": "#7c3aed", "points": [(r["freq_hz"], r["phase_unwrapped_deg"]) for r in results["sweep"]]}],
            hlines=[(-90.0, "-90 deg", "#64748b"), (-180.0, "-180 deg", "#dc2626")],
        )
        ctx.register_plot(g_svg, f"T7 {band.upper()} Gain Flatness")
        ctx.register_plot(p_svg, f"T7 {band.upper()} Phase Shift")

    else:
        f_fixed = float(pot_freq_hz if pot_freq_hz else binfo["pot_freq_hz"])
        dg.apply_wave("SIN", f_fixed, vin_vpp, 0.0, ch=1)
        dg.set_output(1, True)
        print(f"\n=== T7 SINGLE-FREQ CAPTURE (band={band.upper()}, f={format_freq_tag(f_fixed)}, CH1={out_tap.upper()} vs CH2=I) ===")
        row, tdiv = _measure_t7_point(f_fixed)
        results["pot_points"].append(row)
        print(f"  f={format_freq_tag(f_fixed)}: I={row['ref_i_vpp']:.4f} Vpp, {out_tap.upper()}={row['out_vpp']:.4f} Vpp, Gain={row['gain_db']:+.4f} dB, Phase={row['phase_wrapped_deg']:+.2f} deg")
        ctx.take_stable_shot(
            stem=f"{tag}_{format_freq_tag(f_fixed)}",
            label=f"{tag} @ {format_freq_tag(f_fixed)} (Gain {row['gain_db']:+.3f} dB, Ph {row['phase_wrapped_deg']:+.1f} deg)",
            tdiv=tdiv,
            mode="aver",
            trig_source="CHAN2",
            trig_level=0.0,
            is_key=True,
        )
        results["summary"] = {"freq_hz": f_fixed, "gain_db": row["gain_db"], "phase_deg": row["phase_wrapped_deg"]}
        results["checks"].append({"name": f"T7 ({band.upper()}) point unity amplitude", "measured": f"{row['gain_db']:+.4f} dB", "spec": "|gain| < 0.05 dB", "pass": abs(row["gain_db"]) < 0.05})

    dg.all_off()
    return results


# ============================================================================
# T8: Integrator / Differentiator + Ultra-Fast Hysteresis Comparator + MCU
# ============================================================================

def wiring_guide_t8(mode: str) -> str:
    base = "  - Power: J801 (1=+5V, 2=0V, 3=-5V)\n"
    if mode in ("int", "diff"):
        return base + "  - Input: J802 (1=AIN top, 2=0V) <- DG1022U CH1 (tap -> DS1104Z CH2); Output: J803 (1=OUT left, 2=0V) -> DS1104Z CH1\n  - Keep JP801 (RST) open during sweep.\n"
    if mode in ("cmp-bip", "cmp-uni"):
        sw = "JP802=1-3&2-4 (BIP)" if mode == "cmp-bip" else "JP802=3-5 only (UNI)"
        return base + f"  - Mode:  {sw}\n  - Input: J804 (1=CIN top, 2=0V) <- DG1022U CH1 AND tap DS1104Z CH2 directly onto CIN!\n  - Out:   J805.1 (LOC) -> DS1104Z CH1\n"
    if mode == "mcu-freq":
        return base + "  - MCU:   J805.2=GND, J805.3=MCU->PA8, J805.4=3V3->3V3; J804 (CIN) <- DG1022U CH1\n"
    return base + "  - MCU:   JP802=3-5 (UNI); J805.2=GND, J805.3=MCU->PA8, J805.4=3V3->3V3; STM32 PA4(J5.D1) -> J804.1 (CIN)\n"


def run_t8(
    ctx: BenchContext,
    mode: str = "int",
    probe: float = 1.0,
) -> Dict[str, Any]:
    mode = mode.lower()
    dg, sc, mcu = ctx.dg, ctx.sc, ctx.mcu
    dg.all_off()
    dg.set_load_inf(1)
    dg.set_load_inf(2)

    if mode in ("int", "diff"):
        is_int = (mode == "int")
        tag = "T8_INT" if is_int else "T8_DIFF"
        ctx.set_mock_dut(kind="t8_int" if is_int else "t8_diff")
        results: Dict[str, Any] = {
            "test_id": tag,
            "meta": ctx.make_meta(tag),
            "module": "T8",
            "mode": mode,
            "ch2_reference_source": None,
            "static": {},
            "dc_gain": [],
            "ac_sweep": [],
            "waveform_test": [],
            "checks": [],
            "screenshots": ctx.screenshots,
            "plots": ctx.plots,
        }

        sc.prepare_clean_display(["FREQ,CHAN1", "VPP,CHAN1", "VPP,CHAN2", "VAVG,CHAN1"])
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="OFF", scale=0.02, offs=0.0)
        sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="OFF", scale=0.5, offs=0.0)
        sc.set_acq("NORM")
        sc.setup_trigger(source="CHAN1", slope="POS", level=0.0, sweep="AUTO")
        sc.set_timebase(2e-7)
        sc.run_and_stop(2e-7, settle=0.40, force_trigger=True)
        _, v0 = sc.grab_channel(1)
        vrms0 = float(np.sqrt(np.mean((v0 - v0.mean()) ** 2)) * 1000.0)
        results["static"]["20mV_200ns_vrms_mv"] = round(vrms0, 2)
        if vrms0 > 150.0:
            raise RuntimeError(f"SAFETY ABORT: {tag} oscillating with DG OFF (Vrms={vrms0:.1f} mV)")

        dg.apply_wave("SIN", 10000.0, 1.0, 0.0, ch=1)
        dg.set_output(1, True)
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="20M", scale=0.5, offs=0.0)
        sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="20M", scale=0.5, offs=0.0)
        sc.set_timebase(5e-5)
        sc.run_and_stop(5e-5, settle=0.40)
        x2p, v2p = sc.grab_channel(2)
        a2p, _, _, _ = fit_single_tone(x2p, v2p, 10000.0)
        use_dg_ch2 = False
        if a2p > 0.5:
            ch2_src = "board_j802_in"
        else:
            dg.apply_wave("SIN", 10000.0, 1.0, 0.0, ch=2)
            dg.set_output(2, True)
            sc.run_and_stop(5e-5, settle=0.40)
            x2p, v2p = sc.grab_channel(2)
            a2p2, _, _, _ = fit_single_tone(x2p, v2p, 10000.0)
            if a2p2 > 0.5:
                use_dg_ch2 = True
                ch2_src = "dg_ch2_ref"
            else:
                ch2_src = "none_nominal"
                dg.set_output(2, False)
        results["ch2_reference_source"] = ch2_src

        if is_int:
            print("\n=== 1. T8 INTEGRATOR DC GAIN (-10.0x) ===")
            sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="20M", scale=1.0, offs=0.0)
            sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="20M", scale=0.1, offs=0.0)
            sc.set_timebase(2e-4)
            raw_dc = []
            for vdc in [0.0, 0.10, -0.10, 0.20, -0.20, 0.25, -0.25]:
                dg.apply_dc(vdc, ch=1)
                if use_dg_ch2:
                    dg.apply_dc(vdc, ch=2)
                dg.set_output(1, True)
                if use_dg_ch2:
                    dg.set_output(2, True)
                sc.run_and_stop(2e-4, settle=0.30, force_trigger=True)
                _, y1 = sc.grab_channel(1)
                _, y2 = sc.grab_channel(2)
                raw_dc.append((vdc, float(y2.mean()), float(y1.mean())))
            z2, z1 = raw_dc[0][1], raw_dc[0][2]
            gains = []
            for vdc, m2, m1 in raw_dc:
                dvin = (m2 - z2) if ch2_src != "none_nominal" else vdc
                dvout = m1 - z1
                g = (dvout / dvin) if abs(dvin) > 0.05 else None
                if g is not None:
                    gains.append(g)
                results["dc_gain"].append({"set_vin_v": vdc, "d_vin_v": round(dvin, 5), "d_vout_v": round(dvout, 5), "dc_gain": round(g, 3) if g else None})
            if gains:
                med_g = float(np.median(gains))
                results["checks"].append({"name": "T8 Integrator DC gain", "measured": f"{med_g:+.3f}x", "spec": "-10.0x +/- 5%", "pass": abs(med_g - (-10.0)) <= 0.5})

        if is_int:
            ac_plan = [
                (100, 0.25), (300, 0.25), (500, 0.25), (1000, 0.30), (1592, 0.35),
                (3000, 0.50), (5000, 0.80), (10000, 1.50), (15915, 2.00),
                (30000, 3.00), (50000, 3.00), (100000, 3.00), (200000, 3.00), (500000, 3.00),
            ]
            key_shots = {1592, 15915, 100000}
        else:
            ac_plan = [
                (100, 3.0), (500, 3.0), (1000, 3.0), (3000, 2.0), (10000, 1.0),
                (15915, 0.8), (30000, 0.5), (100000, 0.3), (200000, 0.3), (500000, 0.3),
            ]
            key_shots = {1000, 15915, 100000}
        if ctx.quick:
            ac_plan = [ac_plan[0], ac_plan[len(ac_plan) // 3], ac_plan[2 * len(ac_plan) // 3], ac_plan[-1]]

        print(f"\n=== 2. {tag} AC BODE SWEEP ===")
        errs = []
        trig_src = "CHAN2" if ch2_src != "none_nominal" else "CHAN1"
        for f0, vin in ac_plan:
            h_id = integrator_ideal(f0) if is_int else differentiator_ideal(f0)
            id_db = 20.0 * math.log10(max(abs(h_id), 1e-9))
            id_ph = math.degrees(math.atan2(h_id.imag, h_id.real))
            est_out = vin * abs(h_id)
            dg.apply_wave("SIN", f0, vin, 0.0, ch=1)
            if use_dg_ch2:
                dg.apply_wave("SIN", f0, vin, 0.0, ch=2)
            dg.set_output(1, True)
            if use_dg_ch2:
                dg.set_output(2, True)
            tdiv = pick_tdiv(f0, target_cycles=5.0, tmin=2e-7, tmax=5e-3)
            sc.set_timebase(tdiv)
            sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="20M", scale=pick_vscale(vin, vmin=0.02), offs=0.0)
            sc.setup_trigger(source=trig_src, slope="POS", level=0.0, sweep="AUTO")
            sc.auto_range_channel(1, init_scale=pick_vscale(est_out, vmin=0.01), tdiv=tdiv, offs=0.0, vmin=0.01)
            sc.run_and_stop(tdiv)
            x1, v1 = sc.grab_channel(1)
            x2, v2 = sc.grab_channel(2)
            fit1 = fit_sine_harmonics(x1, v1, f0)
            a2, ph2, _, _ = fit_single_tone(x2, v2, f0)
            ref_in = a2 if ch2_src != "none_nominal" else vin
            g_db = 20.0 * math.log10(max(fit1["vpp_f1"], 1e-6) / max(ref_in, 1e-6))
            dph = round(wrap_deg(fit1["phase_deg"] - ph2), 2) if ch2_src == "board_j802_in" else None
            err_db = g_db - id_db
            if f0 <= 200_000:
                errs.append(abs(err_db))
            results["ac_sweep"].append(
                {"freq_hz": f0, "vin_ref_vpp": round(ref_in, 5), "vout_vpp": fit1["vpp_f1"], "gain_db": round(g_db, 3), "ideal_db": round(id_db, 3), "err_db": round(err_db, 3), "phase_deg": dph, "ideal_phase_deg": round(id_ph, 2)}
            )
            print(f"  f={f0:7d} Hz | Gain={g_db:+7.3f} dB (ideal {id_db:+7.3f}, err {err_db:+6.3f} dB)")
            ctx.take_stable_shot(
                stem=f"{tag}_{format_freq_tag(f0)}",
                label=f"{tag} Bode @ {format_freq_tag(f0)} ({g_db:+.2f} dB)",
                tdiv=tdiv,
                mode="aver",
                trig_source=trig_src,
                trig_level=0.0 if trig_src == "CHAN2" else float(fit1["dc_v"]),
                is_key=(f0 in key_shots),
            )

        if errs:
            max_e = max(errs)
            results["checks"].append({"name": f"{tag} Bode accuracy (<=200 kHz)", "measured": f"max err {max_e:.3f} dB", "spec": "< 0.50 dB", "pass": max_e < 0.50})

        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="OFF")
        sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="OFF")
        if is_int:
            tau = 100e-6
            for f_sq, vin_sq in [(20000, 2.0), (50000, 2.0)]:
                dg.apply_wave("SQU", f_sq, vin_sq, 0.0, ch=1)
                if use_dg_ch2:
                    dg.apply_wave("SQU", f_sq, vin_sq, 0.0, ch=2)
                dg.set_output(1, True)
                if use_dg_ch2:
                    dg.set_output(2, True)
                vpp_exact = 20.0 * (vin_sq / 2.0) * math.tanh((1.0 / (4.0 * f_sq)) / tau)
                tdiv = pick_tdiv(f_sq, target_cycles=3.0)
                sc.set_acq("AVER", avg_count=16)
                sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="OFF", scale=pick_vscale(vpp_exact, vmin=0.05), offs=0.0)
                sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="OFF", scale=0.5, offs=0.0)
                sc.setup_trigger(source=trig_src, slope="POS", level=0.0, sweep="NORM")
                sc.set_timebase(tdiv)
                sc.run_and_stop(tdiv, settle=1.0)
                x1, y1 = sc.grab_channel(1)
                vpp_m = float(y1.max() - y1.min())
                err_pct = (vpp_m - vpp_exact) / vpp_exact * 100.0
                fit_t = fit_sine_harmonics(x1, y1, f_sq)
                results["waveform_test"].append({"freq_hz": f_sq, "vpp_meas": round(vpp_m, 4), "vpp_ideal_leaky": round(vpp_exact, 4), "vpp_err_pct": round(err_pct, 2), "hd3_db": fit_t["hd3_db"]})
                print(f"  {f_sq} Hz SQ->TRI: Vpp={vpp_m:.4f} V (ideal {vpp_exact:.4f} V, {err_pct:+.2f}%), HD3={fit_t['hd3_db']:+.1f} dB")
                ctx.take_stable_shot(f"{tag}_sq2tri_{format_freq_tag(f_sq)}", f"{tag} {format_freq_tag(f_sq)} Square->Triangle (16x AVG)", tdiv=tdiv, mode="freeze", is_key=True)
                sc.set_acq("NORM")
        else:
            dg.apply_wave("RAMP", 10000.0, 2.0, 0.0, ch=1)
            dg.set_ramp_symmetry(50.0)
            dg.set_output(1, True)
            sc.set_acq("AVER", avg_count=16)
            sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="OFF", scale=0.5, offs=0.0)
            sc.set_timebase(2e-5)
            sc.run_and_stop(2e-5, settle=1.0)
            _, y1 = sc.grab_channel(1)
            results["waveform_test"].append({"freq_hz": 10000, "vpp_meas": round(float(y1.max() - y1.min()), 4)})
            ctx.take_stable_shot(f"{tag}_tri2sq_10kHz", f"{tag} 10 kHz Triangle->Square (16x AVG)", tdiv=2e-5, mode="freeze", is_key=True)
            sc.set_acq("NORM")

        svg_name = render_logx_svg(
            ctx.plots_dir / f"{tag}_bode.svg",
            title=f"{tag} AC Frequency Response",
            y_label="Gain (dB)",
            series=[
                {"label": "Measured", "color": "#2563eb", "points": [(r["freq_hz"], r["gain_db"]) for r in results["ac_sweep"]]},
                {"label": "Ideal", "color": "#94a3b8", "dash": "5,4", "points": [(r["freq_hz"], r["ideal_db"]) for r in results["ac_sweep"]]},
            ],
        )
        ctx.register_plot(svg_name, f"{tag} Bode Response")
        dg.all_off()
        return results

    if mode in ("cmp-bip", "cmp-uni"):
        is_uni = (mode == "cmp-uni")
        center_nom = 1.65 if is_uni else 0.0
        tag = "T8_CMP_UNI" if is_uni else "T8_CMP_BIP"
        ctx.set_mock_dut(kind="t8_cmp_uni" if is_uni else "t8_cmp_bip")
        results = {
            "test_id": tag,
            "meta": ctx.make_meta(tag),
            "module": "T8",
            "mode": mode,
            "dc_levels": {},
            "hysteresis": {},
            "edge_speed": {},
            "freq_toggle": [],
            "checks": [],
            "screenshots": ctx.screenshots,
            "plots": ctx.plots,
        }

        sc.prepare_clean_display(["FREQ,CHAN1", "VMAX,CHAN1", "VMIN,CHAN1", "VPP,CHAN1"])
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="20M", scale=1.0, offs=-1.5)
        sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="20M", scale=1.0, offs=-1.5 if is_uni else 0.0)
        sc.set_acq("NORM")
        sc.setup_trigger(source="CHAN1", slope="POS", level=1.65, sweep="AUTO")
        sc.set_timebase(2e-4)

        v_lo_in = 0.50 if is_uni else -0.50
        v_hi_in = 2.80 if is_uni else +0.50
        for lbl, vdc in [("cin_low_out_high", v_lo_in), ("cin_high_out_low", v_hi_in)]:
            dg.apply_dc(vdc, ch=1)
            dg.set_output(1, True)
            sc.run_and_stop(2e-4, settle=0.30, force_trigger=True)
            _, y1 = sc.grab_channel(1)
            _, y2 = sc.grab_channel(2)
            results["dc_levels"][lbl] = {"set_cin_v": vdc, "meas_cin_v": round(float(y2.mean()), 4), "meas_loc_v": round(float(y1.mean()), 4)}
        v_hi = results["dc_levels"]["cin_low_out_high"]["meas_loc_v"]
        v_lo = results["dc_levels"]["cin_high_out_low"]["meas_loc_v"]
        if (v_hi - v_lo) < 2.0:
            raise RuntimeError(f"{tag} did not toggle cleanly (Vhi={v_hi:.2f} V, Vlo={v_lo:.2f} V). Check JP802 & J805.1!")
        v_mid = 0.5 * (v_hi + v_lo)
        results["checks"].append({"name": f"{tag} logic swing & polarity", "measured": f"{v_lo:.2f} .. {v_hi:.2f} V (inverting)", "spec": "0..3.3 V inverting", "pass": True})

        dg.apply_wave("RAMP", 500.0, 0.40, center_nom, ch=1)
        dg.set_ramp_symmetry(50.0)
        dg.set_output(1, True)
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="20M", scale=1.0, offs=-1.6)
        sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl="20M", scale=0.1, offs=-center_nom)
        sc.set_timebase(5e-4)
        sc.setup_trigger(source="CHAN1", slope="NEG", level=v_mid, sweep="NORM")

        vth_ups, vth_dns = [], []
        n_shots = 3 if ctx.quick else 8
        for s_idx in range(n_shots):
            sc.run_and_stop(5e-4, settle=0.25)
            _, y1 = sc.grab_channel(1)
            _, y2 = sc.grab_channel(2)
            if s_idx == 0:
                ctx.take_stable_shot(f"{tag}_hysteresis_500Hz", f"{tag} 500 Hz triangle hysteresis", tdiv=5e-4, mode="freeze", is_key=True)
            for i in range(25, len(y1) - 25):
                if y1[i] >= v_mid and y1[i + 1] < v_mid:
                    frac = (y1[i] - v_mid) / max(y1[i] - y1[i + 1], 1e-9)
                    idx = np.arange(i - 20, i + 21)
                    p = np.polyfit(idx, y2[idx], 1)
                    if p[0] > 0:
                        vth_ups.append(float(np.polyval(p, i + frac)))
                elif y1[i] <= v_mid and y1[i + 1] > v_mid:
                    frac = (v_mid - y1[i]) / max(y1[i + 1] - y1[i], 1e-9)
                    idx = np.arange(i - 20, i + 21)
                    p = np.polyfit(idx, y2[idx], 1)
                    if p[0] < 0:
                        vth_dns.append(float(np.polyval(p, i + frac)))
        if vth_ups and vth_dns:
            up_m, dn_m = float(np.median(vth_ups)), float(np.median(vth_dns))
            half_w = 0.5 * (up_m - dn_m) * 1000.0
            ctr = 0.5 * (up_m + dn_m)
            results["hysteresis"] = {"vth_up_v": round(up_m, 5), "vth_dn_v": round(dn_m, 5), "center_v": round(ctr, 5), "half_width_mv": round(half_w, 2)}
            print(f"  Hysteresis: Vth_up={up_m:+.4f} V, Vth_dn={dn_m:+.4f} V, Center={ctr:+.4f} V, Half-width={half_w:.2f} mV")
            results["checks"].append({"name": f"{tag} hysteresis half-width", "measured": f"{half_w:.2f} mV", "spec": "15 - 45 mV (nom ~33 mV)", "pass": 15.0 <= half_w <= 45.0})

        dg.apply_wave("SIN", 100000.0, 1.0, center_nom, ch=1)
        dg.set_output(1, True)
        sc.set_acq("AVER", avg_count=8)
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl="OFF", scale=1.0, offs=-1.6)
        sc.set_timebase(2e-8, offs=0.0)
        for slope, lbl in [("POS", "rise_10_90_ns"), ("NEG", "fall_90_10_ns")]:
            sc.setup_trigger(source="CHAN1", slope=slope, level=v_mid, sweep="NORM")
            sc.run_and_stop(2e-8, settle=0.85)
            x1, y1 = sc.grab_channel(1)
            lo, hi = float(np.percentile(y1, 5)), float(np.percentile(y1, 95))
            span = max(hi - lo, 1e-6)
            if slope == "POS":
                dt_ns = abs(int(np.argmax(y1 >= lo + 0.9 * span)) - int(np.argmax(y1 >= lo + 0.1 * span))) * x1 * 1e9
            else:
                dt_ns = abs(int(np.argmax(y1 <= lo + 0.1 * span)) - int(np.argmax(y1 <= lo + 0.9 * span))) * x1 * 1e9
            results["edge_speed"][lbl] = round(dt_ns, 1)
            ctx.take_stable_shot(f"{tag}_edge_{slope.lower()}", f"{tag} 100 kHz {lbl} ({dt_ns:.1f} ns)", tdiv=2e-8, mode="freeze", is_key=True)
        sc.set_acq("NORM")

        t_freqs = [10000, 100000, 500000, 1000000, 2000000, 5000000, 10000000]
        if ctx.quick:
            t_freqs = [10000, 100000, 1000000, 10000000]
        for f0 in t_freqs:
            dg.set_freq(f0, ch=1, wait=0.14)
            tdiv = pick_tdiv(f0, target_cycles=5.0, tmin=2e-8, tmax=5e-4)
            sc.set_timebase(tdiv)
            sc.setup_trigger(source="CHAN1", slope="POS", level=v_mid, sweep="NORM")
            sc.run_and_stop(tdiv, settle=0.35)
            x1, y1 = sc.grab_channel(1)
            vpp = float(y1.max() - y1.min())
            duty = float(np.mean(y1 > v_mid) * 100.0)
            crossings = [
                (i + (v_mid - y1[i]) / max(y1[i + 1] - y1[i], 1e-9)) * x1
                for i in range(len(y1) - 1)
                if y1[i] <= v_mid and y1[i + 1] > v_mid
            ]
            f_meas = (len(crossings) - 1) / (crossings[-1] - crossings[0]) if len(crossings) >= 2 else 0.0
            results["freq_toggle"].append({"set_freq_hz": f0, "meas_freq_hz": round(f_meas, 1), "vpp_v": round(vpp, 3), "duty_pct": round(duty, 2)})
            print(f"  Toggle {f0:8d} Hz -> meas={f_meas:9.1f} Hz, Vpp={vpp:.2f} V, Duty={duty:.1f}%")
            ctx.take_stable_shot(
                stem=f"{tag}_toggle_{format_freq_tag(f0)}",
                label=f"{tag} toggle @ {format_freq_tag(f0)} (Vpp {vpp:.2f} V)",
                tdiv=tdiv,
                mode="aver",
                trig_source="CHAN1",
                trig_level=v_mid,
                is_key=(f0 in (100000, 1000000, 10000000)),
            )

        r10m = results["freq_toggle"][-1]
        results["checks"].append({"name": f"{tag} 10 MHz full-swing toggle", "measured": f"{r10m['vpp_v']:.2f} Vpp", "spec": ">= 2.8 Vpp", "pass": r10m["vpp_v"] >= 2.8})
        dg.all_off()
        return results

    if mcu is None:
        raise RuntimeError(f"T8 mode '{mode}' requires STM32 serial (--mcu / --com COMx).")

    if mode == "mcu-freq":
        tag = "T8_MCU_FREQ"
        results = {"test_id": tag, "meta": ctx.make_meta(tag), "module": "T8", "mode": mode, "vref": "", "freq_sweep": [], "duty_sweep": [], "checks": [], "screenshots": ctx.screenshots, "plots": ctx.plots}
        results["vref"] = mcu.send_cmd("v", 0.8)
        dg.apply_wave("SIN", 100.0, 1.0, 1.65, ch=1)
        dg.set_output(1, True)
        for f0 in [100, 1000, 10000, 100000, 1000000, 5000000]:
            dg.set_freq(f0, ch=1, wait=0.18)
            rep = mcu.send_cmd("t", 1.2)
            results["freq_sweep"].append({"set_freq_hz": f0, "raw_reply": rep})
            print(f"  PA8 {f0:8d} Hz -> {rep}")
        dg.apply_wave("SQU", 10000.0, 2.0, 1.65, ch=1)
        for dcyc in (20, 50, 80):
            dg.set_square_duty(dcyc, ch=1)
            rep = mcu.send_cmd("t", 1.0)
            results["duty_sweep"].append({"set_in_duty_pct": dcyc, "expected_mcu_duty_pct": 100 - dcyc, "raw_reply": rep})
            print(f"  PA8 duty {dcyc}% -> {rep}")
        dg.all_off()
        return results

    tag = "T8_MCU_HYST"
    results = {"test_id": tag, "meta": ctx.make_meta(tag), "module": "T8", "mode": mode, "vref": "", "scans": [], "checks": [], "screenshots": ctx.screenshots, "plots": ctx.plots}
    results["vref"] = mcu.send_cmd("v", 0.8)
    for i in range(1, 4):
        rep = mcu.send_cmd("y", 3.0)
        results["scans"].append({"run": i, "raw_reply": rep})
        print(f"  Run {i}: {rep}")
    return results
