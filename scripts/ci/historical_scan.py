"""Read exact Git objects into inert regular files, then scan with trusted config.

Never checkout PR content, execute hooks, honor candidate export-ignore attributes,
follow candidate symlinks, load candidate ignore files or accept inline allow tags.
"""
import json
import hashlib
import os
from pathlib import Path,PurePosixPath
import re
import subprocess
import tempfile

SCANNER_SHA256="e18325d568268b6efb6cd0cc721f8bea5667f4cd1c8d03618ab61987f41269ad"
MAX_TREE=128*1024*1024
MAX_FILE=16*1024*1024


def git_env():
    env={k:v for k,v in os.environ.items() if not k.startswith(('GIT_','GITLEAKS_'))}
    env.update(GIT_NO_REPLACE_OBJECTS='1',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull)
    return env


def export_tree(repository,revision,destination):
    if not re.fullmatch('[a-f0-9]{40}',revision):raise ValueError('Exact tree SHA required')
    rows=subprocess.check_output(['git','-C',str(repository),'ls-tree','-rzl','--full-tree',revision],env=git_env(),timeout=30)
    records=[];total=0
    for row in rows.split(b'\0'):
        if not row:continue
        meta,name=row.split(b'\t',1);mode,kind,oid,size=meta.split();relative=name.decode('utf-8')
        path=PurePosixPath(relative)
        if path.is_absolute() or any(x in {'.','..','.git'} for x in path.parts) or '\\' in relative:
            raise ValueError('Unsafe tree path')
        if mode not in {b'100644',b'100755',b'120000'} or kind!=b'blob':raise ValueError('Unsupported tree entry/submodule')
        size=int(size);total+=size
        if not 0<=size<=MAX_FILE or total>MAX_TREE or len(records)>=10000:raise ValueError('Tree byte/file budget')
        records.append((relative,oid,size))
    result=subprocess.run(['git','-C',str(repository),'cat-file','--batch'],input=b''.join(oid+b'\n' for _,oid,_ in records),capture_output=True,check=True,env=git_env(),timeout=60)
    raw=result.stdout;offset=0
    for name,oid,size in records:
        end=raw.index(b'\n',offset);header=raw[offset:end].split()
        if header!=[oid,b'blob',str(size).encode()]:raise ValueError('Git blob identity mismatch')
        offset=end+1;content=raw[offset:offset+size];offset+=size
        if len(content)!=size or raw[offset:offset+1]!=b'\n':raise ValueError('Truncated blob stream')
        offset+=1;target=Path(destination)/name;target.parent.mkdir(parents=True,exist_ok=True)
        # Symlink blob bytes are scanned as data; they never become host symlinks.
        with target.open('xb') as output:output.write(content)
        target.chmod(0o600)
    if offset!=len(raw):raise ValueError('Unexpected Git blob data')
    return len(records)


def run_scans(repository,revision,config,scanner,out_dir,repository_name=None):
    if not re.fullmatch('[a-f0-9]{40}',revision):raise ValueError('Exact source SHA required')
    if repository_name is not None and (not isinstance(repository_name,str) or not re.fullmatch('[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repository_name)):raise ValueError('Enrolled GitHub repository name required')
    if hashlib.sha256(Path(scanner).read_bytes()).hexdigest()!=SCANNER_SHA256:
        raise ValueError('Untrusted scanner binary')
    version=subprocess.check_output([scanner,'version'],text=True,timeout=10).strip()
    if version!='8.24.3':raise ValueError('Checksum-enrolled Gitleaks 8.24.3 required')
    output=Path(out_dir);output.mkdir(parents=True,exist_ok=True);reports={}
    with tempfile.TemporaryDirectory(prefix='cloudforge-durable-scan-') as td:
        work=Path(td);tree=work/'tree';tree.mkdir();export_tree(repository,revision,tree)
        ignore=work/'empty-ignore';ignore.write_bytes(b'')
        # Git mode auto-loads source/.gitleaksignore despite the explicit ignore
        # path. An inert bare object mirror has no candidate working files.
        mirror=work/'history.git'
        if subprocess.check_output(['git','-C',str(repository),'rev-parse','--is-shallow-repository'],env=git_env(),text=True,timeout=10).strip()!='false':
            raise ValueError('Complete source history required')
        subprocess.run(['git','-c','core.hooksPath=/dev/null','init','--bare','-q',str(mirror)],env=git_env(),check=True,timeout=15,capture_output=True)
        subprocess.run(['git','-C',str(mirror),'-c','core.hooksPath=/dev/null','fetch','--no-tags','--no-write-fetch-head',str(Path(repository).resolve()),revision+':refs/heads/scanned'],env=git_env(),check=True,timeout=60,capture_output=True)
        subprocess.run(['git','-C',str(mirror),'symbolic-ref','HEAD','refs/heads/scanned'],env=git_env(),check=True,timeout=10,capture_output=True)
        if repository_name is not None:
            # Trusted identity supplies finding links; no fetch uses this URL.
            subprocess.run(['git','-C',str(mirror),'remote','add','origin','https://github.com/'+repository_name+'.git'],env=git_env(),check=True,timeout=10,capture_output=True)
        for name,source,flags in [('history',mirror,['--log-opts='+revision]),('current',tree,['--no-git'])]:
            report=work/(name+'.json')
            args=[scanner,'detect','--source',str(source),'--config',str(config),'--redact','--report-format','json',
                  '--report-path',str(report),'--no-banner','--ignore-gitleaks-allow','--gitleaks-ignore-path',str(ignore),*flags]
            env=git_env()
            p=subprocess.run(args,cwd=work,env=env,capture_output=True,timeout=120)
            if p.returncode not in (0,1) or not report.is_file():raise ValueError('Scanner error or absent '+name+' report')
            data=report.read_bytes()
            if len(data)>8*1024*1024:raise ValueError('Scanner report budget')
            findings=json.loads(data)
            if not isinstance(findings,list) or (p.returncode==0)!=(findings==[]):raise ValueError('Inconsistent scanner report/exit')
            path=output/('durable-'+name+'.redacted.json')
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as f:f.write(data)
            reports[name]=path
    return reports
