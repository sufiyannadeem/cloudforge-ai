#!/usr/bin/env python3
"""One authorized bounded acquisition, metadata inspection only; no extraction/execution."""
import base64,gzip,hashlib,json,lzma,os,re,shutil,signal,tarfile,time,tomllib,urllib.parse,urllib.request
from pathlib import Path,PurePosixPath
ROOT=Path(__file__).resolve().parents[2];D=ROOT/'deploy/readiness';PLAN=D/'batch-11-9-consolidated-acquisition.PROPOSED.json';PIN='f2b41b559ef91b8e401b37907e7baaf0663c7def7e2262cdb37771b36ac9b62a'
def need(ok,msg):
 if not ok:raise ValueError(msg)
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def save(p,value):
 with p.open('x') as f:json.dump(value,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
def copy(src,dst,pin=None):
 before=digest(src);need(pin is None or before==pin,'input pin mismatch: '+str(src));shutil.copyfile(src,dst);need(digest(dst)==before,'copy integrity failure');return before
need(digest(PLAN)==PIN,'authorization hash mismatch');plan=json.loads(PLAN.read_text());source_manifest=D/Path(plan['manifest_path']).name;need(digest(source_manifest)==plan['manifest_sha256'],'input manifest mismatch');manifest=json.loads(source_manifest.read_text())
parent=Path(plan['storage']['existing_private_parent']);need(parent.is_dir() and not parent.is_symlink() and parent.stat().st_uid==os.getuid() and parent.stat().st_mode&0o077==0,'private owner storage required');need(shutil.disk_usage(parent).free>=plan['total_byte_cap']+1024**3,'insufficient storage')
os.umask(0o077);dest=parent/plan['storage']['new_child'];dest.mkdir(mode=0o700)
start=time.monotonic();batch_start=start;batch_bytes=0;total=0;attempts=0;meta_bytes=0;completed=[];batches=[];transfers=[];metadata_paths=[];status='STOPPED';error=None;current=None

def alarm(*args):raise TimeoutError('batch 600-second budget exceeded')
signal.signal(signal.SIGALRM,alarm)
def tick():need(time.monotonic()-batch_start<600 and time.monotonic()-start<1200,'wall budget exceeded')
class Redirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,url):
  u=urllib.parse.urlsplit(url);need(u.scheme=='https' and u.hostname in plan['transport']['allowed_hosts'] and not u.username and not u.password,'unapproved redirect');need(len(current['redirects'])<2,'redirect cap exceeded')
  if current.get('commit'):need(current['commit'] in urllib.parse.unquote(u.path),'commit changed in redirect')
  current['redirects'].append({'from':req.full_url,'to':url,'status':code,'headers':dict(headers)});save(folder/f"{attempts:03d}-redirect-{len(current['redirects'])}.json",current['redirects'][-1]);return super().redirect_request(req,fp,code,msg,headers,url)
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),Redirect())
expected={}
def add_tree(repo,commit,response):
 try:d=json.loads(response['structuredContent']['content'])
 except (KeyError,TypeError,json.JSONDecodeError):return
 if d.get('tree') and not d.get('truncated'):expected[(repo.lower().removeprefix('https://github.com/').removesuffix('.git'),commit)]={x['path']:x['sha'] for x in d['tree'] if x['type']=='blob'}
for name,r in json.loads((D/'batch-11-9-module-tree-metadata.json').read_text()).items():
 m=next(x for x in manifest['modules'] if x['name']==name);add_tree(m['repository'],m['commit'],r['response'])
for filename in ['batch-11-9-transitive-tree-metadata.json','batch-11-9-nested-tree-metadata.json']:
 for r in json.loads((D/filename).read_text()):add_tree(r['repository'],r['commit'],r['response'])

