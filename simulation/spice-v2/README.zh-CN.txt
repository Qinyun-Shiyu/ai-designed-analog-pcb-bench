ANALOG SUITE V2 / 修订设计与758例重仿真

先打开 REPORT.html（图片已内嵌，可独立阅读），然后阅读 PLAN.md。
BOM_changes.csv 为变更清单，不是经过ERP核验的生产BOM。
CASE_INDEX.csv / VALIDATION.json 是最终有效测试索引与验收状态。

Linux/Debian 复现：
  apt install ngspice python3-numpy python3-scipy python3-matplotlib fonts-noto-cjk
  NGSPICE=/usr/bin/ngspice python3 tools/verify_v2.py all
  python3 tools/write_design.py
  python3 tools/build_report.py

本次实测ngspice 44.2；须带XSPICE模块。Python依赖见requirements.txt。
工作路径可更换，脚本会重建绝对路径网表及.spiceinit。netlists/verified中的已保存网表
记录了本次工作区路径；迁移机器后应使用脚本重建，而非直接运行旧网表。
脚本默认最多3个仿真进程并发，输入未改变时使用缓存；强制重跑可使用一个新解压目录，
或者将 results/verified 下的测试 .dat/.log/.json 另存后移走，保留源文件及models。
所有.seed/.nodeset只提供初值，不固定求解结果。原厂模型文件未改动。

目录：
  baseline/                 原始设计与上轮审查统计，供前后对照
  design.json               最终元件配置
  tools/design.py           SPICE连接关系
  tools/verify_v2.py        各板测试与角点定义、固定随机种子
  models/                   TI原始模型、求解初值
  netlists/verified/        本轮有效网表
  results/verified/         波形数值、日志、逐例元数据和汇总
  plots/                    独立PNG/SVG图，可导出
  datasheets/               被用作证据的数据手册

分组执行：python3 tools/verify_v2.py filters t5 t6 t7 t8 adc numerical
numerical依赖adc组已完成；build_report依赖所有组的manifest均存在。

有效测试：758例。随机滤波器容差样本并不证明所有制造极限。
ADC <0.1 LSB 指已定义等效采样负载相对于真实DC稳态的确定性建立残差。
H7电阻是敏感性假设，不能当作具体STM32H7型号的保证。
LDO与隔离器件未做完整硅片/关断瞬态仿真；PCB/ERC/DRC和实物验收未完成。

存储能力见RESOURCES.json。此工作区ngspice已可运行；约30GiB仍可用。
本轮保存约181MiB原始波形；一万例同样构成的负载约需2.3GiB原始数据，
这不是固定配额。更长的瞬态和更多保存节点会显著增加文件、内存和时间。
建议批量仿真只保存必要节点，分批压缩、归档并维护每例参数和SHA256。
