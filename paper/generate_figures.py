#!/usr/bin/env python3
"""Generate publication-grade Chinese figures for the T1-T8 design paper
strictly from the latest verified ngspice .dat outputs."""

from pathlib import Path
import glob
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "paper" / "figures"
OUT_DIR.mkdir(parents=True, exist_ok=True)

# Register reliable CJK font
for font_path in [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/mnt/c/Windows/Fonts/msyh.ttc",
    "/mnt/c/Windows/Fonts/simhei.ttf",
]:
    if Path(font_path).exists():
        font_manager.fontManager.addfont(font_path)

plt.rcParams.update({
    "font.sans-serif": ["Microsoft YaHei", "Noto Sans CJK SC", "SimHei", "DejaVu Sans"],
    "axes.unicode_minus": False,
    "figure.dpi": 220,
    "savefig.dpi": 220,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "grid.alpha": 0.25,
    "grid.linestyle": "--",
    "font.size": 9.5,
    "axes.titlesize": 10.5,
    "axes.labelsize": 9.5,
    "legend.fontsize": 8.2,
})


def load_dat(path: Path, skip_header: bool = False) -> np.ndarray:
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            s = line.strip()
            if not s:
                continue
            if skip_header and i == 0:
                continue
            parts = s.split()
            try:
                rows.append([float(x) for x in parts])
            except ValueError:
                continue
    return np.array(rows, dtype=float)


