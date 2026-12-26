"""Review PLAN.original.md by reconstructing its circuits in ngspice.

Run: python tools/verify_all_tiles.py [filters|functions|adc|extras|all]
Every .cir, raw numerical table, run log and model provenance is retained.
Unspecified PCB parasitics/load values are explicit assumptions, not measurements.
"""
import sys, json, itertools, math, concurrent.futures
from pathlib import Path
import numpy as np
from scipy import signal
from spice import ROOT, run, acdata, db, cutoff, interp, RAILS, protection

FILTERS={
 'BW':[(2550,6340,4.7e-9,3.3e-9,5620,20500,4.7e-9,470e-12),
       (2550,6340,470e-12,330e-12,5620,20500,470e-12,47e-12),
       (511,1270,470e-12,330e-12,1130,4020,470e-12,47e-12),
       (255,634,470e-12,330e-12,562,2050,470e-12,47e-12)],
 'Bessel':[(1690,4750,4.7e-9,3.3e-9,2430,5760,4.7e-9,1.5e-9),
       (1690,4750,470e-12,330e-12,2430,5760,470e-12,150e-12),
       (332,953,470e-12,330e-12,487,1150,470e-12,150e-12),
       (169,475,470e-12,330e-12,243,576,470e-12,150e-12)]}
FCS=[1e4,1e5,5e5,1e6]
FS=[[50e3,250e3,1e6],[1e6,2.4e6],[1e6,2.4e6,3.6e6],[2.4e6,3.6e6,5e6,10e6]]

def save(name,obj):
    (ROOT/'results'/(name+'.json')).write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False))
    print(name,json.dumps(obj,ensure_ascii=False)[:1600],flush=True)

def adc_stage(src='f2',rf=10000,rhi=30000,vref=3.3,vdda=3.3,model='OPA365'):
    return f'''Vvdda vdda 0 {vdda}
Vref vref 0 {vref}
Rpower vdda avdd 10
Cpower avdd 0 10u
Cbypass avdd 0 100n
Rhi vref refp {rhi}
Rlo refp 0 10k
Rinadc {src} adcn 10k
Rfadc drv adcn {rf}
Xadc refp adcn avdd 0 drv {model}
Riso drv adc 22
Cbucket adc 0 470p
Rloadadc adc 0 1g
'''

def filter_circuit(tile,family,modelkind='vendor',source='dc 0 ac 1',cg_override=None,parasitic=1e-12,buffer='OPA1655',adc_connected=True):
    v=list(FILTERS[family][tile-1])
    real=modelkind!='ideal'
    if real and tile==4 and family=='BW':v[7]=39e-12
    if cg_override is not None:v[7]=cg_override
    model='OPA1656' if real else 'IDEAL';buf=buffer if real else 'IDEAL';adc='OPA365' if real else 'IDEAL'
    c=RAILS+f'Vin src 0 {source}\n'+protection()+f'Xbuf inp buf vp vm buf {buf}\n'
    for k,inp in [(0,'buf'),(1,'f1')]:
        r1,r2,cf,cg=v[k*4:k*4+4];n=k+1
        c+=f'Ra{n} {inp} n{n} {r1}\nRb{n} n{n} p{n} {r2}\nCf{n} n{n} f{n} {cf}\nCg{n} p{n} 0 {cg}\n'
        c+=f'Xf{n} p{n} f{n} vp vm f{n} {model}\n'
        if real:c+=f'Cp{n} p{n} 0 {parasitic}\nCm{n} f{n} 0 {parasitic}\n'
    c+='Rbip f2 bipolar 47\nRload bipolar 0 100k\nCload bipolar 0 10p\n'
    if adc_connected:
        c+=adc_stage(model=adc)
        if real:c+=f'.include "{ROOT}/models/filter_nodeset.inc"\n'
    return c,[model,buf]+([adc] if adc_connected else [])

def filter_metrics(tile,fam,kind,d):
    fc=FCS[tile-1];f,(bip,adc)=acdata(d)
    result={'tile':tile,'family':fam,'model':kind}
    for label,g in [('bipolar',bip),('adc',adc)]:
        norm=db(g)-db(g[0]);band=(f<=.5*fc)
        delay=-np.gradient(np.unwrap(np.angle(g)),2*np.pi*f)
        result[label]={'fc_Hz':cutoff(f,g),'fc_error_pct':100*(cutoff(f,g)/fc-1),
          'passband_pkpk_dB':float(np.ptp(norm[band])), 'at_half_fc_dB':interp(f,norm,.5*fc),
          'group_delay_at_001fc_s':interp(f,delay,.01*fc),
          'alias_dB':{str(int(fs)):-interp(f,norm,fs-.4*fc) for fs in FS[tile-1]}}
    return result

