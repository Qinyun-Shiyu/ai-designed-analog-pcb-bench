# T1–T8 单模块自动化扫频与全频点稳定截图脚本

面向当前已打板实测的 **V2 100×100 mm 合板（`combined-20261120`）**。接好**单个模块的一种固定接线**后，一条命令从头到尾连续跑完扫频、阶跃/时域测试与**每个频点一张稳定的 RIGOL DS1104Z 原图 PNG 截图**，全程无暂停，结束或 Ctrl+C 自动关闭 **RIGOL DG1022U** 输出。

## 稳定截图机制（默认 `--screenshots all`）

每个频点自动执行以下步骤（宁可每个点多花 ~2–3 秒，也要确保波形稳定、干净、无重影）：
1. **自动量程（`auto_range_channel`）**：实测当前频点峰峰值并动态调整 `V/div`，让波形满屏落在约 3.5–6 格且不削顶。
2. **清除旧迹 + 关闭余辉**：启动前设置 `:DISP:TYPE VECT` / `:DISP:GRAD:TIME MIN`，每个频点截屏前发 `:CLE` 避免上个频点残影。
3. **触发锁定 + 均值降噪 + 冻结截屏**：周期正弦扫频点（`≥ 50 Hz`）切到 `:ACQ:TYPE AVER`（默认 `8×`，可用 `--shot-avg 16` 调高）与 `:TRIG:SWE NORM` 锁定在主触发源，轮询 `:TRIG:STAT?` 确认 `TD` 触发锁定并等足 `--shot-settle`（默认 `1.0 s`）后 `:STOP` 冻结，再抓取并校验 PNG 魔数；低频（`< 50 Hz`）、CMRR 32× AVG、双音、迟滞与阶跃按各自物理特性冻结截屏。
4. **示波器底部读数自动配置**：自动开启 `FREQ / VPP / RPH / VAVG` 等屏幕底部测量项，方便直接留档或放进论文。

## 常用命令（单模块、单接线、一跑到底）

- **WSL**：运行 `./run_bench.sh ...`（实机需先设置环境变量 `BENCH_WIN_PYTHON`，指向装有 `pyvisa` / `pyserial` 的 Windows `python.exe`，脚本自动转发访问 NI-VISA / COM；`--mock` 或未设置时走本地 `python3`）
- **Windows**：直接运行 `run_bench.bat ...`

```bash
# 查看仪器 / 查看某模块接线（不操作仪器）
./run_bench.sh --list
./run_bench.sh t7 --show-wiring --t7-band mid

# T1–T4 四阶低通滤波器（每个频点自动稳态截图 + 阶跃截图；加 --mcu 连测 OUT_ADC 与环回）
./run_bench.sh t1
./run_bench.sh t2 --mcu
./run_bench.sh t3
./run_bench.sh t4

# T5 两级前置放大器（V2 档位：x1 / x10 / x100）
./run_bench.sh t5 --t5-gain 100 --t5-coupling dc
./run_bench.sh t5 --t5-gain 10 --t5-coupling ac

# T6 四路缓冲与加减核
./run_bench.sh t6 --t6-mode ch --t6-ch A1
./run_bench.sh t6 --t6-mode cmrr --t6-pair A1_B1
./run_bench.sh t6 --t6-mode sumdiff --t6-pair A1_MINUS_B2

# T7 两级全通移相（CH2=J703.1 I，CH1=J703.4 S2，DG CH2 关闭）
./run_bench.sh t7 --t7-band mid --t7-mode sweep
./run_bench.sh t7 --t7-band mid --t7-mode point --t7-freq 20000

# T8 积分 / 微分 / 比较器 / STM32
./run_bench.sh t8 --t8-mode int
./run_bench.sh t8 --t8-mode cmp-bip
./run_bench.sh t8 --t8-mode cmp-uni
./run_bench.sh t8 --t8-mode mcu-freq --mcu
./run_bench.sh t8 --t8-mode mcu-hyst --mcu
```

## 输出产物

默认保存在 `analog-suite-v2/evidence/bench-<模块>-<时间戳>/`：
- `*.json`：完整扫频与拟合原始数据
- `screenshots/01_*.png, 02_*.png, ...`：按频点顺序编号的 DS1104Z 稳定截屏原图
- `plots/*.svg`：零依赖矢量波特图 / CMRR 图 / T7 幅相图
- `report.md` / `report.html`：含 `PLAN.md` 指标自动判定的图文汇总报告
