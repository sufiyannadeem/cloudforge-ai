import asyncio
import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import runpy
import ssl
import subprocess
import sys
import time
import pytest

ROOT=Path(__file__).resolve().parents[1]
RUNTIME=ROOT/'services/security-runtime'
sys.path.insert(0,str(RUNTIME))
import connect_proxy as proxy
import workload_tls as tls
import approval_service as approval


def policy():
    return proxy.Policy({'version':1,'principals':{'node-containerd':{'credential_sha256':hashlib.sha256(b'x'*40).hexdigest(),'destinations':{'registry.example':['192.0.2.0/24']}}}})


def test_proxy_credentials_and_no_wildcard():
    p=policy()
    assert p.authenticate('Basic '+base64.b64encode(b'node-containerd:'+b'x'*40).decode())=='node-containerd'
    for value in ['','Bearer credential','Basic '+base64.b64encode(b'node-containerd:wrong').decode()]:
        with pytest.raises(ValueError):p.authenticate(value)
    for name in ['*.example','127.0.0.1','registry.example.','Registry.example','a..b','host/path','host@evil']:
        with pytest.raises(ValueError):proxy.host_name(name)
    with pytest.raises(ValueError):proxy.Policy({'version':1,'principals':{}})


def test_dns_rebinding_and_exact_host_port(monkeypatch):
    async def run():
        p=policy();loop=asyncio.get_running_loop()
        async def answers(*args,**kwargs):return [(2,1,6,'',('192.0.2.12',443))]
        monkeypatch.setattr(loop,'getaddrinfo',answers)
        assert await p.resolve('node-containerd','registry.example',443)=='192.0.2.12'
        for host,port in [('evil.example',443),('registry.example',80)]:
            with pytest.raises(ValueError):await p.resolve('node-containerd',host,port)
        for bad in ['127.0.0.1','169.254.169.254','10.2.3.4','::ffff:192.0.2.12']:
            async def rebound(*args,bad=bad,**kwargs):return [(2,1,6,'',('192.0.2.12',443)),(2,1,6,'',(bad,443))]
            monkeypatch.setattr(loop,'getaddrinfo',rebound)
            with pytest.raises(ValueError):await p.resolve('node-containerd','registry.example',443)
    asyncio.run(run())


class Witness:
    def __init__(self):self.head=(0,'0'*64)
    def read(self):return self.head
    def compare_and_swap(self,previous,new):
        if previous!=self.head:raise ValueError('conflict')
        self.head=new


def test_journal_rollback_tamper_and_replayed_intent(tmp_path):
    w=Witness();db=tmp_path/'journal.db';j=approval.WitnessedJournal(db,w)
    j.append({'kind':'approval-intent','approval':'approval-12345678'})
    with pytest.raises(ValueError):j.append({'kind':'approval-intent','approval':'approval-12345678'})
    backup=tmp_path/'old.db'
    import sqlite3
    with sqlite3.connect(db) as source,sqlite3.connect(backup) as dest:source.backup(dest)
    j.append({'kind':'execution-receipt','result':'denied'})
    # A restored database cannot reset the independently witnessed head.
    old=approval.WitnessedJournal(backup,w)
    with pytest.raises(ValueError):old.append({'kind':'anything'})
    with sqlite3.connect(db) as connection:connection.execute("UPDATE events SET body=? WHERE sequence=1",(b'{}',))
    with pytest.raises(ValueError):j.append({'kind':'anything'})


def test_gate_failure_before_cryptographic_or_ledger_actions():
    e=dict(repository='owner/repo',workflow='release.yml',source='a'*40,run_id=1,run_attempt=1,artifact_sha256='b'*64,scope_sha256='c'*64)
    gate={**e,'issued_at':int(time.time())-1,'expires_at':int(time.time())+100,'gates':{'history':'success'}}
    v=approval.GateVerifier({'required_gates':sorted(approval.MANDATORY_GATES),'gate_signer_identity':'pinned'})
    with pytest.raises(ValueError):v.verify(gate,b'',e)
    gate['gates']={name:'success' for name in approval.MANDATORY_GATES};gate['gates']['full-history-gitleaks']='skipped'
    with pytest.raises(ValueError):v.verify(gate,b'',e)


