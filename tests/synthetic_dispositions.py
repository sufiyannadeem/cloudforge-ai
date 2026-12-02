"""Test-only nonsecret records; not a release credential disposition or evidence."""
import hashlib,json
from pathlib import Path

def fixture(root,tmp):
    catalog=json.loads((root/'deploy/readiness/phase3a/finding-dispositions.PROPOSED.json').read_bytes())
    records=[]
    for rid in ('PF-1','PF-2'):
        finding={'RuleID':'synthetic-public-fingerprint','File':rid+'.txt','StartLine':1,'synthetic_test_only':True}
        digest=hashlib.sha256(json.dumps(finding,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        row=next(r for r in catalog['records'] if r['id']==rid)
        row['raw_record_sha256']=digest;row.pop('hosted_record_sha256',None)
        source=tmp/(rid+'.txt');source.write_text('synthetic public test material\n')
        catalog['verified_nonsecret_evidence'][rid]={'path':str(source),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()}
        records.append(finding)
    cat=tmp/'synthetic-catalog.json';cat.write_text(json.dumps(catalog))
    working=tmp/'synthetic-working.json';working.write_text(json.dumps(records))
    return cat,working
