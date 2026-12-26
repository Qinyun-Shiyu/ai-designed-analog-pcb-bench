[English](README.md) | **简体中文**

> **定位说明**：本仓库是 **单块实板（n = 1）的 LLM 辅助模拟电路与四层 PCB 设计案例研究**，“bench”指台架实测（bench testing），并非受控基准测试（benchmark）。平台与模型分工依据 V2 阶段真实会话日志，见技术报告表 1b。

# LLM 辅助设计的八模块四层模拟信号链 PCB 实测（T1–T8 V2）

![T1–T8 100×100 mm 连续四层合板 Gerber 正反面预览](hardware/combined-100x100/T1-T8-Gerber-TOP-BOTTOM.png)

---

## 摘要

当前针对人工智能（大语言模型及智能体）辅助模拟电路与 PCB 设计的探索多停留在网表生成、SPICE 仿真或极简低频演示层面，**普遍缺乏面向真实四层 PCB 实物、具备明确且成熟定量验收指标的端到端硬件测试案例**。为补齐这一真实物理验证样本，本文选取八类电性能边界清晰、理论解析成熟且易于客观量化的基础模拟前端与信号调理模块（`T1–T8`）作为检验载体：上排 `T1–T4` 为跨两个数量级（`10 kHz / 100 kHz / 500 kHz / 1 MHz`）的同构四阶 Butterworth 低通抗混叠滤波器及隔离式 `3.3 V` ADC 驱动前端（`TPS7A2033` + `OPA365` + `TMUX1511`）；下排 `T5–T8` 依次覆盖宽带两级前放（`×1 / ×10 / ×100`）、四路缓冲精密加减核（`A1 + A2 − B1 − B2`、`CMRR ≥ 60 dB`）、两级恒幅全通移相器（`100 Hz – 1 MHz` 覆盖 `−180°`、波动 `< 0.05 dB`）以及缓冲微积分器与 `3.3 V` 高速迟滞比较器。八个模块均按 **`25.0 × 50.0 mm` 独立四层板**完成设计与验证，**在投产阶段合拼为单张 `100.0 × 100.0 mm` 四层板仅用于降低打样与 SMT 贴片消耗（模块间零电气连接、铜距分界 `≥ 1.00 mm`）；贴装回板后已沿模块分界物理切割拆分为独立子板，分别开展台架实测**。

从 V2 电路参数与 `758` 例原厂宏模型 `ngspice` 仿真基线确认起，至 `100 × 100 mm` 拼板制造文件冻结止（2026-11-11 至 2026-11-20），设计由两个 LLM 智能体平台经 **`WSL + 嘉立创 EDA 专业版（JLCEDA Pro）+ easyeda-agent` 技能**接力完成：**Codex CLI**（`gpt-6-astra` / `gpt-6.1-sol` / `gpt-6.2-sol`）主导 11-11 至 11-15 的原理图与首版四层布局布线及 11-20 的合板投产，**Antigravity CLI**（`gemini-4-hydrogen-xhigh` / `gemini-4-carbon-high`）承担独立现场审计并主导 11-16 至 11-19 的 `T1` 治理与 `T5–T8` 整板重构，两个平台按阶段互为实现方与审计方（分工依据本机会话日志，见表 1b），配合确定性工具链（`ngspice`、原生严格 DRC、独立四层 Gerber 审计）与人工现场决策形成闭环。**本文重点剖析了真实四层 PCB 迭代中 AI 多项“先提出、后经物理证伪被迫放弃”的完整决策轨迹，以及原理图可读性治理（由 `easyeda-agent` 技能约束实现模块化分区、在人工引导下消除无标识端口与文字压线实现美观化）和人工在走线微调、过孔精简、三维手指操作空间把关中的双向作用（含静默手改与操作失误带来的真实负面摩擦）**，涵盖五类仅靠网表或常规 DRC 难以拦截的真实工程问题：（1）`T7` 放弃 `OPA2690 + 200 Ω` 双极扩板路线（实测铜阻差已超匹配预算 `2.76×`、扩板破坏拼板且留 `11.01 mm` 地裂口），重置为 `OPA810 + OPA2810` 方案 2B 回归 `25 × 50 mm` 全顶面；（2）`T5/T6` 放弃“经验性并联 `10 nF C0G` 去耦”（揭露早期理想零阻抗电压源仿真使去耦短路失效，计入实测走线电感后暴露 `6.46–12.97 Ω` 反谐振峰）；（3）`T6` 放弃 `60` 件全功能方案（裁剪至 `46` 件）并放弃将 `330 Ω` 求和电阻升至 `1 kΩ/2 kΩ`（寄生角点下 `500 kHz` CMRR 跌至 `53.95/47.10 dB`），改以镜像布局与四通道铜阻配平达成 80 角点最低 `63.36 dB`；（4）`T1–T4` 放弃增量打补丁与冗余 `R114 + C113` 退耦，清零重评地过孔并原地改置 `C119 = 10 nF C0G` 使 `1 MHz` 基准抑制提升 `47.35 dB`；（5）`T5` 放弃反馈阻尼电阻（反而使 VFA 尖峰恶化至 `4.27 dB`）、`T8` 拒绝“仅 DRC=0”的初版布线并放弃 `C810 = 100 nF`（原位换 `10 µF X5R` 将 `5 V` 热插拔过冲由 `8.80 V` 压至 `5.36 V`）。