def test_review_contracts_fail_closed(tmp_path):
    argo=runpy.run_path(str(ROOT/'scripts/prepare-argocd-security.py'))
    config=json.loads((ROOT/'deploy/portfolio/argocd-acquisition.REVIEW-ONLY.json').read_bytes())
    with pytest.raises(ValueError):argo['validate'](config,tmp_path)
    node=runpy.run_path(str(ROOT/'scripts/prepare-node-connectivity.py'))
    with pytest.raises(ValueError):node['prepare']({},tmp_path/'node')


def test_tls_transform_preserves_authorization_and_peer_edges():
    base=runpy.run_path(str(ROOT/'tests/test_portfolio_profile.py'))
    docs=base['base']['renderer'].render(base['portfolio_config']())
    m=runpy.run_path(str(ROOT/'scripts/integrate-workload-tls.py'))
    config={'namespace':'cloudforge','image':'ghcr.io/sufiyannadeem/cloudforge-ai/security-runtime@sha256:'+'a'*64,'certificate_secrets':{n:n+'-tls' for n in m['PORTS']}}
    transformed=m['integrate'](docs,config)
    for d in transformed:
        if d['kind']=='Deployment' and d['metadata']['name'] in m['PORTS']:
            pod=d['spec']['template']['spec'];assert any(c['name']=='workload-tls' for c in pod['containers'])
            app=pod['containers'][0];env={e['name']:e for e in app['env']}
            assert env['CLOUDFORGE_INTERNAL_TLS']['value']=='required'
            assert pod['serviceAccountName'] # Existing per-service identity unchanged.
        if d['kind']=='Service' and d['metadata']['name'] in m['PORTS'] and d['metadata']['name']!='frontend':
            assert all(p['port']==p['targetPort']==8443 for p in d['spec']['ports'])
    assert len([d for d in transformed if d['kind']=='ConfigMap' and d['metadata']['name'].endswith('-tls-runtime')])==6


