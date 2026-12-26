"""Validate retained evidence, plot figures, and build a self-contained HTML report."""
from pathlib import Path
import json,hashlib,html,base64,os,shutil,csv
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
font_path=Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
if font_path.exists():
    font_manager.fontManager.addfont(str(font_path))
    CN=font_manager.FontProperties(fname=str(font_path)).get_name()
else:CN="DejaVu Sans"
from spice import ROOT,MODEL,acdata,db
R=ROOT/'results'/'verified';P=ROOT/'plots';P.mkdir(exist_ok=True)
plt.rcParams.update({'font.family':CN,'axes.unicode_minus':False,'axes.spines.top':False,'axes.spines.right':False,'axes.grid':True,'grid.alpha':.18,'figure.dpi':120,'savefig.dpi':180,'font.size':10})
def read(name):return json.loads((R/(name+'.json')).read_text())
def data(name):return np.loadtxt(R/(name+'.dat'),skiprows=1,ndmin=2)
nom=read('filters_nominal');tol=read('filters_tolerance_summary');t5=read('T5');t6=read('T6');t7=read('T7');t8=read('T8');adc=read('ADC');nums=read('numerical_checks')
sections=['filters','t5','t6','t7','t8','adc','numerical'];manifests={n:read('manifest_'+n) for n in sections};names=sorted({n for group in manifests.values() for n in group})
meta=[];nrows=0;bytes_data=0
for name in names:
    m=read(name);cir=ROOT/'netlists'/'verified'/(name+'.cir');log=(R/(name+'.log')).read_text()
    assert hashlib.sha256(cir.read_bytes()).hexdigest()==m['sha256'],name+' input changed'
    assert m['returncode']==0,name+' process failed'
    assert not any(x in log for x in ['Error:','Error on line','Timestep too small','simulation(s) aborted']),name+' invalid log'
    d=data(name);assert np.isfinite(d).all(),name+' nonfinite'
    nrows+=len(d);bytes_data+=(R/(name+'.dat')).stat().st_size;meta.append(m)
criteria={
 'filter_cutoff_nominal':all(abs(r[o]['fc_error_pct'])<1.5 for r in nom for o in ['bipolar','adc']),
 'filter_cutoff_tested_tolerances':all(max(abs(r[k]) for k in ['fc_error_min_pct','fc_error_max_pct','adc_fc_error_min_pct','adc_fc_error_max_pct'])<1.5 for r in tol),
 'BW_flatness_tested_tolerances':all(r['flatness_max_dB']<.1 for r in tol if r['family']=='BW'),
 'Bessel_magnitude_delay':all(r['flatness_max_dB']<.8 and r['gd_ripple_max_pct']<2 for r in tol if r['family']=='Bessel'),
 'Bessel_step_overshoot':all(r['step_overshoot_pct']<2 for r in nom if r['family']=='Bessel'),
 'T5_x100_BW_and_flatness':all(r['bandwidth_Hz']>=3e6 and r['flatness_dB']<=.2 for r in t5['ac'] if r['g1']==10 and r['g2']==10 and not r['ac_coupled']),
 'T6_defined_matching_corners':t6['summary']['corners_min_CMRR_dB']>=60,
 'T7_amplitude_span':max(r['gain_span_dB'] for r in t7['tuning_summary'])<.05,
 'T7_reaches_180':all(r['max_delay_deg']>180 for r in t7['tuning_summary']),
 'T7_independent_knobs_span':np.ptp([r['gain_dB'] for r in t7['independent_knobs_1MHz']])<.05,
 'T8_typical_hysteresis':all(30<r['half_width_mV']<36 for r in t8['comparator']),
 'ADC_precision_nominal_12bit':all(abs(r['error_LSB'])<.1 for r in adc['settling'] if r['profile'] in ['F103_precision','F407_precision']),
 'ADC_precision_tested_passive_supply_temp_corners':all(abs(r['error_LSB12'])<.1 for r in adc['passive_corners']),
 'numerical_convergence_crosscheck':all(abs(r['tight_Gear_error_LSB'])<.1 for r in nums)}
