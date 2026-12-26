"""V2 circuits, with physical assumptions and component values centralized."""
from baseline import FILTERS as ORIGINAL_FILTERS, FCS
from spice import *
import json

WRAPPERS='''
.subckt FAST p n vp vm out
Xmain p n out vp vm OPA2810
.ends FAST
.subckt FASTBUF p n vp vm out
Xmain p n out vp vm OPA810
.ends FASTBUF
'''
ADC_CONFIG={3.3:499.,3.:453.,2.5:374.}

def adc(src='f2',vref=3.3,vdda=3.3,iso=100,cap=100e-12):
    rf=ADC_CONFIG[vref]
    return f'''Vvdda vdda 0 {vdda}
Vref vref 0 {vref}
Rpower vdda avdd 1
Cpower avdd 0 22u
Cbypass avdd 0 100n
Rhi1 vref refa 4990
Rhi2 refa refb {10*rf}
Rhi3 refb refp {10*rf}
Rlo refp 0 4990
Rinadc {src} adcn 499
Rfadc drv adcn {rf}
Xadc refp adcn avdd 0 drv OPA365
* Independent local LDO supply is represented by Vvdda; MCU powers TMUX1511 only.
* Powered-ON conservative equivalent: Ron(max)=4.5ohm; 6pF at each terminal.
Riso drv adc_pre {iso}
Rswitch adc_pre adc 4.5
Csw_source adc_pre 0 6p
Csw_drain adc 0 6p
Cbucket adc 0 {cap}
Rloadadc adc 0 100k
.nodeset v(avdd)={vdda-.05} v(drv)={vref/2} v(adc)={vref/2}
'''

def flt(tile,family,values=None,source='dc 0 ac 1',pcb=1e-12,connected=True,temp=27,rail=4.7):
    if values is None:
        cfg=ROOT/'design.json'
        values=json.loads(cfg.read_text())['filters'][family][tile-1] if cfg.exists() else ORIGINAL_FILTERS[family][tile-1]
    c=WRAPPERS+f'Vpos vp 0 {rail}\nVneg vm 0 {-rail}\n.temp {temp}\nVin src 0 {source}\n'+protection()+'Xbuf inp buf vp vm buf FASTBUF\n'
    for k,inp in [(0,'buf'),(1,'f1')]:
        r1,r2,cf,cg=values[k*4:k*4+4];n=k+1
        c+=f'Ra{n} {inp} n{n} {r1}\nRb{n} n{n} p{n} {r2}\nCf{n} n{n} f{n} {cf}\nCg{n} p{n} 0 {cg}\nCp{n} p{n} 0 {pcb}\nCm{n} f{n} 0 {pcb}\nXf{n} p{n} f{n} vp vm f{n} FAST\n'
    c+='Rbip f2 bipolar 47\nRload bipolar 0 100k\nCload bipolar 0 10p\n'
    if connected:c+=adc()
    if connected and (ROOT/"models/filter_v2_nodeset.inc").exists():c+=f'.include "{ROOT}/models/filter_v2_nodeset.inc"\n'
    return c,['OPA2810','OPA810']+(['OPA365'] if connected else [])

def preamp(g1,g2,ac=False,source='dc 0 ac 1'):
    c=WRAPPERS+RAILS+f'Vin src 0 {source}\nRsource src jack 50\n'
    c+=('Ccouple jack biased 100n\n' if ac else 'Rcouple jack biased 1m\n')
    c+='Rbias biased 0 1meg\nRprot biased inp 470\nDhi inp vp CLAMP\nDlo vm inp CLAMP\n.model CLAMP D(Is=1n N=1.1 Cjo=1.5p Rs=2 Bv=70)\n'
    for n,g,inp in [(1,g1,'inp'),(2,g2,'s1')]:
        c+=f'X{n} {inp} n{n} vp vm s{n} FAST\nRf{n} s{n} n{n} {1800 if g==10 else .001}\n'
        if g==10:c+=f'Rg{n} n{n} 0 200\n'
        c+=f'Cp{n} n{n} 0 1p\n'
    return c+'Rout s2 out 47\nRload out 0 100k\nCload out 0 10p\n'

