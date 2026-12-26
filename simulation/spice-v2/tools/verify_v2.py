"""V2 acceptance and sensitivity experiments. Run python tools/verify_v2.py all.
SPICE macro-models verify nominal behavior; they do not establish production limits.
"""
import sys, json, itertools, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from spice import *
import design as D
from baseline import t8_integrator

OUT=ROOT/'results'/'verified';OUT.mkdir(exist_ok=True)
START=time.time()
USED=[]
def save(name,data):
    (OUT/(name+'.json')).write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False))
    print(name, json.dumps(data,ensure_ascii=False)[:1800],flush=True)
def runv(name,*args,**kwargs):
    d=run('verified/'+name,*args,**kwargs)
    USED.append(name)
    return d
def parallel(fn,cases):
    with ThreadPoolExecutor(max_workers=3) as pool:return list(pool.map(fn,cases))
def sines(t,y,f):
    sel=t>t.max()-4/f;tt=t[sel]; yy=y[sel]
    # Interpolate on an equidistant grid to avoid adaptive-step weighting bias.
    xx=np.linspace(tt.min(),tt.max(),4001); yy=np.interp(xx,tt,yy)
    mat=np.column_stack([np.ones_like(xx)]+[fun(2*np.pi*f*n*xx) for n in range(1,6) for fun in [np.sin,np.cos]])
    q=np.linalg.lstsq(mat,yy,rcond=None)[0];a=np.hypot(q[1::2],q[2::2])
    return {'DC_V':float(q[0]),'fundamental_peak_V':float(a[0]),'THD_2_to_5_pct':float(100*np.linalg.norm(a[1:])/a[0])}