criteria={k:bool(v) for k,v in criteria.items()};assert all(criteria.values()),criteria
used_models=sorted({m for row in meta for m in row['models']});model_hashes={m:{'file':MODEL[m],'sha256':hashlib.sha256((ROOT/'models'/MODEL[m]).read_bytes()).hexdigest()} for m in used_models}
stat={'valid_SPICE_cases':len(names),'cases_by_section':{k:len(v) for k,v in manifests.items()},'saved_numerical_rows':nrows,'raw_data_bytes':bytes_data,'sum_process_wall_seconds':sum(m['seconds'] for m in meta),'median_process_seconds':float(np.median([m['seconds'] for m in meta])),'max_process_seconds':max(m['seconds'] for m in meta),'criteria':criteria,'model_hashes':model_hashes,'claimed_hardware_signoff':False}
(ROOT/'VALIDATION.json').write_text(json.dumps(stat,indent=2,ensure_ascii=False))
with (ROOT/'CASE_INDEX.csv').open('w',newline='') as out:
 w=csv.writer(out);w.writerow(['case','analysis','seconds','input_sha256']);w.writerows([m['name'],m['command'],m['seconds'],m['sha256']] for m in meta)
# Curated corpus excludes obsolete failed iterations, which remain in scratch folders.
for folder,exts in [(R,['.dat','.log','.json']),(ROOT/'netlists'/'verified',['.cir'])]:
 for path in list(folder.iterdir()):
  if path.suffix not in exts or path.stem in names:continue
  if path.suffix=='.json' and ('seconds' not in json.loads(path.read_text()) if isinstance(json.loads(path.read_text()),dict) else True):continue
  if path.suffix=='.json' and path.stem.startswith('manifest_'):continue
  if path.suffix=='.json' and path.stem not in names and not path.with_suffix('.cir').exists() and path.stem in ['filters_nominal','filters_tolerance','filters_tolerance_summary','T5','T6','T7','T7_tuning','T8','ADC','numerical_checks']:continue
  dest=folder.parent/'excluded_previous_runs';dest.mkdir(exist_ok=True);path.replace(dest/path.name)

def finish(fig,name):
 fig.tight_layout();fig.savefig(P/(name+'.svg'));fig.savefig(P/(name+'.png'));plt.close(fig)
# 1. Four filters: distinguish families and retain ADC loading.
fig,axs=plt.subplots(2,2,figsize=(11,7))
for tile,ax in enumerate(axs.flat,1):
 for fam,color in [('BW','#176b87'),('Bessel','#c06524')]:
  f,(g,a)=acdata(data(f'T{tile}_{fam}_ac'));fc=[1e4,1e5,5e5,1e6][tile-1]
  ax.semilogx(f/fc,db(g)-db(g[0]),label=fam+' 双极性',color=color)
  ax.semilogx(f/fc,db(a)-db(a[0]),'--',color=color,alpha=.65,label=fam+' ADC')
 ax.set(xlim=(.02,10),ylim=(-70,1),xlabel='频率 / 目标 fc',ylabel='归一化幅度 / dB',title=f'T{tile} · {fc/1000:g} kHz');ax.axhline(-3.0103,color='gray',lw=.8);ax.axvline(1,color='gray',lw=.8)
axs[0,0].legend(fontsize=8);finish(fig,'01_filters')
# 2. Tested tolerances.
fig,axs=plt.subplots(1,2,figsize=(11,4.1))
for fam,color,offset in [('BW','#176b87',-.1),('Bessel','#c06524',.1)]:
 rows=[r for r in tol if r['family']==fam];x=np.arange(1,5)+offset;lo=np.array([r['fc_error_min_pct'] for r in rows]);hi=np.array([r['fc_error_max_pct'] for r in rows]);mid=(lo+hi)/2
 axs[0].errorbar(x,mid,yerr=[mid-lo,hi-mid],fmt='o',capsize=5,label=fam,color=color)
 axs[1].plot(range(1,5),[r['flatness_max_dB'] for r in rows],'o-',label=fam,color=color)
