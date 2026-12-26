[English](README.md) | [简体中文](README.zh-CN.md)

[Hardware](#hardware-and-manufacturing-files) · [Measurement Data](#raw-measurement-data) · [Simulation](#simulation-baseline) · [Technical Report](paper/T1-T8-technical-report.zh-CN.md) · [Reproduction](#reproduction) · [License](#license)

# LLM-Assisted Analog Circuit & 4-Layer PCB Case Study (`T1–T8 V2`)

Eight analog signal-conditioning modules (`T1–T8`) were designed by two LLM coding-agent platforms driving EasyEDA Pro, under human direction and with deterministic checks (ngspice, native DRC, independent Gerber audits). They were fabricated on one 4-layer `100 × 100 mm` panel (`336` parts, single-pass SMT, zero rework wires), cut into standalone `25 × 50 mm` boards, and measured on an automated lab bench.

> [!IMPORTANT]
> **What this repository is, and is not.** It is a **single-board (n = 1) case study** of human–LLM co-design that went all the way to fabricated, measured hardware. "Bench" means **bench testing**, not a benchmark. There is no control group (human-only or other-model design) and no board-to-board statistics, so the results document one workflow and cannot rank LLM capability.

<!-- Hero 2x2 evidence grid: replace Row 1 with physical SMT board photo + bench wiring photo once added under docs/photos/ -->
| 4-Layer `100 × 100 mm` Panel Render (Top & Bottom) | Live DS1104Z Bench Capture (`T7` 2 kHz Quadrature `I / Q1 / S2`) |
|---|---|
| ![T1–T8 4-Layer Panel PCB Render](hardware/combined-100x100/T1-T8-Gerber-TOP-BOTTOM.png) | ![T7 Quadrature Oscilloscope Capture](bench-report/t7-20261224/screenshots/16_mid_2000Hz_P_2k_quad_clean.png) |

| Measured `T1–T4` 4th-Order Butterworth Bode (`10 kHz–1 MHz`) | Measured `T6` 4-Channel Matching & True CMRR (`100 Hz–500 kHz`) |
|---|---|
| ![T1–T4 Measured Bode Plot](bench-report/t1-t6-t8-20261223/plots/01_t1_t4_filters_bode.png) | ![T6 Measured CMRR Plot](bench-report/t1-t6-t8-20261223/plots/03_t6_adder_cmrr.png) |

---

## Overview

Most published LLM hardware-design demonstrations stop at netlists, ideal SPICE simulations or low-frequency demos. This repository documents a **fabricated 4-layer analog PCB** whose eight modules have textbook-verifiable, quantitative specifications:

- **`T1–T4` (`10 kHz / 100 kHz / 500 kHz / 1 MHz`)**: copper-identical 4th-order Butterworth anti-aliasing low-pass filters (`OPA810` buffer + `OPA2810` Sallen-Key) with isolated `3.3 V` ADC-driver front ends (`TPS7A2033` + `OPA365` + `TMUX1511` powered-off protection).
- **`T5`**: two-stage broadband preamplifier (`×1 / ×10 / ×100`, DC/AC coupling, `OPA2810`).
- **`T6`**: four-channel buffered precision summer/subtractor (`A1 + A2 − B1 − B2`, `OPA2810` + `OPA1656`, `CMRR ≥ 60 dB` over `100 Hz–500 kHz`).
- **`T7` (Scheme 2B)**: two-stage constant-amplitude all-pass phase shifter (`OPA810` + `OPA2810`, `100 Hz–1 MHz`, crossing `−180°` with a `< 0.05 dB` amplitude target).
- **`T8`**: buffered integrator/differentiator (`INT` build populated) with a `3.3 V` high-speed hysteresis comparator (`TLV3501`) and an $I_{\text{off}}$-isolated MCU output (`SN74LVC1G125`).

Each module is an electrically isolated **`25.0 × 50.0 mm` 4-layer PCB** (`L1` top signal/components, `L15` solid GND, `L16` star power + GND, `L2` bottom GND shield). The eight boards were panelized onto one `100.0 × 100.0 mm` board only to cut prototype cost (`0` inter-module connections, `≥ 1.00 mm` copper pullback), then **cut apart after assembly** and tested individually.

The circuits are deliberately conventional. Meeting `fc ±1.5%` with `±0.1%` resistors and C0G capacitors mostly confirms that assembly and layout did not degrade the design. The interesting part of the study is the layout-level and PDN-level decisions, including the AI proposals that were falsified and abandoned (see [Failed Designs](#failed-designs-and-engineering-decisions)).

> Full technical report (Chinese, with an English abstract): [paper/T1-T8-technical-report.zh-CN.md](paper/T1-T8-technical-report.zh-CN.md)

---

## Measured Results

Measured on a single `INT`-build board (`336` parts; unscreened `±1%` C0G capacitors and off-the-reel `±0.1%` thin-film resistors; zero rework wires) with a `RIGOL DG1022U`, a `RIGOL DS1104Z` (`1×` BNC alligator leads) and an `STM32F407ZG` running [`firmware/f407-filter-test`](firmware/f407-filter-test/README.md).

| Module | Function | Key Measured Results | Target (`docs/PLAN.md`) | Status |
|---|---|---|---|---|
| **T1** | 10 kHz 4th-order LPF + ADC | `BIP`: `fc = 9,972.2 Hz (−0.28%)`, flatness `0.092 dB`, `2fc = −24.22 dB`, `tr = 38.0 µs` | `fc ±1.5%`, `< 0.1 dB` | `BIP` **PASS**; `OUT_ADC` pending `C116` short repair |
| **T2** | 100 kHz 4th-order LPF + ADC | `BIP`: `fc = 99,872.7 Hz (−0.13%)`, flatness `0.008 dB`; `OUT_ADC` `0.2–3.0 Vpp` `0/0` clipping, `PA0→PA4` loopback PASS | Same + MCU loopback | **PASS** (`OUT_ADC` `10×` analog `fc` TBD) |
| **T3** | 500 kHz 4th-order LPF + ADC | `BIP`: `fc = 499.9 kHz (20M)` / `498.4 kHz (OFF)`, `2fc = −24.01 dB`; `OUT_ADC` loopback PASS | Same + MCU loopback | `BIP fc` **PASS** (`OFF` flatness `0.109 dB` and step `1.03 µs` with `1×` leads; `10×` re-check TBD) |
| **T4** | 1 MHz 4th-order LPF + ADC | `BIP`: `fc = 999,833.5 Hz (−0.02%)`, flatness `0.048 dB`, `tr = 380.0 ns`; `OUT_ADC` loopback PASS | Same + MCU loopback | **PASS** (`OUT_ADC` `10×` analog `fc` TBD) |
| **T5** | 2-stage preamp (`×1/×10/×100`) | `×100` `−3 dB` BW **`4.98 MHz`** (sim `5.11 MHz`), flatness `0.159 dB`, AC-mode `+1 V` DC rejection `> 74 dB` | BW `≥ 3 MHz`, `≤ 0.2 dB` | **PASS** |
| **T6** | 4-ch precision summer/subtractor | `100 Hz–500 kHz` single-source CMRR **`≥ 64.39 dB`** (`A1+B1`), **`70.28 dB`** (`A1+B2` @ `500 kHz`); `4 Vpp` `HD2/HD3 ≤ −57.3 dB` | CMRR `≥ 60 dB` | **PASS** (`< 10 mV` DMM DC check TBD) |
| **T7** | 2-stage all-pass shifter (2B) | `MID 20 kHz`: `−0.71°` to `−341.75°` with gain span **`0.0152 dB`**, stage decoupling `0.06°`; extracted `3296W` `C_p ≈ 0.28 pF` | Cross `−180°`, `< 0.05 dB` | `LOW/MID` **PASS** (`HIGH 1 MHz` pot sweep TBD) |
| **T8** | Integrator + 3.3 V comparator | `INT`: `100 Hz–200 kHz` error `< 0.10 dB`, `0.1000 V/µs`; `CMP`: `10 MHz` rail-to-rail toggling, STM32 `5 MHz` frequency and DAC hysteresis loop | `0.100 V/µs` + MCU isolation | `INT` and `CMP/MCU` **PASS** (`DIFF`, `Ioff`, hot-plug TBD) |

CMRR values above 70 dB rely on coherent detection and averaging on an 8-bit oscilloscope. The method, reference wiring and coherence ratios are recorded in [bench-report/t1-t6-t8-20261223/README.md](bench-report/t1-t6-t8-20261223/README.md).

| `T5` Preamp Response & AC Coupling | `T8` Integrator Bode & Comparator Summary |
|---|---|
| ![T5 Preamp Plot](bench-report/t1-t6-t8-20261223/plots/02_t5_preamp_bode.png) | ![T8 Plot](bench-report/t1-t6-t8-20261223/plots/04_t8_int_cmp.png) |

---

## AI Design Workflow

The V2 work ran from loading the simulation baseline (`2026-11-11`) to the manufacturing freeze (`2026-11-20`). The attribution below comes from the local session logs: **48 sessions, 186 human prompts**. Both platforms drove JLCEDA Pro (EasyEDA Pro) through the `easyeda-agent` skill over WSL. They alternated between implementer and independent auditor, and audit findings were passed between them by the human operator.

| Phase | Dates (UTC+8) | Main implementer | Independent auditor | Sessions |
|---|---|---|---|---|
| First-pass implementation | Nov 11–15 | **Codex CLI** (`gpt-6-astra`, `gpt-6.1-sol`): `T1` schematic and 4-layer PCB, `T2–T4` copies, `T5–T8` schematics and first layouts, five-dimension review fixes | **Antigravity CLI** (model field not logged; one session explicitly used Gemini Hydrogen): netlist-vs-simulation checks, first `T1` audit (caught an `Inner1` GND to `T1_VN` `0 mm` short), parallel `T1–T6` repairs | 14 Codex + 6 AGY |
| `T1` rework | Nov 16 | **Codex CLI** (`gpt-6-astra`, `gpt-6.1-sol`): ground-via reset, bottom ground pour, `T2–T4` sync | **Antigravity CLI** (`gemini-4-hydrogen-xhigh`, once `gemini-4-argon-high`): fresh live re-reads ignoring stale docs, cross-layer shielding check, `T5` assessment | 3 Codex + 6 AGY |
| Redesign and sign-off | Nov 17–19 | **Antigravity CLI** (`gemini-4-carbon-high`, once `gemini-4-neon-xhigh`): `C119` change, from-scratch `T5 / T6 / T8 / T7-2B` redesigns, parasitic re-simulation, routing | **Codex CLI** (`gpt-6.1-sol`, `gpt-6.2-sol`): `T5` stitching vias and silkscreen, `T6` first routing pass from the written plan, `T1–T4` panel trial | 13 AGY + 3 Codex |
| Panelization and release | Nov 20 | **Codex CLI** (`gpt-6.2-sol`): 8-board panel, Gerber/BOM/CPL, PCBA quote and part substitutions, wiring guide | Human review | 3 Codex |

Model names are the raw identifiers recorded in the logs.

- **Deterministic gates**: `ngspice-42` re-simulation with extracted trace R/L/C; strict native DRC (`0` errors in 3 consecutive runs on `340` footprints, `888` pads, `193` nets and `366` drills); independent 4-layer Gerber geometry audits.
- **The human's role cut both ways.** The human made the architecture calls (`T6` scope cut, `T7` Scheme 2B reset), pushed schematic readability, hand-tuned traces and vias, and checked 3D finger clearance on switches and jumpers. The human also caused documented problems: unlogged manual edits, and a bench jumper mis-plug (`T5` `×1` self-oscillation at `16.39 MHz`, later guarded by explicit back-side silkscreen).

---

## Failed Designs and Engineering Decisions

Five problems were missed by netlist and DRC checks alone. Each was caught by parasitic extraction or a geometric audit, and redesigned before fabrication:

1. **`T7` `OPA2690 + 200 Ω` on an enlarged two-sided board (abandoned).** The extracted copper-resistance mismatch was `2.76×` the matching budget. The route also needed bottom-side capacitors and a `30 × 50 mm` board, which broke the `100 × 100 mm` panel, and it left an `11.01 mm` ground-return slot. T7 was restarted as top-only **Scheme 2B (`OPA810 + OPA2810`)** in `25 × 50 mm` with `0` signal vias.
2. **Textbook `10 nF C0G ∥ 100 nF X7R` decoupling on `T5 / T6` (abandoned).** Early SPICE runs used ideal zero-impedance sources, which hid the decoupling network. With extracted trace inductance, the extra `10 nF` produced `6.46–12.97 Ω` PDN anti-resonance peaks, so it was removed.
3. **`T6` 60-part feature set and a `1 kΩ / 2 kΩ` summing-resistor increase (abandoned).** The 60 parts used `78.2%` of the usable area and were cut to 46. Raising the `330 Ω` summing resistors dropped `500 kHz` CMRR at the parasitic corners to `53.95 / 47.10 dB`. Rotating `U603` to remove an `'X'` crossing and balancing copper resistance across the four channels gave a worst-case `63.36 dB` over 80 corners (measured `64.39–70.28 dB`).
4. **`T1–T4` incremental via patching and the redundant `R114 + C113` filter (abandoned).** All initial ground vias were deleted and re-justified one by one. 56 fragmented keepouts became 16 aligned 4-layer windows, and adding `C119 = 10 nF C0G` improved `1 MHz` reference rejection by `+47.35 dB`.
5. **`T5` feedback damping resistor, the "DRC = 0" first `T8` layout, and `C810 = 100 nF` (abandoned).** The damping resistor worsened VFA peaking to `4.27 dB` and was reverted. On `T8`, a DRC-clean first route was rejected for poor analog topology. Replacing `C810 = 100 nF` with `10 µF X5R` cut the `5 V` hot-plug overshoot from `8.80 V` to `5.36 V`.

---

## Hardware and Manufacturing Files

| Path | Contents |
|---|---|
| [hardware/combined-100x100/](hardware/combined-100x100/README.md) | `100 × 100 mm` 4-layer panel: `.epro2` source, `T1-T8-Combined-Gerber.zip`, `INT`/`DIFF` BOM & CPL, `bom-update/` resistor substitutions, DFM and Gerber audits, `SHA256SUMS` |
| [hardware/schematics/](hardware/schematics/) | V2 schematics (`T1–T4` filter reference, `T5`, `T6`, `T7-2B` + simulation, `T8`) |
| [hardware/modules-v2/](hardware/modules-v2/) | Frozen per-module `25 × 50 mm` Gerbers, 4-layer copper plots, BOMs, Gerber audits and the `T6/T7/T8` `spice-verification.json` files |
| [docs/PLAN.md](docs/PLAN.md) | V2 electrical specifications, component selection and ADC settling analysis |
| [docs/DESIGN-PROCESS.md](docs/DESIGN-PROCESS.md) | V1 → V2 engineering retrospective and 4-layer PCB rules |
| [docs/wiring-quick-reference.zh-CN.md](docs/wiring-quick-reference.zh-CN.md) | Power-up, wiring and jumper settings, with the [36-connector Pin-1 map](docs/T1-T8-connector-pin1-map.png) |

**Fabrication note**: the `INT` and `DIFF` variants share `T1-T8-Combined-Gerber.zip`. All 32 mounting holes are `Ø 2.70 mm` non-plated slots (`93.0 × 93.0 mm` outer pitch) sized for `M2.5` hardware (standoff hex flat `≤ 4.7 mm`).

---

## Raw Measurement Data

| Path | Contents |
|---|---|
| [bench-report/t1-t6-t8-20261223/](bench-report/t1-t6-t8-20261223/README.md) | `T1–T6` and `T8` bench report (`README.md`, `PAPER-BENCH-REPORT.md`), 20 raw JSON logs and 4 summary plots (`.png` / `.svg`) |
| [bench-report/t7-20261224/](bench-report/t7-20261224/README.md) | `T7` phase-shifter report, `LOW/MID/HIGH` 3-channel sweep JSON/SVG, potentiometer log and **59 raw DS1104Z screenshots** |
| [tools/bench/](tools/bench/README.md) | PyVISA test bench (`DG1022U` + `DS1104Z` + `STM32`) and its mock test suite |
| [firmware/f407-filter-test/](firmware/f407-filter-test/README.md) | `STM32F407ZG` firmware (ADC/DAC loopback, `TIM1` frequency counter, DAC hysteresis sweep) |

Instrument serial numbers in the VISA resource strings are redacted as `<SERIAL-REDACTED>`. No measured values were changed.

### Simulation Baseline

[simulation/spice-v2/](simulation/spice-v2/README.md) holds the **758-case pre-layout ngspice 44.2 baseline**: netlists, per-case results, summary plots, scripts, `VALIDATION.json`, `CASE_INDEX.csv` and the HTML report. TI macro-models are not redistributed; their download sources and SHA-256 hashes are listed there.

### Reproduction

Run the offline bench-script self-test (no instruments needed):

```bash
python3 tools/bench/test_bench_mock.py
```

For hardware-in-the-loop measurements (`RIGOL DG1022U`, `RIGOL DS1104Z`, `STM32F407ZG`), set `BENCH_WIN_PYTHON` when running from WSL, then follow [tools/bench/README.md](tools/bench/README.md), [firmware/f407-filter-test/README.md](firmware/f407-filter-test/README.md) and [docs/wiring-quick-reference.zh-CN.md](docs/wiring-quick-reference.zh-CN.md). To reproduce the simulation baseline, see [simulation/spice-v2/README.md](simulation/spice-v2/README.md#reproduce).

---

## Limitations

- **Study design**: one board, one workflow and no control group. The outcome comes from the combined human + two LLM-agent platforms + deterministic EDA checks, so it cannot be credited to any single model, and it is not a controlled ablation or a benchmark.
- **Single unit and a local defect**: there is no board-to-board spread. On `T1`, an assembly short on `T1_LOCAL_3V3 / C116` disables `OUT_ADC`. `TPS7A2033` current limiting and `R108` keep `OUT_BIPOLAR` working. Repair and re-test are pending.
- **Fixture and supply limits**: unscreened `±1%` C0G capacitors; `1×` BNC alligator leads (about `80–120 pF`), which visibly affect `T3` `OFF` flatness (`0.109 dB`), the step rise time (`1.03 µs`) and `T5` `×1` peaking at `10 MHz`; and a dual switching `±5 V` supply whose `640–880 kHz` and `11–14 MHz` common-mode spikes narrow comparator hysteresis on slow ramps.
- **Open `[TBD]` items**: `T1` `OUT_ADC` after repair; direct `10×`-probe `OUT_ADC` cutoff sweeps on `T1–T4`; `STM32` `2CH_STRESS` settling comparison; DMM-grade quiescent currents and `T6` `< 10 mV` DC offset; `T7` `HIGH` `1 MHz` fixed-frequency pot sweep; `T8` linear-supply hysteresis, `Ioff` power-off leakage, `5 V` hot-plug transient and the `DIFF` build.
- **Tooling reproducibility**: the model identifiers are those exposed by the agent tools at the time (November 2026). Newer model versions may behave differently.

---

## Citation

If you use the hardware design, scripts, firmware, simulation data or measurement data, please cite the repository via [CITATION.cff](CITATION.cff) or GitHub's **"Cite this repository"** button:

```bibtex
@misc{qinyun_shiyu_llm_analog_pcb_2026,
  author       = {Qinyun-Shiyu},
  title        = {LLM-Assisted Analog Circuit and Four-Layer PCB Design: Physical Validation of Eight Signal Conditioning Modules},
  year         = {2026},
  howpublished = {\url{https://github.com/Qinyun-Shiyu/llm-assisted-analog-pcb-bench}},
  note         = {Single-board case study; 4-layer PCB source, Gerber/BOM/CPL, ngspice baseline, PyVISA bench scripts, STM32 firmware and raw measurement data}
}
```

## License

Open source, with one licence per kind of content (full texts in [LICENSES/](LICENSES/)):

| Content | License |
|---|---|
| Hardware design files (`hardware/`) | [CERN-OHL-S-2.0](LICENSES/CERN-OHL-S-2.0.txt) (strongly reciprocal open hardware) |
| Software and scripts (`tools/`, `firmware/`, `paper/generate_figures.py`, `simulation/spice-v2/tools/`, `simulation/spice-v2/netlists/`) | [MIT](LICENSES/MIT.txt) |
| Documentation, reports, measurement and simulation data, images | [CC-BY-4.0](LICENSES/CC-BY-4.0.txt) |

Third-party library footprints and symbols inside the EasyEDA project, and the TI SPICE models and datasheets (not redistributed), remain under their owners' terms. See [LICENSE](LICENSE).