def filters():
    cfg=json.loads((ROOT/'design.json').read_text())
    def one(case):
        tile,fam=case;fc=D.FCS[tile-1];name=f'T{tile}_{fam}';c,m=D.flt(tile,fam)
        op=runv(name+'_op',c,'op',['v(avdd)','v(adc)','v(bipolar)'],m)[0,1:]
        assert 3.15<op[0]<3.3 and 1.4<op[1]<1.9,(name,op)
        d=runv(name+'_ac',c,f'ac dec 240 {fc/1000} 100meg',['v(bipolar)','v(adc)'],m)
        f,gs=acdata(d);row={'tile':tile,'family':fam,'op_avdd_V':float(op[0]),'op_adc_V':float(op[1])}
        fs={'BW':[100000,800000,2400000,5000000],'Bessel':[100000,800000,3600000,8000000]}[fam][tile-1]
        for label,g in zip(['bipolar','adc'],gs):
            norm=db(g)-db(g[0]);band=(f<=.5*fc);gd=-np.gradient(np.unwrap(np.angle(g)),2*np.pi*f)
            sel=(f>=.01*fc)&band
            # Entire first two image intervals of the retained 0..0.4fc baseband.
            aliases=[]
            for k in [1,2]:
                grid=np.linspace(k*fs-.4*fc,k*fs+.4*fc,401)
                aliases.append(float(-np.max(np.interp(np.log10(grid),np.log10(f),norm))))
            row[label]={'fc_Hz':cutoff(f,g),'fc_error_pct':100*(cutoff(f,g)/fc-1),'flatness_to_half_fc_dB':float(np.ptp(norm[band])),
              'at_half_fc_dB':interp(f,norm,.5*fc),'group_delay_ripple_to_half_fc_pct':float(100*np.ptp(gd[sel])/np.mean(gd[sel])),
              'recommended_filter_alias_fs_Hz':fs,'image1_attenuation_dB':aliases[0],'image2_attenuation_dB':aliases[1]}
        # All output loads and ADC stage remain connected.
        c,m=D.flt(tile,fam,source=f'PULSE(0 0.1 {0.2/fc} {0.01/fc} {0.01/fc} {10/fc} {20/fc})')
        d=runv(name+'_step',c+'\n.options method=gear maxord=2\n',f'tran {1/fc/500} {5/fc}',['v(src)','v(bipolar)','v(adc)','v(avdd)'],m,timeout=120)
        assert d[-1,0]>=4.99/fc
        y=d[:,2];t=d[:,0];y0=float(np.mean(y[t<.15/fc]));yf=float(np.mean(y[t>4.5/fc]))
        row['step_overshoot_pct']=float((y.max()-yf)/(yf-y0)*100);row['step_gain']=(yf-y0)/.1
        row['step_ADC_connected']=True
        print(name,'fc error',row['bipolar']['fc_error_pct'],'step',row['step_overshoot_pct'],flush=True)
        return row
    nominal=parallel(one,[(i,fam) for i in range(1,5) for fam in ['BW','Bessel']]);save('filters_nominal',nominal)
    rng=np.random.default_rng(20261110);cases=[]
    for tile in range(1,5):
      for fam in ['BW','Bessel']:
        vals=np.array(cfg['filters'][fam][tile-1]);tol=np.array([.001,.001,.005,.005]*2)
        vectors=[(-np.ones(8),.5e-12),(np.ones(8),1.5e-12)]
        vectors += [(np.array([0,0,a,-a,0,0,b,-b]),cp) for a,b,cp in itertools.product([-1,1],[-1,1],[.5e-12,1.5e-12])]
        vectors += [(rng.uniform(-1,1,8),rng.uniform(.5e-12,1.5e-12)) for _ in range(24)]
        for i,(z,cp) in enumerate(vectors):cases.append((tile,fam,i,(vals*(1+z*tol)).tolist(),cp))
    def corner(x):
        tile,fam,i,values,cp=x;fc=D.FCS[tile-1];c,m=D.flt(tile,fam,values=values,pcb=cp)
        d=runv(f'T{tile}_{fam}_tol{i:02}',c,f'ac dec 160 {fc/100} {fc*8}',['v(bipolar)','v(adc)'],m)
        f,(g,a)=acdata(d);assert abs(db(g[0]))<.1 and abs(db(a[0]))<.1
        gd=-np.gradient(np.unwrap(np.angle(g)),2*np.pi*f);sel=(f>=.02*fc)&(f<=.5*fc)
        return {'tile':tile,'family':fam,'case':i,'kind':'corner' if i<10 else 'random','pcb_pF':cp*1e12,'values':values,
        'fc_error_pct':100*(cutoff(f,g)/fc-1),'adc_fc_error_pct':100*(cutoff(f,a)/fc-1),'flatness_to_half_fc_dB':float(np.ptp(db(g)[f<=.5*fc])),
        'group_delay_ripple_pct':float(100*np.ptp(gd[sel])/np.mean(gd[sel]))}
    detail=parallel(corner,cases);save('filters_tolerance',detail)
    save('filters_tolerance_summary',[{'tile':tile,'family':fam,'cases':len(rows),
       'fc_error_min_pct':min(r['fc_error_pct'] for r in rows),'fc_error_max_pct':max(r['fc_error_pct'] for r in rows),
       'adc_fc_error_min_pct':min(r['adc_fc_error_pct'] for r in rows),'adc_fc_error_max_pct':max(r['adc_fc_error_pct'] for r in rows),
       'flatness_max_dB':max(r['flatness_to_half_fc_dB'] for r in rows),'gd_ripple_max_pct':max(r['group_delay_ripple_pct'] for r in rows)}
       for tile in range(1,5) for fam in ['BW','Bessel'] for rows in [[r for r in detail if r['tile']==tile and r['family']==fam]]])

def preamp():
    result=[]
    for g1,g2,ac in [(1,1,False),(10,1,False),(1,10,False),(10,10,False),(1,1,True),(10,10,True)]:
        name=f'T5_{g1}x{g2}_AC{int(ac)}';c=D.preamp(g1,g2,ac)
        d=runv(name,c,'ac dec 160 0.01 100meg',['v(out)'],['OPA2810','OPA810']);f,(g,)=acdata(d)
        sel=(f>=100)&(f<=1e6);ref=interp(f,db(g),100)
        row={'g1':g1,'g2':g2,'ac_coupled':ac,'gain_100Hz':10**(ref/20),'gain_1MHz':10**(interp(f,db(g),1e6)/20),'flatness_dB':float(np.ptp(db(g)[sel]))}
        if not ac:row['bandwidth_Hz']=cutoff(f,g)
        else:
            sel=f<100;i=np.argmin(np.abs(db(g)[sel]-ref+3.0103));row['low_cutoff_Hz']=float(f[sel][i])
        result.append(row)
    d=runv('T5_large_1MHz',D.preamp(10,10,source='SIN(0 0.015 1meg)'),'tran 0.5n 8u',['v(src)','v(out)'],['OPA2810','OPA810'])
    save('T5',{'ac':result,'large_1MHz_15mV_peak':sines(d[:,0],d[:,2],1e6)})