axs[0].axhline(1.5,color='#b03a2e',ls='--');axs[0].axhline(-1.5,color='#b03a2e',ls='--');axs[0].set(xticks=[1,2,3,4],xlabel='子板编号 T',ylabel='截止频率误差 / %',title='每种配置：10 角点 + 24 随机样本')
axs[1].axhline(.1,color='#176b87',ls='--');axs[1].axhline(.8,color='#c06524',ls='--');axs[1].set(xticks=[1,2,3,4],xlabel='子板编号 T',ylabel='至 0.5fc 幅度变化 / dB',title='Butterworth 与 Bessel 采用不同指标')
for ax in axs:ax.legend();
finish(fig,'02_tolerances')
# 3. T5 frequency response and large signal.
fig,axs=plt.subplots(1,2,figsize=(11,4.1))
for g1,g2 in [(1,1),(10,1),(1,10),(10,10)]:
 f,(g,)=acdata(data(f'T5_{g1}x{g2}_AC0'));axs[0].semilogx(f,db(g)-db(g[0]),label=f'{g1}×{g2}')
axs[0].set(xlim=(100,2e7),ylim=(-6,.5),xlabel='频率 / Hz',ylabel='相对低频增益 / dB',title='T5 幅频响应');axs[0].axvline(1e6,color='gray',ls='--');axs[0].legend()
d=data('T5_large_1MHz');sel=d[:,0]>4e-6;axs[1].plot(d[sel,0]*1e6,d[sel,2],label='输出');axs[1].plot(d[sel,0]*1e6,d[sel,1]*100,'--',label='输入 ×100');axs[1].set(xlabel='时间 / µs',ylabel='电压 / V',title='1 MHz / 15 mV 峰值输入');axs[1].legend();finish(fig,'03_preamp')
# 4. T6 CMRR envelope from explicit corners.
fig,axs=plt.subplots(1,2,figsize=(11,4.1));curves=[]
for r in t6['corners']:
 f,(g,)=acdata(data(f"T6_corner{r['case']:02}"));curves.append(-db(g))
curves=np.array(curves);axs[0].fill_between(f,curves.min(axis=0),curves.max(axis=0),alpha=.25,color='#176b87',label='80 角点包络');axs[0].semilogx(f,curves.min(axis=0),color='#176b87',label='最差曲线');axs[0].axhline(60,color='#b03a2e',ls='--');axs[0].set(xlabel='频率 / Hz',ylabel='约等效 CMRR / dB（差模增益≈1）',title='T6：匹配源阻抗与指定寄生范围');axs[0].legend(fontsize=8)
for ofs,color in [(-.99156,'#176b87'),(0,'#4f772d'),(.99156,'#c06524')]:
 parts=[data(f'T6_dc_g2_ofs{ofs}_dir{s}') for s in [-1,1]];d=np.concatenate(parts);idx=np.argsort(d[:,0]);axs[1].plot(d[idx,0],d[idx,2],label=f'偏置 {ofs:.3f} V',color=color)
axs[1].set(xlabel='A1 输入 / V',ylabel='输出 / V',title='T6：G=2 的偏置调节');axs[1].legend(fontsize=8);finish(fig,'04_summer')
# 5. T7 tuning amplitude and phase.
fig,axs=plt.subplots(1,2,figsize=(11,4.1));rows=[r for r in read('T7_tuning') if r['band']=='FINE' and r['frequency_Hz']==1e6];rows.sort(key=lambda r:r['R1_ohm']);x=np.array([r['R1_ohm'] for r in rows]);g=np.array([r['gain_dB'] for r in rows]);ph=-np.array([r['phase_relative_zero_deg'] for r in rows]);axs[0].plot(ph,g-g[0],'o-',ms=3);axs[0].axhline(-.05,color='#b03a2e',ls='--');axs[0].set(xlabel='相对零参考的延迟 / 度',ylabel='相对最小电阻设置的幅度 / dB',title='T7：1 MHz 调相幅度变化')
for band,color in [('LOW','#176b87'),('MID','#c06524'),('HIGH','#4f772d'),('FINE','#824c99')]:
 rr=[r for r in t7['tuning_summary'] if r['band']==band];axs[1].semilogx([r['frequency_Hz'] for r in rr],[r['min_delay_deg'] for r in rr],'o--',color=color);axs[1].semilogx([r['frequency_Hz'] for r in rr],[r['max_delay_deg'] for r in rr],'o-',color=color,label=band)
