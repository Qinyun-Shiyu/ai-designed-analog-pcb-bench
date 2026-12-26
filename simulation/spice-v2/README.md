# V2 ngspice Validation Baseline (758 cases)

This directory publishes the pre-layout SPICE validation baseline for the V2 circuits. The README, technical report and design notes cite it as the "758-case ngspice baseline". These cases were run **before** schematic capture and PCB layout. They check the V2 circuit values against the V2 targets using unmodified Texas Instruments macro-models.

They are separate from the later layout-stage checks with extracted copper parasitics, which are published per module as `hardware/modules-v2/*/spice-verification.json` (run with ngspice-42).

- Simulator: ngspice 44.2 with XSPICE
- Valid cases: **758** (filters 296, ADC settling 207, T7 phase shifter 141, T6 summer 96, T5 preamp 7, T8 integrator/comparator 7, numerical cross-checks 4)
- Acceptance summary: [`VALIDATION.json`](VALIDATION.json) (`claimed_hardware_signoff: false`; this baseline does not sign off hardware)
- Case index: [`CASE_INDEX.csv`](CASE_INDEX.csv)
- Full illustrated report (Chinese, self-contained HTML; download and open in a browser): [`REPORT.html`](REPORT.html)

## Contents

| Path | Contents |
|---|---|
| `netlists/verified/` | The 758 netlists that produced the published results |
| `results/verified/*.json` | Per-case metadata, extracted metrics and per-group summaries |
| `plots/` | Summary figures (PNG/SVG) |
| `baseline/` | V1 baseline statistics and the V1 plan, kept for before/after comparison |
| `tools/` | Circuit definitions (`design.py`), test and corner definitions with fixed random seeds (`verify_v2.py`), the ngspice runner and the report builder |
| `models/*_nodeset.inc` | Initial-condition hints only; they do not pin the solution |
| `design.json`, `PLAN.md`, `BOM_changes.csv` | Final component values, the V2 plan at simulation time, and the V1 → V2 BOM change list |
| `sources.json`, `new_sources.json`, `st_sources.json`, `datasheet_sources_v2.json` | Download URLs and SHA-256 hashes of the vendor models and datasheets used |
| `MANIFEST.sha256` | Original SHA-256 manifest of the complete simulation package, including files not redistributed here |
| `README.zh-CN.txt` | Original reproduction notes (Chinese) |

## Not included

- **TI SPICE macro-models** (`OPA810`, `OPA2810`, `OPA1656`, `OPA365`, `TLV3501`, …) and **vendor datasheets**. They remain under their owners' copyright. Download them from the URLs in `sources.json`, check them against the hashes in `sources.json` / `MANIFEST.sha256` / `VALIDATION.json` (`model_hashes`), and place them under `models/<package-id>/` as listed in `MANIFEST.sha256`.
- **Raw waveform data** (`results/verified/*.dat`, `*.log`, about 190 MB). These are omitted to keep the repository small and are planned for the archived release.

## Reproduce

```bash
sudo apt install ngspice python3-numpy python3-scipy python3-matplotlib fonts-noto-cjk
pip install -r requirements.txt
# put the TI models under models/ (see "Not included"), then:
NGSPICE=/usr/bin/ngspice python3 tools/verify_v2.py all
python3 tools/write_design.py
python3 tools/build_report.py
```

The saved netlists contain the absolute workspace path of the original run (`/workspace/analog-suite-v2/...`). Regenerate them with the scripts instead of running the saved files directly. Groups can be run separately: `python3 tools/verify_v2.py filters t5 t6 t7 t8 adc numerical` (`numerical` depends on `adc`).

## Scope limits

- Randomized tolerance samples on the filters do not prove every manufacturing extreme.
- "ADC < 0.1 LSB" means the deterministic settling residual of the defined equivalent sampling load, relative to the true DC steady state, for the selected sampling window.
- The STM32H7 sampling resistance is a sensitivity assumption, not a guarantee for any specific H7 part.
- LDO start-up and isolation-switch power-off transients were not fully simulated here.

## License

Scripts (`tools/`) and netlists (`netlists/`) are MIT. Data, plots, the report and the notes are CC-BY-4.0. See the repository [`LICENSE`](../../LICENSE).