def filters():
    results=[]
    for tile in range(1,5):
        for fam in FILTERS:
            for kind in ['ideal','vendor']:
                fc=FCS[tile-1];name=f'T{tile}_{fam}_{kind}'
                c,models=filter_circuit(tile,fam,kind)
                d=run(name+'_ac',c,f'ac dec 180 {fc/1000} 100meg',['v(bipolar)','v(adc)'],models)
                row=filter_metrics(tile,fam,kind,d)
                # A small step evaluates filter response without slew-rate overload.
                c,models=filter_circuit(tile,fam,kind,f'PULSE(0 0.1 {0.2/fc} {0.001/fc} {0.001/fc} {10/fc} {20/fc})',adc_connected=False)
                d=run(name+'_step',c,f'tran {1/fc/500} {5/fc}',['v(src)','v(bipolar)'],models)
                t=d[:,0];y=d[:,2];initial=float(np.mean(y[t<.15/fc]));final=float(np.mean(y[t>4.5/fc]))
                row['step_overshoot_pct']=float((y.max()-final)/(final-initial)*100)
                row['step_final_gain']=(final-initial)/.1
                row['step_adc_connected']=False
                results.append(row);print(name,'fc',row['bipolar']['fc_Hz'],'ADC',row['adc']['fc_Hz'],flush=True)
    save('filters_summary',results)
    variants=[]
    for cg in [39e-12,43e-12,47e-12]:
        for cp in [0,1e-12,2e-12]:
            c,m=filter_circuit(4,'BW',cg_override=cg,parasitic=cp)
            d=run(f'T4_BW_cg{cg*1e12:g}_pcb{cp*1e12:g}_ac',c,'ac dec 180 1000 100meg',['v(bipolar)','v(adc)'],m)
            row=filter_metrics(4,'BW','vendor',d);row.update(cg_pF=cg*1e12,pcb_pF=cp*1e12);variants.append(row)
    save('filter_variants',variants)

def t5_circuit(g1,g2,ac=False,lowR=False,source='dc 0 ac 1'):
    c=RAILS+f'Vin src 0 {source}\nRsource src jack 50\n'
    c+=('Ccouple jack biased 100n\n' if ac else 'Rcouple jack biased 1u\n')
    c+='Rbias biased 0 1meg\nRprot biased inp 470\nDhi inp vp CLAMP\nDlo vm inp CLAMP\n.model CLAMP D(Is=1n N=1.1 Cjo=1.5p Rs=2 Bv=70)\n'
    for n,g,inp in [(1,g1,'inp'),(2,g2,'s1')]:
        rf,rg=(1800,200) if lowR else (10200,1130)
        c+=f'X{n} {inp} n{n} vp vm s{n} OPA1656\nRf{n} s{n} n{n} {rf}\n'
        if g>1:c+=f'Rg{n} n{n} 0 {rg}\n'
        c+=f'Cpcb{n} n{n} 0 1p\n'
    return c+'Rout s2 out 47\nRload out 0 100k\nCload out 0 10p\n'

def t6_circuit(mode='A',extra=False,rs=None,ofs=0,gain=1,model='OPA1656',open_unused=False):
    r=[1e4]*6 if rs is None else rs
    c=RAILS
    vals={'A':[1,0,0,0],'B':[0,0,1,0],'CM':[1,1,1,1],'pairCM':[1,0,1,0]}[mode]
    for i,(node,a) in enumerate(zip(['a1','a2','b1','b2'],vals)):
        if not (open_unused and node in ['a2','b2']):c+=f'V{node} {node} 0 dc 0 ac {a}\n'
    c+=f'R601 a1 p {r[0]}\nR602 a2 p {r[1]}\nR603 p 0 {r[2]}\nR604 b1 n {r[3]}\nR605 b2 n {r[4]}\nR606 core n {r[5]}\n'
    if extra:c+='R607 n 0 10k\n'
    c+=f'Xcore p n vp vm core {model}\nCpp p 0 1p\nCpn n 0 1p\n'
    # Loaded 10k offset potentiometer, physical wiper position from -4.7 to +4.7.
    alpha=np.clip((ofs/4.7+1)/2,1e-6,1-1e-6)
    c+=f'Rpot_hi vp wiper {10000*(1-alpha)}\nRpot_lo wiper vm {10000*alpha}\nR608 core n2 10k\nR609 wiper n2 10k\nR610 outpre n2 {10000*gain}\nXgain 0 n2 vp vm outpre {model}\n'
    return c+'Rout outpre out 47\nRload out 0 100k\nCload out 0 10p\n'