def summer(mode='A',resistors=None,source_rs=None,ofs=0,gain=1,pcb_p=1e-12,pcb_n=1e-12):
    # Four independent high-Z buffers; matched 0.01% summing resistors.
    r=resistors or [330]*6;rs=source_rs or [50]*4;c=WRAPPERS+RAILS
    amps={'A':[1,0,0,0],'B':[0,0,1,0],'CM':[1,1,1,1],'pairCM':[1,0,1,0]}[mode]
    for i,(name,a,rsource) in enumerate(zip(['a1','a2','b1','b2'],amps,rs)):
        c+=f'V{name} {name}src 0 dc 0 ac {a}\nRsrc{i} {name}src {name}jack {max(rsource,.001)}\nRb{i} {name}jack 0 1meg\nRp{i} {name}jack {name}in 100\nCbin{i} {name}in 0 1p\nDhi{i} {name}in vp CLAMP\nDlo{i} vm {name}in CLAMP\nXbuf{i} {name}in {name} vp vm {name} FAST\n'
    c+=f'R601 a1 p {r[0]}\nR602 a2 p {r[1]}\nR603 p 0 {r[2]}\nR604 b1 n {r[3]}\nR605 b2 n {r[4]}\nR606 core n {r[5]}\nCpp p 0 {pcb_p}\nCcomp p 0 1.3p\nCpn n 0 {pcb_n}\nXcore p n vp vm core FAST\n'
    c+='.model CLAMP D(Is=1n N=1.1 Cjo=1.5p Rs=2 Bv=70)\n'
    # 18.7k + 10k pot + 18.7k across +/-4.7V; buffered wiper range +/-0.99156V.
    alpha=float(np.clip((ofs/(4.7*10000/47400)+1)/2,1e-7,1-1e-7))
    c+=f'Rendhi vp pothi 18.7k\nRendlo potlo vm 18.7k\nRpothi pothi offset {10000*(1-alpha)}\nRpotlo offset potlo {10000*alpha}\nXofs offset ofsb vp vm ofsb OPA197\nR608 core n2 1k\nR609 ofsb n2 1k\nR610 pre n2 {1000*gain}\nXgain 0 n2 vp vm pre FAST\nRout pre out 47\nRload out 0 100k\nCload out 0 10p\n'
    c+=f'.nodeset v(core)=0 v(pre)={-gain*ofs} v(out)={-gain*ofs} v(ofsb)={ofs} v(n2)=0\n'
    if (ROOT/'models/summer_v2_nodeset.inc').exists():c+=f'.include "{ROOT}/models/summer_v2_nodeset.inc"\n'
    return c.replace(' OPA197',' OPAx197').replace('Xcore p n vp vm core FAST','Xcore p n vp vm core OPA1656')

def comparator(mode='bipolar',source='dc 0',rh=None):
    if rh is None:rh=60400 if mode=='bipolar' else 27400
    c=f'''Vcc vcc 0 3.3
Vin src 0 {source}
Rtop vcc p 1k
Rbottom p 0 1k
Rhyst cmp p {rh}
Xcmp p n 0 vcc 0 cmp TLV3501
Rout cmp out 100
Cload out 0 10p
Rload out 0 1meg
Cpp p 0 1p
Cpn n 0 1p
'''
    c+='Rin src n 1k\n'
    if mode=='bipolar':c+='Rref vcc n 1k\n'
    return c

def sample_test(radc=1000,cadc=8e-12,vin=-1.5,previous=0,vref=3.3,vdda=3.3,extra_pad=5e-12):
    c=f'Vin in 0 {vin}\n'+adc('in',vref,vdda)
    c+=f'''Cpad adc 0 {extra_pad}
Vprevious previous 0 {previous}
Vgate gate 0 PWL(0 0 999.999n 0 1u 1 3u 1)
Ereset rst 0 value={{1-v(gate)}}
Ssample adc sh gate 0 SAMPLER
Sreset sh previous rst 0 RESET
Csample sh 0 {cadc}
.model SAMPLER SW(Ron={radc} Roff=1e15 Vt=0.5 Vh=0)
.model RESET SW(Ron=10 Roff=1e15 Vt=0.5 Vh=0)
'''
    return c

PHASE_WRAPPER='''
.subckt PHASEAMP p n vp vm out
Xmain p n vp vm out vp OPA2690
.ends PHASEAMP
'''
BANDS={'LOW':(470e-9,[100,1000,5000]),'MID':(22e-9,[2000,10000,100000]),'HIGH':(1e-9,[40000,100000,500000]),'FINE':(100e-12,[400000,500000,1000000])}
def phase(cap,r1,r2=None,source='dc 0 ac 1',pcb=1e-12,zero=False,bridge=200):
    if r2 is None:r2=r1
    c=WRAPPERS+PHASE_WRAPPER+RAILS+f'Vin src 0 {source}\n'+protection()+'Xbuf inp buf vp vm buf FASTBUF\n'
    for n,inp,r in [(1,'buf',r1),(2,'s1',r2)]:
        if zero:c+=f'Rt{n} {inp} p{n} 0.001\n'
        else:c+=f'Rt{n} {inp} p{n} {r}\nCt{n} p{n} 0 {cap}\n'
        c+=f'Cpp{n} p{n} 0 {pcb}\nRin{n} {inp} n{n} {bridge}\nRf{n} s{n} n{n} {bridge}\nCpn{n} n{n} 0 {pcb}\nX{n} p{n} n{n} vp vm s{n} PHASEAMP\n'
    return c+'Rout s2 out 47\nRload out 0 100k\nCload out 0 10p\n'
