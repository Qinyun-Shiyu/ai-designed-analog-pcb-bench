"""Generate the revised design and delta BOM from the final value table."""
import json,csv
from pathlib import Path
from spice import ROOT
cfg=json.loads((ROOT/'design.json').read_text())
def val(x):
    if x>=1000:return f'{x/1000:g} kΩ'
    if x>=1:return f'{x:g} Ω'
    return f'{x*1e9:g} nF' if x>=1e-9 else f'{x*1e12:g} pF'
tables={}
for family in ['BW','Bessel']:
    lines=['|子板|目标截止|R1A|R2A|Cf1|Cg1|R1B|R2B|Cf2|Cg2|','|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for i,v in enumerate(cfg['filters'][family]):lines.append('|T'+str(i+1)+'|'+['10 kHz','100 kHz','500 kHz','1 MHz'][i]+'|'+'|'.join(val(x) for x in v)+'|')
    tables[family]='\n'.join(lines)
text='''# 模拟信号链拼板设计修订版 V2

版本日期：2026-11-10。来源：用户提供的 `PLAN.md`，原文保存在 `baseline/PLAN.v1.md`。本文件替代 V1 的电路参数、接口供电和验收条款；文件内原先的执行计划只是设计背景。本次交付为修订电路、SPICE 网表、逐板仿真及证据，未生成 PCB、Gerber 或完成 ERC/DRC。

## 1. 修订范围与验收边界

保留 100 × 100 mm、2 × 4 可拆分拼板，子板 25 × 50 mm，T1–T4 同版不同贴装、其余四款独立布局。仍为五款电路板。V-Cut 线为 x=25/50/75 mm、y=50 mm，线两侧各 1 mm 禁布；M2.5 孔径 2.7 mm、孔心距边 3.5 mm、焊盘外径 4.4 mm。新增器件占位必须在后续布局阶段核对。

本版的通过条件明确区分如下：

|项目|V2 验收条件|对 V1 的修改|
|---|---|---|
|T1–T4 截止|两路输出误差均在 ±1.5% 内；按下述 R/C、寄生范围抽样和角点复核|重新选型、提高关键电容值并重新配阻|
|Butterworth 平坦度|0 至 0.5fc 幅度变化 <0.1 dB|保留原指标|
|Bessel|0.5fc 衰减 ≤0.8 dB，0.01fc–0.5fc 群时延变化 ≤2%，小信号阶跃过冲 ≤2%|取消不符合 Bessel 理论的 0.1 dB 平坦度与“零过冲”|
|T5|×100 带宽 ≥3 MHz；100 Hz–1 MHz 幅度变化 ≤0.2 dB|增加明确平坦度上限，接受输入电压噪声增加|
|T6|100 Hz–500 kHz CMRR ≥60 dB；源阻抗须匹配，推荐 50 Ω、差值 ≤10 Ω|增加四路缓冲、匹配电阻和补偿；不再保证任意源阻抗|
|T7|所测频点、调节范围内幅度变化 <0.05 dB；覆盖 −180°，另有 0°参考位置|取消有限电位器“连续无盲区到精确零度”的表述|
|T8|积分/微分功能正确；比较器典型迟滞半宽约 33 mV，记录真实中心偏移|修正迟滞电阻、单极性模式与封装|
|ADC|选定长采样窗口下，开关电容等效负载的确定性建立残差 <0.1 LSB（12 位）|放弃所有 MCU 最短采样窗口都通过的要求；H7 只做参数敏感性|

这些是宏模型、已定义负载和被测角点下的结论，不能代替器件工艺极限、布局寄生、温漂、EMI 和实板测量。抽样通过不等于穷尽所有组合。

## 2. 公共供电、接口和布局

- 外部供电为 ±5 V；本次运放仿真轨为保护二极管后 ±4.7 V。建议整板电源每轨至少 0.3 A，优先留到 0.5 A 并设置限流；这是选型余量，尚未完成整板热仿真和上电浪涌核算。
- 保留入口肖特基二极管、每轨 10 µF 与每芯片每轨 100 nF。采用防呆连接器；删除“任意反接绝不损坏、漏电必定小于 1 µA”的保证。二极管压降、温度和外部信号回流需实测。
- T1–T4 与 T8 各新增/统一使用 `TPS7A2033PDBVR` 板载 3.3 V LDO：IN 接正轨，EN 接 IN，GND 接地，NC 悬空，OUT 为 3V3_LOCAL。IN 1 µF、OUT 2.2 µF，并确保直流偏压降容后的有效输出电容 ≥1 µF。数据手册给出输出精度 ±1.5%；仿真以理想直流供电和此电压范围表示，未包含 LDO 动态宏模型。
- 滤波器输出座改为 1×6P：1 OUT_BIPOLAR、2 GND、3 OUT_ADC、4 MCU_VDDA、5 ADC_VREF、6 ADC_CONNECT。第 4 脚只供模拟隔离开关，**不再供 OPA365**。ADC_VREF 是外部参考输入；没有 MCU 时默认断开 ADC_CONNECT，仅使用双极性输出。
- 所有模拟输出负载约定为 ≥100 kΩ、连线与测量总电容约 10 pF；47 Ω 输出电阻不是任意长度电缆稳定性的保证。输入信号源仿真为 50 Ω。
- 顶层放器件；底层尽量连续地，仅在高阻敏感焊盘下按实际提取结果局部净空。仿真假设每敏感节点新增对地寄生 1 pF，容差复核 0.5–1.5 pF；不能凭“挖铜 1 mm”认定真实寄生一定小于 0.5 pF。

## 3. T1–T4 四阶滤波器

输入：插座 100 kΩ 下拉 → 470 Ω 保护电阻及双轨低电容钳位 → `OPA810IDBVR` 跟随器。钳位仿真使用通用二极管，每颗 Cjo=1.5 pF；真实选件的电容和漏电需复核。

滤波核换为 `OPA2810IDR`（双运放，SOIC-8）。每节明确连接为：前级输出 → R1 → 节点 N → R2 → 同相端 P；Cf 接 N 与本节输出；Cg 接 P 与地；反相端直接接本节输出。两个低通节串联。输出一路经 47 Ω 接 OUT_BIPOLAR，另一路接 ADC 电平变换。

电阻用 E96、±0.1%；滤波电容用 C0G/NP0，要求实际落在标称 ±0.5% 内。可采购更高精度品或对 1% 器件测量分选；普通 1% 料直接贴装不符合此次容差假设。以下为完整替换表，旧值作废。

### 3.1 Butterworth 默认贴装

@BW@

### 3.2 Bessel 备选贴装

@BESSEL@

只允许二选一装配，不能混用两套阻容表。Bessel 的小过冲和约 0.7 dB 半截止衰减是本版接受的特性。二阶旁路、高通互换、任意替代运放不在这轮通过范围内；这些配置若保留焊盘，必须标注“另行验证”。

OPA2810 的电压噪声典型约 6 nV/√Hz，高于 OPA1656 的约 2.9 nV/√Hz；本版用噪声代价换取高频响应余量，没有声称保持 V1 的噪声水平。

## 4. ADC 驱动与 MCU 连接

### 4.1 电路与阻值

`OPA365AIDBVR` 由 3V3_LOCAL 经 **1 Ω + 22 µF || 100 nF** 供电。单电源反相变换，输入电阻固定 499 Ω；同相参考采用下表分压。输出经 **100 Ω → TMUX1511 → 100 pF 电荷桶 → OUT_ADC**，OUT_ADC 另加 100 kΩ 下拉。100 pF 用 C0G ±1%。反馈采自 OPA365 输出、位于隔离电阻之前。

|外部 VREF|Rin|Rfb|同相端上臂 Rhi|下臂 Rlo|理想驱动器公式|
|---|---:|---:|---|---:|---|
|3.3 V|499 Ω|499 Ω|4.99k + 4.99k + 4.99k|4.99 kΩ|1.65 − Vin|
|3.0 V|499 Ω|453 Ω|4.99k + 4.53k + 4.53k|4.99 kΩ|1.50 − (453/499)Vin|
|2.5 V|499 Ω|374 Ω|4.99k + 3.74k + 3.74k|4.99 kΩ|1.25 − (374/499)Vin|

电阻 ±0.1%，反馈与分压尽量选低温漂匹配组。上式先给出驱动器输出；100 kΩ 下拉与 100 Ω、开关导通电阻造成约 0.1% 的固定衰减，此外仍有器件失调和电阻误差。报告中的 <0.1 LSB 指相对于**该电路实际稳态值的采样建立误差**；完整直流精度需要两点校准，不能把它称作 ADC 总误差。

OPA365 输入范围按滤波器送入的实际瞬时电压约束为 ±1.5 V。大阶跃时 Butterworth 可产生约 11% 过冲，应据此进一步降低满幅阶跃输入；不能同时保证任意满幅阶跃、无削顶和满量程映射。

### 4.2 掉电隔离和使能

`TMUX1511PWR` 采用 TSSOP-14，一条通道用于上述模拟信号，VDD 接 MCU_VDDA、GND 接公共地、100 nF 去耦；SEL 接 ADC_CONNECT 并用 100 kΩ 下拉。闲置通道 SEL 接地，S/D 接地。信号通道在 MCU 掉电时具有数据手册定义的隔离功能。仿真使用最坏导通电阻 4.5 Ω，并在两端各加 6 pF 作为保守导通电容负载；这不是厂商开关瞬态宏模型。

MCU_VDDA 与外部 VREF 必须配套，VREF 不高于允许的 ADC 参考电压。先使 MCU 电源、VREF 和本板电源稳定，至少等待 1 ms，再置 ADC_CONNECT=1，继续等待 10 µs 后采样；关机前置 0 并等待 ≥10 µs。掉电隔离允许的是有限漏电：TMUX1511 全温度额定关断漏电最高 ±2 µA，100 kΩ 下拉对应静态上界约 0.2 V。其供电关断延迟最长 4 µs，突发掉电/热插拔仍需按具体 MCU 的注入电流和电源时序实测，不作“零反灌”的绝对承诺。

### 4.3 采样与抗混叠

|后端|模型|采用的建立窗口|用途|
|---|---|---|---|
|STM32F103|内部 1 kΩ、8 pF|14 MHz ADC 时钟，13.5 cycles = 964.3 ns|12 位确定性建立；理论转换上限 0.538 MS/s（另加 12.5 转换周期）|
|STM32F407|内部最坏 6 kΩ、4 pF|36 MHz ADC 时钟，28 cycles = 777.8 ns|12 位确定性建立；理论转换上限约 0.900 MS/s（另加 12 转换周期）|
|STM32H7|4 pF，R 开关仅假设 0.5/1/2 kΩ|示例 8.5 / 32.5 cycles @36 MHz = 236.1 / 902.8 ns|12/16 位残差敏感性；不能据此对任何 H7 型号签核|

同时保留 F103 107.1 ns、F407 83.3 ns 的快速模式测试作为对照，不将它们列为通过的接口规格。采样电容测试模拟前一通道处于相反电位后的 acquisition；没有包含量化噪声、INL/DNL、热噪声、参考噪声、时钟抖动和连续多通道序列。

本版低通抗混叠建议采样率：Butterworth 的 T1/T2/T3/T4 分别为 0.1/0.8/2.4/5 MS/s；Bessel 为 0.1/0.8/3.6/8 MS/s，保留基带为 0–0.4fc。报告扫查前两个镜像区间。这些是**滤波器衰减所需采样率**，不是 MCU 吞吐量承诺。T1 可配 F103；T2 可配 F407；T3/T4 应通过 OUT_BIPOLAR 接另行验证的高速 ADC 前端，不能同时套用上表慢采样窗口和更高采样率。

本版已切断 OPA365 对 MCU_VDDA 的动态供电负载，但 VREF 分压仍有直流负载；不再承诺任何未定义 MCU 参考源的纹波都 <0.5 mV。

## 5. T5 两级前置放大器

核心换为 `OPA2810IDR`。每级 ×10：反馈 1.80 kΩ、下臂 200 Ω；每级 ×1：**短接反馈电阻且断开下臂**，用双极选择开关/成组跳线保证这两个动作一起发生，禁止只开下臂仍保留高阻反馈。两级可选 ×1、×10、×100。输入 AC 档仍为 100 nF + 1 MΩ，DC 档短接耦合电容；输入 470 Ω 及钳位，输出 47 Ω。

×100 标称小信号带宽约 5.11 MHz，1 MHz 增益约 98.39；平坦度按 0.2 dB 验收。约定输出峰值 ≤3 V，×100 输入峰值因此 ≤30 mV，并扣除失调余量；实测点为 1 MHz、输入 15 mV 峰值。模型中的极小谐波不是实物 THD 保证。

## 6. T6 加减、增益与偏置

四路输入分别加 1 MΩ 下拉、100 Ω 保护电阻、低电容双轨钳位及 OPA2810 跟随器；使用两颗双运放。不得悬空输入或用高阻源直接宣称高频 CMRR 达标。

求和核心保留 OPA1656：R601/R602 从 A1/A2 到同相端，R603 从同相端到地；R604/R605 从 B1/B2 到反相端，R606 为输出反馈。六颗均改为 **330 Ω**，要求六路最大比值偏差 ≤0.01%，推荐配对筛选或精密匹配网络。同相端追加 **1.3 pF C0G 补偿**，另预留微调位；结合板上真实寄生用共模扫频校准。R607 接地支路删除，不装也不作为调节选项。

核心关系仍为 Vcore=A1+A2−B1−B2。后级改为 OPA2810 反相求和：R608=R609=1 kΩ，反馈 1 kΩ + 1 kΩ 多圈电位器（滑臂与一端短接），增益 G=1–2。偏置 10 kΩ 多圈电位器两端各串 18.7 kΩ 接 ±4.7 V，滑臂经 OPA197 缓冲，范围约 ±0.992 V。零偏置档将缓冲输入切到地，不能把一个低阻电位器滑臂直接短接到地。Vout=−G(Vcore+Vofs)。要求 |Vcore|≤2 V、|G(Vcore+Vofs)|≤3 V。

T6 共需要 OPA2810 双运放三颗（四个输入缓冲和一个输出级，剩余通道跟随地）、OPA1656 一颗（剩余通道跟随地）、OPA197 一颗。输入夹具约定为 50 Ω、四路差值 ≤10 Ω；仿真覆盖 45/55 Ω 极限配对、敏感节点 0.5–1.5 pF 和指定匹配电阻角点。不同高阻信号源需分别缓冲/匹配后重新验证。

## 7. T7 两级全通移相

输入缓冲换为 OPA810，双全通核心换为 **OPA2690IDR，SOIC-8**；桥臂 Rin=Rf=200 Ω，选相对匹配 0.01% 组。该 SOIC-8 器件没有关断引脚，厂商 SPICE 子电路中的虚拟 DIS 输入固定接正轨，不得照模型的第六个参数画出错误实物引脚。

OPA2690 为双极输入，50 kΩ 电位器会产生明显直流误差。故每级电位器改为 5 kΩ（滑臂与端点连接），串联 4.7 Ω，并按下表换电容。每级 H=(1−sRC)/(1+sRC)，两级相位相加，两只旋钮可独立调节。

|档位|每级电容|主要使用范围|说明|
|---|---:|---|---|
|LOW|470 nF|100 Hz–5 kHz|建议薄膜，允许较大体积；不能当作常规 0805 C0G 采购|
|MID|22 nF|2 kHz–100 kHz|C0G 或合适薄膜|
|HIGH|1 nF|40 kHz–500 kHz|C0G|
|FINE|100 pF|400 kHz–1 MHz|C0G；改善高频零度附近分辨率|

0°参考开关同时断开两节调相电容并把各同相输入接到对应前级信号，运放与输出路径仍在回路中。它是测量参考位置；实际端到端传播相位仍随频率变化。有限串阻、端阻和接触电阻意味着连续旋钮不能从严格 0° 无间隙开始。报告列出理想电位器模型的最小相位；端阻、走线和开关电容会进一步改变它。所有档位均能跨过 −180°，不再称“0–180° 无盲区”。

按 ±1.5 V 输入设计。保留约 ±0.3 V 的直流误差预算和校准测试点；OPA2690 输入偏置电流导致的直流偏移不能当成滤波器输出零偏。电容、旋钮和桥臂布线对称，反馈环路最短；本版高速器件不能随意套用原布局。

## 8. T8 积分、微分与比较器

积分器沿用 OPA1656 缓冲 + 反相核：Rin=10 kΩ、Cf=1 nF、并联泄放 100 kΩ。泄放使 DC 增益有限为 −10，**不能阻止较大直流输入使输出饱和**；约定 DC 输入 ≤±0.3 V，输出约 ±3 V。清零跳线只用于受控复位，禁止在大输入信号时持续短接反馈。

微分选件：输入 1 nF 串 1 kΩ，反馈 10 kΩ 并 47 pF；此模式的 100 kΩ 泄放电阻必须 DNP。两种模式互斥贴装。

比较器使用 `TLV3501AIDBVR`，正确封装为 **SOT-23-6**：1 −IN、2 V−/GND、3 +IN、4 V+/3V3_LOCAL、5 OUT、6 SHDN/GND。**SHDN 接低使能**。仿真子电路引脚顺序为 IN+、IN−、SHDN、V+、V−、OUT，与物理引脚号不同。

正端参考上下臂改为各 1 kΩ。双极模式：负端通过 1 kΩ 接信号，通过 1 kΩ 接 3V3_LOCAL，正反馈 60.4 kΩ。单极模式：负端通过 1 kΩ 直接接 0–3.3 V 信号，断开到 3V3_LOCAL 的 1 kΩ 支路，同时正反馈切换为 27.4 kΩ。使用两组互锁跳线或双极开关切换，旧版“JP8_REF 接地即可”作废。

典型仿真阈值：双极约 +35.08/−31.10 mV（中心约 +1.99 mV，半宽约 33.09 mV）；单极约 1.68352/1.61846 V。TLV3501 内部迟滞与输入失调必须计入；这些不是全温度精密阈值保证。

保留 OUT_LOCAL，经 100 Ω 可直接接示波器。新增独立 MCU 输出：`SN74LVC1G125DBVR` 的 VCC 接 MCU_VDD（3.3 V），输入接比较器输出并加 100 kΩ 下拉，/OE 接地，输出经 100 Ω 接 OUT_MCU，MCU 侧加 10 kΩ 下拉及芯片 100 nF 去耦。该器件 Ioff 功能用于 MCU 掉电隔离（数据手册最大 ±10 µA；下拉对应 0.1 V 静态界），不能把 OUT_LOCAL 直接接未上电 MCU。本轮 SPICE 波形是比较器本地输出，MCU 缓冲器的边沿/热插拔时序仅完成数据手册级审查，尚未用 IBIS 或实物签核。

## 9. 模型、复现与后续交付界限

`design.json` 为最终滤波器阻容表与关键配置；`tools/design.py` 明确连接关系；`netlists/verified/` 为完整仿真网表；`results/verified/` 保存数据、日志及统计。TI 原始模型没有改参数来迎合目标。模型与数据手册来源见 provenance 文件。

`.nodeset` 文件仅提供非线性求解初始猜测，不锁定节点电压；滤波器另有独立工作点检查，防止将未稳定的供电点当作有效 AC 结果。理想电源、通用二极管、开关等效参数都已明示。

在生产前仍须完成：按实际封装绘制原理图并 ERC；五款子板布板、寄生提取与 DRC；确认新增器件及薄膜电容机械容纳；验证 LDO 噪声、热、供电切换与漏电；测量 CMRR、T7 幅相和具体 ADC 板的多通道采样。此处没有将这些未完成项目写成已通过。
'''
text=text.replace('@BW@',tables['BW']).replace('@BESSEL@',tables['Bessel'])
(ROOT/'PLAN.md').write_text(text)
rows=[]
for fam in ['BW','Bessel']:
 for i,values in enumerate(cfg['filters'][fam],1):
  for ref,value in zip(['R1A','R2A','Cf1','Cg1','R1B','R2B','Cf2','Cg2'],values):rows.append([f'T{i}',fam,ref,val(value),'0.1%' if ref.startswith('R') else '0.5% actual selected',1,'0805','Replaces V1 value'])
parts=[['T1-T4','all','U_FLT','OPA2810IDR','',4,'SOIC-8','Replace OPA1656'],['T1-T4,T7','all','U_BUF','OPA810IDBVR','',5,'SOT-23-5','Replace OPA1655'],['T1-T4','all','U_ADC','OPA365AIDBVR','',4,'SOT-23-5','499 ohm input; feedback by VREF'],['T1-T4,T8','all','U_LDO','TPS7A2033PDBVR','1.5% max',5,'SOT-23-5','Independent local 3.3 V'],['T1-T4','all','U_ISO','TMUX1511PWR','',4,'TSSOP-14','MCU-powered, enable pulldown'],['T1-T4','all','Rpower','1 ohm','1%',4,'0805','22uF+100nF'],['T1-T4','all','Riso','100 ohm','1%',4,'0805','Before isolation switch'],['T1-T4','all','Cbucket','100 pF','1%',4,'0805 C0G','After isolation switch'],['T1-T4','all','Rbleed_ADC','100 kohm','1%',4,'0805','After isolation switch'],['T5','all','U5','OPA2810IDR','',1,'SOIC-8','1.8k/200 x10; hard-short feedback x1'],['T6','all','U6_BUF/GAIN','OPA2810IDR','',3,'SOIC-8','4 buffers+output amplifier'],['T6','all','U6_CORE','OPA1656IDR','',1,'SOIC-8','R607 deleted; unused amp follows ground'],['T6','all','U6_OFS','OPA197IDBVR','',1,'SOT-23-5','Buffer bounded offset pot'],['T6','all','R601-R606','330 ohm','0.01% max relative spread',6,'0805 / matched network','Do not substitute independent 0.1%'],['T6','all','Ccomp','1.3 pF','C0G; trim on board',1,'0805','Plus input to ground'],['T7','all','U7','OPA2690IDR','',1,'SOIC-8','Model DIS tied to +rail; no physical DIS pin'],['T7','all','RV7A/B','5 kohm multi-turn','',2,'3296W-1-502LF','Wiper tied to end; series 4.7 ohm'],['T7','LOW','Ct1/Ct2','470 nF','film, phase calibrated',2,'Film footprint','Do not require 0805 C0G'],['T7','MID','Ct1/Ct2','22 nF','C0G/film',2,'0805 or selected film',''],['T7','HIGH','Ct1/Ct2','1 nF','C0G',2,'0805',''],['T7','FINE','Ct1/Ct2','100 pF','C0G',2,'0805',''],['T7','all','Rin/Rfb','200 ohm','0.01% relative',4,'0805','Matched bridge'],['T8','all','U8_CMP','TLV3501AIDBVR','',1,'SOT-23-6','Correct physical pinout in PLAN.md'],['T8','bipolar','Rhyst','60.4 kohm','0.1%',1,'0805','Select together with input reference branch'],['T8','unipolar','Rhyst','27.4 kohm','0.1%',1,'0805','Disconnect negative-input reference resistor'],['T8','MCU output','U8_ISO','SN74LVC1G125DBVR','Ioff support',1,'SOT-23-5','MCU-powered; OUT_LOCAL separate']]
rows+=parts
with (ROOT/'BOM_changes.csv').open('w',newline='') as out:
 w=csv.writer(out);w.writerow(['tile','assembly','reference','value_or_part','tolerance','quantity','footprint','note']);w.writerows(rows)
cfg.pop('tuning',None)
cfg.update({'ADC':{'amplifier':'OPA365','supply':'independent TPS7A2033PDBVR local 3.3 V','R_power_ohm':1,'C_power_uF':22,'R_in_ohm':499,'R_fb_ohm_by_vref':{'3.3':499,'3.0':453,'2.5':374},'R_iso_ohm':100,'switch':'TMUX1511PWR powered by MCU_VDDA','switch_model_Ron_max_ohm':4.5,'switch_model_each_terminal_pF':6,'bucket_pF':100,'pull_down_ohm':100000},'T5':{'amplifier':'OPA2810','feedback_ohm':1800,'gain_resistor_ohm':200},'T6':{'input_buffer':'OPA2810','core':'OPA1656','post_gain':'OPA2810','offset_buffer':'OPAx197','summing_resistors_ohm':330,'relative_R_spread_pct':.01,'positive_input_compensation_pF':1.3,'source_R_mismatch_limit_ohm':10},'T7':{'input_buffer':'OPA810','core':'OPA2690','bridge_ohm':200,'series_R_ohm':4.7,'pot_ohm':5000,'C_bands_F':[470e-9,22e-9,1e-9,100e-12]},'T8':{'comparator':'TLV3501','comparator_package':'SOT-23-6','bipolar_Rhyst_ohm':60400,'unipolar_Rhyst_ohm':27400,'MCU_output_isolator':'SN74LVC1G125'},'connectivity_source':'tools/design.py','physical_CAD_status':'not generated'})
(ROOT/'design.json').write_text(json.dumps(cfg,indent=2,ensure_ascii=False))
print('Wrote PLAN.md, BOM_changes.csv and final design.json')