最终制造文件（`340` 封装、`888` 焊盘、`193` 独立网络、`366` 钻孔）三次原生严格 DRC 为 `0`，按默认 `INT` 版（`336` 件，未手工挑件筛选 `±1%` C0G 电容与同卷 `±0.1%` 电阻）一次贴片回板并物理切割分板后，零飞线完成 `T1–T8` 独立上电与自动化实测。已测结果显示：`T1–T4` 双极主输出（`OUT_BIPOLAR`）截止频率误差均落在 `−0.017%` 至 `−0.443%`（指标 `±1.5%`），`T5` `×100` 档 `-3 dB` 带宽实测 `4.98 MHz`（与仿真 `5.11 MHz` 差 `−2.5%`），`T6` 在未配对电阻且未装 `C610` 下 `100 Hz–500 kHz` 真 CMRR 全段 `≥ 64.39 dB`（`A1+B2` `500 kHz` 达 `70.28 dB`），`T7` `MID 20 kHz` 全程调相（`−0.71°` 至 `−341.75°`）恒幅极差 `0.0152 dB` 且实板反推 `3296W` 端间电容仅 `C_p ≈ 0.28 pF`（优于保守假设 `1.0 pF` 近 4 倍），`T8` 积分器 `100 Hz–200 kHz` 幅频误差 `< 0.10 dB`、比较器实现 `10 MHz` 满幅翻转与 STM32 `5 MHz` 测频及 DAC 迟滞扫描闭环。本文同时如实报告实板暴露的局部装配缺陷（`T1` `C116 / T1_LOCAL_3V3` 对地短路）、测试条件边界（`1×` 鳄鱼夹容性负载、未筛选 `±1%` 电容下 `T3` 关闭带宽限制极差 `0.109 dB` 与阶跃偏慢、开关电源毛刺）及尚留空的未测专项。

**关键词**：AI 辅助 PCB 设计；实物硬件测试案例；模拟信号链；四层 PCB 协同设计；寄生参数提取；电源分配网络（PDN）反谐振；实板验证

> 完整全文见 [T1-T8 模拟信号链合板设计与验证小论文](paper/T1-T8-technical-report.zh-CN.md)。

---

## 实测验收总表与曲线