@pytest.fixture
def certificates(tmp_path):
    def run(*args):subprocess.run(['openssl',*args],check=True,capture_output=True)
    run('req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(tmp_path/'ca.key'),'-out',str(tmp_path/'ca.crt'),'-days','1','-subj','/CN=fixture-ca')
    def issue(name,identity,days='1'):
        folder=tmp_path/name;folder.mkdir()
        run('req','-newkey','rsa:2048','-nodes','-keyout',str(folder/'tls.key'),'-out',str(folder/'request'),'-subj','/CN=fixture')
        (folder/'ext').write_text('subjectAltName=DNS:'+identity+'\nextendedKeyUsage=serverAuth,clientAuth\n')
        run('x509','-req','-in',str(folder/'request'),'-CA',str(tmp_path/'ca.crt'),'-CAkey',str(tmp_path/'ca.key'),'-CAcreateserial','-out',str(folder/'tls.crt'),'-days',days,'-extfile',str(folder/'ext'))
        (folder/'ca.crt').write_bytes((tmp_path/'ca.crt').read_bytes())
        return folder
    return issue


def test_real_mtls_wrong_name_missing_client_rotation_fail_closed(tmp_path,certificates):
    server_dir=certificates('server','server.test');client_dir=certificates('client','client.test');wrong_dir=certificates('wrong','wrong.test')
    async def run():
        async def handle(reader,writer):
            try:
                tls.peer_identity(writer.get_extra_info('peercert'),{'client.test'})
                writer.write(b'accepted');await writer.drain()
            except ValueError:pass
            writer.close()
        link=tmp_path/'current';link.symlink_to(server_dir)
        creds=tls.Credentials(link)
        bridge=tls.Bridge(creds,{'client.test'},1234)
        server=await asyncio.start_server(handle,'127.0.0.1',0,ssl=bridge.server_context())
        port=server.sockets[0].getsockname()[1]
        async def call(directory,identity):
            reader,writer=await asyncio.open_connection('127.0.0.1',port,ssl=tls.Credentials(directory).context(),server_hostname=identity)
            data=await reader.read();writer.close();await writer.wait_closed();return data
        try:
            assert await call(client_dir,'server.test')==b'accepted'
            with pytest.raises(ssl.SSLError):await call(client_dir,'wrong.test')
            assert await call(wrong_dir,'server.test')==b''
            context=ssl.create_default_context(cafile=str(server_dir/'ca.crt'))
            try:
                reader,writer=await asyncio.open_connection('127.0.0.1',port,ssl=context,server_hostname='server.test')
                try:assert await reader.read()==b'' # TLS1.3 may finish client-side before rejection arrives.
                finally:writer.close()
            except (ssl.SSLError,ConnectionError):pass
            # Atomic valid replacement is picked up by the next handshake.
            new_dir=certificates('replacement','replacement.test');replacement=tmp_path/'next';replacement.symlink_to(new_dir);replacement.replace(link)
            assert await call(client_dir,'replacement.test')==b'accepted'
            with pytest.raises(ssl.SSLError):await call(client_dir,'server.test')
            expired=certificates('expired','replacement.test',days='-1')
            replacement=tmp_path/'expired-next';replacement.symlink_to(expired);replacement.replace(link)
            with pytest.raises(ssl.SSLError):await call(client_dir,'replacement.test')
            replacement=tmp_path/'valid-next';replacement.symlink_to(new_dir);replacement.replace(link)
            (new_dir/'tls.key').write_text('corrupt')
            with pytest.raises((ssl.SSLError,ConnectionError)):await call(client_dir,'replacement.test')
        finally:server.close();await server.wait_closed()
    asyncio.run(run())


def test_real_https_connect_does_not_forward_credentials(tmp_path,certificates,monkeypatch):
    directory=certificates('proxy','proxy.test')
    async def run():
        captured=[];audits=[]
        async def echo(reader,writer):
            captured.append(await reader.read(1024));writer.write(b'opaque-response');await writer.drain();writer.close()
        upstream=await asyncio.start_server(echo,'127.0.0.1',0)
        upstream_port=upstream.sockets[0].getsockname()[1]
        original=asyncio.open_connection
        async def dial(host,port,**kwargs):
            if host=='192.0.2.12' and port==443:return await original('127.0.0.1',upstream_port)
            return await original(host,port,**kwargs)
        monkeypatch.setattr(asyncio,'open_connection',dial)
        loop=asyncio.get_running_loop()
        async def resolve(*args,**kwargs):return [(2,1,6,'',('192.0.2.12',443))]
        monkeypatch.setattr(loop,'getaddrinfo',resolve)
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(str(directory/'tls.crt'),str(directory/'tls.key'))
        server=await asyncio.start_server(proxy.ConnectProxy(policy(),audits.append).handle,'127.0.0.1',0,ssl=context,limit=8192)
        client_context=ssl.create_default_context(cafile=str(directory/'ca.crt'))
        port=server.sockets[0].getsockname()[1]
        try:
            for authority,credential,expected in [('registry.example',b'node-containerd:'+b'x'*40,b'200'),('evil.example',b'node-containerd:'+b'x'*40,b'403'),('registry.example',b'node-containerd:wrong',b'403')]:
                reader,writer=await original('127.0.0.1',port,ssl=client_context,server_hostname='proxy.test')
                writer.write(b'CONNECT '+authority.encode()+b':443 HTTP/1.1\r\nHost: '+authority.encode()+b':443\r\nProxy-Authorization: Basic '+base64.b64encode(credential)+b'\r\n\r\n');await writer.drain()
                header=await reader.readuntil(b'\r\n\r\n');assert expected in header.split(b'\r\n')[0]
                if expected==b'200':
                    writer.write(b'opaque-client-tls');await writer.drain();assert await reader.read(1024)==b'opaque-response'
                writer.close();await writer.wait_closed()
            assert captured==[b'opaque-client-tls']
            assert all(set(a)=={'principal','outcome','duration_ms'} for a in audits)
            assert 'xxxxxxxx' not in json.dumps(audits)
        finally:
            server.close();upstream.close();await server.wait_closed();await upstream.wait_closed()
    asyncio.run(run())


def test_mandatory_gate_inventory_cannot_be_reduced():
    with pytest.raises(ValueError):approval.GateVerifier({'required_gates':['unit-test']})


def test_registry_publisher_protected_verifier_and_upload_origin(tmp_path):
    m=runpy.run_path(str(ROOT/'scripts/durable-release.py'))
    layout=m['Layout'](tmp_path/'layout')
    binding=dict(repository='owner/repo',source='a'*40,workflow='release.yml',run_id=1,run_attempt=1,signer='synthetic')
    descriptor=layout.package(binding,{k:b'fixture' for k in m['KINDS']})
    publisher=m['RegistryPublisher']('https://registry.example','owner/repo',token='synthetic-not-issued')
    for url in ['https://evil.example/v2/owner/repo/blobs/uploads/x','/v2/other/repo/blobs/uploads/x']:
        with pytest.raises(ValueError):publisher.request('PUT',url)
    calls=[]
    def request(method,path,data=b'',content_type=None):
        calls.append((method,path))
        return (202,{'Location':'/v2/owner/repo/blobs/uploads/fixture'},b'') if method=='POST' else (201,{},b'')
    publisher.request=request;publisher.fetch=lambda d,manifest=False:layout.get(d)
    def deny(*args):raise ValueError('No protected authority')
    with pytest.raises(ValueError):publisher.publish(descriptor,layout,{},deny)
    assert not calls
    expected={'manifest':descriptor['digest']}
    def verify(invocation,identity):
        if invocation!=expected or identity!=descriptor['digest']:raise ValueError('binding')
    assert publisher.publish(descriptor,layout,expected,verify)==descriptor
    assert calls[-1]==('PUT','/v2/owner/repo/manifests/'+descriptor['digest'])


def test_gate_claims_need_actual_cosign_verification(monkeypatch):
    e=dict(repository='owner/repo',workflow='release.yml',source='a'*40,run_id=1,run_attempt=1,artifact_sha256='b'*64,scope_sha256='c'*64)
    statement={**e,'issued_at':int(time.time())-1,'expires_at':int(time.time())+100,'gates':{n:'success' for n in approval.MANDATORY_GATES}}
    verifier=approval.GateVerifier({'required_gates':sorted(approval.MANDATORY_GATES),'gate_signer_identity':'https://github.com/owner/repo/.github/workflows/release.yml@refs/heads/main'})
    commands=[]
    class Result:returncode=1
    def reject(command,**options):commands.append(command);return Result()
    monkeypatch.setattr(approval.subprocess,'run',reject)
    with pytest.raises(ValueError):verifier.verify(statement,b'forged',e)
    assert '--certificate-github-workflow-sha' in commands[0]
    assert not any('insecure' in flag or 'ignore' in flag for flag in commands[0])


def test_proxy_render_has_exact_cni_ranges_and_no_ambient_credentials():
    render=runpy.run_path(str(ROOT/'scripts/render-connect-proxy.py'))['render']
    c=dict(image='ghcr.io/sufiyannadeem/cloudforge-ai/security-runtime@sha256:'+'a'*64,policy_secret='proxy-policy',tls_secret='proxy-server',client_apps=['finops-service','infrastructure-service'],node_cidrs=['10.40.1.0/24'],destination_cidrs=['192.0.2.0/24'])
    docs=render(c);deployment=next(d for d in docs if d['kind']=='Deployment')
    pod=deployment['spec']['template']['spec'];assert pod['automountServiceAccountToken'] is False
    assert not pod.get('hostNetwork') and not pod['containers'][0].get('env')
    with pytest.raises(ValueError):render({**c,'destination_cidrs':['0.0.0.0/0']})
    with pytest.raises(ValueError):render({**c,'destination_cidrs':['169.254.169.254/32']})


def test_witnessed_revocation_cannot_be_erased_by_ledger_restore(tmp_path):
    journal=approval.WitnessedJournal(tmp_path/'audit.db',Witness())
    class Controller:
        def revoke(self,identity):self.revoked=identity
    controller=Controller()
    boundary=approval.Boundary(controller,journal,None,{'operator_peer_names':['operator.test']},{})
    with pytest.raises(ValueError):boundary.revoke('requester.test',{'approval_id':'approval-12345678'})
    boundary.revoke('operator.test',{'approval_id':'approval-12345678'})
    assert controller.revoked=='approval-12345678'
    with pytest.raises(ValueError):journal.append({'kind':'approval-intent','approval':'approval-12345678'})


def test_keyless_restore_requires_existing_contract_and_image_verifiers(tmp_path,monkeypatch):
    m=runpy.run_path(str(ROOT/'scripts/durable-release.py'))
    layout=m['Layout'](tmp_path/'store');expected=dict(repository='owner/repo',source='a'*40,workflow='release.yml',run_id=9,run_attempt=2,signer='keyless')
    descriptor=layout.package(expected,{k:b'fixture' for k in m['KINDS']})
    original=runpy.run_path;calls=[]
    def verify_contract(*args):calls.append('contract');return {'run_id':'9','run_attempt':'2'}
    def verify_manifest(*args):calls.append('images')
    def load(path,*args,**kwargs):
        if str(path).endswith('/release-images.py'):return {'verify_contract':verify_contract,'verify_manifest':verify_manifest}
        return original(path,*args,**kwargs)
    monkeypatch.setattr(runpy,'run_path',load)
    assert m['restore_keyless_contract'](layout,descriptor,expected,'b'*64,'owner/repo','a'*40,tmp_path/'restore')==descriptor['digest']
    assert calls==['contract','images']


def test_bounded_proxy_listener_rejects_unauthorized_destination(certificates,capsys):
    import socket
    directory=certificates('listener','proxy.test')
    async def run():
        reserved=socket.socket();reserved.bind(('127.0.0.1',0));port=reserved.getsockname()[1];reserved.close()
        task=asyncio.create_task(proxy.serve({'version':1,'principals':policy().principals},str(directory/'tls.crt'),str(directory/'tls.key'),'127.0.0.1',port))
        await asyncio.sleep(0)
        context=ssl.create_default_context(cafile=str(directory/'ca.crt'))
        try:
            reader,writer=await asyncio.open_connection('127.0.0.1',port,ssl=context,server_hostname='proxy.test')
            credential=base64.b64encode(b'node-containerd:'+b'x'*40)
            writer.write(b'CONNECT evil.example:443 HTTP/1.1\r\nHost: evil.example:443\r\nProxy-Authorization: Basic '+credential+b'\r\n\r\n');await writer.drain()
            assert b'403' in await reader.readuntil(b'\r\n\r\n')
            writer.close();await writer.wait_closed()
        finally:
            task.cancel();await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())
    output=capsys.readouterr().out
    assert 'xxxxxxxx' not in output and 'evil.example' not in output


