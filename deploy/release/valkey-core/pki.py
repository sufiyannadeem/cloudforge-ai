#!/usr/bin/env python3
"""Argo CD <-> Valkey mTLS PKI lifecycle (init / issue / renew / rotate-ca / finalize / revoke / status). Local openssl only.

Distinct identities (server, 3 clients, probe), each with its own fresh ECDSA P-256 key (0600). CA private keys are ENCRYPTED at rest
(AES-256, passphrase read from the 0600 file named by PKI_CA_PASSPHRASE_FILE; never argv/env value/stdout). State must be outside any git tree and 0700.
Valkey 9.0.8 has no CRL, so revocation = CA rotation, done fail-closed in two recoverable phases:
  rotate-ca  : STAGE a new CA generation + every identity; trust becomes old+new (atomic replace). Nothing destroyed. Roll workloads onto the new identities.
  finalize   : atomically publish NEW-only trust, reload trust in Valkey, CLIENT KILL all sessions, then PROVE an old-CA certificate is rejected.
               Any failure => FAIL CLOSED: the old (possibly compromised) CA is NEVER re-trusted; trust stays NEW-only, state=enforcement_failed, exit 1; `finalize` is retryable.
               Only after proof are old CA keys/identities destroyed and the generation committed.
  revoke ROLE: stage + finalize in one step (emergency)."""
import argparse,json,os,secrets,shutil,subprocess,sys,tempfile,time
from pathlib import Path
ROLES={'server':'argocd-redis','client-server':'argocd-redis-client-server','client-repo-server':'argocd-redis-client-repo-server','client-application-controller':'argocd-redis-client-application-controller','probe':'argocd-redis-probe'}
MAX_DAYS=90;CA_DAYS=365
def die(m):sys.stderr.write('pki FAIL: '+m+'\n');sys.exit(1)
def run(*a,**k):
    r=subprocess.run(list(a),capture_output=True,text=True,**k)
    if r.returncode:die(a[1]+' failed: '+r.stderr.strip()[:200])
    return r.stdout
def in_git_tree(p):
    p=Path(p).resolve()
    return any((d/'.git').exists() for d in [p,*p.parents])
def passfile():
    p=os.environ.get('PKI_CA_PASSPHRASE_FILE')
    if not p:die('PKI_CA_PASSPHRASE_FILE required (CA keys are encrypted at rest)')
    f=Path(p)
    if not f.is_file() or f.stat().st_mode&0o077:die('passphrase file must exist with mode 0600')
    if len(f.read_text().strip())<16:die('passphrase too short (>=16)')
    if in_git_tree(f):die('passphrase file must be outside any git tree')
    return str(f)
def check_state(state,create):
    s=Path(state).expanduser()
    if in_git_tree(s.parent if not s.exists() else s):die('state dir must be outside any git work tree (no private keys in the repository)')
    if not s.exists():
        if not create:die('state dir missing')
        s.mkdir(parents=True,mode=0o700)
    if s.stat().st_mode&0o077:die('state dir must be owner-only (0700)')
    return s
def atomic_write(path,data,mode=0o600):
    path=Path(path);fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.tmp-')
    try:
        os.write(fd,data if isinstance(data,bytes) else data.encode());os.fchmod(fd,mode);os.fsync(fd);os.close(fd);os.replace(tmp,path)
        dfd=os.open(path.parent,os.O_RDONLY);os.fsync(dfd);os.close(dfd)
    except BaseException:
        try:os.unlink(tmp)
        except OSError:pass
        raise
def write_state(s,st):atomic_write(s/'state.json',json.dumps(st,indent=1,sort_keys=True))
def read_state(s):
    if not (s/'state.json').exists():die('not initialised')
    return json.loads((s/'state.json').read_text())
def sans(role,ns,release):
    if role!='server':return None
    svc=f'{release}-redis';return [svc,f'{svc}.{ns}',f'{svc}.{ns}.svc',f'{svc}.{ns}.svc.cluster.local']
def genkey(path):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
    Path(path).write_text(run('openssl','genpkey','-algorithm','EC','-pkeyopt','ec_paramgen_curve:P-256'));os.chmod(path,0o600)
