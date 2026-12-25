# Analog Suite V2 — AI 辅助真实四层 PCB 设计与台架闭环验证（T1–T8 模拟信号链合板）

> **AI-Assisted Real-World 4-Layer Analog PCB Design & Bench Verification Case Study**  
> 从电路架构纠偏、SPICE 仿真、EasyEDA Pro 四层布局布线与独立 CAM 审计、`100 × 100 mm` 拼板制造，到 STM32F407 联调固件、Python VISA 自动化仪表台架测试、实测误差归因与完整验证报告的全链条公开仓库。

![T1–T8 100×100 mm 连续四层合板 Gerber 正反面预览](hardware/combined-100x100/T1-T8-Gerber-TOP-BOTTOM.png)

---

## 一、项目亮点：AI 如何参与真实四层模拟硬件的工程闭环

本项目不是概念性的“AI 画个原理图演示”，而是一套**经过工厂制板、SMT 贴片并完成仪表 + MCU 实板台架联调**的八模块四层模拟信号链（`100 × 100 mm` 连续四层合板，340 封装 / 888 焊盘 / 193 网络 / 366 钻孔 / 32 铣切安装孔，各模块电源与地完全独立）：

1. **规格纠偏与仿真先行（SPICE 证伪与收敛）**：
   - AI 辅助完成从 V1 到 V2 的架构纠偏（[PLAN.md](docs/PLAN.md)），覆盖 `T1–T4` 基准噪声 PSRR 对比、`T6` 80 角点寄生 CMRR、`T7` 方案 2B 抗寄生与解耦、`T8` 热插拔/PDN 与迟滞窗口建模。
   - **完整保留被物理证伪的路线与人工协同复盘**：见验证小论文 [§2.3 AI 方案提出与物理证伪 / §2.4 人工双向作用实证](paper/T1-T8-模拟信号链合板设计与验证小论文.md) 及 [设计过程复盘](docs/DESIGN-PROCESS.md)。
2. **四层 PCB 自动化约束审计与独立 CAM 闭环**：
   - 统一执行 4 层叠层、板边 `≥ 1.0 mm` 退让、`M2.5` 四角 `Ø 2.70 mm` 铣切孔与 `6 × 6 mm` 禁布、高阻反相节点四层避铜窗（No-Pour Window）、独立四层 Gerber 开短路与钻孔到异网间距审计（`validation.json` / `gerber-audit.json` / `combined-dfm.json`）。
3. **AI 协同编写自动化测试台架与 MCU 固件**：
   - **Python VISA 自动化测试套件**（[tools/bench/](tools/bench/README.md)）：自动控制 `RIGOL DG1022U` + `RIGOL DS1104Z` 与串口联调 STM32F407，执行多点扫频、谐波/互调 FFT、单源并联真 CMRR 测量、三通道幅相展开与报告自动绘图（含 `test_bench_mock.py` 单元测试）。
   - **STM32F407 联调固件**（[firmware/f407-filter-test/](firmware/f407-filter-test/README.md)）：支持 `PA0 ADC1 → PA4 DAC_OUT1` 实时环回、多采样率 ADC 采集、`TIM1` 自动切换门控测频（实测至 `5 MHz`）及 DAC 扫描迟滞阈值。
4. **实测数据、原始 JSON、示波器截屏与工程小论文全量透明公开**：
   - 不仅展示通过项，也完整记录台架局限（`1×` 鳄鱼夹容性负载、现场开关电源共模毛刺、HSI 时钟频偏）以及实板待修硬件缺陷（T1 `T1_LOCAL_3V3 / C116` 对地短路）。

---

## 二、实板台架验收总表（2026-12-23 / 12-24 实测）

被测硬件：`T1-T8-Combined` V2 合板（T8 INT 装配版） + STM32F407ZG 联调底板 · 测试仪器：`RIGOL DG1022U` + `RIGOL DS1104Z`（`1×` 探头，详见 [T1–T6/T8 联调报告](bench-report/t1-t6-t8-20261223/README.md)、[论文口径详报](bench-report/t1-t6-t8-20261223/PAPER-BENCH-REPORT.md) 与 [T7 实测报告](bench-report/t7-20261224/README.md)）。

