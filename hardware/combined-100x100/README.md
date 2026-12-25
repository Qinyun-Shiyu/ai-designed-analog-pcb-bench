# T1–T8 合板制造文件

**100 × 100 mm，四铜层，一张连续 PCB。** 顶视从左到右，上排是 T1、T2、T3、T4，下排是 T5、T6、T7、T8。八个模块各保留独立的信号、供电和地。板材仅铣切外缘及 32 个安装孔，模块之间保留连续板材。

- [四层 Gerber ZIP](T1-T8-Combined-Gerber.zip) 包含铜层、阻焊、丝印、钢网、外形和钻孔。机械外形为 100 × 100 mm，独立钻孔共 366 个，32 个约 Ø2.70 mm 的非金属化安装孔位于 GKO。239 个电气过孔已包含在 366 个钻孔内。
- [嘉立创 EDA 可编辑工程](T1-T8-Combined.epro2) 在 Windows 本地目录实际导入并打开，回读与两轮保存重载一致。工程含一张合板 PCB，原理图编辑仍在源工程 `analog-suite-v2-jlc`。
- [正反面预览](T1-T8-Gerber-TOP-BOTTOM.png) 由实际 Gerber 绘制。背面按翻板后从下方观察的方向显示。

## 装配文件

默认采用 **T8 INT**。两个选项共用同一份 Gerber。T1–T4 使用各自的 Butterworth 定稿料件，T6 的 C610 两个版本均为空装。

|T8 贴装|整板采购 BOM|SMT BOM|SMT 坐标 CPL|装配数|
|---|---|---|---|---:|
|INT 默认|[BOM-INT.csv](BOM-INT.csv)|[BOM-SMT-INT.csv](BOM-SMT-INT.csv)|[CPL-SMT-INT.csv](CPL-SMT-INT.csv)|336 件，298 贴片、38 插件|
|DIFF|[BOM-DIFF.csv](BOM-DIFF.csv)|[BOM-SMT-DIFF.csv](BOM-SMT-DIFF.csv)|[CPL-SMT-DIFF.csv](CPL-SMT-DIFF.csv)|337 件，299 贴片、38 插件|

- INT 的 C807 为 1 nF（C326587），R805、R806、C808 空装。
- DIFF 的 C807 为 47 pF C0G（C326999），R803、R804 空装。
- 各版 SMT BOM 和 CPL 的位号逐一匹配。CPL 的 mm 坐标、旋转和面别沿用嘉立创 EDA 的整板导出。340 个实物位置的官方原始坐标见 [整板原始坐标](T1-T8-Combined-Placement.csv)，包含空装与手工插件位置。[嘉立创 BOM 与 CPL 格式](https://jlcpcb.com/help/article/advice-for-bom-and-cpl-files-preparation)
- T2、T3、T4 分别采用 2xx、3xx、4xx 位号。BOM 已按源板实例的料号对账，保留筛选和匹配备注。[位号对照表](designator-map.csv)

## 验证记录

两轮保存重载、原生归档导入回读和严格 PCB DRC 均通过，三次 DRC 都为 0 项。原始八份 PCB 文件的 SHA-256 与合板前一致。[工程验收](validation.json)

实际 Gerber 逐模块核对了四层铜、阻焊、丝印、钢网和钻孔。193 个电气网络全连通且相互隔离，8 个 NC 焊盘保持隔离。铜距模块分界至少 1.002 mm，铜距安装孔至少 0.651 mm，正反面丝印与阻焊开窗零重叠。[Gerber 实测几何审核](gerber-audit.json)

板厂 CAM、装配工艺和实板验收仍待完成。补充 DFM 的 29 条警告及覆盖限制见 [原始补充检查](combined-dfm.json)。
