#!/usr/bin/env python3
"""Acquire exactly one authorized Redis source archive; never unpack or execute it."""
import hashlib,json,os,shutil,signal,time,urllib.parse,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];D=ROOT/'deploy/readiness'
PIN='357ea5ae475beeb6a45492104c7ad6e105c1fff04f466f7e63877e1b2ef86a51'
H=lambda b:hashlib.sha256(b).hexdigest()
def need(ok,msg):
 if not ok:raise ValueError(msg)
def save(p,d):
 with p.open('x') as f:json.dump(d,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
def put(src,dst,pin=None):
 raw=src.read_bytes();need(pin is None or H(raw)==pin,'source pin mismatch')
 with dst.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 need(H(dst.read_bytes())==H(raw),'persistent copy hash mismatch');return H(raw)
planfile=D/'batch-11-9-redis-source-acquisition.PROPOSED.json';need(H(planfile.read_bytes())==PIN,'plan authorization mismatch');plan=json.loads(planfile.read_text())
parent=Path(plan['storage']['existing_private_parent']);need(parent.is_dir() and not parent.is_symlink() and parent.stat().st_uid==os.getuid() and parent.stat().st_mode&0o077==0,'private storage required');need(shutil.disk_usage(parent).free>1024**3,'insufficient disk')
os.umask(0o077);dest=parent/plan['storage']['new_child'];dest.mkdir(mode=0o700)
start=time.monotonic();received=0;attempts=0;redirects=[];status='STOPPED';error=None;apk_accepted=False
try:
 put(planfile,dest/'authorized-plan.json',PIN);put(Path(__file__),dest/Path(__file__).name)
 old=parent/'reacquisition-01/resume-01/apk02-continuation-01'
 verification=json.loads((old/'integrity-verification.json').read_text());need(H((old/'integrity-verification.json').read_bytes())=='61d1b753fa5e0ab281af02ce4a398784b9824024b594919ba26a3dc0f4e5074c','APK02 integrity receipt mismatch')
 need(H((old/'integrity-manifest.json').read_bytes())==verification['manifest_sha256'],'APK02 integrity manifest mismatch')
 evidence=json.loads((old/'integrity-manifest.json').read_text())
 for name,pin in evidence.items():
  path=old/name;need(not Path(name).is_absolute() and '..' not in Path(name).parts and not path.is_symlink() and path.is_file(),'unsafe evidence path');need(H(path.read_bytes())==pin,'APK02 evidence mismatch: '+name)
 mf=old/'apk02-final-exact-manifest.json';need(H(mf.read_bytes())=='bfcd4958868f6a4bdaf6e1380dd5dfc3abcce4a7987c779ed13f1b4b0ccf7a8e','owner accepted manifest hash mismatch');manifest=json.loads(mf.read_text())
 need(manifest['package_count']==53 and len(manifest['objects'])==53,'APK02 count mismatch')
 for o in manifest['objects']:
  need(o['repository_architecture']=='x86_64' and o['native_architecture'] in ['x86_64','noarch'] and o['native_signature_verified'] is True,'APK02 declaration mismatch')
  path=old/'APK02'/o['filename'];need(path.stat().st_size==o['bytes'] and H(path.read_bytes())==o['sha256'],'APK02 payload mismatch')
  observed=json.loads((old/'APK02'/(o['filename']+'.native-observation.json')).read_text())
  need(all(observed[k]==o[k] for k in observed),'APK02 authenticated observation mismatch')
 apk_accepted=True;save(dest/'apk02-owner-acceptance.json',{'accepted':True,'authority':'explicit owner acceptance in this chat','manifest_sha256':H(mf.read_bytes()),'packages':53,'bytes':175065030,'verified_evidence_files':len(evidence),'payload_hashes_and_authenticated_observations_match':True,'prior_native_signature_evidence_preserved':True,'APK01_acceptance_preserved':True,'executable_lock_approval':False})
 metadatafile=D/'batch-11-9-redis-publisher-metadata.json';put(metadatafile,dest/metadatafile.name);metadata=json.loads(metadatafile.read_text())
 tag=json.loads(metadata['redis-tag']['structuredContent']['content']);commit=json.loads(metadata['redis-commit']['structuredContent']['content']);recipe=metadata['official-recipe']['structuredContent']['content']
 source=plan['source'];need(tag['ref']=='refs/tags/'+source['version'] and tag['object']['type']=='commit' and tag['object']['sha']==commit['sha']==source['commit'],'version/commit binding mismatch')
 need('ENV REDIS_VERSION='+source['version'] in recipe and 'ARG REDIS_DOWNLOAD_URL='+source['archive_url'] in recipe and 'ARG REDIS_DOWNLOAD_SHA='+source['archive_sha256'] in recipe,'official recipe binding mismatch')
 publisher={'version':source['version'],'commit':source['commit'],'tag_ref_binding_verified':True,'official_recipe_checksum_binding_verified':True,'evidence_transport':'connected GitHub read-only API/file tool; raw returned content retained','commit_verification':commit['verification'],'maintainer_signature_verified':False,'source_use_approved':False,'claim':'Official repository tag/commit and official recipe checksum consistency; unsigned commit is not maintainer-signature authentication.'}
 save(dest/'publisher-binding.json',publisher)
 transfer_start=time.monotonic()
 def expired(*args):raise TimeoutError('source 600-second budget expired')
 signal.signal(signal.SIGALRM,expired);signal.setitimer(signal.ITIMER_REAL,600)
 class Redirect(urllib.request.HTTPRedirectHandler):
  def redirect_request(self,req,fp,code,msg,headers,newurl):
   need(len(redirects)<2,'redirect cap exceeded');u=urllib.parse.urlsplit(newurl);need(u.scheme=='https' and u.hostname in plan['transport']['allowed_hosts'] and not u.username and not u.password,'redirect outside approved hosts')
   redirects.append({'from':req.full_url,'status':code,'to':newurl,'headers':dict(headers)});save(dest/f'redirect-{len(redirects)}.json',redirects[-1]);return super().redirect_request(req,fp,code,msg,headers,newurl)
 opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),Redirect());attempts=1
 request=urllib.request.Request(source['archive_url'],headers={'User-Agent':'CloudForge-authorized-evidence/11.9','Accept-Encoding':'identity'})
 archive=dest/'redis-8.6.8.tar.gz'
 with opener.open(request,timeout=120) as response:
  need(response.status==200,'source HTTP status mismatch');save(dest/'response.json',{'url':response.geturl(),'status':response.status,'headers':dict(response.headers)})
  length=response.headers.get('Content-Length');need(length is None or int(length)<=314572800,'source size exceeds cap')
  with archive.open('xb') as f:
   while True:
    chunk=response.read(min(1024*1024,314572800-received+1))
    if not chunk:break
    received+=len(chunk);need(received<=314572800,'source byte cap exceeded');f.write(chunk)
   f.flush();os.fsync(f.fileno())
  need(length is None or received==int(length),'short source transfer')
 digest=H(archive.read_bytes());need(digest==source['archive_sha256'],'source archive checksum mismatch');need(time.monotonic()-transfer_start<=600,'source wall budget exceeded');archive.chmod(0o400)
 status='ACQUIRED_CHECKSUM_AND_UPSTREAM_BINDINGS_VERIFIED_QUARANTINED'