def plot_t1_vref_and_ac():
    before = load_dat(ROOT / "deliverables/t1-t5-update-20261117/spice/vref_psrr_before_no_C119.dat", skip_header=True)
    after = load_dat(ROOT / "deliverables/t1-t5-update-20261117/spice/vref_psrr_after_C119_10nF.dat", skip_header=True)
    t1ac = load_dat(ROOT / "deliverables/t1-t5-update-20261117/spice/T1_BW_ac_updated.dat", skip_header=True)

    f_b = before[:, 0]
    mag_b = 20.0 * np.log10(np.hypot(before[:, 3], before[:, 4]) + 1e-18)
    f_a = after[:, 0]
    mag_a = 20.0 * np.log10(np.hypot(after[:, 3], after[:, 4]) + 1e-18)

    f_ac = t1ac[:, 0]
    bip_db = 20.0 * np.log10(np.hypot(t1ac[:, 1], t1ac[:, 2]) + 1e-18)
    adc_db = 20.0 * np.log10(np.hypot(t1ac[:, 3], t1ac[:, 4]) + 1e-18)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.5, 4.0))

    # Left: VREF -> OUT_ADC rejection
    ax1.semilogx(f_b, mag_b, color="#C84B31", lw=2.0, ls="--", label="改前（无 C119）")
    ax1.semilogx(f_a, mag_a, color="#1B6CA8", lw=2.2, label="改后（REFP 并联 C119 = 10 nF C0G）")
    ax1.axvline(1e6, color="#555555", ls=":", lw=1.1)
    idx_1m_b = int(np.argmin(np.abs(f_b - 1e6)))
    idx_1m_a = int(np.argmin(np.abs(f_a - 1e6)))
    yb, ya = mag_b[idx_1m_b], mag_a[idx_1m_a]
    ax1.scatter([1e6, 1e6], [yb, ya], color=["#C84B31", "#1B6CA8"], s=28, zorder=5)
    ax1.annotate(
        f"1 MHz 改善 {yb - ya:.2f} dB\n({yb:.2f} → {ya:.2f} dB)",
        xy=(1e6, ya), xytext=(1.2e4, -58),
        arrowprops=dict(arrowstyle="->", color="#1B6CA8", lw=1.2),
        fontsize=8.3, color="#1B6CA8",
        bbox=dict(boxstyle="round,pad=0.3", fc="#F4F8FB", ec="#1B6CA8", alpha=0.92),
    )
    ax1.set_xlim(10, 1e7)
    ax1.set_ylim(-82, 2)
    ax1.set_xlabel("频率 / Hz")
    ax1.set_ylabel("VREF → OUT_ADC 耦合增益 / dB")
    ax1.set_title("(a) T1–T4 基准节点 C119 噪声抑制对比")
    ax1.legend(loc="lower left", frameon=True)

    # Right: T1 updated dual-output AC response
    ax2.semilogx(f_ac, bip_db, color="#1B6CA8", lw=2.2, label="OUT_BIPOLAR（±1.5 V 双极输出）")
    ax2.semilogx(f_ac, adc_db, color="#E07A5F", lw=1.8, ls="--", label="OUT_ADC（OPA365 + TMUX1511）")
    ax2.axhline(-3.0, color="#666666", ls=":", lw=1.0)
    ax2.axvline(1e4, color="#666666", ls=":", lw=1.0)
    ax2.annotate("fc = 10.00 kHz (-3 dB)\n两路重合，C119 不影响通带",
                 xy=(1e4, -3.0), xytext=(120, -25),
                 arrowprops=dict(arrowstyle="->", color="#333333", lw=1.1),
                 fontsize=8.3, bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#888888", alpha=0.92))
    ax2.set_xlim(10, 2e5)
    ax2.set_ylim(-75, 3)
    ax2.set_xlabel("频率 / Hz")
    ax2.set_ylabel("幅度响应 / dB")
    ax2.set_title("(b) T1 更新后双输出幅频响应（10 kHz Butterworth）")
    ax2.legend(loc="lower left", frameon=True)

    fig.tight_layout()
    out = OUT_DIR / "fig_sim_t1_vref_psrr.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print("Saved:", out, f"(1MHz before={yb:.2f} dB, after={ya:.2f} dB)")


def plot_t6_cmrr_and_t6_t7_pdn():
    t6_dir = ROOT / "cad/t6-reroute-20261118/spice-reroute"
    # Differential gain reference from basis_0.dat (matching verify_reroute_spice.py)
    b0 = load_dat(t6_dir / "basis_0.dat", skip_header=True)
    f_b0 = b0[:, 0]
    dg_b0 = np.hypot(b0[:, 3], b0[:, 4])

    cm_files = [
        ("cm_pair_A1_B2_symmetric.dat", "对称对 A1+B2（理想电阻）", "#1B6CA8", "-", 1.0),
        ("cm_pair_A2_B1_symmetric.dat", "对称对 A2+B1（理想电阻）", "#2A9D8F", "-", 1.0),
        ("cm_pair_A1_B1_cross.dat", "交叉对 A1+B1（理想电阻）", "#E9C46A", "--", 1.0),
        ("cm_four_ch_common.dat", "四路共模（理想电阻）", "#6C5CE7", "-.", 2.0),
    ]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.8, 4.1))

    # 80 corners envelope
    corner_paths = sorted(glob.glob(str(t6_dir / "corner_*.dat")))
    c_freqs = None
    c_cmrrs = []
    for cp in corner_paths:
        arr = load_dat(Path(cp), skip_header=True)
        if c_freqs is None:
            c_freqs = arr[:, 0]
            num_c = np.interp(np.log10(c_freqs), np.log10(f_b0), dg_b0)
        mag = np.hypot(arr[:, 3], arr[:, 4])  # v(out)
        c_cmrrs.append(20.0 * np.log10(num_c / (mag + 1e-18)))
    c_mat = np.vstack(c_cmrrs)
    c_min = np.min(c_mat, axis=0)
    c_max = np.max(c_mat, axis=0)

    mask_c = c_freqs <= 5e5
    ax1.fill_between(c_freqs[mask_c], c_min[mask_c], c_max[mask_c],
                     color="#E76F51", alpha=0.22, label="80 角点包络（含电阻/寄生/源阻失配）")
    ax1.semilogx(c_freqs[mask_c], c_min[mask_c], color="#C84B31", lw=2.0, label=f"80 角点最坏下界（最低 {c_min[mask_c].min():.2f} dB）")

    for fname, lbl, col, ls, mult in cm_files:
        arr = load_dat(t6_dir / fname, skip_header=True)
        f = arr[:, 0]
        m = f <= 5e5
        num = mult * np.interp(np.log10(f), np.log10(f_b0), dg_b0)
        cmrr = 20.0 * np.log10(num / (np.hypot(arr[:, 3], arr[:, 4]) + 1e-18))
        ax1.semilogx(f[m], cmrr[m], color=col, lw=1.6, ls=ls, label=lbl)

    ax1.axhline(60.0, color="#B00020", ls="--", lw=1.3, label="设计指标下限 60 dB")
    ax1.set_xlim(100, 5e5)
    ax1.set_ylim(55, 118)
    ax1.set_xlabel("频率 / Hz")
    ax1.set_ylabel("CMRR / dB")
    ax1.set_title("(a) T6 全铜网寄生提取后 CMRR（100 Hz–500 kHz）")
    ax1.legend(loc="lower left", frameon=True, fontsize=7.6)

    # Right: T6 & T7-2B extracted PDN impedance (1-80 MHz)
    t6_pdn = [
        ("pdn_VP_u603_p.dat", "T6 U603 VP (峰 0.99 Ω)", "#1B6CA8", "-"),
        ("pdn_VN_u602_p.dat", "T6 U602 VN (峰 1.31 Ω)", "#2A9D8F", "-"),
        ("pdn_VN_u603_p.dat", "T6 U603 VN (峰 1.27 Ω)", "#52B788", "--"),
    ]
    for fname, lbl, col, ls in t6_pdn:
        arr = load_dat(t6_dir / fname, skip_header=True)
        f_mhz = arr[:, 0] / 1e6
        z = np.hypot(arr[:, 1], arr[:, 2])
        m = (f_mhz >= 1.0) & (f_mhz <= 80.0)
        ax2.semilogx(f_mhz[m], z[m], color=col, lw=1.7, ls=ls, label=lbl)

    t7_pdn_dir = ROOT / "cad/t7-routing-2b-20261119/spice-routed"
    t7_pdn = [
        ("pdn_u701_vp/out.dat", 1, "T7 U701 VP (峰 0.61 Ω)", "#E9C46A", "--"),
        ("pdn_u702_vp/out.dat", 2, "T7 U702 VP (峰 1.79 Ω)", "#E76F51", "-"),
        ("pdn_u702_vn/out.dat", 4, "T7 U702 VN (峰 1.28 Ω)", "#9B5DE5", "-."),
    ]
    for rel, col_idx, lbl, col, ls in t7_pdn:
        arr = load_dat(t7_pdn_dir / rel, skip_header=False)
        f_mhz = arr[:, 0] / 1e6
        z = arr[:, col_idx]
        m = (f_mhz >= 1.0) & (f_mhz <= 80.0)
        ax2.semilogx(f_mhz[m], z[m], color=col, lw=1.7, ls=ls, label=lbl)

    ax2.axhline(2.0, color="#B00020", ls="--", lw=1.3, label="PDN 阻抗目标上限 2.0 Ω")
    ax2.set_xlim(1.0, 80.0)
    ax2.set_ylim(0.0, 2.25)
    ax2.set_xlabel("频率 / MHz")
    ax2.set_ylabel("|Z_PDN| / Ω")
    ax2.set_title("(b) T6 与 T7-2B 提取铜网电源轨阻抗（1–80 MHz）")
    ax2.legend(loc="upper right", frameon=True, fontsize=7.6, ncol=1)

    fig.tight_layout()
    out = OUT_DIR / "fig_sim_t6_t7_cmrr_pdn.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print("Saved:", out, f"(80-corner min={c_min[mask_c].min():.2f} dB)")


