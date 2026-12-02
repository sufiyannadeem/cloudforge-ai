#!/usr/bin/env python3
"""Read-only main-source prerequisite for publishing; never issues release approval."""
import json
import os
import re
import subprocess


def validate(runs,checks,sha):
    for workflow in ('.github/workflows/ci.yml','.github/workflows/security.yml'):
        rows=[r for r in runs if r.get('head_sha')==sha and r.get('head_branch')=='main' and r.get('event')=='push' and r.get('path')==workflow]
        if not rows:raise ValueError('Missing exact-main verification: '+workflow)
        latest=max(rows,key=lambda r:(int(r['id']),int(r['run_attempt'])))
        if latest.get('status')!='completed' or latest.get('conclusion')!='success':raise ValueError('Latest main verification did not succeed: '+workflow)
    sonar=[c for c in checks if c.get('head_sha')==sha and c.get('name')=='SonarCloud Code Analysis' and c.get('app',{}).get('id')==12526]
    if not sonar:raise ValueError('Missing exact-source SonarCloud check')
    latest=max(sonar,key=lambda c:int(c['id']))
    if latest.get('status')!='completed' or latest.get('conclusion')!='success':raise ValueError('Latest SonarCloud check did not succeed')


def main():
    if os.getenv('GITHUB_ACTIONS')!='true' or os.getenv('GITHUB_EVENT_NAME')!='workflow_dispatch' or os.getenv('GITHUB_REF')!='refs/heads/main':
        raise ValueError('Protected manual main publication only')
    repo=os.environ['GITHUB_REPOSITORY'];sha=os.environ['GITHUB_SHA']
    if not re.fullmatch('[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo) or not re.fullmatch('[a-f0-9]{40}',sha):raise ValueError('Invalid source identity')
    def pages(path,key):
        items=[];total_bytes=0;sep='&' if '?' in path else '?'
        for page in range(1,21):
            raw=subprocess.check_output(['gh','api',f'{path}{sep}per_page=100&page={page}'],text=True,timeout=90)
            total_bytes+=len(raw.encode('utf-8'))
            if total_bytes>8*1024*1024:raise ValueError('Main evidence budget')
            payload=json.loads(raw)
            batch=payload.get(key)
            if not isinstance(batch,list):raise ValueError('Unexpected GitHub API payload')
            items.extend(batch)
            if len(batch)<100:break
        else:
            raise ValueError('Main evidence pagination budget')
        return items
    runs=pages(f'repos/{repo}/actions/runs?event=push&head_sha={sha}','workflow_runs')
    checks=pages(f'repos/{repo}/commits/{sha}/check-runs','check_runs')
    validate(runs,checks,sha)
    print('Exact-main CI, Security and SonarCloud passed; separate publication approval still required.')


if __name__=='__main__':main()