def new_ca(s,gen):
    d=s/'ca'/f'gen-{gen}';d.mkdir(parents=True,mode=0o700);pf=passfile()
    fd=os.open(d/'ca.key',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
    (d/'ca.key').write_text(run('openssl','genpkey','-algorithm','EC','-pkeyopt','ec_paramgen_curve:P-256','-aes-256-cbc','-pass','file:'+pf));os.chmod(d/'ca.key',0o600)
    run('openssl','req','-new','-x509','-key',str(d/'ca.key'),'-passin','file:'+pf,'-sha256','-days',str(CA_DAYS),'-subj',f'/CN=cloudforge-argocd-redis-ca-gen{gen}','-addext','basicConstraints=critical,CA:TRUE,pathlen:0','-addext','keyUsage=critical,keyCertSign,cRLSign','-out',str(d/'ca.crt'))
    if 'ENCRYPTED' not in (d/'ca.key').read_text():die('CA key not encrypted')
def issue(s,role,ns,release,days,gen=None):
    if role not in ROLES:die('unknown role')
    if not 1<=days<=MAX_DAYS:die(f'lifetime must be 1..{MAX_DAYS} days')
    st=read_state(s);gen=gen or st['generation'];ca=s/'ca'/f'gen-{gen}';pf=passfile()
    ver=time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())+'-'+secrets.token_hex(3)
    d=s/'identities'/role/ver;d.mkdir(parents=True,mode=0o700);genkey(d/'tls.key')
    names=sans(role,ns,release)
    ext=['basicConstraints=critical,CA:FALSE','keyUsage=critical,digitalSignature','subjectKeyIdentifier=hash','authorityKeyIdentifier=keyid']
    ext+=['extendedKeyUsage=serverAuth','subjectAltName='+','.join('DNS:'+n for n in names)] if role=='server' else ['extendedKeyUsage=clientAuth']
    (d/'ext').write_text('\n'.join(ext)+'\n')
    run('openssl','req','-new','-key',str(d/'tls.key'),'-subj','/CN='+(names[0] if names else ROLES[role]),'-out',str(d/'csr'))
    serial=secrets.randbits(127)|(1<<126)
    run('openssl','x509','-req','-in',str(d/'csr'),'-CA',str(ca/'ca.crt'),'-CAkey',str(ca/'ca.key'),'-passin','file:'+pf,'-set_serial',hex(serial),'-days',str(days),'-sha256','-extfile',str(d/'ext'),'-out',str(d/'tls.crt'))
    (d/'ca.crt').write_bytes((ca/'ca.crt').read_bytes())
    for f in('csr','ext'):(d/f).unlink()
    for f in d.iterdir():os.chmod(f,0o600)
    st=read_state(s);st['issued'].setdefault(role,[]).append({'version':ver,'serial':hex(serial),'generation':gen,'not_after_days':days,'issued_at':int(time.time())});write_state(s,st);return d
def current(st,role,gen=None):
    l=[e for e in st['issued'].get(role,[]) if e['generation']==(gen or st['generation'])];return l[-1] if l else None
def identity_dir(s,role,entry):
    """Only issuer-generated identity directories are addressable; state-file values never form argv or rmtree paths unvalidated."""
    import re
    version=entry.get('version') if isinstance(entry,dict) else None
    if role not in ROLES or type(version) is not str or not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}',version):
        die('invalid identity version in state')
    root = Path(s).resolve(strict=True)
    target = root/'identities'/role/version
    if target.resolve() != target:
        die('identity path contains a symbolic link')
    if not target.is_relative_to(root):
        die('identity path escapes private state')
    return target
def verify(s,gen=None,roles=None):
    st=read_state(s);pubs={};serials=set();bad=[]
    for role in (roles or ROLES):
        cur=current(st,role,gen)
        if not cur:bad.append(role+': no identity');continue
        d=identity_dir(s,role,cur)
        if subprocess.run(['openssl','verify','-CAfile',str(d/'ca.crt'),str(d/'tls.crt')],capture_output=True).returncode:bad.append(role+': chain')
        pub=run('openssl','pkey','-in',str(d/'tls.key'),'-pubout')
        if pub in pubs:bad.append(role+': key reuse')
        pubs[pub]=role
        if cur['serial'] in serials:bad.append(role+': serial reuse')
        serials.add(cur['serial'])
        if oct(os.stat(d/'tls.key').st_mode&0o777)!='0o600':bad.append(role+': key mode')
    return bad