| 模块 | 功能 | 核心实测结果 | 设计指标（`PLAN.md`） | 状态 |
|---|---|---|---|---|
| **T1** | 10 kHz 四阶 Butterworth LPF + ADC | `fc = 9,972.2 Hz (-0.28%)`，通带平坦度 `0.092 dB`，`2fc = -24.22 dB`，阶跃 `tr = 38.0 µs` | `fc ±1.5%`，`0–0.5fc < 0.1 dB`，`2fc ≈ -24.1 dB` | `BIP` **通过**；`OUT_ADC` 待修 `C116` 对地短路后补测 |
| **T2** | 100 kHz 四阶 Butterworth LPF + ADC | `fc = 99,872.7 Hz (-0.13%)`，平坦度 `0.008 dB`，`OUT_ADC` `0.2–3.0 Vpp` `0/0` 削顶，`PA0→PA4` 环回延迟 `1.51 µs` | 同上 + `OUT_ADC` 与 MCU 环回闭环 | **通过** |
| **T3** | 500 kHz 四阶 Butterworth LPF + ADC | `fc = 498.4–499.9 kHz (-0.02%~-0.32%)`，`2fc = -24.01 dB`，`OUT_ADC` 与 `PA0→PA4` 环回全通过 | 同上 | **通过** |
| **T4** | 1 MHz 四阶 Butterworth LPF + ADC | `fc = 999,833.5 Hz (-0.02%)`，平坦度 `0.048 dB`，`2fc = -23.95 dB`，阶跃 `tr = 380 ns`，`OUT_ADC` 环回全通过 | 同上 | **通过** |
| **T5** | 两级前置放大器（`×1 / ×10 / ×100`，DC/AC） | `×100` `-3 dB` 带宽 **`4.98 MHz`**（仿真 `5.11 MHz`），`1 kHz–1 MHz` 平坦度 `0.159 dB`；`AC` 档 `f_L = 1.64–1.69 Hz`，`+1 V` DC 抑制 `> 74 dB` | `×100` BW `≥ 3 MHz`，平坦度 `≤ 0.2 dB` | **通过** |
| **T6** | 四路精密加减法器（`A1+A2−B1−B2`） | 四路极性与增益 `0.9999–1.0012×`；`A1+B1` / `A1+B2` 单源并联真 CMRR `100 Hz–500 kHz` 全段 **`≥ 64.4 dB`**（`500 kHz` 达 `64.5 / 70.3 dB`） | `100 Hz–500 kHz` CMRR `≥ 60 dB` | **通过** |
| **T7** | 两级恒幅全通移相器（方案 2B，LOW/MID/HIGH） | `MID 20 kHz` 电位器全程 **`−0.71° .. −341.75°`**，幅值极差 **`0.0152 dB`**；两级解耦变动仅 **`0.06°`**；三档扫频下限均跨过 `−180°`；实测 `3296W` 寄生电容 `C_p ≈ 0.28 pF` | 覆盖 `0°` 至过 `−180°`，恒幅极差 `< 0.05 dB` | **通过** |
| **T8** | 有损积分器 + 3.3 V 高速迟滞比较器（INT 版） | 积分器 `100 Hz–200 kHz` 逐点误差 `< 0.10 dB`，`20/50 kHz` 三角波 `HD3 = -19.0 dB`；双极/单极比较器 `10 MHz` 满幅翻转；STM32 `PA8` `5 MHz` 测频与 `PA4` 单极迟滞闭环通过 | 积分斜率 `0.100 V/µs`，高速迟滞 + MCU 隔离 | **通过** |

### 实测汇总曲线与示波器实拍节选

| T1–T4 四阶滤波实测波特图 | T5 前置放大幅频与隔直实测 |
|---|---|
| ![T1-T4 Bode](bench-report/t1-t6-t8-20261223/plots/01_t1_t4_filters_bode.png) | ![T5 Preamp](bench-report/t1-t6-t8-20261223/plots/02_t5_preamp_bode.png) |

| T6 四路频响与真 CMRR 实测 | T8 积分器波特图与比较器汇总 |
|---|---|
| ![T6 CMRR](bench-report/t1-t6-t8-20261223/plots/03_t6_adder_cmrr.png) | ![T8 Int/Cmp](bench-report/t1-t6-t8-20261223/plots/04_t8_int_cmp.png) |

