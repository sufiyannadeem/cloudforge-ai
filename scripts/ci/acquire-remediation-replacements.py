#!/usr/bin/env python3
"""Acquire exactly approved changed inputs; inspect data, never execute/extract code."""
from pathlib import Path,PurePosixPath
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from secure_paths import confined_path, confined_file, private_directory
from unchanged_input_guard import unchanged_inputs
import base64,gzip,hashlib,json,lzma,os,shutil,signal,subprocess,tarfile,time,tomllib,urllib.parse,urllib.request
ROOT=Path(__file__).resolve().parents[2];D=ROOT/'deploy/readiness';PLAN=D/'batch-11-9-remediation-replacements.PROPOSED.json';PIN='2153eef726076afd328d4ddda24db7c127c614faf9b23ad07f054a3c4fdfa1be'
def need(ok,msg):
 if not ok:raise ValueError(msg)
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
def save(p,v):
 with p.open('x') as f:json.dump(v,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
def copy(src,dst,pin=None):
 before=digest(src);need(pin is None or before==pin,'input hash mismatch: '+str(src));shutil.copyfile(src,dst);need(digest(dst)==before,'copy hash mismatch')
need(digest(PLAN)==PIN,'plan hash mismatch');plan=json.load(open(PLAN));parent=private_directory(plan['storage']['existing_private_parent']);need(parent.is_dir() and not parent.is_symlink() and parent.stat().st_uid==os.getuid() and parent.stat().st_mode&0o077==0,'unsafe private storage');need(shutil.disk_usage(parent).free>=1073741824,'insufficient disk');cached_manifests=[]
for ancestor in [parent,*parent.parents]:
    candidate=ancestor/'acquired-exact-manifest.json'
    if candidate.is_file() and not candidate.is_symlink():cached_manifests.append(json.load(open(candidate)))
need(not unchanged_inputs(plan['objects'],cached_manifests),'Already cached approved artifact: acquisition denied; use verified cache reuse without network and preserve the original approved plan.')
os.umask(0o077);dest=confined_path(parent,plan['storage']['new_child'],must_exist=False);dest.mkdir(mode=0o700);start=time.monotonic();attempts=0;total=0;expanded=0;objects=[];current=None;status='STOPPED';error=None

def expired(*a):raise TimeoutError('600-second authorization limit expired')
signal.signal(signal.SIGALRM,expired);signal.setitimer(signal.ITIMER_REAL,600)
def tick():need(time.monotonic()-start<600,'wall cap exceeded')
def run(args):
 tick();p=subprocess.run(args,capture_output=True,timeout=min(30,max(.1,600-(time.monotonic()-start))),env={'PATH':'/usr/bin:/bin','LC_ALL':'C'});r={'args':args,'returncode':p.returncode,'stdout':p.stdout.decode(errors='replace'),'stderr':p.stderr.decode(errors='replace')};return r
class Redirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,url):
  u=urllib.parse.urlsplit(url);need(u.scheme=='https' and u.hostname in plan['transport']['allowed_hosts'] and not u.username and not u.password,'unapproved redirect');need(len(current['redirects'])<2,'redirect limit');current['redirects'].append({'from':req.full_url,'to':url,'status':code,'headers':dict(headers)});save(dest/f'{attempts:02d}-redirect-{len(current["redirects"])}.json',current['redirects'][-1]);return super().redirect_request(req,fp,code,msg,headers,url)
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),Redirect())
def fetch(o,p):
 global attempts,total,current
 tick();attempts+=1;need(attempts<=14,'object limit');cap=o['bytes'] if o['name'] in ['rust','libevent'] else 33554432;current={'object':o,'attempt':attempts,'received_bytes':0,'redirects':[],'status':'STARTED'};save(dest/f'{attempts:02d}-start.json',current);u=urllib.parse.urlsplit(o['url']);need(u.scheme=='https' and u.hostname in plan['transport']['allowed_hosts'],'unapproved source URL')
 with opener.open(urllib.request.Request(o['url'],headers={'User-Agent':'CloudForge-authorized-quarantine/11.9','Accept-Encoding':'identity'}),timeout=min(120,max(.1,600-(time.monotonic()-start)))) as response:
  need(response.status==200,'HTTP status mismatch');current['response']={'url':response.geturl(),'status':response.status,'headers':dict(response.headers)};save(dest/f'{attempts:02d}-response.json',current['response']);length=response.headers.get('Content-Length');need(length is None or int(length)<=cap,'object Content-Length exceeds approved cap')
  if o['bytes'] is not None and length is not None:need(int(length)==o['bytes'],'pinned HTTP length mismatch')
  h=hashlib.sha256()
  with p.open('xb') as f:
   while True:
    tick();b=response.read(min(1048576,cap-current['received_bytes']+1))
    if not b:break
    total+=len(b);current['received_bytes']+=len(b);need(total<=536870912 and current['received_bytes']<=cap,'byte budget exceeded');f.write(b);h.update(b)
   f.flush();os.fsync(f.fileno())
  need(length is None or current['received_bytes']==int(length),'short response')
 need(o['bytes'] is None or o['bytes']==current['received_bytes'],'pinned size mismatch');need(h.hexdigest()==o['sha256'],'pinned SHA256 mismatch');need(digest(p)==o['sha256'],'persistent payload mismatch');p.chmod(0o400);current.update(status='PIN_VERIFIED',sha256=h.hexdigest());save(dest/f'{attempts:02d}-download-receipt.json',current)