def stage(s,ns,release,days):
    st=read_state(s)
    if st.get('pending'):die('a rotation is already pending; run finalize')
    to=st['generation']+1
    try:
        new_ca(s,to)
        for r in ROLES:issue(s,r,ns,release,days,gen=to)
        bad=verify(s,to)
        if bad:die('; '.join(bad))
    except SystemExit:
        shutil.rmtree(s/'ca'/f'gen-{to}',ignore_errors=True)   # staging failed: discard, current generation untouched
        st=read_state(s)
        for r in ROLES:
            for e in [e for e in st['issued'].get(r,[]) if e['generation']==to]:shutil.rmtree(identity_dir(s,r,e),ignore_errors=True)
            st['issued'][r]=[e for e in st['issued'].get(r,[]) if e['generation']!=to]
        write_state(s,st);raise
    st=read_state(s);st['pending']={'from':st['generation'],'to':to,'phase':'staged'}
    tr=s/'trust';tr.mkdir(mode=0o700,exist_ok=True)
    atomic_write(tr/'ca.crt',(s/'ca'/f'gen-{st["generation"]}'/'ca.crt').read_bytes()+(s/'ca'/f'gen-{to}'/'ca.crt').read_bytes(),0o644)   # transition: old+new
    write_state(s,st)
def validated_endpoint(o):
    import ipaddress
    import re

    host = o.host
    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.split('.')
        if len(host) > 253 or not all(
            re.fullmatch(
                r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',
                label
            ) for label in labels
        ):
            raise ValueError('Invalid Valkey hostname')

    if type(o.port) is not int or not 1 <= o.port <= 65535:
        raise ValueError('Invalid Valkey port')

    if o.server_ca_path not in {
        '/app/config/redis-tls/ca.crt',
        '/trust/ca.crt',
    }:
        raise ValueError('Unapproved server CA path')

    return host, str(o.port)


def trusted_cli_file(value):
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Absolute trusted file required")

    if path.resolve(strict=True) != path:
        raise ValueError("Symlinked CLI input denied")

    info = path.stat()
    if not path.is_file() or info.st_nlink != 1:
        raise ValueError("Regular single-link file required")
    if info.st_uid not in (0, os.getuid()):
        raise ValueError("Untrusted file owner")
    if info.st_mode & 0o022:
        raise ValueError("Writable executable or TLS input denied")

    for parent in path.parents:
        info = parent.stat()
        if info.st_uid not in (0, os.getuid()):
            raise ValueError("Untrusted ancestor owner")
        if info.st_mode & 0o022:
            if not (info.st_mode & 0o1000 and info.st_uid == 0):
                raise ValueError("Writable ancestor denied")

    return path


def cli_base(o,cacert,cert,key,*,test_cli=None):
    host, port = validated_endpoint(o)

    if test_cli is None:
        located = shutil.which(
            'valkey-cli',
            path='/usr/local/bin:/usr/bin:/bin'
        )
        if not located:
            raise ValueError('Valkey CLI unavailable')
        executable = Path(located)
        if executable.stat().st_uid != 0:
            raise ValueError('System Valkey executable must be root-owned')
    else:
        executable = Path(test_cli)
        if not executable.is_absolute():
            raise ValueError('Explicit executable must be absolute')

    executable = trusted_cli_file(executable)
    if not os.access(executable, os.X_OK):
        raise ValueError('Invalid Valkey executable')
    if executable.stat().st_mode & 0o022:
        raise ValueError('Writable executable denied')

    paths = []
    for value in (cacert, cert, key):
        path = trusted_cli_file(value)
        paths.append(str(path))

    return [
        str(executable), '--tls',
        '--cacert', paths[0],
        '--cert', paths[1],
        '--key', paths[2],
        '-h', host, '-p', port
    ]