def t7_circuit(cap,r,source='dc 0 ac 1',second=True):
    c=RAILS+f'Vin src 0 {source}\n'+protection()+ 'Xbuf inp buf vp vm buf OPA1655\n'
    for n,inp in [(1,'buf'),(2,'s1')]:
        c+=f'Rt{n} {inp} p{n} {r}\nCt{n} p{n} 0 {cap}\nCp{n} p{n} 0 1p\nRin{n} {inp} n{n} 10k\nRf{n} s{n} n{n} 10k\nCn{n} n{n} 0 1p\nX{n} p{n} n{n} vp vm s{n} OPA1656\n'
    return c+f'Rout {"s2" if second else "s1"} out 47\nRload out 0 100k\nCload out 0 10p\n'

def t8_integrator(differentiate=False,remove_bleed=False,source='dc 0 ac 1'):
    c=RAILS+f'Vin src 0 {source}\n'+protection()+'Xbuf inp buf vp vm buf OPA1656\n'
    if differentiate:
        c+='Cin buf damp 1n\nRdamp damp n 1k\nRfb outpre n 10k\nCfb outpre n 47p\n'
        if not remove_bleed:c+='Rbleed outpre n 100k\n'
    else:c+='Rin buf n 10k\nCfb outpre n 1n\nRbleed outpre n 100k\n'
    return c+'Xint 0 n vp vm outpre OPA1656\nCpcb n 0 1p\nRout outpre out 47\nRload out 0 100k\nCload out 0 10p\n'

def t8_comparator(source,rh=200000,ref_ground=False,loadcap=10e-12,parasitic=1e-12):
    c=f'''Vcc vcc 0 3.3
Vin src 0 {source}
R807 vcc p 10k
R808 p 0 10k
R809 cmp p {rh}
R810 src n 10k
R811 {'0' if ref_ground else 'vcc'} n 10k
Xcmp p n 0 vcc 0 cmp TLV3501
R812 cmp out 100
Cload out 0 {loadcap}
Rload out 0 1meg
Cpp p 0 {parasitic}
Cpn n 0 {parasitic}
'''
    return c