def test_actual_approval_https_boundary_requires_enrolled_mtls_peer(certificates):
    import threading
    server_dir=certificates('approval-server','approval.test');client_dir=certificates('approval-client','client.test');wrong_dir=certificates('approval-wrong','wrong.test')
    class Boundary:
        policy={'submitter_peer_names':['client.test'],'operator_peer_names':['operator.test']}
        calls=[]
        def submit(self,peer,request):self.calls.append(peer);raise ValueError('Missing real gate evidence')
    boundary=Boundary();server=approval.Server(('127.0.0.1',0),boundary,tls.Credentials(server_dir).context(server=True))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    async def run():
        for directory in [client_dir,wrong_dir]:
            reader,writer=await asyncio.open_connection('127.0.0.1',server.server_address[1],ssl=tls.Credentials(directory).context(),server_hostname='approval.test')
            writer.write(b'POST /v1/approval-reservations HTTP/1.1\r\nHost: approval.test\r\nContent-Length: 2\r\n\r\n{}');await writer.drain()
            response=await reader.read();assert b'403' in response and b'"execution":"denied"' in response
            writer.close();await writer.wait_closed()
    try:
        asyncio.run(run());assert boundary.calls==['client.test']
    finally:server.shutdown();server.server_close();thread.join(timeout=3)