def fetch(obj,path):
 global attempts,total,batch_bytes,current
 tick();need(attempts<325,'object budget exceeded');attempts+=1
 current={'ordinal':attempts,'url':obj['url'],'kind':obj['kind'],'commit':obj.get('commit'),'received_bytes':0,'redirects':[],'status':'STARTED'};transfers.append(current);save(folder/f'{attempts:03d}-start.json',current)
 u=urllib.parse.urlsplit(obj['url']);need(u.scheme=='https' and u.hostname in plan['transport']['allowed_hosts'],'unapproved URL')
 req=urllib.request.Request(obj['url'],headers={'User-Agent':'CloudForge-authorized-quarantine/11.9','Accept-Encoding':'identity'})
 with opener.open(req,timeout=min(120,max(0.1,600-(time.monotonic()-batch_start)))) as response:
  need(response.status==200,'HTTP status mismatch');current['response']={'url':response.geturl(),'status':response.status,'headers':dict(response.headers)};save(folder/f'{attempts:03d}-response.json',current['response'])
  length=response.headers.get('Content-Length');need(length is None or int(length)<=314572800,'object Content-Length exceeds 300 MiB cap');h=hashlib.sha256()
  with path.open('xb') as f:
   while True:
    tick();chunk=response.read(min(1024*1024,314572800-current['received_bytes']+1))
    if not chunk:break
    total+=len(chunk);batch_bytes+=len(chunk);current['received_bytes']+=len(chunk)
    need(current['received_bytes']<=314572800 and batch_bytes<=2147483648 and total<=4294967296,'byte budget exceeded');f.write(chunk);h.update(chunk)
   f.flush();os.fsync(f.fileno())
  need(length is None or current['received_bytes']==int(length),'short transfer')
 observed=h.hexdigest();need(obj.get('sha256') is None or observed==obj['sha256'],'approved SHA256 mismatch')
 if obj.get('bytes') is not None:need(current['received_bytes']==obj['bytes'],'approved byte identity mismatch')
 current.update(status='DOWNLOADED',sha256=observed);save(folder/f'{attempts:03d}-download-receipt.json',current);need(digest(path)==observed,'persistent download hash mismatch');path.chmod(0o400)
 return observed

def inspect(path,obj,label):
 global meta_bytes
 tick();selected=[];names=set();count=0;root=None;verified=0;unbound=0
 opener=lzma.open if path.name.endswith('.xz') else gzip.open
 exp=expected.get((obj.get('repository','').lower().removeprefix('https://github.com/').removesuffix('.git'),obj.get('commit')), {})
 with opener(path,'rb') as stream:
  with tarfile.open(fileobj=stream,mode='r|') as archive:
   for member in archive:
    tick();count+=1;need(count<=100000,'archive member cap exceeded');parts=PurePosixPath(member.name).parts;need(parts and not PurePosixPath(member.name).is_absolute() and '..' not in parts,'unsafe archive path');root=root or parts[0];need(parts[0]==root,'archive root mismatch')
    name=parts[-1];rel='/'.join(parts[1:])
    wanted=member.isfile() and (name in ['Cargo.toml','Cargo.toml.orig','Cargo.lock','.gitmodules','pyproject.toml','uv.lock','poetry.lock','setup.cfg','setup.py','Makefile','CMakeLists.txt','meson.build','package.json','version','rustc-version','components'] or name.endswith(('.mk','.cmake')) or re.fullmatch('requirements[^/]*\\.txt',name) or name.lower().startswith(('license','licence','copying','copyright','notice')))
    if not wanted:continue
    need(member.name not in names,'duplicate metadata member');names.add(member.name);need(member.size<=16777216,'metadata file exceeds 16 MiB');meta_bytes+=member.size;need(meta_bytes<=268435456,'metadata total exceeds 256 MiB');raw=archive.extractfile(member).read(16777217);need(len(raw)==member.size,'metadata length mismatch');sha=hashlib.sha256(raw).hexdigest();gitsha=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw, usedforsecurity=False).hexdigest()
    if rel in exp:need(gitsha==exp[rel],'commit-bound metadata Git blob mismatch: '+rel);verified+=1
    else:unbound+=1
    selected.append({'path':rel,'bytes':len(raw),'sha256':sha,'git_blob_sha1':gitsha,'matches_retained_commit_tree':rel in exp,'content_base64':base64.b64encode(raw).decode()})
    if obj['kind']=='cargo-registry-archive' and rel=='Cargo.toml':
     package=tomllib.loads(raw.decode())['package'];need(package['name']==obj['name'] and package['version']==obj['version'],'crate identity mismatch')
   pax=archive.pax_headers
  # Exhaust compression stream to validate gzip CRC/xz integrity without extracting files.
  while stream.read(1024*1024):tick()
 if obj.get('commit'):
  need(root and root.lower().endswith('-'+obj['commit'].lower()),'archive root does not bind requested commit')
  if pax.get('comment'):need(pax['comment']==obj['commit'],'archive pax commit mismatch')
 if obj['kind']=='cargo-registry-archive':need(root==obj['name']+'-'+obj['version'] and any(x['path']=='Cargo.toml' for x in selected),'crate root/manifest missing')
 out=folder/(label+'-metadata.json');save(out,{'object':obj,'archive_root':root,'members':count,'pax_headers':pax,'metadata_git_blobs_verified':verified,'metadata_without_retained_tree_binding':unbound,'selected':selected,'archive_compression_integrity_verified':True,'filesystem_extraction':False,'source_execution':False});metadata_paths.append(str(out.relative_to(dest)));return {'metadata_path':str(out.relative_to(dest)),'metadata_sha256':digest(out),'members':count,'metadata_git_blobs_verified':verified,'archive_compression_integrity_verified':True}
