import subprocess,re,json,sys,tempfile,os,datetime,glob
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[2] / "scripts"))
from secure_paths import operator_path

T=operator_path(sys.argv[1]); h=tempfile.mkdtemp(); os.chmod(h,0o700)
G=lambda *a:subprocess.run(['gpg','--homedir',h,'--batch','--status-fd','1',*a],capture_output=True,text=True)
G('--import',str(T/'net/web-flow.gpg'))
colons=subprocess.run(['gpg','--homedir',h,'--with-colons','--list-keys','--fixed-list-mode'],capture_output=True,text=True).stdout
keys=[]
for l in colons.splitlines():
    f=l.split(':')
    if f[0] in('pub','sub'): keys.append(dict(t=f[0],keyid=f[4],created=f[5],expires=f[6],validity=f[1],caps=f[11]))
    if f[0]=='fpr': keys[-1]['fpr']=f[9]
out={'keys':keys,'sigs':{}}
for p in sorted((T/'signed-commits').glob('*.sig')):
    pl=p.with_suffix('.payload'); sha=p.stem
    now=G('--verify',str(p),str(pl)).stdout
    v=re.search(r'VALIDSIG (\w+) (\S+) (\d+) \d+ \d+ \d+ \d+ \d+ \d+ (\w+)',now)
    ts=int(v.group(3)) if v else None
    st=[s for s in ('EXPKEYSIG','REVKEYSIG','GOODSIG','BADSIG','ERRSIG','EXPSIG') if s in now]
    r={'now_status':st,'sig_time_utc':datetime.datetime.fromtimestamp(ts,datetime.UTC).isoformat() if ts else None,'primary_fpr':v.group(4) if v else None}
    if ts:
        # expiry ENFORCED at signing time (not bypassed): freeze clock to signature creation time
        z=G('--faked-system-time',f'{datetime.datetime.fromtimestamp(ts,datetime.UTC).strftime("%Y%m%dT%H%M%S")}!','--verify',str(p),str(pl)).stdout
        r['at_sig_time_status']=[s for s in ('EXPKEYSIG','REVKEYSIG','GOODSIG','BADSIG','EXPSIG','KEYREVOKED') if s in z]
    pay=pl.read_text(); r['author']=re.search(r'^author (.*) \d+ [+-]\d{4}$',pay,re.M).group(1) if re.search(r'^author ',pay,re.M) else None
    r['committer']=re.search(r'^committer (.*) \d+ [+-]\d{4}$',pay,re.M).group(1)
    out['sigs'][sha]=r
(T/'signature-history.json').write_text(json.dumps(out,indent=1)); print(json.dumps(out,indent=0)[:3800])
