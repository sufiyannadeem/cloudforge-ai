#!/usr/bin/env python3
"""Least-privilege audit of the rendered manifests (independent of upstream equivalence, which only proves we did not change upstream's privileges).
Fails on: any ClusterRole/ClusterRoleBinding; wildcard apiGroups/resources/verbs/resourceNames; escalate/bind/impersonate/approve/sign verbs; access to
secrets, RBAC objects, CRDs, namespaces, nodes, tokens outside the argocd namespace; Roles outside argocd or an explicitly enrolled tenant namespace; cluster Secret without namespaces restriction
or with clusterResources!=false; ServiceAccount token automount on the Valkey and secret-init pods is checked by manifest_audit.
Usage: rbac_audit.py MANIFESTS.yaml -> prints JSON {violations}; exit 1 if any."""
import json,sys,yaml
from pathlib import Path
from runpy import run_path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path
project_namespace=run_path(str(Path(__file__).resolve().parents[1]/"argocd/enrollment.py"))["project_namespace"]
DANGEROUS_VERBS={'escalate','bind','impersonate','approve','sign','*'}
SENSITIVE={'secrets','roles','rolebindings','clusterroles','clusterrolebindings','customresourcedefinitions','namespaces','nodes','serviceaccounts','serviceaccounts/token','networkpolicies','ingresses','tokenreviews','subjectaccessreviews','certificatesigningrequests','mutatingwebhookconfigurations','validatingwebhookconfigurations'}
def audit(docs):
    v=[]
    clusters=[d for d in docs if d['kind']=='Secret' and (d['metadata'].get('labels') or {}).get('argocd.argoproj.io/secret-type')=='cluster']
    allowed_ns={'argocd'}
    if len(clusters)>1:
        v.append('Expected a single aggregate in-cluster enrollment Secret')
    for secret in clusters:
        scopes=(secret.get('stringData') or {}).get('namespaces','').split(',')
        try:
            expected={project_namespace(ns.removeprefix('cf-')) for ns in scopes}
            if len(expected)!=len(scopes) or expected!=set(scopes):
                raise ValueError('Non-canonical enrollment')
            projects={d['metadata']['name'] for d in docs if d['kind']=='AppProject' and d['metadata']['name']!='default'}
            if projects!=expected:
                raise ValueError('The in-cluster namespaces and AppProjects differ')
            allowed_ns.update(expected)
        except (TypeError, ValueError):
            v.append('Invalid or incomplete cluster namespace enrollment')
    for d in docs:
        k,n,ns=d['kind'],d['metadata']['name'],d['metadata'].get('namespace') or 'argocd'
        if k in('ClusterRole','ClusterRoleBinding'):v.append(f'{k}/{n}: cluster-wide RBAC is not permitted');continue
        if k=='Role':
            if ns not in allowed_ns:v.append(f'Role/{n}: namespace {ns} not allowed')
            for r in d.get('rules') or []:
                res=set(r.get('resources') or []);vb=set(r.get('verbs') or [])
                if '*' in (r.get('apiGroups') or [])+list(res)+(r.get('resourceNames') or []) or '*' in vb:v.append(f'Role/{n}: wildcard')
                if vb&DANGEROUS_VERBS:v.append(f'Role/{n}: dangerous verb {sorted(vb&DANGEROUS_VERBS)}')
                if ns!='argocd' and res&SENSITIVE:v.append(f'Role/{n}: sensitive resource {sorted(res&SENSITIVE)} outside argocd')
                if res&{'roles','rolebindings','clusterroles','clusterrolebindings','customresourcedefinitions','nodes','namespaces'}:v.append(f'Role/{n}: privilege-escalation surface {sorted(res)}')
        if k=='RoleBinding':
            if ns not in allowed_ns:v.append(f'RoleBinding/{n}: namespace {ns} not allowed')
            if d['roleRef']['kind']!='Role':v.append(f'RoleBinding/{n}: must bind a namespaced Role')
            for s in d.get('subjects') or []:
                if s['kind']!='ServiceAccount' or s.get('namespace','argocd')!='argocd':v.append(f'RoleBinding/{n}: subject {s}')
        if k=='AppProject':
            spec=d.get('spec') or {}
            if n=='default':
                if spec!={'sourceRepos':[],'destinations':[],'clusterResourceWhitelist':[],
                          'namespaceResourceBlacklist':[{'group':'*','kind':'*'}]}:
                    v.append('Default AppProject must deny all deployment')
            elif (n not in allowed_ns or spec.get('destinations')!=[{'server':'https://kubernetes.default.svc','namespace':n}]
                  or spec.get('clusterResourceWhitelist')!=[] or not spec.get('sourceRepos')
                  or any('*' in repo for repo in spec['sourceRepos'])):
                v.append(f'AppProject/{n}: scope differs from namespace enrollment')
        if k=='Secret' and (d['metadata'].get('labels') or {}).get('argocd.argoproj.io/secret-type')=='cluster':
            sd=d.get('stringData') or {}
            if not sd.get('namespaces') or '*' in sd['namespaces'] or sd.get('clusterResources')!='false':v.append(f'Secret/{n}: cluster Secret must list namespaces and set clusterResources=false')
    return v
if __name__=='__main__':
    v=audit([d for d in yaml.safe_load_all(operator_path(sys.argv[1],must_exist=True).open()) if d]);print(json.dumps({'gate':'argocd_rbac_least_privilege','violations':v}));sys.exit(1 if v else 0)