| 模块 | 功能 | 核心实测结果 | 设计指标（`PLAN.md`） | 状态 |
|---|---|---|---|---|
| **T1** | 10 kHz 四阶 LPF + ADC | `fc = 9,972.2 Hz (-0.28%)`，平坦度 `0.092 dB`，`2fc = -24.22 dB` | `fc ±1.5%`，`< 0.1 dB` | `BIP` **通过**；`OUT_ADC` 待修 `C116` 短路 |
| **T2** | 100 kHz 四阶 LPF + ADC | `fc = 99,872.7 Hz (-0.13%)`，平坦度 `0.008 dB`，`PA0→PA4` 环回通过 | 同上 + MCU 环回 | **通过** |
| **T3** | 500 kHz 四阶 LPF + ADC | `fc = 498.4–499.9 kHz`，`2fc = -24.01 dB`，`PA0→PA4` 环回通过 | 同上 + MCU 环回 | **通过** |
| **T4** | 1 MHz 四阶 LPF + ADC | `fc = 999,833.5 Hz (-0.02%)`，平坦度 `0.048 dB`，`tr = 380 ns` | 同上 + MCU 环回 | **通过** |
| **T5** | 两级前放（`×1/×10/×100`） | `×100` BW **`4.98 MHz`**，平坦度 `0.159 dB`，AC 偏置抑制 `> 74 dB` | BW `≥ 3 MHz`，`≤ 0.2 dB` | **通过** |
| **T6** | 四路精密加减核 | `100 Hz–500 kHz` 真 CMRR 全段 **`≥ 64.39 dB`**（`500 kHz` 达 `70.28 dB`） | CMRR `≥ 60 dB` | **通过** |
| **T7** | 两级全通移相（方案 2B） | `20 kHz` `−0.71°..−341.75°` 极差 **`0.0152 dB`**，解耦 `0.06°` | 过 `−180°`，`< 0.05 dB` | **通过** |
| **T8** | 积分器 + 3.3 V 高速比较器 | 积分误差 `< 0.10 dB`；比较器 `10 MHz` 翻转、STM32 `5 MHz` 测频闭环 | `0.100 V/µs` + MCU 隔离 | **通过** |

| T1–T4 四阶滤波实测波特图 | T5 前置放大幅频与隔直实测 |
|---|---|
| ![T1-T4 Bode](bench-report/t1-t6-t8-20261223/plots/01_t1_t4_filters_bode.png) | ![T5 Preamp](bench-report/t1-t6-t8-20261223/plots/02_t5_preamp_bode.png) |

| T6 四路频响与真 CMRR 实测 | T8 积分器波特图与比较器汇总 |
|---|---|
| ![T6 CMRR](bench-report/t1-t6-t8-20261223/plots/03_t6_adder_cmrr.png) | ![T8 Int/Cmp](bench-report/t1-t6-t8-20261223/plots/04_t8_int_cmp.png) |

| T7 2 kHz 三通道正交示波器实拍（`I / Q1 / S2`） | V2 合板正面 36 连接器 1 脚定位图 |
|---|---|
| ![T7 Scope](bench-report/t7-20261224/screenshots/16_mid_2000Hz_P_2k_quad_clean.png) | ![接口定位](docs/T1-T8-connector-pin1-map.png) |

---

## 仓库目录与复现

