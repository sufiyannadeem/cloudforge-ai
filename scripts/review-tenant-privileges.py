#!/usr/bin/env python3
"""Produce a concrete exact-name RBAC candidate, never activate reduced privileges.

Pre-registration must pre-create active/preview Services and Deployment skeletons
under separate independent authorization. Existing dynamic lifecycle cannot use
this candidate until executor apply/recovery is migrated transactionally.
"""
import copy,re


def candidate(role_documents,approved_workload_names):
    if (not approved_workload_names or len(approved_workload_names)>4 or len(set(approved_workload_names))!=len(approved_workload_names)
            or any(not re.fullmatch('[a-z0-9][a-z0-9-]{0,48}',n) for n in approved_workload_names)):
        raise ValueError('Exact pre-registered workload names required')
    docs=copy.deepcopy(role_documents)
    for doc in docs:
        if doc.get('kind')!='Role' or doc['metadata']['name']!='cloudforge-deployer':continue
        for rule in doc['rules']:
            if rule['resources']==['services']:
                rule['resourceNames']=sorted(set(approved_workload_names)|{n+'-preview' for n in approved_workload_names})
                rule['verbs']=['get','patch']
            if rule['resources']==['deployments']:
                # list/watch cannot use unrestricted watches under exact-name RBAC;
                # a separate lifecycle watch change is required before activation.
                rule['resourceNames']=sorted(approved_workload_names);rule['verbs']=['get','patch']
    return {'status':'REVIEW_ONLY_INCOMPATIBLE_WITH_CURRENT_DYNAMIC_CREATE_PATH','activation_enabled':False,
            'requirements':['independent transactional pre-registration and recovery','executor migration preserving rolling/canary/bluegreen/promotion/rollback','live exact-name and admission negative proof'],
            'scanner_closure_claimed':False,'documents':docs}