axs[1].axhline(180,color='gray',ls=':');axs[1].set(xlabel='频率 / Hz',ylabel='相对相位调节范围 / 度',title='实线最大、虚线最小；另有 0°参考');axs[1].legend(fontsize=8);finish(fig,'05_phase')
# 6. T8.
fig,axs=plt.subplots(1,2,figsize=(11,4.1));d=data('T8_int_square');sel=d[:,0]>.8e-3;axs[0].plot(d[sel,0]*1e3,d[sel,1],label='输入');axs[0].plot(d[sel,0]*1e3,d[sel,2],label='积分输出');axs[0].set(xlabel='时间 / ms',ylabel='电压 / V',title='T8：10 kHz 方波积分');axs[0].legend()
d=data('T8_cmp_bipolar');axs[1].plot(d[:,1]*1000,d[:,2],color='#c06524');axs[1].set(xlabel='输入电压 / mV',ylabel='本地比较器输出 / V',xlim=(-60,60),title='T8：真实模型迟滞约 66.17 mV');finish(fig,'06_integrator_comparator')
# 7. ADC settling to actual DC target.
fig,axs=plt.subplots(1,2,figsize=(11,4.1))
for profile,label,color in [('F103_precision','F103 / 1kΩ, 8pF','#176b87'),('F407_precision','F407 / 6kΩ, 4pF','#c06524')]:
 d=data(f'ADC_{profile}_ref3.3_vin-1.5');sel=d[:,0]>=1e-6;err=(d[0,1]-d[:,2])/(3.3/4096);axs[0].semilogy((d[sel,0]-1e-6)*1e9,np.maximum(abs(err[sel]),1e-6),label=label,color=color)
axs[0].axhline(.1,color='#b03a2e',ls='--');axs[0].set(xlim=(0,1050),ylim=(1e-5,1e4),xlabel='采样开关闭合后 / ns',ylabel='绝对建立残差 / LSB12',title='3.3 V 参考，前一采样电容=0 V');axs[0].legend(fontsize=8)
for profile,label,color in [('F103','F103','#176b87'),('F407','F407','#c06524')]:
 vals=[abs(r['error_LSB12']) for r in adc['passive_corners'] if r['profile']==profile];axs[1].plot(range(len(vals)),np.maximum(vals,1e-7),'o',ms=3,color=color,label=label)
axs[1].set_yscale('log');axs[1].axhline(.1,color='#b03a2e',ls='--');axs[1].set(xlabel='角点编号',ylabel='选定长窗口残差 / LSB12',title='电源 ±1.5%、温度与阻容/焊盘角点');axs[1].legend();finish(fig,'07_adc')