def inspect(o,p):
 global expanded
 selection=[];count=0;root=None;seen=set();package=None;openstream=lzma.open if p.name.endswith('.xz') else gzip.open
 with openstream(p,'rb') as stream:
  with tarfile.open(fileobj=stream,mode='r|') as archive:
   for m in archive:
    tick();count+=1;need(count<=100000,'member limit exceeded');parts=PurePosixPath(m.name).parts;need(parts and not PurePosixPath(m.name).is_absolute() and '..' not in parts,'unsafe member path');root=root or parts[0];need(parts[0]==root,'multiple roots');name=parts[-1];rel='/'.join(parts[1:]);wanted=m.isfile() and (name in ['Cargo.toml','Cargo.toml.orig','Cargo.lock','CMakeLists.txt','configure.ac','configure.in','Makefile','version','rustc-version','components'] or name.endswith(('.cmake','.mk')) or name.lower().startswith(('license','licence','copying','copyright','notice')))
    if not wanted:continue
    need(rel not in seen and m.size<=16777216,'duplicate/oversized metadata');seen.add(rel);raw=archive.extractfile(m).read(16777217);need(len(raw)==m.size,'short metadata');expanded+=len(raw);need(expanded<=134217728,'128-MiB metadata cap exceeded');selection.append({'path':rel,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'content_base64':base64.b64encode(raw).decode()})
    if o['kind']=='cargo-registry-remediation' and rel=='Cargo.toml':
     package=tomllib.loads(raw.decode())['package'];need(package['name']==o['name'] and package['version']==o['version'],'Cargo package identity mismatch');need(package.get('license'),'missing crate license declaration')
   pax=archive.pax_headers
  while stream.read(1048576):tick()
 if o['kind']=='cargo-registry-remediation':need(root==o['name']+'-'+o['version'] and package is not None,'crate archive root missing/mismatch')
 elif o['name']=='rust':need(root=='rust-1.100.0-x86_64-unknown-linux-musl','Rust archive root identity mismatch')
 elif o['name']=='libevent':need(root=='libevent-2.1.13-stable','Libevent root version mismatch')
 out=dest/f'{attempts:02d}-metadata.json';save(out,{'object':o,'root':root,'members':count,'pax_headers':pax,'package':package,'selected':selection,'compression_integrity_verified':True,'filesystem_extraction':False,'source_execution':False});return {'path':out.name,'sha256':digest(out),'members':count,'crate_license':package.get('license') if package else None}
