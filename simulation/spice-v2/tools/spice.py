"""Reproducible ngspice harness; no model fitting to target specifications."""
from pathlib import Path
import os, subprocess, time, json, hashlib, shutil
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
EXE = os.environ.get('NGSPICE') or shutil.which('ngspice') or '/workspace/ngspice-evaluation/runtime/usr/bin/ngspice'
MODEL = {'OPA1656':'SBOMAW6/OPA1656.LIB', 'OPA1655':'SBOMC44/OPA1655.LIB',
         'OPA365':'SBOC133/OPA365.lib', 'OPAx197':'SBOMA34/OPAx197.LIB',
         'TLV3501':'SBOMBU5/tlv3501.lib',
         'OPA2810':'SBOMB78/opa2810_a.lib','OPA810':'SBOMB73/opa810_a.lib',
         'OPA2690':'SBOM521/OPA2690.lib'}
IDEAL = '.subckt IDEAL p n vp vm out\nEamp out 0 p n 1e9\n.ends IDEAL\n'

def setup():
    init = ROOT/'init'
    init.mkdir(exist_ok=True)
    cm = Path(EXE).resolve().parents[1]/'lib/x86_64-linux-gnu/ngspice'
    (init/'spinit').write_text('set num_threads=1\n' + '\n'.join('codemodel '+str(cm/(n+'.cm')) for n in ['spice2poly','analog','digital','xtradev','xtraevt','table'])+'\n')
    (ROOT/'.spiceinit').write_text('set ngbehavior=ps\nset num_threads=1\n')

def run(name, circuit, command, signals, models=(), force=False, timeout=90):
    """Use wrdata single scale; AC columns are real/imag pairs, tran/DC scalar."""
    path = ROOT/'results'/name
    path.parent.mkdir(parents=True,exist_ok=True)
    cir = ROOT/'netlists'/(name+'.cir')
    cir.parent.mkdir(parents=True,exist_ok=True)
    text = name+'\n'+''.join(f'.include "{ROOT / "models" / MODEL[m]}"\n' for m in sorted(set(models)) if m!='IDEAL')+IDEAL
    text += '.options reltol=1e-5 abstol=1e-12 vntol=1e-7\n.temp 27\n'+circuit+'\n'
    text += '.control\nset wr_singlescale\nset wr_vecnames\nset numdgt=15\n'+command+'\n'
    text += f'wrdata {path}.dat '+ ' '.join(signals)+'\nquit\n.endc\n.end\n'
    digest = hashlib.sha256(text.encode()).hexdigest()
    meta = Path(str(path)+'.json')
    datafile = Path(str(path)+'.dat')
    logfile=Path(str(path)+'.log')
    if not force and meta.exists() and datafile.exists() and logfile.exists() and json.loads(meta.read_text()).get('sha256')==digest:
        oldlog=logfile.read_text()
        if not any(s in oldlog for s in ['Error:','Error on line','Timestep too small','simulation(s) aborted']):
            data=np.loadtxt(datafile,skiprows=1,ndmin=2)
            if np.all(np.isfinite(data)):return data
    cir.write_text(text)
    start=time.perf_counter()
    result = subprocess.run([EXE,'-b',str(cir)],cwd=ROOT,env={**os.environ,'SPICE_SCRIPTS':str(ROOT/'init'),'OMP_NUM_THREADS':'1'},capture_output=True,timeout=timeout)
    log=result.stdout.decode(errors='replace')+result.stderr.decode(errors='replace')
    logfile.write_text(log)
    meta.write_text(json.dumps({'name':name,'seconds':time.perf_counter()-start,'returncode':result.returncode,'sha256':digest,'models':list(models),'command':command,'signals':signals},indent=2))
    if result.returncode or 'Error:' in log or 'Error on line' in log or 'Timestep too small' in log or not datafile.exists():
        raise RuntimeError(name+' failed: '+log[-4000:])
    data=np.loadtxt(datafile,skiprows=1,ndmin=2)
    if not np.all(np.isfinite(data)):raise RuntimeError(name+' contains nonfinite data')
    return data

def acdata(d):
    return d[:,0], [d[:,i]+1j*d[:,i+1] for i in range(1,d.shape[1],2)]

def db(v): return 20*np.log10(np.maximum(np.abs(v),1e-30))
def interp(f,y,x): return float(np.interp(np.log10(x),np.log10(f),y))
def cutoff(f,g):
    rel=db(g)-db(g[0]); idx=np.flatnonzero(rel<=-3.01029995664)
    if not len(idx): return float('nan')
    i=idx[0]
    if i==0:return float(f[0])
    return float(10**np.interp(-3.01029995664, rel[i-1:i+1][::-1],np.log10(f[i-1:i+1])[::-1]))

RAILS='Vpos vp 0 4.7\nVneg vm 0 -4.7\n'
def protection(src='src',out='inp',bias='100k'):
    return f'Rsource {src} jack 50\nRbias jack 0 {bias}\nRprotect jack {out} 470\nDhi {out} vp CLAMP\nDlo vm {out} CLAMP\n.model CLAMP D(Is=1n N=1.1 Cjo=1.5p Rs=2 Bv=70)\n'

setup()
if __name__=='__main__':
    for model in ['OPA1656','OPA1655','OPA365','OPAx197']:
        c=RAILS+'Vsingle vs 0 3.3\nVin in 0 dc 0.5 ac 1\n'
        c+=f'Xop in out '+('vs 0' if model=='OPA365' else 'vp vm')+f' out {model}\nRload out 0 100k\n'
        d=run('smoke_'+model,c,'ac dec 30 100 100meg',['v(out)'],[model])
        f,(g,)=acdata(d)
        print(model,'gain=',abs(g[0]),'unity follower cutoff Hz=',cutoff(f,g),flush=True)