def functions():
    t5=[]
    for g1,g2,ac,lowR in [(1,1,False,False),(10,1,False,False),(1,10,False,False),(10,10,False,False),(10,10,False,True),(1,1,True,False)]:
        name=f'T5_g{g1}_{g2}_ac{int(ac)}_lowR{int(lowR)}'
        d=run(name,t5_circuit(g1,g2,ac,lowR),'ac dec 150 0.01 100meg',['v(out)'],['OPA1656'])
        f,(g,)=acdata(d);ref=interp(f,db(g),100)
        idx=(f>=100)&(f<=1e6)
        row={'name':name,'gain_at_100Hz':10**(ref/20),'gain_at_1MHz':10**(interp(f,db(g),1e6)/20),'flatness_100Hz_1MHz_dB':float(np.ptp(db(g)[idx]))}
        if not ac:row['bandwidth_Hz']=cutoff(f,g)
        else:
            sel=f<100;i=np.argmin(np.abs(db(g)[sel]-(ref-3.0103)));row['low_cutoff_Hz']=float(f[sel][i])
        t5.append(row)
    # Large-signal gain x100, 15mV peak at 1MHz.
    run('T5_1MHz_large_signal',t5_circuit(10,10,source='SIN(0 0.015 1meg)'),'tran 2n 8u',['v(src)','v(out)'],['OPA1656'])
    save('T5_summary',t5)
    t6=[]
    for extra in [False,True]:
        vectors={}
        for mode in ['A','B','CM','pairCM']:
            d=run(f'T6_{mode}_R607{int(extra)}',t6_circuit(mode,extra),'ac dec 160 10 10meg',['v(core)','v(out)'],['OPA1656'])
            f,(core,out)=acdata(d);vectors[mode]=core
        gain=(vectors['A']-vectors['B'])/2
        cmrr=db(gain/vectors['pairCM']);four=db(2*gain/vectors['CM'])
        t6.append({'R607_fitted':extra,'A_gain_100Hz':interp(f,db(vectors['A']),100),'B_gain_100Hz':interp(f,db(vectors['B']),100),
           'pair_CMRR_dB':{str(int(x)):interp(f,cmrr,x) for x in [100,1e4,1e5,5e5]},
           'four_common_CMRR_dB_500k':interp(f,four,5e5),
           'AB_amplitude_mismatch_dB_500k':interp(f,db(vectors['A']/(-vectors['B'])),5e5),
           'AB_phase_mismatch_deg_500k':interp(f,np.angle(vectors['A']/(-vectors['B']),deg=True),5e5)})
    # Explicit resistor-ratio corners; these are allowed by individual +/-0.1% tolerances.
    for label,rs in [('worst_plus',[9990,9990,10010,10010,10010,9990]),('worst_minus',[10010,10010,9990,9990,9990,10010])]:
        d=run('T6_'+label,t6_circuit('pairCM',rs=rs),'ac dec 40 100 1meg',['v(core)'],['OPA1656']);f,(g,)=acdata(d)
        t6.append({'case':label,'pair_common_residual_dB_100Hz':interp(f,db(g),100),'pair_common_residual_dB_500k':interp(f,db(g),5e5)})
    for mode in ['A','B']:
        run('T6_open_unused_'+mode,t6_circuit(mode,open_unused=True),'ac dec 80 100 1meg',['v(core)'],['OPA1656'])
    # DC sweep both gain settings, with the offset pot at center and quarter travel.
    for gain in [1,2]:
        for ofs in [0,2.35]:
            c=t6_circuit('A',gain=gain,ofs=ofs).replace('Va1 a1 0 dc 0 ac 1','Va1 a1 0 0')
            run(f'T6_dc_gain{gain}_ofs{ofs}',c,'dc Va1 -3 3 0.01',['v(core)','v(out)','v(wiper)'],['OPA1656'])
    save('T6_summary',t6)
    t7=[]
    bands=[('LOW',47e-9,[100,1e3,5e3]),('MID',2.2e-9,[2e3,1e4,1e5]),('HIGH',100e-12,[4e4,5e5,1e6])]
    for band,cap,freqs in bands:
        # Include endpoint settings and the theoretical -180deg settings at all anchor frequencies.
        resistances=sorted(set([47,50047]+list(np.geomspace(47,50047,17))+[1/(2*np.pi*ff*cap) for ff in freqs]))
        for k,r in enumerate(resistances):
            d=run(f'T7_{band}_r{k:02}',t7_circuit(cap,r),'ac dec 100 1 10meg',['v(out)'],['OPA1655','OPA1656'])
            f,(g,)=acdata(d);phase=np.unwrap(np.angle(g))*180/np.pi
            for ff in freqs:
                t7.append({'band':band,'frequency_Hz':ff,'R_ohm':r,'gain_dB':interp(f,db(g),ff),'phase_deg':interp(f,phase,ff),'ideal_phase_deg':-4*np.arctan(2*np.pi*ff*r*cap)*180/np.pi})
    save('T7_summary',t7)
    t8=[]
    for diff in [False,True]:
        for remove in ([False,True] if diff else [False]):
            name=f'T8_{"diff" if diff else "int"}_removebleed{int(remove)}'
            d=run(name+'_ac',t8_integrator(diff,remove),'ac dec 150 10 100meg',['v(out)'],['OPA1656']);f,(g,)=acdata(d)
            t8.append({'name':name,'gain_100Hz':10**(interp(f,db(g),100)/20),'gain_10kHz':10**(interp(f,db(g),1e4)/20),'phase_10kHz_deg':interp(f,np.angle(g,deg=True),1e4)})
    points=[(0,0),(10e-6,0)]
    for k in range(20):
        t=(10+50*k)*1e-6;v=.5 if k%2==0 else -.5
        points.extend([(t+10e-9,v),(t+50e-6,v)])
    waveform='PWL('+ ' '.join(f'{t:g} {v:g}' for t,v in points)+')'
    d=run('T8_integrator_square',t8_integrator(source=waveform),'tran 100n 1m',['v(src)','v(out)'],['OPA1656'])
    sel=d[:,0]>.8e-3;t8.append({'integrator_10kHz_square_0p5Vpeak_out_min':float(d[sel,2].min()),'out_max':float(d[sel,2].max())})
    run('T8_integrator_dc',t8_integrator(source='0'),'dc Vin -0.6 0.6 0.005',['v(src)','v(out)'],['OPA1656'])
    for rh in [200000,402000,604000]:
        d=run(f'T8_cmp_threshold_r{rh}',t8_comparator('PWL(0 -0.2 1u -0.2 101u 0.2 201u -0.2)',rh=rh),'tran 5n 201u',['v(src)','v(out)','v(p)','v(n)'],['TLV3501'])
        y=d[:,2];cross=np.flatnonzero((y[:-1]-1.65)*(y[1:]-1.65)<0)
        crossings=[]
        for i in cross:
            if d[i,0]<1e-6:continue
            frac=(1.65-y[i])/(y[i+1]-y[i]);crossings.append({'t_s':float(d[i,0]+frac*(d[i+1,0]-d[i,0])),'input_V':float(d[i,1]+frac*(d[i+1,1]-d[i,1])),'direction':'rise' if y[i+1]>y[i] else 'fall'})
        t8.append({'comparator_feedback_ohm':rh,'crossings':crossings})
    for freq in [1e3,1e6]:
        d=run(f'T8_cmp_sine_{freq:g}',t8_comparator(f'SIN(0 1.5 {freq})'),f'tran {1/freq/1000} {5/freq}',['v(src)','v(out)'],['TLV3501'])
        t8.append({'comparator_sine_Hz':freq,'out_min_V':float(d[:,2].min()),'out_max_V':float(d[:,2].max())})
    d=run('T8_cmp_unipolar_ref_ground',t8_comparator('PWL(0 0 1u 0 101u 3.3 201u 0)',ref_ground=True),'tran 10n 201u',['v(src)','v(out)'],['TLV3501'])
    cross=np.flatnonzero((d[:-1,2]-1.65)*(d[1:,2]-1.65)<0)
    t8.append({'unipolar_ref_ground_switch_inputs_V':[float(d[i,1]) for i in cross if d[i,0]>1e-6]})
    save('T8_summary',t8)