except Exception as e:error=type(e).__name__+': '+str(e)
finally:
 signal.setitimer(signal.ITIMER_REAL,0)
 receipt={'status':status,'error':error,'authorized_plan_sha256':PIN,'APK02_accepted':apk_accepted,'source_objects_attempted':attempts,'archive_bytes':received,'elapsed_seconds':round(time.monotonic()-start,3),'source_archive_sha256':H((dest/'redis-8.6.8.tar.gz').read_bytes()) if (dest/'redis-8.6.8.tar.gz').exists() else None,'persistent_directory':str(dest),'source_use_approved':False,'extracted':False,'source_executed':False,'module_vendor_payloads_acquired':False,'mandatory_security_gates':'unchanged','solo_policy_active':False}
 save(dest/'source-receipt.json',receipt)
 manifest={str(p.relative_to(dest)):H(p.read_bytes()) for p in sorted(dest.rglob('*')) if p.is_file()};save(dest/'integrity-manifest.json',manifest)
 for name,pin in manifest.items():need(H((dest/name).read_bytes())==pin,'source persistent integrity mismatch')
 save(dest/'integrity-verification.json',{'all_hashes_match':True,'verified_files':len(manifest),'manifest_sha256':H((dest/'integrity-manifest.json').read_bytes()),'receipt_sha256':H((dest/'source-receipt.json').read_bytes())})
 print(json.dumps(receipt),flush=True);print('receipt_sha256='+H((dest/'source-receipt.json').read_bytes()),flush=True);print('integrity_sha256='+H((dest/'integrity-verification.json').read_bytes()),flush=True)
