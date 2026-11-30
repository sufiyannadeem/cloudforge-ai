#!/usr/bin/env python3
"""Derive the runtime-test server command and probe from the POST-RENDERED manifest (args are never re-typed). Usage: gen RENDERED.yaml INPUTS_DIR"""
import shlex,sys,yaml
docs=[d for d in yaml.safe_load_all(open(sys.argv[1])) if d];I=sys.argv[2]
r=[d for d in docs if d['kind']=='Deployment' and d['metadata'].get('labels',{}).get('app.kubernetes.io/component')=='redis'][0]['spec']['template']['spec']['containers'][0]
sub=lambda s:s.replace('/app/config/redis-tls','/inputs/certs/redis-tls').replace('/app/config/redis-probe','/inputs/certs/probe').replace('/usr/lib/valkey','/inputs/rootfs/usr/lib/valkey').replace('/usr/bin/','/inputs/rootfs/usr/bin/').replace('$(REDIS_PASSWORD)','"$TESTPW"')
args=[sub(a) for a in r['args']]
q=lambda a:'"$TESTPW"' if a=='"$TESTPW"' else shlex.quote(a)
open(I+'/start-server.sh','w').write('#!/bin/sh\nexec $VKLOAD /inputs/rootfs/usr/bin/valkey-server --dir /work '+' '.join(q(a) for a in args)+'\n')
open(I+'/probe.sh','w').write('#!/bin/sh\n'+sub(r['readinessProbe']['exec']['command'][2]).replace('/inputs/rootfs/usr/bin/valkey-cli','$VKLOAD /inputs/rootfs/usr/bin/valkey-cli')+'\n')
