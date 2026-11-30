#!/usr/bin/env python3
"""Refreshed-vulnerability-intelligence gate. Usage: vuln_intel_gate.py TRIVY_DB_METADATA.json OUT.json
The Trivy DB must have been downloaded within the last 2h (i.e. for THIS run) and be at most 48h older than its download. Missing/stale => violations => no publication."""
import json,sys
from datetime import datetime,timedelta,timezone

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path

def ts(v):
    v=v.replace('Z','+00:00');h,_,r=v.partition('.')
    if r:frac,_,tz=r.partition('+');v=h+'.'+frac[:6]+('+'+tz if tz else '+00:00')
    return datetime.fromisoformat(v)
def main(meta,out,now=None):
    meta=operator_path(meta,must_exist=True);out=operator_path(out)
    now=now or datetime.now(timezone.utc);m=json.load(open(meta));v=[]
    try:
        d,u=ts(m['DownloadedAt']),ts(m['UpdatedAt'])
        if now-d>timedelta(hours=2):v.append('vulnerability DB not downloaded for this run')
        if d-u>timedelta(hours=48):v.append('vulnerability DB data older than 48h')
    except Exception:v.append('vulnerability DB metadata unreadable')
    json.dump({'violations':v,'checked_at':now.isoformat(),'metadata':m},open(out,'w'));return 1 if v else 0
if __name__=='__main__':sys.exit(main(*sys.argv[1:3]))
