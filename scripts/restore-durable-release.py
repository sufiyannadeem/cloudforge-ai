#!/usr/bin/env python3
"""Clean-host, digest-pinned read-only restore. No execution or publication."""
import argparse,json,runpy
from pathlib import Path
m=runpy.run_path(str(Path(__file__).with_name('durable-release.py')))

def restore(policy,descriptor,cache,output,token=None):
    if set(policy)!={'registry','registry_repository','binding','contract_sha256'}:
        raise ValueError('Exact independently reviewed restore policy required')
    layout=m['Layout'](cache)
    m['RegistryReader'](policy['registry'],policy['registry_repository'],token).cache(descriptor,layout)
    binding=policy['binding']
    return m['restore_keyless_contract'](layout,descriptor,binding,policy['contract_sha256'],binding['repository'],binding['source'],output)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--policy',type=Path,required=True);p.add_argument('--descriptor',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    restore(json.loads(a.policy.read_bytes()),json.loads(a.descriptor.read_bytes()),a.cache,a.output)