def test_oci_manifest_inventory_and_publication_paths_fail_closed():
    m=runpy.run_path(str(ROOT/'scripts/durable-release.py'))
    for value in [{},{'schemaVersion':2,'mediaType':m['MEDIA'],'config':{},'layers':[{}]*100}]:
        with pytest.raises(ValueError):m['manifest_document'](json.dumps(value).encode())
    publisher=m['RegistryPublisher']('https://registry.example','owner/repo',token='synthetic-not-issued')
    for method,path in [('DELETE','/v2/owner/repo/manifests/sha256:'+'a'*64),('PUT','/v2/owner/repo/../../other/repo/blobs/uploads/x'),('PUT','/v2/owner/repo/blobs/uploads/%2e%2e')]:
        with pytest.raises(ValueError):publisher.request(method,path)


def test_actual_workload_bridge_preserves_signed_request_bytes(certificates):
    server_dir=certificates('service-bridge','service.test');client_dir=certificates('caller-bridge','caller.test')
    async def run():
        received=[]
        async def backend(reader,writer):
            received.append(await reader.readuntil(b'\r\n\r\n'))
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok');await writer.drain();writer.close()
        native=await asyncio.start_server(backend,'127.0.0.1',0)
        server_bridge=tls.Bridge(tls.Credentials(server_dir),{'caller.test'},native.sockets[0].getsockname()[1])
        remote=await asyncio.start_server(server_bridge.incoming,'127.0.0.1',0,ssl=server_bridge.server_context())
        remote_port=remote.sockets[0].getsockname()[1]
        client_bridge=tls.Bridge(tls.Credentials(client_dir),set(),1234)
        async def connect(reader,writer):await client_bridge.outgoing(reader,writer,'127.0.0.1','service.test',remote_port)
        local=await asyncio.start_server(connect,'127.0.0.1',0)
        request=b'GET /projects?limit=1 HTTP/1.1\r\nHost: project-service\r\nX-CloudForge-Identity: synthetic-fixture-only\r\nConnection: close\r\n\r\n'
        try:
            reader,writer=await asyncio.open_connection('127.0.0.1',local.sockets[0].getsockname()[1]);writer.write(request);await writer.drain()
            response=await reader.read();assert b'200 OK' in response and response.endswith(b'ok')
            writer.close();await writer.wait_closed();assert received==[request]
        finally:
            for server in [local,remote,native]:server.close();await server.wait_closed()
    asyncio.run(run())