try:
 copy(PLAN,dest/'authorized-plan.json',PIN);copy(Path(__file__),dest/Path(__file__).name);need(digest(D/'batch-11-9-offline-remediation-manifest.json')==plan['remediation_manifest_sha256'],'remediation manifest mismatch');copy(D/'batch-11-9-offline-remediation-manifest.json',dest/'parent-remediation-manifest.json',plan['remediation_manifest_sha256'])
 need(digest(parent/'integrity-receipt.json')=='866ff0accd66df616239a230431c7255abd4cfab3320f098f067015b632ec585','parent seal mismatch');iv=json.load(open(parent/'integrity-receipt.json'));need(digest(parent/'evidence-sha256.json')==iv['manifest_sha256'],'parent evidence manifest mismatch');prior=json.load(open(parent/'evidence-sha256.json'))
 for name,pin in prior.items():need(not Path(name).is_absolute() and '..' not in Path(name).parts and digest(confined_file(parent,name))==pin,'parent evidence changed: '+name);tick()
 for name,pin in plan['draft_patch_sha256'].items():need(digest(confined_file(parent,name))==pin,'patch draft changed')
 save(dest/'parent-integrity-reverification.json',{'files':len(prior),'all_hashes_match':True,'all_originals_and_locks_preserved':True})
 home=dest/'gpg-home';home.mkdir(mode=0o700);key=parent.parent/'trust-security/rust-release-key.asc';copy(key,dest/'rust-release-key.asc');records=[]
 for args in [['--import',str(dest/'rust-release-key.asc')],['--status-fd','1','--verify',str(parent/'release-metadata/rust-channel-signature.raw'),str(parent/'release-metadata/rust-channel.raw')]]:
  record=run(['gpg','--batch','--no-options','--no-auto-key-retrieve','--homedir',str(home)]+args);records.append(record);need(record['returncode']==0,'Rust publisher signature failure')
 need('VALIDSIG 108F66205EAEB0AAA8DD5E1C85AB96E6FA1BE5FE' in records[-1]['stdout'],'Rust signer mismatch');signed=tomllib.loads((parent/'release-metadata/rust-channel.raw').read_text());rust=next(x for x in plan['objects'] if x['name']=='rust');need(signed['pkg']['rust']['target']['x86_64-unknown-linux-musl']['xz_hash']==rust['sha256'],'Rust signed hash mismatch');save(dest/'rust-publisher-authentication.json',{'records':records,'signed_manifest_hash_matches_approved_archive':True,'global_ownertrust_or_policy_changed':False})
 for o in plan['objects']:
  p=confined_path(dest,f'{attempts+1:02d}-'+o['url'].rsplit('/',1)[-1],must_exist=False);fetch(o,p);meta=inspect(o,p);record={**o,'observed_sha256':digest(p),'observed_bytes':current['received_bytes'],'archive_path':p.name,'metadata':meta,'pin_verified':True,'archive_compression_integrity_verified':True,'source_use_approved':False};save(dest/f'{attempts:02d}-verified-receipt.json',record);objects.append(record)
  print(json.dumps({'verified_objects':len(objects),'name':o['name'],'version':o['version'],'bytes_so_far':total}),flush=True)
 need(len(objects)==14,'final count mismatch');status='ALL_REPLACEMENT_INPUTS_ACQUIRED_NOT_EXECUTION_APPROVED'
except Exception as e:error=type(e).__name__+': '+str(e);print(error,flush=True)
finally:
 signal.setitimer(signal.ITIMER_REAL,0);receipt={'status':status,'error':error,'plan_sha256':PIN,'attempted_objects':attempts,'verified_objects':len(objects),'downloaded_bytes':total,'elapsed_seconds':round(time.monotonic()-start,3),'metadata_bytes_inspected':expanded,'current_transfer':current,'persistent_directory':str(dest),'install_or_build_allowed':False,'source_execution':False,'all_four_modules_preserved':True,'mandatory_security_gates':'unchanged','solo_policy_active':False};save(dest/'acquisition-receipt.json',receipt);save(dest/'acquired-exact-manifest.json',{'objects':objects,'status':status});files={str(p.relative_to(dest)):digest(p) for p in sorted(dest.rglob('*')) if p.is_file()};save(dest/'evidence-sha256.json',files)
 for name,pin in files.items():need(digest(confined_file(dest,name))==pin,'persistent integrity verification failure')
 save(dest/'integrity-receipt.json',{'all_hashes_match':True,'files':len(files),'manifest_sha256':digest(dest/'evidence-sha256.json'),'acquisition_receipt_sha256':digest(dest/'acquisition-receipt.json')});print(json.dumps({k:v for k,v in receipt.items() if k!='current_transfer'}),flush=True);print('acquisition_receipt_sha256='+digest(dest/'acquisition-receipt.json'),flush=True);print('integrity_receipt_sha256='+digest(dest/'integrity-receipt.json'),flush=True)