def adc_tests():
    """SAR switch/hold equivalent model, not a transistor model of any STM32."""
    summary=[]
    cases=[('F103',1000,8e-12,107.142857e-9,12),('F407',6000,4e-12,83.333333e-9,12)]
    # H7 RADC is not specified; explicit sensitivity cases, never a silicon pass/fail.
    cases += [(f'H7_assumed_R{r}',r,4e-12,69.444444e-9,16) for r in [500,1000,2000]]
    for name,rs,cs,ts,bits in cases:
        for real in [False,True]:
            if real:
                c='Vin in 0 -1.5\n'+adc_stage('in');models=['OPA365']
            else:
                c='Vdriver drv 0 3.15\nRiso drv adc 22\nCbucket adc 0 470p\nVrail avdd 0 3.3\n';models=[]
            # Sample cap starts at 0V (previous channel), current channel is 3.15V.
            c+=f'''Vgate gate 0 PWL(0 0 999.999n 0 1u 1 2u 1)
Ereset rst 0 value={{1-v(gate)}}
Ssample adc sh gate 0 SAMPLER
Sreset sh 0 rst 0 RESET
Csample sh 0 {cs}
.model SAMPLER SW(Ron={rs} Roff=1e15 Vt=0.5 Vh=0)
.model RESET SW(Ron=10 Roff=1e15 Vt=0.5 Vh=0)
'''
            d=run(f'ADC_{name}_{"vendor" if real else "ideal"}',c,'tran 0.2n 1.6u',['v(adc)','v(sh)','v(drv)','v(avdd)'],models)
            t=d[:,0];target=float(np.mean(d[t<.9e-6,1]));v=float(np.interp(1e-6+ts,t,d[:,2]));err=target-v
            summary.append({'case':name,'driver':'OPA365' if real else 'ideal','sample_R_ohm':rs,'sample_C_pF':cs*1e12,'sample_window_ns':ts*1e9,'target_V':target,'sample_V':v,'error_mV':err*1000,'error_LSB12':err/(3.3/4096),'error_LSB16':err/(3.3/65536),
               'reference_resolution_bits':bits,'is_H7_guarantee':False})
    dc=[]
    for ref,rf,rhi in [(3.3,10000,30000),(3.,9090,28000),(2.5,7500,24900)]:
        for vdda in sorted(set([ref,3.3])):
            c='Vin in 0 0\n'+adc_stage('in',rf,rhi,ref,vdda)
            d=run(f'ADC_dc_ref{ref}_vdda{vdda}',c,'dc Vin -1.5 1.5 0.01',['v(adc)','v(avdd)'],['OPA365'])
            dc.append({'vref':ref,'vdda':vdda,'output_at_minus1p5_V':float(d[0,1]),'output_at_plus1p5_V':float(d[-1,1]),'center_V':float(np.interp(0,d[:,0],d[:,1])),'avdd_V':float(np.mean(d[:,2]))})
    # Supply-current/ripple experiment with explicit, assumed 1ohm upstream impedance.
    c='Vin in 0 SIN(0 1.5 1meg)\n'+adc_stage('in')
    c=c.replace('Vvdda vdda 0 3.3','Vvdda supply 0 3.3\nRupstream supply vdda 1').replace('Vref vref 0 3.3','Rref vdda vref 1m')
    d=run('ADC_rail_ripple_assumed_1ohm',c,'tran 2n 20u',['v(adc)','v(avdd)','v(vdda)','i(Vvdda)'],['OPA365'])
    sel=d[:,0]>15e-6
    supply={'upstream_assumed_ohm':1,'local_avdd_pp_mV':float(np.ptp(d[sel,2])*1000),'vdda_pp_mV':float(np.ptp(d[sel,3])*1000),'feed_current_pp_mA':float(np.ptp(d[sel,4])*1000),
        'note':'Illustrative supply model; MCU VDDA source impedance, ESR/ESL and ADC reference load not provided.'}
    save('ADC_summary',{'settling':summary,'dc':dc,'supply_example':supply})

