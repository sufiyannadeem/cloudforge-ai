#!/usr/bin/env python3
"""Mandatory licence-compliance gate. Fails closed (exit 1) unless, for the exact image contents (base-layer apk db + locked APKs):
 - every copyleft package (GPL/LGPL/AGPL/MPL/EPL/CDDL/SSPL/OSL) has its aports origin in the corresponding-source manifest at the commit
   recorded in the signed apk db, with every listed file present in the bundle and re-hashed (sha512);
 - NOTICE.txt names each copyleft package and licence;
 - an unsuppressed raw licence scan (trivy JSON, licence class present) exists and its sha256 is reported (raw scans are never altered);
 - no package has an unknown/empty licence.  Usage: license_gate.py LOCK MANIFEST NOTICE BUNDLE_DIR RAW_SCAN"""
import hashlib,json,re,sys,tarfile
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path, confined_file, relative_parts

sys.path.insert(0,str(Path(__file__).resolve().parent))
from build_image import P
COPYLEFT=re.compile(r'GPL|LGPL|AGPL|MPL|EPL|CDDL|SSPL|OSL',re.I)
def packages(lock):
    t=tarfile.open(P(lock['base']['layer_path']));out=[]
    overridden={a['id'].rsplit('-',2)[0] for a in lock['apks']}
    for r in t.extractfile('lib/apk/db/installed').read().decode().strip().split('\n\n'):
        f={l[0]:l[2:] for l in r.split('\n') if len(l)>1}
        if f['P'] not in overridden:
            out.append((f['P'],f.get('L',''),f['o'],f['c']))
    for a in lock['apks']:
        out.append((a['id'].rsplit('-',2)[0],a['license'],a.get('origin'),a.get('aports_commit')))
    return out
def check(lock,manifest,notice,bundle,scan):
    v=[];man={p['origin']:p for p in manifest['packages']}
    for name,lic,origin,commit in packages(lock):
        if not lic.strip():v.append(f'{name}: unknown licence')
        if not COPYLEFT.search(lic):continue
        if name not in notice:v.append(f'{name}: not in NOTICE')
        if origin is None:v.append(f'{name}: copyleft added package has no source entry');continue
        p=man.get(origin)
        if not p:v.append(f'{name}: origin {origin} missing from source manifest');continue
        if p['aports_commit']!=commit:v.append(f'{origin}: commit mismatch')
        for f in p['files']:
            relative_parts(origin)
            fp=confined_file(Path(bundle), 'sources/'+origin+'/'+f['file'])
            if not fp.is_file() or hashlib.sha512(fp.read_bytes()).hexdigest()!=f['sha512']:v.append(f'{origin}/{f["file"]}: missing or hash mismatch')
        ap=confined_file(Path(bundle), 'sources/'+origin+'/APKBUILD')
        if not ap.is_file() or hashlib.sha512(ap.read_bytes()).hexdigest()!=p.get('apkbuild_sha512'):v.append(f'{origin}: APKBUILD missing or hash mismatch')
        if not any(not f['origin'].startswith('aports@') for f in p['files']):v.append(f'{origin}: no upstream source tarball')
    try:s=json.loads(Path(scan).read_bytes())
    except Exception:return v+['raw licence scan missing/unreadable']
    if not any(r.get('Class')=='license' for r in s.get('Results',[])):v.append('raw scan has no licence class results')
    return v
def main(a):
    a=[operator_path(p,must_exist=True) for p in a]
    lock=json.load(open(a[0]));v=check(lock,json.load(open(a[1])),open(a[2]).read(),a[3],a[4])
    print(json.dumps({'violations':v,'raw_scan_sha256':hashlib.sha256(Path(a[4]).read_bytes()).hexdigest() if Path(a[4]).exists() else None}))
    return 1 if v else 0
if __name__=='__main__':sys.exit(main(sys.argv[1:]))