def plot_t8_riskfix():
    t8_dir = ROOT / "cad/t8-riskfix-20261119/spice-routed"
    hp = load_dat(t8_dir / "mcu_hotplug.dat", skip_header=False)
    pdn = load_dat(t8_dir / "pdn_all.dat", skip_header=False)
    int_tr = load_dat(t8_dir / "int_tr.dat", skip_header=False)
    cmp_sw = load_dat(t8_dir / "cmp_sw_BIP_1_3_plus_2_4.dat", skip_header=False)

    fig, axes = plt.subplots(2, 2, figsize=(10.6, 7.6))

    # (a) 5V hot-plug transient
    ax = axes[0, 0]
    t_us = hp[:, 0] * 1e6
    m = t_us <= 4.0
    # downsample lightly if dense
    step = max(1, int(np.sum(m) // 4000))
    ax.plot(t_us[m][::step], hp[m, 2][::step], color="#C84B31", lw=1.7, ls="--", label="改前 C810 = 100 nF（峰 8.80 V）")
    ax.plot(t_us[m][::step], hp[m, 1][::step], color="#1B6CA8", lw=2.0, label="改后 C810 = 10 µF（峰 5.36 V）")
    ax.axhline(6.5, color="#B00020", ls=":", lw=1.3, label="SN74LVC1G125 绝对耐压 6.5 V")
    ax.axhline(5.5, color="#E07A5F", ls="-.", lw=1.1, label="推荐工作上限 5.5 V")
    ax.set_xlim(0, 4.0)
    ax.set_ylim(0, 9.6)
    ax.set_xlabel("时间 / µs")
    ax.set_ylabel("U803 VCC (T8_MCU_VDD) / V")
    ax.set_title("(a) T8 外接 5 V 线缆热插拔瞬态过冲抑制")
    ax.legend(loc="upper right", frameon=True, fontsize=7.8)

    # (b) T8 4-rail PDN
    ax = axes[0, 1]
    f_mhz = pdn[:, 0] / 1e6
    m = (f_mhz >= 1.0) & (f_mhz <= 80.0)
    ax.semilogx(f_mhz[m], pdn[m, 1], color="#1B6CA8", lw=1.8, label="U801 VP（峰 1.23 Ω）")
    ax.semilogx(f_mhz[m], pdn[m, 2], color="#E76F51", lw=1.8, label="U801 VN（峰 1.72 Ω）")
    ax.semilogx(f_mhz[m], pdn[m, 3], color="#2A9D8F", lw=1.8, label="U802 3V3_LOCAL（峰 1.31 Ω）")
    ax.semilogx(f_mhz[m], pdn[m, 4], color="#6C5CE7", lw=1.8, ls="--", label="U803 MCU_VDD（峰 0.98 Ω）")
    ax.axhline(2.0, color="#B00020", ls="--", lw=1.2, label="目标上限 2.0 Ω")
    ax.set_xlim(1.0, 80.0)
    ax.set_ylim(0, 2.2)
    ax.set_xlabel("频率 / MHz")
    ax.set_ylabel("|Z_PDN| / Ω")
    ax.set_title("(b) T8 风险闭环后四路电源轨阻抗（1–80 MHz）")
    ax.legend(loc="upper right", frameon=True, fontsize=7.8)

    # (c) Integrator 10 kHz square -> triangle
    ax = axes[1, 0]
    t_us_i = int_tr[:, 0] * 1e6
    mi = (t_us_i >= 250.0) & (t_us_i <= 450.0)
    ax.plot(t_us_i[mi] - 250.0, int_tr[mi, 1], color="#1B6CA8", lw=1.9, label="OUT_INT（Vpp = 1.009 V）")
    ax.set_xlabel("稳态窗口时间 / µs")
    ax.set_ylabel("输出电压 / V")
    ax.set_title("(c) T8 积分器（INT 默认版）10 kHz ±0.2 V 方波响应")
    ax.legend(loc="upper right", frameon=True, fontsize=8.0)

    # (d) Comparator bipolar hysteresis transfer
    ax = axes[1, 1]
    vin_mv = cmp_sw[:, 1] * 1e3
    vout = cmp_sw[:, 2]
    # Split rising and falling halves
    mid = len(vin_mv) // 2
    ax.plot(vin_mv[:mid], vout[:mid], color="#1B6CA8", lw=2.0, label="上升扫频（Vth+ ≈ -46.6 mV）")
    ax.plot(vin_mv[mid:], vout[mid:], color="#E76F51", lw=2.0, ls="--", label="下降扫频（Vth- ≈ -114.3 mV）")
    ax.set_xlim(-220, 120)
    ax.set_ylim(-0.2, 3.6)
    ax.set_xlabel("输入电压 V_CMP_IN / mV")
    ax.set_ylabel("本地输出 V_OUT_LOCAL / V")
    ax.set_title("(d) T8 比较器双极模式迟滞回线（半宽 33.86 mV）")
    ax.legend(loc="lower left", frameon=True, fontsize=7.8)

    fig.tight_layout()
    out = OUT_DIR / "fig_sim_t8_riskfix.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    print("Saved:", out, f"(hotplug old={hp[:,2].max():.3f}V, new={hp[:,1].max():.3f}V)")


if __name__ == "__main__":
    plot_t1_vref_and_ac()
    plot_t6_cmrr_and_t6_t7_pdn()
    plot_t8_riskfix()