def extras():
    # Analytic checks complement, and are distinguished from, SPICE executions.
    b,a=signal.bessel(4,1,analog=True,norm='mag')
    bessel={'half_fc_dB':float(db(signal.freqs(b,a,[.5])[1][0])),
            'point625fc_dB':float(db(signal.freqs(b,a,[.625])[1][0]))}
    freqs=np.logspace(-3,3,10000);bf=abs(signal.freqs(b,a,freqs)[1]);idx=np.flatnonzero(db(bf)<-.1)[0];bessel['flat01dB_fraction']=float(freqs[idx])
    # Monte Carlo on intended ideal topology only: uniform independent R +/-0.1%, C +/-1%.
    rng=np.random.default_rng(20261110);mc=[]
    for fam in FILTERS:
        for tile,vals in enumerate(FILTERS[fam],1):
            v=np.array(vals)[None,:]* (1+rng.uniform(-1,1,(10000,8))*np.array([.001,.001,.01,.01]*2))
            lo=np.full(10000,.7*FCS[tile-1]);hi=np.full(10000,1.3*FCS[tile-1])
            for _ in range(36):
                f=(lo+hi)/2;s=2j*np.pi*f;h=np.ones(10000,dtype=complex)
                for k in [0,4]:
                    r1,r2,cf,cg=v[:,k:k+4].T
                    h/=1+s*cg*(r1+r2)+s*s*r1*r2*cf*cg
                mask=abs(h)>1/np.sqrt(2);lo=np.where(mask,f,lo);hi=np.where(mask,hi,f)
            fc=(lo+hi)/2
            mc.append({'tile':tile,'family':fam,'method':'analytic ideal independent uniform tolerances','samples':10000,'p005_Hz':float(np.quantile(fc,.005)),'p995_Hz':float(np.quantile(fc,.995)),'min_Hz':float(fc.min()),'max_Hz':float(fc.max()),'fraction_outside_1p5pct':float(np.mean(abs(fc/FCS[tile-1]-1)>.015))})
    save('analytic_summary',{'bessel':bessel,'monte_carlo':mc,'seed':20261110})


if __name__=='__main__':
    mode=sys.argv[1] if len(sys.argv)>1 else 'all'
    if mode in ['all','filters']:filters()
    if mode in ['all','functions']:functions()
    if mode in ['all','adc']:adc_tests()
    if mode in ['all','extras']:extras()
