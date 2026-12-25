"""Automated bench sweep & per-frequency stable screenshot routines for T1-T4 (V2 combined board)."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np

from bench_ctx import BenchContext
from report import render_logx_svg
from signal_math import (
    compute_fft_peaks,
    compute_step_metrics,
    filter_4th_db,
    filter_4th_mag,
    fit_sine_harmonics,
    fit_single_tone,
    format_freq_tag,
    interpolate_cutoff_hz,
    pick_tdiv,
    pick_vscale,
    wrap_deg,
)

T1_T4_SPECS: Dict[str, Dict[str, Any]] = {
    "t1": {
        "name": "T1 (10 kHz 4th-order LPF)",
        "fc_hz": 10_000.0,
        "bwl": "20M",
        "step_freq_hz": 500.0,
        "step_tdiv_s": 2e-5,
        "step_tr_theo_us": 38.7,
        "mcu_fs_cmd": "1",
        "mcu_fs_hz": 100_000,
        "fine_freqs": [
            50, 100, 200, 500, 1000, 2000, 3000, 5000, 7000, 8000,
            9000, 9500, 9800, 9900, 10000, 10100, 10200, 10500, 11000,
            12000, 15000, 20000, 25000, 30000,
        ],
        "key_shot_freqs": {1000, 10000, 20000},
        "amp_freqs": [100, 1000, 5000, 10000, 20000],
        "adc_plan": [(1000, 0.2), (1000, 1.0), (1000, 2.0), (1000, 3.0), (5000, 1.0), (10000, 1.0)],
        "loopback_freq_hz": 1000.0,
    },
    "t2": {
        "name": "T2 (100 kHz 4th-order LPF)",
        "fc_hz": 100_000.0,
        "bwl": "20M",
        "step_freq_hz": 5_000.0,
        "step_tdiv_s": 2e-6,
        "step_tr_theo_us": 3.87,
        "mcu_fs_cmd": "2",
        "mcu_fs_hz": 800_000,
        "fine_freqs": [
            1000, 2000, 5000, 10000, 20000, 30000, 50000, 70000, 80000,
            90000, 95000, 98000, 99000, 100000, 101000, 102000, 105000,
            110000, 120000, 150000, 200000, 250000, 300000,
        ],
        "key_shot_freqs": {10000, 100000, 200000},
        "amp_freqs": [1000, 10000, 50000, 100000, 200000],
        "adc_plan": [(10000, 0.2), (10000, 1.0), (10000, 2.0), (10000, 3.0), (50000, 1.0), (100000, 1.0)],
        "loopback_freq_hz": 10000.0,
    },
    "t3": {
        "name": "T3 (500 kHz 4th-order LPF)",
        "fc_hz": 500_000.0,
        "bwl": "OFF",
        "step_freq_hz": 20_000.0,
        "step_tdiv_s": 5e-7,
        "step_tr_theo_us": 0.774,
        "mcu_fs_cmd": "2",
        "mcu_fs_hz": 800_000,
        "fine_freqs": [
            5000, 10000, 20000, 50000, 100000, 200000, 250000, 350000, 400000,
            450000, 480000, 490000, 500000, 510000, 520000, 550000, 600000,
            750000, 1000000, 1250000, 1500000,
        ],
        "key_shot_freqs": {50000, 500000, 1000000},
        "amp_freqs": [10000, 100000, 250000, 500000, 1000000],
        "adc_plan": [(10000, 0.2), (10000, 1.0), (10000, 2.0), (10000, 3.0), (50000, 1.0), (100000, 1.0)],
        "loopback_freq_hz": 10000.0,
    },
    "t4": {
        "name": "T4 (1 MHz 4th-order LPF)",
        "fc_hz": 1_000_000.0,
        "bwl": "OFF",
        "step_freq_hz": 50_000.0,
        "step_tdiv_s": 2e-7,
        "step_tr_theo_us": 0.387,
        "mcu_fs_cmd": "2",
        "mcu_fs_hz": 800_000,
        "fine_freqs": [
            10000, 50000, 100000, 200000, 500000, 700000, 800000, 900000,
            950000, 980000, 990000, 1000000, 1010000, 1020000, 1050000, 1100000,
            1200000, 1500000, 2000000, 2500000, 3000000,
        ],
        "key_shot_freqs": {100000, 1000000, 2000000},
        "amp_freqs": [10000, 100000, 500000, 1000000, 2000000],
        "adc_plan": [(10000, 0.2), (10000, 1.0), (10000, 2.0), (10000, 3.0), (50000, 1.0), (100000, 1.0), (200000, 1.0)],
        "loopback_freq_hz": 10000.0,
    },
}


def wiring_guide_filter(mod: str, with_mcu: bool) -> str:
    idx = mod[1]
    conn = (
        f"  - Power:  J{idx}01 (1=+5V, 2=0V, 3=-5V)\n"
        f"  - Input:  J{idx}02 (1=IN bottom, 2=GND top) <- DG1022U CH1 (High-Z); optional tap -> DS1104Z CH2\n"
        f"  - Output: J{idx}03 (1=BIP, 2=GND) -> DS1104Z CH1\n"
    )
    if with_mcu:
        conn += (
            f"  - MCU:    J{idx}03.3=ADC->PA0, .4=VDDA->3V3, .5=VREF->3V3, .6=EN->PB0, .2=GND; "
            f"PA4(J5.D1)->DS1104Z CH2 for loopback\n"
        )
    return conn


def run_filter_test(
    ctx: BenchContext,
    mod: str,
    filter_type: str = "butterworth",
    vin_vpp: float = 1.0,
    probe: float = 1.0,
    bwl_override: Optional[str] = None,
    with_amp_sweep: bool = True,
) -> Dict[str, Any]:
    """Run full frequency sweep with a stable screenshot at every frequency point, plus step & optional MCU."""
    mod = mod.lower()
    spec = T1_T4_SPECS[mod]
    fc_nom = float(spec["fc_hz"])
    bwl = bwl_override.upper() if bwl_override else str(spec["bwl"])
    tag = mod.upper()
    ctx.set_mock_dut(kind="lpf", fc=fc_nom, filter_type=filter_type)

    results: Dict[str, Any] = {
        "test_id": tag,
        "meta": ctx.make_meta(tag),
        "module": tag,
        "filter_type": filter_type,
        "fc_nom_hz": fc_nom,
        "vin_vpp": vin_vpp,
        "bwl": bwl,
        "ch2_ref_detected": False,
        "static": {},
        "fine_sweep": [],
        "summary": {},
        "amplitude_sweep": {},
        "step_response": {},
        "mcu": {},
        "checks": [],
        "screenshots": ctx.screenshots,
        "plots": ctx.plots,
    }

    dg, sc, mcu = ctx.dg, ctx.sc, ctx.mcu
    dg.all_off()
    dg.set_load_inf(1)
    dg.set_load_inf(2)

    # 1. Static check (DG OFF)
    sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl=bwl, scale=0.05, offs=0.0)
    sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl=bwl, scale=0.5, offs=0.0)
    sc.set_acq("NORM")
    sc.setup_trigger(source="CHAN1", slope="POS", level=0.0, sweep="AUTO")
    sc.set_timebase(1e-4)
    sc.run_and_stop(1e-4, settle=0.45, force_trigger=True)
    x0, v0 = sc.grab_channel(1)
    ac0 = v0 - float(np.mean(v0))
    static_scope = {
        "vavg_mv": round(float(np.mean(v0) * 1000.0), 2),
        "vpp_mv": round(float((v0.max() - v0.min()) * 1000.0), 2),
        "vrms_mv": round(float(np.sqrt(np.mean(ac0 ** 2)) * 1000.0), 2),
        "top_peaks_hz_mvpp": compute_fft_peaks(x0, v0, top_k=4),
    }
    results["static"]["scope_off"] = static_scope
    print(f"\n=== 1. {tag} STATIC CHECK (DG OFF, BWL={bwl}) ===")
    print(f"  CH1 BIP: Vavg={static_scope['vavg_mv']:+.2f} mV, Vpp={static_scope['vpp_mv']:.1f} mV, Vrms={static_scope['vrms_mv']:.2f} mV")

    adc_ok = False
    if mcu is not None:
        vref_txt = mcu.send_cmd("v", 0.6)
        mcu.send_cmd("3", 0.25)
        mcu.send_cmd("d", 0.25)
        m_off = mcu.parse_csv(mcu.send_cmd("c", 0.45))
        mcu.send_cmd("e", 0.25)
        m_on = mcu.parse_csv(mcu.send_cmd("c", 0.45))
        results["mcu"]["static"] = {"vref_txt": vref_txt, "en0": m_off, "en1": m_on}
        print(f"  MCU VREF: {vref_txt}")
        print(f"  MCU EN=0 (10 kS/s): {m_off}")
        print(f"  MCU EN=1 (10 kS/s): {m_on}")
        adc_ok = bool(m_on and 1.40 <= m_on["mean_v"] <= 1.95)
        if m_off:
            results["checks"].append(
                {
                    "name": f"{tag} OUT_ADC EN=0 leakage",
                    "measured": f"{m_off['mean_v']*1000.0:.2f} mV",
                    "spec": "<= 200 mV (10 kS/s)",
                    "pass": m_off["mean_v"] <= 0.20,
                }
            )
        results["checks"].append(
            {
                "name": f"{tag} OUT_ADC EN=1 midpoint",
                "measured": f"{m_on['mean_v']:.4f} V" if m_on else "N/A",
                "spec": "1.50 - 1.85 V (VREF/2)",
                "pass": adc_ok,
            }
        )

    # Probe whether Scope CH2 is connected to the filter input node
    probe_f = min(1000.0, fc_nom * 0.1)
    dg.apply_wave("SIN", probe_f, vin_vpp, 0.0, ch=1)
    dg.set_output(1, True)
    tdiv_p = pick_tdiv(probe_f, target_cycles=4.0)
    sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl=bwl, scale=pick_vscale(vin_vpp), offs=0.0)
    sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl=bwl, scale=pick_vscale(vin_vpp), offs=0.0)
    sc.set_timebase(tdiv_p)
    sc.run_and_stop(tdiv_p, settle=0.45)
    x2p, v2p = sc.grab_channel(2)
    a2p, _, _, _ = fit_single_tone(x2p, v2p, probe_f)
    has_ch2_ref = (0.5 * vin_vpp) <= a2p <= (1.6 * vin_vpp)
    results["ch2_ref_detected"] = has_ch2_ref
    if has_ch2_ref:
        sc.prepare_clean_display(["FREQ,CHAN1", "VPP,CHAN1", "VPP,CHAN2", "RPH,CHAN1,CHAN2", "VAVG,CHAN1"])
        print(f"  [Probe] Scope CH2 detected input reference ({a2p:.4f} Vpp) -> dual-channel trigger & relative gain/phase enabled.")
    else:
        sc.setup_channel(2, disp=False)
        sc.prepare_clean_display(["FREQ,CHAN1", "VPP,CHAN1", "VRMS,CHAN1", "VAVG,CHAN1"])
        print(f"  [Probe] Scope CH2 has no input tap ({a2p:.3f} Vpp) -> single-channel mode (nominal Vin={vin_vpp:.3f} Vpp).")

    # 2. Fine Frequency Sweep (every point auto-ranged + stable screenshot)
    freqs: List[float] = list(spec["fine_freqs"])
    if ctx.quick:
        freqs = sorted({float(freqs[0]), float(freqs[len(freqs) // 4]), float(freqs[len(freqs) // 2 - 2]), fc_nom, float(freqs[len(freqs) // 2 + 2]), fc_nom * 2.0, float(freqs[-1])})
    key_shots = set(spec["key_shot_freqs"])

    print(f"\n=== 2. {tag} FINE FREQUENCY SWEEP ({filter_type}, Vin={vin_vpp:.3f} Vpp, BWL={bwl}) ===")
    print(f"{'Freq(Hz)':>10s} | {'Ref_In(V)':>9s} | {'Out_Vpp':>8s} | {'Gain_dB':>8s} | {'Theo_dB':>8s} | {'Err_dB':>7s} | {'Ph(deg)':>8s} | {'HD2/HD3':>11s}")
    print("-" * 88)

    for f in freqs:
        dg.set_freq(f, ch=1, wait=0.14)
        est_g = filter_4th_mag(f, fc_nom, filter_type)
        est_out = max(vin_vpp * est_g, 0.020)
        tdiv = pick_tdiv(f, target_cycles=5.0, tmin=5e-8, tmax=2e-2)
        sc.set_timebase(tdiv)
        if has_ch2_ref:
            sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl=bwl, scale=pick_vscale(vin_vpp), offs=0.0)
            trig_src = "CHAN2"
        else:
            trig_src = "CHAN1"
        sc.setup_trigger(source=trig_src, slope="POS", level=0.0, sweep="AUTO")
        vs1 = sc.auto_range_channel(1, init_scale=pick_vscale(est_out, target_divs=4.5, vmin=0.005), tdiv=tdiv, offs=0.0, vmin=0.005)
        sc.run_and_stop(tdiv)

        x1, v1 = sc.grab_channel(1)
        fit1 = fit_sine_harmonics(x1, v1, f)
        ref_v = vin_vpp
        dph: Optional[float] = None
        if has_ch2_ref:
            x2, v2 = sc.grab_channel(2)
            a2, ph2, _, _ = fit_single_tone(x2, v2, f)
            if a2 > 0.2 * vin_vpp:
                ref_v = a2
                dph = round(wrap_deg(fit1["phase_deg"] - ph2), 2)

        gain_db = 20.0 * math.log10(max(fit1["vpp_f1"], 1e-6) / max(ref_v, 1e-6))
        theo_db = filter_4th_db(f, fc_nom, filter_type)
        row = {
            **fit1,
            "freq_hz": f,
            "vin_ref_vpp": round(ref_v, 5),
            "vscale": vs1,
            "tdiv": tdiv,
            "gain_db": round(gain_db, 3),
            "theo_db": round(theo_db, 3),
            "err_db": round(gain_db - theo_db, 3),
            "phase_deg": dph,
        }
        results["fine_sweep"].append(row)
        ph_s = f"{dph:+8.2f}" if dph is not None else "     ---"
        print(
            f"{f:10.0f} | {ref_v:9.4f} | {fit1['vpp_f1']:8.4f} | {gain_db:+8.3f} | "
            f"{theo_db:+8.3f} | {gain_db - theo_db:+7.3f} | {ph_s} | {fit1['hd2_db']:+5.1f}/{fit1['hd3_db']:+5.1f}"
        )

        trig_lvl = 0.0 if has_ch2_ref else float(fit1["dc_v"])
        is_key = (f in key_shots) or (abs(f - fc_nom) < 1e-3)
        ctx.take_stable_shot(
            stem=f"{tag}_{format_freq_tag(f)}",
            label=f"{tag} @ {format_freq_tag(f)} (Gain {gain_db:+.2f} dB)",
            tdiv=tdiv,
            mode="aver" if f >= 50.0 else "single",
            trig_source=trig_src,
            trig_level=trig_lvl,
            is_key=is_key,
        )

    fc_est = interpolate_cutoff_hz(results["fine_sweep"], target_db=-3.0103, descending=True)
    fc_err_pct = ((fc_est - fc_nom) / fc_nom * 100.0) if fc_est else None
    pb_pts = [r["gain_db"] for r in results["fine_sweep"] if r["freq_hz"] <= 0.5 * fc_nom]
    pb_span = (max(pb_pts) - min(pb_pts)) if pb_pts else None
    stop_2fc = next((r["gain_db"] for r in results["fine_sweep"] if abs(r["freq_hz"] - 2.0 * fc_nom) < 0.02 * fc_nom), None)
    results["summary"] = {
        "fc_est_hz": round(fc_est, 1) if fc_est else None,
        "fc_err_pct": round(fc_err_pct, 3) if fc_err_pct is not None else None,
        "passband_0_to_0p5fc_span_db": round(pb_span, 3) if pb_span is not None else None,
        "stopband_2fc_db": stop_2fc,
    }
    print(
        f"\n--> {tag} fc = {results['summary']['fc_est_hz']} Hz "
        f"({results['summary']['fc_err_pct']:+.2f}%) | 0-0.5fc span = {pb_span:.3f} dB | 2fc = {stop_2fc} dB"
        if fc_err_pct is not None and pb_span is not None
        else f"\n--> {tag} summary: {results['summary']}"
    )

    if fc_err_pct is not None:
        results["checks"].append(
            {
                "name": f"{tag} cutoff fc (-3.01 dB)",
                "measured": f"{fc_est:.1f} Hz ({fc_err_pct:+.2f}%)",
                "spec": f"{fc_nom:.0f} Hz +/- 1.5%",
                "pass": abs(fc_err_pct) <= 1.5,
            }
        )
    if pb_span is not None:
        if filter_type == "butterworth":
            results["checks"].append(
                {
                    "name": f"{tag} passband flatness (0 - 0.5 fc)",
                    "measured": f"{pb_span:.3f} dB",
                    "spec": "< 0.10 dB (Butterworth)",
                    "pass": pb_span < 0.10,
                }
            )
        else:
            results["checks"].append(
                {
                    "name": f"{tag} 0.5 fc attenuation (Bessel)",
                    "measured": f"{min(pb_pts):+.3f} dB",
                    "spec": ">= -0.80 dB (Bessel)",
                    "pass": min(pb_pts) >= -0.80,
                }
            )

    # 3. Optional Multi-Amplitude Linearity Sweep (numerical)
    if with_amp_sweep and not ctx.quick:
        print(f"\n=== 3. {tag} AMPLITUDE LINEARITY SWEEP (0.2, 0.5, 2.0, 3.0 Vpp) ===")
        for amp in (0.2, 0.5, 2.0, 3.0):
            dg.apply_wave("SIN", spec["amp_freqs"][0], amp, 0.0, ch=1)
            dg.set_output(1, True)
            rows = []
            for f in spec["amp_freqs"]:
                dg.set_freq(f, ch=1, wait=0.10)
                est_out = max(amp * filter_4th_mag(f, fc_nom, filter_type), 0.025)
                sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl=bwl, scale=pick_vscale(est_out), offs=0.0)
                tdiv = pick_tdiv(f, target_cycles=5.0, tmin=5e-8, tmax=2e-2)
                sc.set_timebase(tdiv)
                sc.run_and_stop(tdiv)
                x1, v1 = sc.grab_channel(1)
                fit1 = fit_sine_harmonics(x1, v1, f)
                gdb = 20.0 * math.log10(max(fit1["vpp_f1"], 1e-6) / amp)
                rows.append({**fit1, "freq_hz": f, "vin_vpp": amp, "gain_db": round(gdb, 3)})
            results["amplitude_sweep"][str(amp)] = rows
            print(f"  Vin={amp:.1f} Vpp @ {spec['amp_freqs'][1]} Hz -> Out={rows[1]['vpp_f1']:.4f} Vpp ({rows[1]['gain_db']:+.3f} dB), HD2/3={rows[1]['hd2_db']:+.1f}/{rows[1]['hd3_db']:+.1f} dB")

    # 4. Square-wave Step Response (8x AVG + frozen stable screenshot)
    print(f"\n=== 4. {tag} SQUARE-WAVE STEP RESPONSE ({spec['step_freq_hz']:.0f} Hz, 1.0 Vpp, 8x AVG) ===")
    dg.apply_wave("SQU", spec["step_freq_hz"], 1.0, 0.0, ch=1)
    dg.set_output(1, True)
    sc.set_acq("AVER", avg_count=8)
    sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl=bwl, scale=0.2, offs=0.0)
    sc.setup_trigger(source="CHAN1", slope="POS", level=0.0, sweep="NORM")
    sc.set_timebase(spec["step_tdiv_s"], offs=0.0)
    sc.run_and_stop(spec["step_tdiv_s"], settle=1.0)
    xs, vs = sc.grab_channel(1)
    results["step_response"] = compute_step_metrics(xs, vs)
    print(f"  Step: {results['step_response']} (theory tr ~{spec['step_tr_theo_us']} us)")
    ctx.take_stable_shot(
        stem=f"{tag}_step_{format_freq_tag(spec['step_freq_hz'])}",
        label=f"{tag} step response ({format_freq_tag(spec['step_freq_hz'])} 1 Vpp, 8x AVG)",
        tdiv=spec["step_tdiv_s"],
        mode="freeze",
        is_key=True,
    )
    sc.set_acq("NORM")

    # 5. Optional STM32 OUT_ADC + PA0->PA4 Loopback
    if mcu is not None and adc_ok:
        mcu.send_cmd(spec["mcu_fs_cmd"], 0.25)
        print(f"\n=== 5. {tag} STM32 OUT_ADC VERIFICATION ({spec['mcu_fs_hz']//1000} kS/s) ===")
        adc_rows = []
        plan = spec["adc_plan"][:3] if ctx.quick else spec["adc_plan"]
        for f_a, amp in plan:
            dg.apply_wave("SIN", f_a, amp, 0.0, ch=1)
            dg.set_output(1, True)
            ma = mcu.capture_wave_hsi_fit(f_a)
            gdb = 20.0 * math.log10(max(ma["vpp_f1"], 1e-6) / amp)
            adc_rows.append({"freq_hz": f_a, "vin_vpp": amp, "gain_db": round(gdb, 3), **ma})
            print(f"  f={f_a:6d} Hz, Vin={amp:.1f} Vpp -> ADC={ma['vpp_f1']:.4f} Vpp ({gdb:+.2f} dB), DC={ma['dc_v']:.4f} V, SINAD={ma['sinad_db']:.1f} dB, clip={ma['clip_lo']}/{ma['clip_hi']}")
        results["mcu"]["adc_checks"] = adc_rows
        any_clip = any((r["clip_lo"] > 0 or r["clip_hi"] > 0) for r in adc_rows)
        results["checks"].append(
            {
                "name": f"{tag} OUT_ADC clipping (0.2-3.0 Vpp)",
                "measured": "0/0" if not any_clip else "CLIPPED",
                "spec": "0/0 clip",
                "pass": not any_clip,
            }
        )

        f_lb = float(spec["loopback_freq_hz"])
        dg.apply_wave("SIN", f_lb, 1.0, 0.0, ch=1)
        dg.set_output(1, True)
        ctx.set_mock_dut(kind="loopback")
        lb_rep = mcu.send_cmd("l", 0.30)
        sc.setup_channel(1, disp=True, coup="DC", probe=probe, bwl=bwl, scale=0.5, offs=0.0)
        sc.setup_channel(2, disp=True, coup="DC", probe=probe, bwl=bwl, scale=0.5, offs=-1.65)
        tdiv_lb = pick_tdiv(f_lb, target_cycles=4.0)
        sc.set_timebase(tdiv_lb)
        sc.setup_trigger(source="CHAN1", slope="POS", level=0.0, sweep="AUTO")
        sc.run_and_stop(tdiv_lb, settle=0.70)
        x1, v1 = sc.grab_channel(1)
        x2, v2 = sc.grab_channel(2)
        a1, ph1, _, _ = fit_single_tone(x1, v1, f_lb)
        a2, ph2, dc2, _ = fit_single_tone(x2, v2, f_lb)
        results["mcu"]["loopback"] = {
            "reply": lb_rep,
            "freq_hz": f_lb,
            "ch1_bip_vpp": round(a1, 4),
            "ch2_pa4_vpp": round(a2, 4),
            "ch2_pa4_dc_v": round(dc2, 4),
            "gain_db": round(20.0 * math.log10(max(a2, 1e-6) / max(a1, 1e-6)), 2),
            "phase_deg": round(wrap_deg(ph2 - ph1), 1),
        }
        print(f"  Loopback CH1(BIP) vs CH2(PA4): {results['mcu']['loopback']}")
        ctx.take_stable_shot(
            stem=f"{tag}_loopback_pa0_pa4_{format_freq_tag(f_lb)}",
            label=f"{tag} STM32 PA0->PA4 loopback @ {format_freq_tag(f_lb)}",
            tdiv=tdiv_lb,
            mode="aver",
            trig_source="CHAN1",
            trig_level=0.0,
            is_key=True,
        )
        mcu.send_cmd(" ", 0.20)

    dg.all_off()

    svg_name = render_logx_svg(
        ctx.plots_dir / f"{tag}_bode.svg",
        title=f"{spec['name']} ({filter_type.title()}) Bode Magnitude",
        y_label="Gain (dB)",
        series=[
            {"label": "Measured BIP", "color": "#2563eb", "points": [(r["freq_hz"], r["gain_db"]) for r in results["fine_sweep"]]},
            {"label": f"Ideal {filter_type.title()}", "color": "#94a3b8", "dash": "5,4", "points": [(r["freq_hz"], r["theo_db"]) for r in results["fine_sweep"]]},
        ],
        hlines=[(-3.0103, "-3.01 dB", "#dc2626")],
        vlines=[(fc_nom, f"fc={format_freq_tag(fc_nom)}", "#16a34a")],
    )
    ctx.register_plot(svg_name, f"{tag} Bode Magnitude")
    return results