def summer():
    models=['OPA2810','OPA810','OPA1656','OPAx197'];rnom=np.ones(6)*330
    nominal={}
    for mode in ['A','B','pairCM','CM']:
        d=runv('T6_'+mode,D.summer(mode),'ac dec 180 100 10meg',['v(core)','v(out)'],models);f,(g,o)=acdata(d);nominal[mode]=(g,o)
    dg=(nominal['A'][0]-nominal['B'][0])/2
    cm=db(dg/nominal['pairCM'][0]);summary={'nominal_pair_CMRR_500k_dB':interp(f,cm,5e5),'nominal_pair_CMRR_min_to500k_dB':float(cm[f<=5e5].min()),
      'A_gain_at100Hz':float(abs(nominal['A'][0][0])),'B_gain_at100Hz':float(abs(nominal['B'][0][0])),
      'four_common_CMRR_500k_dB':interp(f,db(2*dg/nominal['CM'][0]),5e5)}
    cases=[]
    # All 64 resistor extrema; +/-0.005% absolute about a common scale => 0.01% spread.
    for i,z in enumerate(itertools.product([-1,1],repeat=6)):
        cases.append((i,(rnom*(1+np.array(z)*.00005)).tolist(),[50]*4,1e-12,1e-12))
    for j,(rs,cp,cn) in enumerate(itertools.product([[45,55,55,45],[55,45,45,55]],[.5e-12,1.5e-12],[.5e-12,1.5e-12])):
        for sign in [-1,1]:
            z=np.array([1,1,-1,-1,-1,1])*sign
            cases.append((64+2*j+(sign+1)//2,(rnom*(1+z*.00005)).tolist(),rs,cp,cn))
    def one(x):
        i,rs,src,cp,cn=x;c=D.summer('pairCM',rs,src,pcb_p=cp,pcb_n=cn)
        d=runv(f'T6_corner{i:02}',c,'ac dec 100 100 500k',['v(core)'],models);ff,(g,)=acdata(d)
        dgx=np.interp(np.log10(ff),np.log10(f),abs(dg));cm=db(dgx/g)
        return {'case':i,'pair_CMRR_min_dB':float(cm.min()),'pair_CMRR_500k_dB':float(cm[-1]),'R_ohm':rs,'source_R_ohm':src,'Cp_pF':cp*1e12,'Cn_pF':cn*1e12}
    corners=parallel(one,cases);summary['corners_min_CMRR_dB']=min(r['pair_CMRR_min_dB'] for r in corners)
    dc=[]
    for gain in [1,2]:
      for ofs in [-.99156,0,.99156]:
        c=D.summer('A',ofs=ofs,gain=gain)
        parts=[runv(f'T6_dc_g{gain}_ofs{ofs}_dir{direction}',c,f'dc Va1 0 {direction*.5} {direction*.01}',['v(core)','v(out)','v(ofsb)'],models) for direction in [-1,1]]
        d=np.concatenate(parts)
        expected=-gain*(d[:,1]+d[:,3]);dc.append({'gain':gain,'offset_setting':ofs,'max_output_error_mV':float(np.max(abs(d[:,2]-expected))*1000),'actual_offset_V':float(d[0,3]),'output_min_V':float(d[:,2].min()),'output_max_V':float(d[:,2].max())})
    save('T6',{'summary':summary,'corners':corners,'dc':dc})

def phase():
    models=['OPA2810','OPA810','OPA2690'];freqs=[100,1000,2000,5000,10000,40000,100000,400000,500000,1000000]
    d=runv('T7_zero',D.phase(100e-12,4.7,zero=True),'ac dec 180 1 10meg',['v(out)'],models);fz,(gz,)=acdata(d);pz=np.unwrap(np.angle(gz))*180/np.pi
    cases=[]
    for band,(cap,anchors) in D.BANDS.items():
        rs=sorted(set(np.geomspace(4.7,5004.7,25).tolist()+[1/(2*np.pi*ff*cap) for ff in anchors if 4.7<1/(2*np.pi*ff*cap)<5004.7]))
        for i,r in enumerate(rs):cases.append((band,cap,anchors,i,r,r,1e-12))
    def one(x):
        band,cap,anchors,i,r1,r2,pcb=x;c=D.phase(cap,r1,r2,pcb=pcb)
        d=runv(f'T7_{band}_r{i:02}',c,'ac dec 180 1 10meg',['v(out)'],models);f,(g,)=acdata(d);ph=np.unwrap(np.angle(g))*180/np.pi
        return [{'band':band,'frequency_Hz':ff,'R1_ohm':r1,'R2_ohm':r2,'gain_dB':interp(f,db(g),ff),'phase_relative_zero_deg':interp(f,ph,ff)-interp(fz,pz,ff)} for ff in anchors]
    rows=[r for group in parallel(one,cases) for r in group];save('T7_tuning',rows)
    summary=[]
    for band,(cap,anchors) in D.BANDS.items():
      for ff in anchors:
        rr=[r for r in rows if r['band']==band and r['frequency_Hz']==ff]
        summary.append({'band':band,'frequency_Hz':ff,'gain_span_dB':float(np.ptp([r['gain_dB'] for r in rr])),'min_gain_dB':min(r['gain_dB'] for r in rr),'max_gain_dB':max(r['gain_dB'] for r in rr),'min_delay_deg':-max(r['phase_relative_zero_deg'] for r in rr),'max_delay_deg':-min(r['phase_relative_zero_deg'] for r in rr)})
    # Independent knobs and unbalanced 0.01% bridge resistors; 1MHz fine range.
    rng=np.random.default_rng(1702);ind=[]
    for i in range(24):
        r1,r2=np.exp(rng.uniform(np.log(4.7),np.log(5004.7),2));c=D.phase(100e-12,r1,r2,pcb=rng.uniform(.5e-12,1.5e-12))
        for n in [1,2]:
            for rname in ['Rin','Rf']:c=c.replace(f'{rname}{n} '+('buf' if n==1 and rname=='Rin' else 's1' if rname=='Rin' else f's{n}')+f' n{n} 200',f'{rname}{n} '+('buf' if n==1 and rname=='Rin' else 's1' if rname=='Rin' else f's{n}')+f' n{n} {200*(1+rng.uniform(-.00005,.00005))}')
        d=runv(f'T7_independent{i:02}',c,'ac lin 1 1meg 1meg',['v(out)'],models);_,(g,)=acdata(d);ind.append({'r1':float(r1),'r2':float(r2),'gain_dB':float(db(g[0]))})
    ops=[]
    for r in [4.7,5004.7]:
        d=runv(f'T7_op_{r}',D.phase(100e-12,r),'op',['v(s1)','v(s2)'],models);ops.append({'R':r,'s1_DC_V':float(d[0,1]),'s2_DC_V':float(d[0,2])})
    trans=[]
    for r in [1/(2*np.pi*1e6*100e-12),5004.7]:
        d=runv(f'T7_large_{r:.3f}',D.phase(100e-12,r,source='SIN(0 1.5 1meg)'),'tran .25n 8u',['v(src)','v(out)'],models);trans.append({'R':r,**sines(d[:,0],d[:,2],1e6)})
    save('T7',{'tuning_summary':summary,'independent_knobs_1MHz':ind,'op':ops,'large_1MHz_1p5V_peak':trans})

def functions8():
    ac=[]
    for diff in [False,True]:
        d=runv('T8_'+('diff' if diff else 'int')+'_ac',t8_integrator(diff,remove_bleed=True),'ac dec 150 10 100meg',['v(out)'],['OPA1656']);f,(g,)=acdata(d)
        ac.append({'mode':'differentiator' if diff else 'integrator','gain_10kHz':10**(interp(f,db(g),1e4)/20),'phase_10kHz_deg':interp(f,np.angle(g,deg=True),1e4)})
    points=[(0,0),(10e-6,0)]
    for k in range(20):
        tt=(10+50*k)*1e-6; vv=.5 if k%2==0 else -.5
        points.extend([(tt+100e-9,vv),(tt+50e-6,vv)])
    waveform='PWL('+' '.join(f'{tt:g} {vv:g}' for tt,vv in points)+')'
    d=runv('T8_int_square',t8_integrator(source=waveform)+'\n.options method=gear maxord=2\n','tran 100n 1m',['v(src)','v(out)'],['OPA1656']);sel=d[:,0]>.8e-3
    square={'min_V':float(d[sel,2].min()),'max_V':float(d[sel,2].max())}
    d=runv('T8_int_dc',t8_integrator(source='0'),'dc Vin -.3 .3 .005',['v(out)'],['OPA1656'])
    dc={'min_V':float(d[:,1].min()),'max_V':float(d[:,1].max())}
    cmp=[]
    for mode,center in [('bipolar',0),('unipolar',1.65)]:
        lo=center-.2;hi=center+.2;src=f'PWL(0 {lo} 1u {lo} 101u {hi} 201u {lo})'
        d=runv('T8_cmp_'+mode,D.comparator(mode,src),'tran 5n 201u',['v(src)','v(out)','v(p)','v(n)'],['TLV3501'])
        cross=np.flatnonzero((d[:-1,2]-1.65)*(d[1:,2]-1.65)<0);vals=[]
        for i in cross:
            if d[i,0]<1e-6:continue
            a=(1.65-d[i,2])/(d[i+1,2]-d[i,2]);vals.append(float(d[i,1]+a*(d[i+1,1]-d[i,1])))
        cmp.append({'mode':mode,'switching_input_V':vals,'center_V':float(np.mean(vals)),'half_width_mV':float(np.ptp(vals)*500)})
    d=runv('T8_cmp_1MHz',D.comparator('bipolar','SIN(0 1.5 1meg)'),'tran .2n 5u',['v(src)','v(out)'],['TLV3501']);sel=d[:,0]>1e-6
    save('T8',{'ac':ac,'integrator_square_10kHz_0p5Vpeak':square,'integrator_dc_input_pm0p3V':dc,'comparator':cmp,'comparator_1MHz_out_min_V':float(d[sel,2].min()),'comparator_1MHz_out_max_V':float(d[sel,2].max())})

def adc():
    cases=[]
    for profile,r,c,ns,bits in [('F103_fast',1000,8e-12,107.142857,12),('F103_precision',1000,8e-12,964.285714,12),('F407_fast',6000,4e-12,83.333333,12),('F407_precision',6000,4e-12,777.777778,12)]+[(f'H7_assumed_R{r}',r,4e-12,236.111111,16) for r in [500,1000,2000]]+[(f'H7_long_assumed_R{r}',r,4e-12,902.777778,16) for r in [500,1000,2000]]:
      for ref in [3.3,3.,2.5]:
       for vin,prev in [(-1.5,0),(1.5,ref)]:cases.append((profile,r,c,ns,bits,ref,vin,prev))
    def one(x):
        profile,r,c,ns,bits,ref,vin,prev=x;circ=D.sample_test(r,c,vin,prev,ref,3.3)
        name=f'ADC_{profile}_ref{ref}_vin{vin}'
        d=runv(name,circ,'tran .25n 2.4u',['v(adc)','v(sh)','v(drv)','v(avdd)'],['OPA365'])
        t=d[:,0];assert t[-1]>1e-6+ns*1e-9;target=float(np.mean(d[t<.9e-6,1]));err=target-d[:,2];sample=float(np.interp(1e-6+ns*1e-9,t,err))
        sel=t>=1e-6;bad=t[sel][abs(err[sel])>.1*ref/2**bits]
        return {'profile':profile,'R_ADC_ohm':r,'C_ADC_pF':c*1e12,'window_ns':ns,'bits':bits,'vref':ref,'input_V':vin,'previous_V':prev,'actual_target_V':target,
          'error_LSB':sample/(ref/2**bits),'error_LSB12':sample/(ref/4096),'last_outside_0p1LSB_ns':float((bad[-1]-1e-6)*1e9) if len(bad) else 0.,'avdd_V':float(d[0,4]),'is_H7_silicon_guarantee':False}
    rows=parallel(one,cases)
    dc=[]
    for ref in [3.3,3.,2.5]:
        d=runv(f'ADC_dc_ref{ref}','Vin in 0 0\n'+D.adc('in',ref,3.3),'dc Vin -1.5 1.5 .01',['v(adc)','v(avdd)'],['OPA365'])
        ideal=ref/2-D.ADC_CONFIG[ref]/499*d[:,0]
        dc.append({'vref':ref,'output_min_V':float(d[:,1].min()),'output_max_V':float(d[:,1].max()),'center_V':float(np.interp(0,d[:,0],d[:,1])),'nominal_formula_max_deviation_mV':float(np.max(abs(d[:,1]-ideal))*1000)})
    # Passive-driver corners for the selected precision windows at 3.3V.
    corner=[]
    for profile,r,c,ns in [('F103',1000,8e-12,964.285714),('F407',6000,4e-12,777.777778)]:
      for temp,iso,cap,pad,vlocal in itertools.product([0,27,70],[99,101],[99e-12,101e-12],[3e-12,10e-12],[3.2505,3.3,3.3495]):
        circ=D.sample_test(r,c,extra_pad=pad,vdda=vlocal).replace('Riso drv adc_pre 100',f'Riso drv adc_pre {iso}').replace('Cbucket adc 0 1e-10',f'Cbucket adc 0 {cap}')+f'\n.temp {temp}\n'
        name=f'ADC_corner_{profile}_{len(corner):02}'
        d=runv(name,circ,'tran .5n 2.4u',['v(adc)','v(sh)','v(avdd)'],['OPA365'])
        tar=float(np.mean(d[d[:,0]<.9e-6,1]));err=(tar-np.interp(1e-6+ns*1e-9,d[:,0],d[:,2]))/(3.3/4096)
        corner.append({'profile':profile,'temp_C':temp,'local_supply_V':vlocal,'Riso':iso,'bucket_pF':cap*1e12,'pad_pF':pad*1e12,'error_LSB12':float(err)})
    save('ADC',{'settling':rows,'dc':dc,'passive_corners':corner,'note':'Switched-capacitor equivalent circuit. DC acquisition residual excludes ADC INL/DNL, thermal noise, reference error and aperture jitter.'})


def numerical_checks():
    summary=json.loads((OUT/'ADC.json').read_text());rows=[]
    worst=max(summary['passive_corners'],key=lambda r:abs(r['error_LSB12']))
    profile=worst['profile'];radc,cadc,ns=(1000,8e-12,964.285714) if profile=='F103' else (6000,4e-12,777.777778)
    c=D.sample_test(radc,cadc,vdda=worst['local_supply_V'],extra_pad=worst['pad_pF']*1e-12)
    c=c.replace('Riso drv adc_pre 100',f"Riso drv adc_pre {worst['Riso']}").replace('Cbucket adc 0 1e-10',f"Cbucket adc 0 {worst['bucket_pF']*1e-12}")+f"\n.temp {worst['temp_C']}\n"
    cases=[('worst_precision_corner',c,ns,12,3.3,worst['error_LSB12'])]
    for profile in ['F103_precision','F407_precision','H7_long_assumed_R2000']:
        r=max([r for r in summary['settling'] if r['profile']==profile],key=lambda r:abs(r['error_LSB']))
        c=D.sample_test(r['R_ADC_ohm'],r['C_ADC_pF']*1e-12,r['input_V'],r['previous_V'],r['vref'],3.3)
        cases.append((profile,c,r['window_ns'],r['bits'],r['vref'],r['error_LSB']))
    for name,c,ns,bits,ref,old in cases:
        c+='\n.options reltol=1e-7 abstol=1e-14 vntol=1e-9 method=gear maxord=2\n'
        d=runv('NUM_'+name,c,'tran .1n 2.4u',['v(adc)','v(sh)'],['OPA365'])
        target=float(np.mean(d[d[:,0]<.9e-6,1]));err=(target-np.interp(1e-6+ns*1e-9,d[:,0],d[:,2]))/(ref/2**bits)
        rows.append({'case':name,'bits':bits,'window_ns':ns,'standard_error_LSB':old,'tight_Gear_error_LSB':float(err),'difference_LSB':float(err-old)})
    save('numerical_checks',rows)

if __name__=='__main__':
    sections={'filters':filters,'t5':preamp,'t6':summer,'t7':phase,'t8':functions8,'adc':adc,'numerical':numerical_checks}
    selected=sys.argv[1:] or ['all']
    for name,fn in sections.items():
        if 'all' in selected or name in selected:
            USED.clear();print('START',name,flush=True);fn()
            (OUT/('manifest_'+name+'.json')).write_text(json.dumps(sorted(set(USED)),indent=2))
            print('DONE',name,round(time.time()-START,1),'s',flush=True)