def esc(x):return html.escape(str(x))
def table(headers,rows):return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+esc(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'
def fig(name,caption):return '<figure><img alt="'+esc(caption)+'" src="data:image/svg+xml;base64,'+base64.b64encode((P/(name+'.svg')).read_bytes()).decode()+'"><figcaption>'+esc(caption)+'</figcaption></figure>'
body='<div class="eyebrow">ANALOG SUITE · V2 · 2026-11-10</div><h1>设计已修订，八块子板已重仿真</h1><p class="lead">核心模拟功能通过本报告定义的模型验收。新增掉电隔离器件完成数据手册审查和导通负载建模；H7 硅片、电源掉电时序与实际 PCB 尚未签核。</p>'
body+='<div class="cards">'+''.join('<div><b>'+esc(a)+'</b><span>'+esc(b)+'</span></div>' for a,b in [(str(len(names)),'有效 ngspice 测试用例'),('8 块','逐板功能与接口复核'),('272 组','滤波器容差/寄生样本'),('144 组','ADC 电源、温度与无源角点')])+'</div>'
body+='<p><a href="PLAN.md">修订设计 PLAN.md</a> · <a href="BOM_changes.csv">BOM 变更表</a> · <a href="CASE_INDEX.csv">全部测试索引</a> · <a href="VALIDATION.json">机器可读验收结果</a></p>'
body+='<h2>先看修复结果与代价</h2>'
t5row=next(r for r in t5['ac'] if r['g1']==r['g2']==10 and not r['ac_coupled']);t7span=max(r['gain_span_dB'] for r in t7['tuning_summary']);adcmax=max(abs(r['error_LSB12']) for r in adc['passive_corners'])
body+=table(['模块','主要修改','本次结果','使用条件或代价'],[
 ['T1–T4','OPA810/OPA2810；重配 E96 阻值及较大电容','截止与定义通带指标通过','R 0.1%；C 实际 0.5%；寄生 0.5–1.5pF'],
 ['T5','OPA2810；1.8k/200；×1 短接反馈',f'×100 带宽 {t5row["bandwidth_Hz"]/1e6:.3f} MHz；平坦度 {t5row["flatness_dB"]:.3f} dB','输入电压噪声典型从约 2.9 增至 6 nV/√Hz'],
 ['T6','四路缓冲；330Ω匹配组；1.3pF补偿；缓冲偏置',f'80 角点最低 CMRR {t6["summary"]["corners_min_CMRR_dB"]:.2f} dB','源阻抗匹配差 ≤10Ω；电阻相对差 ≤0.01%'],
 ['T7','OPA2690；5k电位器；四档电容',f'同向旋钮 {t7span:.4f} dB；独立旋钮 {np.ptp([r["gain_dB"] for r in t7["independent_knobs_1MHz"]]):.4f} dB','0°参考 + 连续跨越180°；近零仍有端阻边界'],
 ['T8','迟滞60.4k/27.4k；输入模式重接；正确6脚封装',f'双极迟滞半宽 {t8["comparator"][0]["half_width_mV"]:.2f} mV','中心有约2mV典型失调；不能当精密零阈值'],
 ['ADC','独立3.3V；1Ω/22µF；499Ω反馈；100Ω/100pF；隔离开关',f'144角点最大残差 {adcmax:.5f} LSB12','F103 13.5周期；F407 28周期；总精度需校准']])
body+='<div class="note">规格修订已明示：Bessel 改按 ≤0.8 dB 半截止衰减、≤2% 群时延变化与≤2%过冲验收；T7 不再宣称有限旋钮从严格0°连续无间隙起调；ADC不再承诺所有最短采样窗口通过。这些属于修订验收条件，不能算成对原不成立指标的“仿真通过”。</div>'
body+='<h2>T1–T4：每档滤波器结果</h2>'
rows=[]
for r in nom:
 t=next(t for t in tol if t['tile']==r['tile'] and t['family']==r['family']);rows.append([f'T{r["tile"]} {r["family"]}',f'{r["bipolar"]["fc_Hz"]:.2f}',f'{r["bipolar"]["fc_error_pct"]:+.3f}%',f'{r["adc"]["fc_error_pct"]:+.3f}%',f'{min(t["fc_error_min_pct"],t["adc_fc_error_min_pct"]):+.3f} 至 {max(t["fc_error_max_pct"],t["adc_fc_error_max_pct"]):+.3f}%',f'{t["flatness_max_dB"]:.4f}',f'{t["gd_ripple_max_pct"]:.3f}%',f'{r["step_overshoot_pct"]:.3f}%'])
body+=table(['配置','双极截止 Hz','标称误差','ADC标称误差','两路角点误差范围','最差幅度变化dB','最差群时延变化','标称阶跃过冲'],rows)
body+='<p>每配置 10 个指定角点 + 24 个固定种子的均匀随机样本。不是制造良率或全组合最坏值证明。阶跃测试中 ADC 支路保持连接，输入阶跃为 0.1 V；宏模型动态供电工作点已独立检查。</p>'+fig('01_filters','实线双极性输出，虚线 ADC 接口输出。')+fig('02_tolerances','不同滤波家族采用各自合理的验收指标。')
body+='<h3>抗混叠与实际采样后端</h3>'+table(['配置','建议滤波采样率 MS/s','第1镜像最小衰减 dB','第2镜像最小衰减 dB'],[[f'T{r["tile"]} {r["family"]}',r['bipolar']['recommended_filter_alias_fs_Hz']/1e6,f'{r["bipolar"]["image1_attenuation_dB"]:.2f}',f'{r["bipolar"]["image2_attenuation_dB"]:.2f}'] for r in nom])
body+='<p>扫查的是 [k·fs−0.4fc, k·fs+0.4fc]（k=1、2）的整个区间。T1 可配 F103，T2 可配 F407；T3/T4 的上述采样率应配另行验证的高速 ADC 前端。没有把滤波器所需采样率冒充 STM32 可同时满足的吞吐量。</p>'
body+='<h2>T5：增益、带宽与大信号</h2>'+table(['两级增益','AC耦合','100Hz增益','1MHz增益','幅度变化dB','−3dB带宽MHz'],[[f'{r["g1"]}×{r["g2"]}',r['ac_coupled'],f'{r["gain_100Hz"]:.4f}',f'{r["gain_1MHz"]:.4f}',f'{r["flatness_dB"]:.4f}',f'{r.get("bandwidth_Hz",0)/1e6:.3f}' if not r['ac_coupled'] else '低截止约1.585Hz'] for r in t5['ac']])+fig('03_preamp','1 MHz、15 mV峰值输入时，输出基波约1.476 V峰值。厂商宏模型不等于实测失真或噪声。')
body+='<h2>T6：共模抑制、增益和偏置</h2><p>删去错误的 R607；增加四路输入缓冲、330Ω匹配网络、1.3pF补偿和偏置缓冲。标称500kHz CMRR为 '+f'{t6["summary"]["nominal_pair_CMRR_500k_dB"]:.2f} dB'+ '，80个被测角点最低 '+f'{t6["summary"]["corners_min_CMRR_dB"]:.2f} dB'+ '。偏置约 ±0.992V，输出必须遵守 |G(Vcore+Vofs)|≤3V。对任意不匹配的高阻信号源没有60dB保证。</p>'+fig('04_summer','64个匹配电阻极端组合，加16个源阻抗与寄生组合。')
body+='<h2>T7：幅度改进与真实相位边界</h2>'+table(['档位','频率kHz','调节幅度变化dB','最小相对延迟°','最大相对延迟°'],[[r['band'],r['frequency_Hz']/1000,f'{r["gain_span_dB"]:.5f}',f'{r["min_delay_deg"]:.3f}',f'{r["max_delay_deg"]:.3f}'] for r in t7['tuning_summary']])+fig('05_phase','相位相对于保留同一放大路径的零参考状态；旋钮端阻尚未包含在理想电位器模型中。')
body+='<p>补充24组独立旋钮/桥臂与寄生扰动。5k电位器末端的典型输出DC为 '+f'{t7["op"][-1]["s2_DC_V"]:.3f} V'+ '；±1.5V、1MHz大信号测试无明显削顶。470nF低档采用薄膜器件，机械尺寸需布板核对。</p>'
body+='<h2>T8：积分、微分与双模式比较器</h2>'+table(['模式','上/下转换输入电压','典型中心','迟滞半宽mV'],[[r['mode'],' / '.join(f'{x:.6f} V' for x in r['switching_input_V']),f'{r["center_V"]:.6f} V',f'{r["half_width_mV"]:.3f}'] for r in t8['comparator']])+fig('06_integrator_comparator','10kHz、±0.5V方波积分得到约±1.223V输出；比较器工作点包含内部失调和迟滞。')
body+='<p>微分模式必须拆除100kΩ泄放电阻。TLV3501使用SOT-23-6，SHDN接地。新增 SN74LVC1G125 的 MCU输出与本地示波器输出分开；其关断保护已按数据手册设计，但本轮波形仅直接验证本地比较器输出。</p>'
body+='<h2>ADC：快速模式不通过，长窗口重新验收</h2>'
rows=[]
for profile in dict.fromkeys(r['profile'] for r in adc['settling']):
 rr=[r for r in adc['settling'] if r['profile']==profile];err=max(abs(r['error_LSB']) for r in rr);status='通过所测等效负载' if 'precision' in profile else '仅敏感性，非H7型号保证' if 'H7' in profile else '不列为通过规格';rows.append([profile,rr[0]['window_ns'],rr[0]['bits'],f'{err:.6g}',status])
body+=table(['配置','采样窗口ns','分辨率bits','6组端点/VREF最大绝对残差LSB','结论'],rows)+fig('07_adc','每个采样测试均从相反电位的采样电容开始。残差相对于真实DC稳态，不包含固定失调和增益误差。')
body+='<p>供电角点为3.2505/3.3/3.3495V；温度0/27/70°C；100Ω隔离电阻±1%、100pF±1%、焊盘3/10pF，共144组。温度仅是宏模型的温度行为，不代表全部硅片参数极限。收紧容差100倍、改用Gear并减小到0.1ns步长的复核如下。</p>'+table(['复核配置','bits','原计算残差LSB','严格求解残差LSB'],[[r['case'],r['bits'],f'{r["standard_error_LSB"]:.6g}',f'{r["tight_Gear_error_LSB"]:.6g}'] for r in nums])
body+='<p>100kΩ输出下拉使接口有约0.1%固定衰减。3.3V参考下本次DC端点约 '+f'{adc["dc"][0]["output_min_V"]:.6f} / {adc["dc"][0]["output_max_V"]:.6f} V'+ '，需两点校准；不能将微小建立残差说成同样精度的绝对电压测量。</p>'
body+='<h2>下载、复现、资源与剩余工作</h2><p>ngspice 44.2 已可用。Python脚本使用3个独立进程并发，模型文件保持TI原样。测试输入、原始数值与日志全部保留，'+str(nrows)+'行数值，原始数据约 '+f'{bytes_data/2**20:.1f} MiB'+ '；有效测试累计进程用时 '+f'{stat["sum_process_wall_seconds"]:.1f}秒'+ '（是逐进程用时之和，不是整轮并发耗时）。重复运行可命中缓存。</p>'
body+='<pre>NGSPICE=/usr/bin/ngspice python3 tools/verify_v2.py all\npython3 tools/write_design.py\npython3 tools/build_report.py</pre>'
body+='<p>本次完成电路层面的修订与仿真。PCB/ERC/DRC、LDO动态/噪声、模拟开关掉电转态、MCU输出缓冲时序、具体H7采样模型和实物校准尚未完成。模拟开关与逻辑隔离器都有有限漏电与延迟，因此删除了V1“绝无倒灌/绝不超压”的绝对表述。</p>'
body+='<h3>主要来源</h3><ul>'+''.join('<li><a href="'+url+'">'+esc(label)+'</a></li>' for label,url in [('TI OPA2810 / 模型SBOMB78','https://www.ti.com/product/OPA2810'),('TI OPA810 / 模型SBOMB73','https://www.ti.com/product/OPA810'),('TI OPA2690 / 模型SBOM521','https://www.ti.com/product/OPA2690'),('TI OPA365','https://www.ti.com/product/OPA365'),('TI TLV3501','https://www.ti.com/product/TLV3501'),('TI TMUX1511','https://www.ti.com/lit/ds/symlink/tmux1511.pdf'),('TI SN74LVC1G125','https://www.ti.com/lit/ds/symlink/sn74lvc1g125.pdf'),('TI TPS7A20','https://www.ti.com/lit/ds/symlink/tps7a20.pdf')])+'</ul><p class="muted">STM32官方文档下载信息保存在 st_sources.json；全部模型文件SHA256保存在 VALIDATION.json。最终有效用例只以七份manifest和CASE_INDEX.csv为准。</p>'
css='body{margin:0;background:#f5f7fa;color:#22313b;font:16px/1.7 system-ui,"Noto Sans CJK SC",sans-serif}main{max-width:1120px;margin:auto;padding:36px 28px 72px}h1{font-size:34px;line-height:1.3}h2{margin-top:44px;border-bottom:2px solid #dbe5eb;padding-bottom:8px}h3{margin-top:28px}.eyebrow{color:#176b87;font-size:13px;letter-spacing:2px}.lead{font-size:18px}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:24px 0}.cards div{background:white;border:1px solid #dce6ed;border-radius:9px;padding:20px}.cards b{display:block;font-size:28px;color:#176b87}.cards span{font-size:13px}.scroll{overflow:auto}table{border-collapse:collapse;background:white;font-size:13px;width:100%;line-height:1.6}th,td{padding:10px 12px;border:1px solid #dce5eb;text-align:left}th{background:#e7eff4;white-space:nowrap}figure{background:white;margin:24px 0;padding:12px;border-radius:8px;border:1px solid #e0e7ed}img{width:100%;height:auto}figcaption,.muted{color:#617482;font-size:13px}.note{border-left:4px solid #c48b2c;background:#fff7e7;padding:15px 20px;margin:22px 0}a{color:#12658c}pre{background:#233442;color:#e8f3fa;padding:18px;overflow:auto;border-radius:6px}@media(max-width:650px){main{padding:20px 12px}.cards{grid-template-columns:repeat(2,1fr)}h1{font-size:27px}}'
(ROOT/'REPORT.html').write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>模拟信号链 V2 修订与重仿真</title><style>'+css+'</style><main>'+body+'</main></html>')
print(json.dumps(stat,ensure_ascii=False,indent=2))