| 目录 / 文件 | 内容说明 |
|---|---|
| [paper/T1-T8-technical-report.zh-CN.md](paper/T1-T8-technical-report.zh-CN.md) | 完整技术报告（设计流程、证伪案例、人工双向作用实证、实测对照与全部图表） |
| [simulation/spice-v2/](simulation/spice-v2/README.md) | V2 布局前 `758` 例 `ngspice 44.2` 仿真基线（网表、逐例结果、汇总图、脚本、`VALIDATION.json`、`CASE_INDEX.csv` 与 HTML 报告；TI 原厂模型不随仓库分发，附下载来源与 SHA-256） |
| [docs/DESIGN-PROCESS.md](docs/DESIGN-PROCESS.md) | V1 → V2 设计复盘与四层 PCB 工程规范 |
| [docs/PLAN.md](docs/PLAN.md) | V2 八模块电路规格、器件选型与 ADC 采样建立分析基线 |
| [docs/wiring-quick-reference.zh-CN.md](docs/wiring-quick-reference.zh-CN.md) | V2 合板上电、接线、跳线与档位速查（附 [接口定位图](docs/T1-T8-connector-pin1-map.png)） |
| [hardware/combined-100x100/](hardware/combined-100x100/README.md) | `100 × 100 mm` 四层合板制板包（`.epro2`、`Gerber.zip`、INT/DIFF BOM & CPL、`bom-update/`、审计报告与 `SHA256SUMS`） |
| [hardware/schematics/](hardware/schematics/) | V2 原理图导出（T1–T4 拓扑参考、T5 改版、T6、T7-2B 及仿真、T8） |
| [hardware/modules-v2/](hardware/modules-v2/) | T1–T8 各单板冻结基线 Gerber、四层铜皮图、独立 BOM 与审计 JSON |
| [bench-report/t1-t6-t8-20261223/](bench-report/t1-t6-t8-20261223/README.md) | T1–T6、T8 实板联调报告（含 `PAPER-BENCH-REPORT.md`）、20 份原始 JSON 与 4 组实测图表 |
| [bench-report/t7-20261224/](bench-report/t7-20261224/README.md) | T7 移相实测报告、三档扫频 JSON/SVG 及 **59 张 DS1104Z 原始示波器截屏** |
| [tools/bench/](tools/bench/README.md) | Python VISA 自动化台架脚本（DG1022U + DS1104Z + STM32）与 mock 单元测试 |
| [firmware/f407-filter-test/](firmware/f407-filter-test/README.md) | STM32F407ZG 联调固件源码（ADC/DAC 实时环回、TIM1 测频、DAC 迟滞扫描） |

**测试台架脚本自检（无需真机）：**
```bash
python3 tools/bench/test_bench_mock.py
```

**制板与装配说明**：`hardware/combined-100x100/T1-T8-Combined-Gerber.zip` 为 4 层 `100 × 100 mm` 连续合板，INT/DIFF 共用 Gerber；32 颗安装孔均为 `Ø 2.70 mm` 无铜铣切孔（四角主孔心距 `93.0 × 93.0 mm`），适配 **`M2.5`** 螺丝与对边 `≤ 4.7 mm` 的铜柱/尼龙柱。上电前请先核对 [docs/wiring-quick-reference.zh-CN.md](docs/wiring-quick-reference.zh-CN.md)。

**实测数据说明**：VISA 资源串中的仪器序列号已统一脱敏为 `<SERIAL-REDACTED>`，测量数值未作任何改动。WSL 下实机运行台架脚本前需设置环境变量 `BENCH_WIN_PYTHON`（见 [tools/bench/README.md](tools/bench/README.md)）。

---

## 许可证

本仓库开源，按内容类型分别授权（完整条款见 [LICENSES/](LICENSES/) 与 [LICENSE](LICENSE)）：

| 内容 | 许可证 |
|---|---|
| 硬件设计文件（`hardware/`：EasyEDA 工程、Gerber、BOM/CPL、原理图与 PCB 导出） | [CERN-OHL-S-2.0](LICENSES/CERN-OHL-S-2.0.txt)（强互惠开源硬件许可） |
| 软件与脚本（`tools/`、`firmware/`、`paper/generate_figures.py`、`simulation/spice-v2/tools/` 与 `netlists/`） | [MIT](LICENSES/MIT.txt) |
| 文档、报告、实测与仿真数据、图片 | [CC-BY-4.0](LICENSES/CC-BY-4.0.txt) |

EasyEDA 工程内引用的第三方封装/符号库，以及未随仓库分发的 TI SPICE 模型与数据手册，仍归其权利人所有。