def enforce(s,st,o,*,test_cli=None):
    """Reload trust, terminate every session, then PROVE an old-CA certificate is rejected. Raises RuntimeError on any failure."""
    frm,to=st['pending']['from'],st['pending']['to'];newtrust=s/'trust'/'ca.crt'
    admin=identity_dir(s,'probe',current(st,'probe',to))
    base=cli_base(o,newtrust,admin/'tls.crt',admin/'tls.key',test_cli=test_cli)
    for cmd in(['CONFIG','SET','tls-ca-cert-file',o.server_ca_path],['CLIENT','KILL','TYPE','normal'],['CLIENT','KILL','TYPE','pubsub']):
        r=subprocess.run(base+cmd,capture_output=True,text=True,timeout=30)
        if r.returncode:raise RuntimeError(' '.join(cmd[:3])+' failed')
    old=identity_dir(s,'client-server',current(st,'client-server',frm))
    r=subprocess.run(cli_base(o,newtrust,old/'tls.crt',old/'tls.key',test_cli=test_cli)+['PING'],capture_output=True,text=True,timeout=30)
    if r.returncode == 0 or 'PONG' in r.stdout:
        raise RuntimeError('old-CA certificate still accepted')

    # An unrelated transport failure (e.g., connection refused or timeout) is not
    # evidence that the server rejected the retired certificate. Over TLS 1.3,
    # OpenSSL/Valkey 9 validates the client cert post-handshake and closes/resets
    # the connection cleanly once the server rejects the old-CA certificate.
    diagnostic = r.stderr.lower()
    rejection_markers = (
        'alert unknown ca',
        'alert bad certificate',
        'alert certificate revoked',
        'error: server closed the connection',
        'error: connection reset by peer',
    )
    if not any(marker in diagnostic for marker in rejection_markers):
        raise RuntimeError('old-CA rejection could not be established')
    r=subprocess.run(base+['PING'],capture_output=True,text=True,timeout=30)
    if r.returncode or 'PONG' not in r.stdout:raise RuntimeError('new identity rejected')
def finalize(s,o,*,test_cli=None):
    st=read_state(s);p=st.get('pending')
    if not p:die('no pending rotation')
    frm,to=p['from'],p['to'];tr=s/'trust'
    atomic_write(tr/'ca.crt',(s/'ca'/f'gen-{to}'/'ca.crt').read_bytes(),0o644)   # atomic: readers see old+new or new, never a partial file
    try:enforce(s,st,o,test_cli=test_cli)
    except Exception as e:
        atomic_write(tr/'ca.crt',(s/'ca'/f'gen-{to}'/'ca.crt').read_bytes(),0o644);st['pending']['phase']='enforcement_failed';write_state(s,st)   # re-assert NEW-only; never restore old trust
        die('enforcement failed ('+str(e)+'); old CA remains UNTRUSTED (new-only trust kept), rerun finalize')
    shutil.rmtree(s/'ca'/f'gen-{frm}')
    for r in ROLES:
        for e in [e for e in st['issued'].get(r,[]) if e['generation']!=to]:shutil.rmtree(identity_dir(s,r,e),ignore_errors=True)
        st['issued'][r]=[e for e in st['issued'].get(r,[]) if e['generation']==to]
    st['generation']=to;st.pop('pending');write_state(s,st)
def main(*,test_cli=None):
    # Restrict permissions for all newly created PKI files
    # and intermediate directories.
    os.umask(0o077)
    p=argparse.ArgumentParser();p.add_argument('state');p.add_argument('cmd',choices=['init','issue','renew','rotate-ca','finalize','revoke','status']);p.add_argument('role',nargs='?')
    p.add_argument('--namespace',default='argocd');p.add_argument('--release',default='argocd');p.add_argument('--days',type=int,default=30)
    p.add_argument('--host',default='127.0.0.1');p.add_argument('--port',type=int,default=6380);p.add_argument('--server-ca-path',default='/app/config/redis-tls/ca.crt');o=p.parse_args()
    s=check_state(o.state,o.cmd=='init')
    if o.cmd=='init':
        if (s/'state.json').exists():die('already initialised')
        new_ca(s,1);write_state(s,{'generation':1,'issued':{}});tr=s/'trust';tr.mkdir(mode=0o700);atomic_write(tr/'ca.crt',(s/'ca/gen-1/ca.crt').read_bytes(),0o644);print('initialised');return
    if o.cmd in('issue','renew'):
        if not o.role:die('role required')
        st=read_state(s)
        if st.get('pending'):die('rotation pending; finalize first')
        print(issue(s,o.role,o.namespace,o.release,o.days));bad=verify(s,roles=[o.role])
        if bad:die('; '.join(bad))
        return
    elif o.cmd=='rotate-ca':stage(s,o.namespace,o.release,o.days);print('staged generation',read_state(s)['pending']['to'],'(trust=old+new); roll workloads, then finalize')
    elif o.cmd=='finalize':finalize(s,o,test_cli=test_cli);print('finalized generation',read_state(s)['generation'])
    elif o.cmd=='revoke':
        if o.role not in ROLES:die('valid role required')
        if not read_state(s).get('pending'):stage(s,o.namespace,o.release,o.days)
        finalize(s,o,test_cli=test_cli);print('revoked',o.role,'-> generation',read_state(s)['generation'])
    bad=verify(s) if not read_state(s).get('pending') else []
    if bad:die('; '.join(bad))
if __name__=='__main__':main()