try:
 copy(PLAN,dest/'authorized-plan.json',PIN);copy(source_manifest,dest/'input-manifest.json',plan['manifest_sha256']);copy(Path(__file__),dest/Path(__file__).name)
 for name,pin in manifest['metadata_evidence_sha256'].items():copy(D/name,dest/name,pin)
 for batch in plan['batches']:
  batch_start=time.monotonic();batch_bytes=0;signal.setitimer(signal.ITIMER_REAL,min(600,1200-(time.monotonic()-start)));folder=dest/f"batch-{batch['batch']:02d}";folder.mkdir(mode=0o700);local=[]
  if batch['batch']==1:
   source=parent/'redis-source-01';receipt=json.loads((source/'integrity-verification.json').read_text());need(digest(source/'integrity-verification.json')=='96fafb060708bb0e2f7e079a4a8ed113e7f27e87809f17f545b818610b948a53','Redis source integrity receipt mismatch');need(digest(source/'integrity-manifest.json')==receipt['manifest_sha256'],'Redis source manifest mismatch')
   for name,pin in json.loads((source/'integrity-manifest.json').read_text()).items():need(digest(source/name)==pin,'retained Redis source evidence mismatch')
   inspect(source/'redis-8.6.8.tar.gz',{'kind':'redis-source','version':'8.6.8','repository':'https://github.com/redis/redis'},'redis-source')
  for obj in batch['objects']:
   filename=f"{attempts+1:03d}-"+(obj.get('name') or obj.get('repository','').split('/')[-1] or 'rust')+'-'+(obj.get('version') or obj.get('commit') or 'archive')+('.tar.xz' if obj['url'].endswith('.xz') else '.tar.gz');path=folder/filename;observed=fetch(obj,path);metadata=inspect(path,obj,f'{attempts:03d}')
   record={**obj,'observed_sha256':observed,'observed_bytes':current['received_bytes'],'archive_path':str(path.relative_to(dest)),'hash_provisional':obj.get('sha256') is None,'publisher_signature_verified':False,'source_use_approved':False,**metadata};save(folder/f'{attempts:03d}-verified-receipt.json',record);completed.append(record);local.append(record)
  tick();batch_receipt={'batch':batch['batch'],'objects':len(local),'bytes':batch_bytes,'elapsed_seconds':round(time.monotonic()-batch_start,3),'objects_with_verified_known_sha256':sum(not o['hash_provisional'] for o in local),'provisional_archive_hashes':sum(o['hash_provisional'] for o in local),'source_use_approved':False};save(folder/'batch-receipt.json',batch_receipt);batches.append(batch_receipt);print(json.dumps(batch_receipt),flush=True)
 need(attempts==325 and len(completed)==325,'final object count mismatch');status='QUARANTINE_ACQUISITION_COMPLETE_NOT_SOURCE_USE_APPROVAL'
except Exception as e:error=type(e).__name__+': '+str(e);print(error,flush=True)
finally:
 signal.setitimer(signal.ITIMER_REAL,0)
 result={'status':status,'error':error,'authorized_plan_sha256':PIN,'attempted_objects':attempts,'completed_verified_objects':len(completed),'downloaded_bytes':total,'elapsed_seconds':round(time.monotonic()-start,3),'batches':batches,'current_transfer':current,'persistent_directory':str(dest),'metadata_bytes_inspected':meta_bytes,'source_use_approved':False,'source_executed':False,'filesystem_extraction':False,'mandatory_security_gates':'unchanged','solo_policy_active':False}
 save(dest/'acquisition-receipt.json',result);save(dest/'acquired-exact-manifest.json',{'objects':completed,'metadata_receipts':metadata_paths,'status':status,'unreviewed_hashes_remain_provisional':True})
 hashes={str(p.relative_to(dest)):digest(p) for p in sorted(dest.rglob('*')) if p.is_file()};save(dest/'integrity-manifest.json',hashes)
 for name,pin in hashes.items():need(digest(dest/name)==pin,'persistent integrity mismatch')
 save(dest/'integrity-verification.json',{'verified_files':len(hashes),'all_hashes_match':True,'manifest_sha256':digest(dest/'integrity-manifest.json'),'receipt_sha256':digest(dest/'acquisition-receipt.json')})
 print(json.dumps(result),flush=True);print('receipt_sha256='+digest(dest/'acquisition-receipt.json'),flush=True);print('integrity_sha256='+digest(dest/'integrity-verification.json'),flush=True)