def test_approval_render_uses_private_ledger_and_separate_callers():
    render=runpy.run_path(str(ROOT/'scripts/render-approval-service.py'))['render']
    config=dict(image='ghcr.io/sufiyannadeem/cloudforge-ai/security-runtime@sha256:'+'a'*64,config_secret='controller-config',tls_secret='controller-tls',trust_configmap='combined-public-trust',proxy_secret='controller-proxy',storage_class='reviewed-encrypted-gp3',witness_cidrs=['10.50.1.2/32'],submitter_apps=['protected-runner'],operator_apps=['revocation-operator'])
    docs=render(config);stateful=next(d for d in docs if d['kind']=='StatefulSet')
    assert stateful['spec']['template']['spec']['automountServiceAccountToken'] is False
    assert stateful['spec']['volumeClaimTemplates'][0]['spec']['resources']['requests']['storage']=='5Gi'
    assert stateful['spec']['updateStrategy']['type']=='OnDelete'
    with pytest.raises(ValueError):render({**config,'operator_apps':['protected-runner']})
    with pytest.raises(ValueError):render({**config,'witness_cidrs':['0.0.0.0/0']})


def test_actual_signed_idp_enrollment_cannot_be_fabricated(tmp_path,certificates):
    reviewer=certificates('reviewer','reviewer.test');authority=reviewer.parent/'ca.key'
    public=tmp_path/'reviewer-public.pem';authority_public=tmp_path/'authority-public.pem'
    for private,output in [(reviewer/'tls.key',public),(authority,authority_public)]:
        subprocess.run(['openssl','pkey','-in',str(private),'-pubout','-out',str(output)],check=True,capture_output=True)
    now=int(time.time());policy={'identity_issuer':'https://idp.example','scope_sha256':'c'*64}
    enrollment=dict(issuer=policy['identity_issuer'],subject='synthetic-fixture-only',reviewer_id=2,public_key_sha256=hashlib.sha256(public.read_bytes()).hexdigest(),scope_sha256='c'*64,role='independent-reviewer',issued_at=now-1,expires_at=now+100,independence_checked=True)
    def sign(value):return subprocess.run(['openssl','dgst','-sha256','-sign',str(authority)],input=approval.canonical(value),capture_output=True,check=True).stdout
    assert approval.verify_enrollment(enrollment,sign(enrollment),authority_public,public,policy,now)==2
    for key,value in [('issuer','https://other.example'),('public_key_sha256','d'*64),('scope_sha256','d'*64),('independence_checked',False),('expires_at',now-1)]:
        changed={**enrollment,key:value}
        with pytest.raises(ValueError):approval.verify_enrollment(changed,sign(changed),authority_public,public,policy,now)
    with pytest.raises(ValueError):approval.verify_enrollment(enrollment,b'forged',authority_public,public,policy,now)


def test_independent_witness_store_atomic_monotonic_and_no_reset(tmp_path):
    import concurrent.futures
    import witness_service
    database=tmp_path/'independent-witness.db'
    with pytest.raises(ValueError):witness_service.Store(database,{'controller.test'})
    witness_service.Store.bootstrap(database);store=witness_service.Store(database,{'controller.test'})
    def reserve(_):
        try:store.compare_and_swap((0,'0'*64),(1,'a'*64));return True
        except ValueError:return False
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:assert sum(pool.map(reserve,range(16)))==1
    assert witness_service.Store(database,{'controller.test'}).read()==(1,'a'*64)
    with pytest.raises(ValueError):store.compare_and_swap((1,'a'*64),(0,'0'*64))
    with pytest.raises(FileExistsError):witness_service.Store.bootstrap(database)
