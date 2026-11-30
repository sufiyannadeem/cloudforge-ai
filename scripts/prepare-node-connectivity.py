#!/usr/bin/env python3
"""Prepare root-only containerd proxy drop-in locally. Never install/restart it.

Host SG/firewall, private API/STS/DNS endpoints and cold-pull redirect inventory
must be independently approved. Merely setting HTTPS_PROXY is NOT egress isolation.
"""
from pathlib import Path
import os,re
from urllib.parse import urlsplit


def prepare(config,output):
    required={'https_proxy','trust_bundle','private_bypass_hosts','proxy_policy_sha256','host_firewall_receipt_sha256'}
    if set(config)!=required:raise ValueError('Exact node connectivity bindings required')
    for key in ['proxy_policy_sha256','host_firewall_receipt_sha256']:
        if not isinstance(config[key],str) or not re.fullmatch('[0-9a-f]{64}',config[key]):raise ValueError('Independent endpoint/firewall evidence required')
    proxy=urlsplit(config['https_proxy'])
    if (proxy.scheme!='https' or not proxy.hostname or proxy.port!=8443 or not proxy.username or not proxy.password
            or len(proxy.password)<32 or proxy.path not in {'','/'} or proxy.query or proxy.fragment
            or any(c in config['https_proxy'] for c in ['\n','\r','"','\\','%'])):
        raise ValueError('Exact TLS proxy with isolated node credential required')
    hosts=config['private_bypass_hosts']
    if not isinstance(hosts,list) or not hosts or len(hosts)>32 or any(not re.fullmatch('[a-z0-9][a-z0-9.-]*[a-z0-9]',h) or '*' in h for h in hosts):raise ValueError('Exact private endpoint bypass only')
    if config['trust_bundle']!='/etc/cloudforge/combined-proxy-public-ca.pem':raise ValueError('Combined trust bundle required')
    output=Path(output)
    if output.exists():raise ValueError('New root-only output directory required')
    output.mkdir(mode=0o700,parents=True)
    env='HTTPS_PROXY='+config['https_proxy']+'\nHTTP_PROXY=\nALL_PROXY=\nNO_PROXY=localhost,127.0.0.1,'+','.join(hosts)+'\nSSL_CERT_FILE='+config['trust_bundle']+'\n'
    path=output/'node-proxy.env';path.write_text(env);path.chmod(0o600)
    (output/'containerd-proxy.conf').write_text('[Service]\nEnvironmentFile=/etc/cloudforge/node-proxy.env\n')
    (output/'INSTALL-BLOCKED.txt').write_text('Review-only. Verify host-level default-deny and exact private endpoint firewall; enroll combined trust; install root-only env/drop-in; test correct/wrong proxy credentials, DNS rebinding, missing ACLs, ECR/GHCR redirect hosts and containerd cold pulls. No installation or restart performed.\n')
    return output