| T7 2 kHz 三通道正交示波器实拍（`I / Q1 / S2`） | V2 合板正面 36 连接器 1 脚定位图 |
|---|---|
| ![T7 Scope](bench-report/t7-20261224/screenshots/16_mid_2000Hz_P_2k_quad_clean.png) | ![接口定位](docs/T1-T8-接口定位.png) |

---

## 三、仓库目录导航

| 目录 / 文件 | 内容说明 |
|---|---|
| [paper/T1-T8-模拟信号链合板设计与验证小论文.md](paper/T1-T8-模拟信号链合板设计与验证小论文.md) | **核心技术报告 / 小论文**：面向 AI 辅助真实四层 PCB 设计的完整案例、设计迭代证伪记录与台架实测对照 |
| [docs/DESIGN-PROCESS.md](docs/DESIGN-PROCESS.md) | 从 V1 到 V2 的设计复盘与全流程工程纪律 |
| [docs/PLAN.md](docs/PLAN.md) | V2 全部 8 模块电路规格、元器件选型与 ADC 建立分析基线 |
| [docs/接线速查.md](docs/接线速查.md) | V2 合板上电、接线、跳线与档位速查（附 [接口定位图](docs/T1-T8-接口定位.png)） |
| [hardware/combined-100x100/](hardware/combined-100x100/README.md) | **V2 `100 × 100 mm` 四层合板全套制造文件**：`T1-T8-Combined.epro2`、`T1-T8-Combined-Gerber.zip`、INT/DIFF 双变体 BOM & CPL、`bom-update/` 替料表、DFM/Gerber 审计报告与 `SHA256SUMS` |
| [hardware/schematics/](hardware/schematics/) | V2 原理图导出（T1–T4 拓扑参考、T5 改版后、T6、T7-2B 及仿真、T8） |
| [hardware/modules-v2/](hardware/modules-v2/) | V2 八块子板独立冻结基线（各板 Gerber、正反面及四层铜皮预览、独立 BOM 与审计 JSON） |
| [bench-report/t1-t6-t8-20261223/](bench-report/t1-t6-t8-20261223/README.md) | T1–T6、T8 实板联调报告、论文口径详报、20 份原始实测 JSON 与 4 组汇总图表 |
| [bench-report/t7-20261224/](bench-report/t7-20261224/README.md) | T7 两级全通移相实测报告、电位器点测日志、三档扫频 JSON/SVG 及 **59 张 DS1104Z 原始示波器截屏** |
| [tools/bench/](tools/bench/README.md) | Python 自动化台架测试套件（PyVISA + RIGOL + STM32 联调脚本与 mock 单测） |
| [firmware/f407-filter-test/](firmware/f407-filter-test/README.md) | STM32F407ZG 实板联调固件源码（CMake 工程，ADC/DAC 环回、测频与迟滞扫描） |

---

## 四、快速复现与使用注意

1. **制板与贴片**：
   - `hardware/combined-100x100/T1-T8-Combined-Gerber.zip` 为 **4 层 `100 × 100 mm` 连续合板**，INT 与 DIFF 两种 T8 装配变体共用同一份 Gerber，按需选用对应的 `BOM-SMT-INT.csv` / `CPL-SMT-INT.csv`（或 `DIFF`）；4 颗精密电阻缺料等效替代版见 `hardware/combined-100x100/bom-update/`。
   - 合板 32 颗安装孔（含四角主孔心距 `93.0 × 93.0 mm`）均为 `Ø 2.70 mm` 无铜铣切孔，适配 **`M2.5`** 螺丝与对边 `≤ 4.7 mm` 的铜柱/尼龙柱。
2. **上电与联调**：
   - 上电前先查阅 [docs/接线速查.md](docs/接线速查.md)：各模块电源与地独立，顶边 3P 排针均为 `1:+5V / 2:0V / 3:-5V`；T5/T7/T8 跳帽请断电插拔。
3. **运行测试台架自检（无需真机即可跑 mock 单测）**：
   ```bash
   python3 tools/bench/test_bench_mock.py
   ```
