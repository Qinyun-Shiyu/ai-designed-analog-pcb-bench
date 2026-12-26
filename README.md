[English](README.md) | [简体中文](README.zh-CN.md)

[Hardware](#hardware-and-manufacturing-files) · [Measurement Data](#raw-measurement-data) · [Technical Report](paper/T1-T8-模拟信号链合板设计与验证小论文.md) · [Reproduction](#reproduction)

# AI-Assisted Analog Circuit & 4-Layer PCB Bench (`T1–T8 V2`)

End-to-end physical validation of eight analog signal-conditioning modules (`T1–T8`) designed with LLM agents and deterministic verification tools, fabricated on a 4-layer `100 × 100 mm` panelized PCB (`336` SMT/THT parts, single-pass assembly, zero rework wires), singulated into standalone `25 × 50 mm` sub-boards, and characterized on an automated laboratory bench.

<!-- Hero 2x2 evidence grid: replace Row 1 with physical SMT board photo + bench wiring photo once added under docs/photos/ -->
| 4-Layer `100 × 100 mm` Panel Render (Top & Bottom) | Live DS1104Z Bench Capture (`T7` 2 kHz Quadrature `I / Q1 / S2`) |
|---|---|
| ![T1–T8 4-Layer Panel PCB Render](hardware/combined-100x100/T1-T8-Gerber-TOP-BOTTOM.png) | ![T7 Quadrature Oscilloscope Capture](bench-report/t7-20261224/screenshots/16_mid_2000Hz_P_2k_quad_clean.png) |

| Measured `T1–T4` 4th-Order Butterworth Bode (`10 kHz–1 MHz`) | Measured `T6` 4-Channel Matching & True CMRR (`100 Hz–500 kHz`) |
|---|---|
| ![T1–T4 Measured Bode Plot](bench-report/t1-t6-t8-20261223/plots/01_t1_t4_filters_bode.png) | ![T6 Measured CMRR Plot](bench-report/t1-t6-t8-20261223/plots/03_t6_adder_cmrr.png) |

---

## Overview

Most published AI/LLM hardware design demonstrations stop at netlists, ideal SPICE simulations, or low-frequency demos. This repository provides a concrete **fabricated 4-layer analog PCB hardware case study** benchmarked against quantitative, textbook-verifiable analog specifications across eight independent modules:

- **`T1–T4` (`10 kHz / 100 kHz / 500 kHz / 1 MHz`)**: Copper-identical 4th-order Butterworth anti-aliasing low-pass filters (`OPA2810`) with isolated `3.3 V` ADC-driver front ends (`TPS7A2033` + `OPA365` + `TMUX1511` powered-off protection).
- **`T5`**: Two-stage broadband preamplifier (`×1 / ×10 / ×100`, DC/AC coupling, `OPA2810`).
- **`T6`**: Four-channel buffered precision summer/subtractor (`A1 + A2 − B1 − B2`, `OPA2810` + `OPA1656`, `CMRR ≥ 60 dB` over `100 Hz–500 kHz`).
- **`T7` (Scheme 2B)**: Two-stage constant-amplitude all-pass phase shifter (`OPA810` + `OPA2810`, `100 Hz–1 MHz`, crossing `−180°` with `< 0.05 dB` amplitude target).
- **`T8`**: Buffered integrator/differentiator (`INT` build populated) paired with a `3.3 V` high-speed hysteresis comparator (`TLV3501`) and $I_{\text{off}}$-isolated MCU interface (`SN74LVC1G125`).

Each module is designed and verified as an electrically isolated **`25.0 × 50.0 mm` 4-layer PCB** (`L1` top signal/components, `L15` solid GND, `L16` star power + GND, `L2` bottom GND shield). All eight boards were panelized into a single `100.0 × 100.0 mm` board (`0` inter-module electrical connections, `≥ 1.00 mm` copper pullback) strictly to reduce prototype fabrication and SMT cost, then **physically cut into eight standalone boards** after SMT assembly for independent bench testing.

> Full technical report (Chinese, with English Abstract): [paper/T1-T8-模拟信号链合板设计与验证小论文.md](paper/T1-T8-模拟信号链合板设计与验证小论文.md)

---

## Measured Results

Tested on a single `INT`-build board (`336` parts: unscreened `±1%` C0G capacitors and off-the-reel `±0.1%` thin-film resistors, zero rework wires) using `RIGOL DG1022U`, `RIGOL DS1104Z` (`1×` BNC alligator leads), and `STM32F407ZG` (`firmware/f407-filter-test`).

| Module | Function | Key Measured Results | Target (`docs/PLAN.md`) | Status |
|---|---|---|---|---|
| **T1** | 10 kHz 4th-order LPF + ADC | `BIP`: `fc = 9,972.2 Hz (−0.28%)`, flatness `0.092 dB`, `2fc = −24.22 dB`, `tr = 38.0 µs` | `fc ±1.5%`, `< 0.1 dB` | `BIP` **PASS**; `OUT_ADC` pending `C116` short repair |
| **T2** | 100 kHz 4th-order LPF + ADC | `BIP`: `fc = 99,872.7 Hz (−0.13%)`, flatness `0.008 dB`; `OUT_ADC` `0.2–3.0 Vpp` `0/0` clipping, `PA0→PA4` loopback PASS | Same + MCU loopback | **PASS** (`OUT_ADC` `10×` analog `fc` TBD) |
| **T3** | 500 kHz 4th-order LPF + ADC | `BIP`: `fc = 499.9 kHz (20M)` / `498.4 kHz (OFF)`, `2fc = −24.01 dB`; `OUT_ADC` loopback PASS | Same + MCU loopback | `BIP fc` **PASS** (`OFF` flatness `0.109 dB` & step `1.03 µs` under `1×` probe; `10×` check TBD) |
| **T4** | 1 MHz 4th-order LPF + ADC | `BIP`: `fc = 999,833.5 Hz (−0.02%)`, flatness `0.048 dB`, `tr = 380.0 ns`; `OUT_ADC` loopback PASS | Same + MCU loopback | **PASS** (`OUT_ADC` `10×` analog `fc` TBD) |
| **T5** | 2-stage preamp (`×1/×10/×100`) | `×100` `−3 dB` BW **`4.98 MHz`** (sim `5.11 MHz`), flatness `0.159 dB`, AC `+1 V` DC rejection `> 74 dB` | BW `≥ 3 MHz`, `≤ 0.2 dB` | **PASS** |
| **T6** | 4-ch precision summer/subtractor | `100 Hz–500 kHz` true single-source CMRR **`≥ 64.39 dB`** (`A1+B1`), **`70.28 dB`** (`A1+B2` @ `500 kHz`), `4 Vpp` `HD2/HD3 ≤ −57.3 dB` | CMRR `≥ 60 dB` | **PASS** (`< 10 mV` DMM DC TBD) |
| **T7** | 2-stage all-pass shifter (2B) | `MID 20 kHz`: `−0.71°` to `−341.75°` gain span **`0.0152 dB`**, stage decoupling `0.06°`; extracted `3296W` `C_p ≈ 0.28 pF` | Cross `−180°`, `< 0.05 dB` | `LOW/MID` **PASS** (`HIGH 1 MHz` pot sweep TBD) |
| **T8** | Integrator + 3.3 V comparator | `INT`: `100 Hz–200 kHz` error `< 0.10 dB`, `0.1000 V/µs`; `CMP`: `10 MHz` rail-to-rail toggle, STM32 `5 MHz` freq & DAC hysteresis loop | `0.100 V/µs` + MCU isolation | `INT` & `CMP/MCU` **PASS** (`DIFF`, `Ioff`, hot-plug TBD) |

| `T5` Preamp Response & AC Coupling | `T8` Integrator Bode & Comparator Summary |
|---|---|
| ![T5 Preamp Plot](bench-report/t1-t6-t8-20261223/plots/02_t5_preamp_bode.png) | ![T8 Plot](bench-report/t1-t6-t8-20261223/plots/04_t8_int_cmp.png) |

---

## AI Design Workflow

Scoped strictly from V2 specification & `758`-case TI vendor-model `ngspice-42` baseline confirmation (`2026-11-11`) through manufacturing panel freeze (`2026-11-20`):

- **Primary implementation stack**: `Gemini Carbon (High)` running in Antigravity CLI (`agy`) over `WSL + JLCEDA Pro (EasyEDA Pro) + easyeda-agent` skill for schematic entry, modular partitioning, and 4-layer PCB placement/routing.
- **Independent cross-audit**: `GPT-6 / 6.1 Astra` performing adversarial layout, copper-net, and schematic-to-PCB audits.
- **Deterministic gates**: `ngspice-42` parasitic re-simulation from extracted trace R/L/C, strict native DRC (`0` errors across 3 consecutive runs on `340` footprints / `888` pads / `193` nets / `366` drills), and independent 4-layer Gerber geometric audits.
- **Human-in-the-loop (bidirectional role)**: Architecture cuts (`T6` scope reduction, `T7` Scheme 2B reset), schematic readability prompting, fine trace/via cleanup, and 3D finger-clearance checks on switches/jumpers—alongside documented negative friction from unlogged manual edits and a bench jumper mis-plug (`T5` `×1` self-oscillation at `16.39 MHz`, later guarded by explicit back-side silkscreen).

---

## Failed Designs and Engineering Decisions

Five physical failure modes initially proposed or missed during netlist/DRC-only passes, then falsified by parasitic extraction or geometric audit and redesigned before fabrication:

1. **`T7` (`OPA2690 + 200 Ω` dual-sided expanded board → abandoned)**: Extracted copper resistance mismatch exceeded the matching budget by `2.76×`, required bottom-side decoupling and a `30 × 50 mm` board expansion (breaking the `100 × 100 mm` panel), and left an `11.01 mm` ground-return slot. Reset from scratch to top-only **Scheme 2B (`OPA810 + OPA2810`)** in `25 × 50 mm` with `0` signal vias.
2. **`T5 / T6` textbook `10 nF C0G ∥ 100 nF X7R` decoupling (abandoned)**: Earlier ideal zero-impedance voltage-source SPICE runs shorted out the decoupling network; once real trace inductance was extracted, the parallel `10 nF` created `6.46–12.97 Ω` PDN anti-resonance peaks and was removed.
3. **`T6` 60-part feature bloat & `1 kΩ / 2 kΩ` summing resistor increase (abandoned)**: The initial 60-part circuit occupied `78.2%` of usable area and was cut to 46 parts. Raising the `330 Ω` summing resistors to `1 kΩ / 2 kΩ` degraded `500 kHz` parasitic-corner CMRR to `53.95 / 47.10 dB`. Rotating `U603` to eliminate an `'X'` crossing and balancing copper resistance across four channels achieved `63.36 dB` worst-case 80-corner simulated CMRR (measured `64.39–70.28 dB`).
4. **`T1–T4` incremental via patching & redundant `R114 + C113` filtering (abandoned)**: All 19 initial ground vias were deleted and re-evaluated point-by-point; 56 fragmented keepouts were consolidated into 16 aligned 4-layer windows, and `C119 = 10 nF C0G` improved `1 MHz` reference rejection by `+47.35 dB`.
5. **`T5` feedback damping resistor & `T8` "DRC=0" first layout / `C810 = 100 nF` (abandoned)**: Adding a feedback damping resistor on `T5` worsened VFA peaking to `4.27 dB` and was reverted. On `T8`, a DRC-clean initial route was rejected for poor analog topology, and replacing `C810 = 100 nF` with `10 µF X5R` reduced `5 V` hot-plug overshoot from `8.80 V` to `5.36 V`.

---

## Hardware and Manufacturing Files

| Path | Contents |
|---|---|
| [hardware/combined-100x100/](hardware/combined-100x100/README.md) | `100 × 100 mm` 4-layer panel package: `.epro2` source, `T1-T8-Combined-Gerber.zip`, `INT`/`DIFF` BOM & CPL, `bom-update/` resistor substitutions, DFM/Gerber audits, `SHA256SUMS` |
| [hardware/schematics/](hardware/schematics/) | V2 schematics (`T1–T4` filter reference, `T5`, `T6`, `T7-2B` + sim, `T8`) |
| [hardware/modules-v2/](hardware/modules-v2/) | Individual `25 × 50 mm` frozen Gerber packages, 4-layer copper plots, BOMs, Gerber audits, and `T6/T7/T8` `spice-verification.json` |
| [docs/PLAN.md](docs/PLAN.md) | V2 electrical specifications, component selection, and ADC settling analysis |
| [docs/DESIGN-PROCESS.md](docs/DESIGN-PROCESS.md) | V1 → V2 engineering retrospective and 4-layer PCB rules |
| [docs/接线速查.md](docs/接线速查.md) | Power-up, wiring, jumper settings, and [36-connector Pin-1 map](docs/T1-T8-接口定位.png) |

**Fabrication note**: `INT` and `DIFF` variants share `T1-T8-Combined-Gerber.zip`. All 32 mounting holes are `Ø 2.70 mm` non-plated slots (`93.0 × 93.0 mm` outer pitch) sized for `M2.5` hardware (`≤ 4.7 mm` standoff hex flat).

---

## Raw Measurement Data

| Path | Contents |
|---|---|
| [bench-report/t1-t6-t8-20261223/](bench-report/t1-t6-t8-20261223/README.md) | `T1–T6` & `T8` bench report (`README.md`, `PAPER-BENCH-REPORT.md`), 20 raw JSON measurement logs, and 4 summary plots (`.png` / `.svg`) |
| [bench-report/t7-20261224/](bench-report/t7-20261224/README.md) | `T7` phase-shifter report, `LOW/MID/HIGH` 3-channel sweep JSON/SVG, pot log, and **59 raw DS1104Z oscilloscope PNG captures** |
| [tools/bench/](tools/bench/README.md) | PyVISA automated testbench (`DG1022U` + `DS1104Z` + `STM32`) and mock test suite |
| [firmware/f407-filter-test/](firmware/f407-filter-test/README.md) | `STM32F407ZG` firmware (ADC/DAC loopback, `TIM1` frequency counter, DAC hysteresis sweep) |

### Reproduction

Run the offline bench-script self-test (no laboratory instruments required):

```bash
python3 tools/bench/test_bench_mock.py
```

For full hardware-in-the-loop measurements (`RIGOL DG1022U`, `RIGOL DS1104Z`, `STM32F407ZG`), follow [tools/bench/README.md](tools/bench/README.md), [firmware/f407-filter-test/README.md](firmware/f407-filter-test/README.md), and [docs/接线速查.md](docs/接线速查.md).

---

## Limitations

- **Single-unit assembly & local defect**: Measurements cover one `INT`-build board (no board-to-board statistical spread). On `T1`, a local assembly short on `T1_LOCAL_3V3 / C116` disabled `OUT_ADC` (while `TPS7A2033` current limiting and `R108` kept `OUT_BIPOLAR` fully functional); repair and re-test are pending.
- **Fixture & supply boundaries**: Sweeps used unscreened `±1%` C0G capacitors, `1×` BNC alligator leads (`~80–120 pF` capacitive load, visibly affecting `T3` `OFF` flatness `0.109 dB` / step rise time `1.03 µs` and `T5` `×1` `10 MHz` peaking), and a dual switching `±5 V` supply (`640–880 kHz` & `11–14 MHz` common-mode spikes narrowing comparator hysteresis on slow ramps).
- **Remaining `[TBD]` bench items**: `T1` post-repair `OUT_ADC`; direct `10×`-probe `OUT_ADC` analog cutoff sweeps on `T1–T4`; `STM32` `2CH_STRESS` settling comparison; DMM-grade quiescent currents and `T6` `< 10 mV` DC offset; `T7` `HIGH` `1 MHz` fixed-frequency pot sweep; `T8` linear-supply hysteresis, `Ioff` power-off leakage, `5 V` hot-plug transient, and `DIFF` build.
- **Attribution boundary**: Results reflect a coupled human + LLM-agent + deterministic-EDA workflow rather than an isolated autonomous-model benchmark.

---

## Citation

If you use the hardware designs, automation scripts, firmware, or measurement dataset, please cite this repository using [CITATION.cff](CITATION.cff) (or GitHub's **"Cite this repository"** button):

```bibtex
@misc{qinyun_shiyu_ai_analog_pcb_bench_2026,
  author       = {Qinyun-Shiyu},
  title        = {AI-Assisted Analog Circuit and Four-Layer PCB Design: Physical Validation of Eight Signal Conditioning Modules},
  year         = {2026},
  howpublished = {\url{https://github.com/Qinyun-Shiyu/llm-assisted-analog-pcb-bench}},
  note         = {Open-source 4-layer PCB designs, schematics, Gerber/BOM/CPL, PyVISA bench scripts, STM32 firmware, and raw measurement dataset}
}
```
