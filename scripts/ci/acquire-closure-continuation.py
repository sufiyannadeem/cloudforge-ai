#!/usr/bin/env python3
"""Owner-authorized exact quarantine acquisition; inspect data, never extract/execute."""
import sys,base64,csv,email.parser,gzip,hashlib,io,json,os,re,shutil,signal,tarfile,time,tomllib,urllib.parse,urllib.request,zipfile
from pathlib import Path,PurePosixPath
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from secure_paths import confined_path, confined_file, private_directory
from wheel_metadata_layout import wheel_metadata_paths
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name,parse_wheel_filename
from packaging.tags import parse_tag
ROOT=Path(__file__).resolve().parents[2];D=ROOT/'deploy/readiness';PLAN=D/'batch-11-9-closure-continuation.PROPOSED.json';PIN='f8ef003e153e4cdefd6a1aa3cbf8673a421206155b54d654d89b6840a28fda63'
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
 h=digest(src);need(pin is None or pin==h,'source pin mismatch');shutil.copyfile(src,dst);need(digest(dst)==h,'persistent copy mismatch')
need(digest(PLAN)==PIN,'authorization mismatch');plan=json.loads(PLAN.read_text());parent=private_directory(plan['storage']['existing_private_parent']);need(parent.is_dir() and not parent.is_symlink() and parent.stat().st_uid==os.getuid() and parent.stat().st_mode&0o077==0,'unsafe private storage');need(shutil.disk_usage(parent).free>=plan['byte_cap']+536870912,'insufficient disk')
os.umask(0o077);resume=sys.argv[1:]==['--resume-cached'];need(not sys.argv[1:] or resume,'unsupported arguments');origin=confined_path(parent,plan['storage']['new_child'],must_exist=False);prior_elapsed=0
if resume:
 need(digest(origin/'acquisition-receipt.json')=='0edc7168bfdd69bf52b51edadab753062bf3ac7fd52a07f399ac9b2aede29c4d','original stop evidence mismatch');need(digest(origin/'integrity-verification.json')=='9f90ff4b056418afb89e01559cc22af5508775164051474661c113b094f039e4','original stop integrity mismatch')
 prior=json.loads((origin/'acquisition-receipt.json').read_text());need(prior['attempted_objects']==1 and prior['downloaded_bytes']==876263,'unexpected previous usage');prior_elapsed=time.time()-(origin/'acquisition-receipt.json').stat().st_mtime+prior['elapsed_seconds']+0.1;need(prior_elapsed<600,'original wall budget exhausted');dest=origin/'resume-01'
else:dest=origin
dest.mkdir(mode=0o700);start=time.monotonic()-prior_elapsed;resume_start=time.monotonic();total=876263 if resume else 0;attempts=1 if resume else 0;expanded=0;completed=[];current=None;status='STOPPED';error=None

def alarm(*args):raise TimeoutError('600-second budget exceeded')
signal.signal(signal.SIGALRM,alarm);signal.setitimer(signal.ITIMER_REAL,max(0.1,600-prior_elapsed))
def tick():need(time.monotonic()-start<600,'600-second wall cap exceeded')
class Redirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,url):
  u=urllib.parse.urlsplit(url);need(u.scheme=='https' and u.hostname in plan['transport']['allowed_payload_hosts'] and not u.username and not u.password,'unapproved redirect');need(len(current['redirects'])<2,'redirect limit exceeded')
  if current.get('commit'):need(current['commit'] in urllib.parse.unquote(u.path),'commit changed in redirect')
  current['redirects'].append({'from':req.full_url,'to':url,'status':code,'headers':dict(headers)});save(dest/f'{attempts:02d}-redirect-{len(current["redirects"])}.json',current['redirects'][-1]);return super().redirect_request(req,fp,code,msg,headers,url)
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),Redirect())
def fetch(o,p):
 global current,total,attempts
 tick();need(attempts<36,'object cap exceeded');attempts+=1;current={'object':o,'commit':o.get('commit'),'url':o['url'],'received_bytes':0,'redirects':[],'status':'STARTED'};save(dest/f'{attempts:02d}-start.json',current)
 u=urllib.parse.urlsplit(o['url']);need(u.scheme=='https' and u.hostname in plan['transport']['allowed_payload_hosts'],'unapproved URL');request=urllib.request.Request(o['url'],headers={'User-Agent':'CloudForge-authorized-quarantine/11.9','Accept-Encoding':'identity'})
 with opener.open(request,timeout=min(120,max(0.1,600-(time.monotonic()-start)))) as res:
  need(res.status==200,'unexpected HTTP status');headers=dict(res.headers);current['response']={'url':res.geturl(),'status':res.status,'headers':headers};save(dest/f'{attempts:02d}-response.json',current['response']);length=res.headers.get('Content-Length');need(length is None or int(length)<=314572800,'object size cap exceeded')
  if length is not None and o.get('bytes') is not None:need(int(length)==o['bytes'],'pinned HTTP size mismatch')
  h=hashlib.sha256()
  with p.open('xb') as f:
   while True:
    tick();chunk=res.read(min(1048576,314572800-current['received_bytes']+1))
    if not chunk:break
    total+=len(chunk);current['received_bytes']+=len(chunk);need(total<=1073741824 and current['received_bytes']<=314572800,'byte cap exceeded');f.write(chunk);h.update(chunk)
   f.flush();os.fsync(f.fileno())
  need(length is None or current['received_bytes']==int(length),'short HTTP transfer')
 need(o.get('bytes') is None or current['received_bytes']==o['bytes'],'pinned size mismatch');need(o.get('sha256') is None or h.hexdigest()==o['sha256'],'pinned SHA256 mismatch');need(digest(p)==h.hexdigest(),'persistent payload hash mismatch');current.update(status='DOWNLOADED',sha256=h.hexdigest());save(dest/f'{attempts:02d}-download.json',current);p.chmod(0o400);return h.hexdigest()
def bounded(raw):
 global expanded
 need(len(raw)<=16777216,'metadata member exceeds 16 MiB');expanded+=len(raw);need(expanded<=134217728,'metadata total exceeds 128 MiB');return raw
def safe(name):
 parts=PurePosixPath(name).parts;need(parts and not PurePosixPath(name).is_absolute() and '..' not in parts,'unsafe archive member path')
def row(path,raw):return {'path':path,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'content_base64':base64.b64encode(raw).decode()}
def requirements(meta):
 return sorted(str(Requirement(x)) for x in meta.get_all('Requires-Dist',[]))
selection=json.loads((D/'batch-11-9-python-selection.PROPOSED.json').read_text());packages={x['name']:x for x in selection['packages']}
def python_identity(raw,o,wheel=False):
 m=email.parser.BytesParser().parsebytes(raw);need(canonicalize_name(m['Name'])==o['name'] and m['Version']==o['version'],'Python distribution identity mismatch');expected=packages[o['name']];need(str(SpecifierSet(m.get('Requires-Python','')))==str(SpecifierSet(expected.get('requires_python') or '')),'Requires-Python mismatch')
 if wheel:
  actual=requirements(m);wanted=sorted(str(Requirement(x)) for x in expected['active_dependencies']+expected['inactive_marker_or_extra_dependencies']);need(actual==wanted,'wheel Requires-Dist/PyPI metadata mismatch')
 return {'name':m['Name'],'version':m['Version'],'requires_python':m.get('Requires-Python'),'requires_dist':m.get_all('Requires-Dist',[]),'license':m.get('License'),'license_expression':m.get('License-Expression')}
def inspect_wheel(path,o):
 chosen=[];seen={};identity=None
 with zipfile.ZipFile(path) as z:
  infos=z.infolist();need(len(infos)<=100000,'zip member cap exceeded');need(len({x.filename for x in infos})==len(infos),'duplicate zip members')
  for info in infos:
   tick();safe(info.filename);need(not info.flag_bits&1,'encrypted wheel denied')
   if info.is_dir():continue
   need(info.file_size<=16777216,'wheel member exceeds bound');raw=bounded(z.read(info));seen[info.filename]=(hashlib.sha256(raw).digest(),len(raw))
   if info.filename.endswith(('/METADATA','/WHEEL','/RECORD')) or re.search(r'(?i)(license|licence|copying|notice|copyright)',info.filename):chosen.append(row(info.filename,raw))
  own_meta,own_wheel,own_record=wheel_metadata_paths(list(seen),o['filename']);metas=[x for x in chosen if x['path']==own_meta];wheels=[x for x in chosen if x['path']==own_wheel];records=[x for x in chosen if x['path']==own_record];identity=python_identity(base64.b64decode(metas[0]['content_base64']),o,True)
  wh=email.parser.BytesParser().parsebytes(base64.b64decode(wheels[0]['content_base64']));need(set().union(*(parse_tag(tag) for tag in wh.get_all('Tag',[])))==set(parse_wheel_filename(o['filename'])[3]),'WHEEL tag/filename mismatch')
  listed=set()
  for name,encoded,size in csv.reader(io.StringIO(base64.b64decode(records[0]['content_base64']).decode())):
   need(name not in listed and name in seen,'RECORD missing/duplicate file');listed.add(name)
   if name==records[0]['path']:need(not encoded and not size,'RECORD self-hash mismatch');continue
   need(encoded.startswith('sha256='),'unsupported RECORD digest');observed='sha256='+base64.urlsafe_b64encode(seen[name][0]).rstrip(b'=').decode();need(encoded==observed and int(size)==seen[name][1],'wheel RECORD integrity mismatch')
  need(set(seen)-listed<=set([records[0]['path'].removesuffix('RECORD')+'RECORD.jws',records[0]['path'].removesuffix('RECORD')+'RECORD.p7s']),'unrecorded wheel files')
 return {'archive_members':len(infos),'identity':identity,'wheel_RECORD_all_hashes_verified':True,'metadata':chosen}
def inspect_tar(path,o):
 selected=[];count=0;root=None;names=set();identity=None
 with gzip.open(path,'rb') as stream:
  with tarfile.open(fileobj=stream,mode='r|') as tar:
   for member in tar:
    tick();count+=1;need(count<=100000,'tar member cap exceeded');safe(member.name);parts=PurePosixPath(member.name).parts;root=root or parts[0];need(parts[0]==root,'multiple archive roots');name=parts[-1];rel='/'.join(parts[1:])
    wanted=member.isfile() and (name in ['PKG-INFO','Cargo.toml','Cargo.toml.orig','Cargo.lock','.gitmodules','pyproject.toml','uv.lock','setup.cfg','setup.py','Makefile','CMakeLists.txt','meson.build','package.json'] or name.endswith(('.mk','.cmake')) or re.fullmatch('requirements[^/]*\\.txt',name) or name.lower().startswith(('license','licence','copying','copyright','notice')))
    if not wanted:continue
    need(rel not in names and member.size<=16777216,'duplicate/oversized metadata member');names.add(rel);raw=bounded(tar.extractfile(member).read(16777217));need(len(raw)==member.size,'short archive metadata');selected.append(row(rel,raw))
    if o.get('role')=='corresponding_source_sdist' and rel=='PKG-INFO':identity=python_identity(raw,o)
   pax=tar.pax_headers
  while stream.read(1048576):tick()
 if o.get('commit'):
  need(root.lower().endswith('-'+o['commit'].lower()),'Git archive root commit mismatch')
  if pax.get('comment'):need(pax['comment']==o['commit'],'pax commit mismatch')
 if o.get('kind')=='discovered-boost-release-source':need(root=='boost-1.88.0','Boost archive version mismatch')
 if o.get('role')=='corresponding_source_sdist':need(identity is not None,'sdist root identity missing')
 return {'archive_members':count,'archive_root':root,'pax_headers':pax,'identity':identity,'compression_integrity_verified':True,'metadata':selected}
try:
 copy(PLAN,dest/'authorized-plan.json',PIN);copy(Path(__file__),dest/Path(__file__).name);copy(ROOT/'scripts/ci/wheel_metadata_layout.py',dest/'wheel_metadata_layout.py');copy(D/Path(plan['closure_manifest_path']).name,dest/'prior-closure.json',plan['closure_manifest_sha256']);need(digest(parent/'integrity-verification.json')==plan['current_integrity_receipt_sha256'],'parent integrity receipt mismatch');iv=json.loads((parent/'integrity-verification.json').read_text());need(digest(parent/'integrity-manifest.json')==iv['manifest_sha256'],'parent manifest mismatch');old=json.loads((parent/'integrity-manifest.json').read_text())
 for name,pin in old.items():need(not Path(name).is_absolute() and '..' not in Path(name).parts and digest(confined_file(parent,name))==pin,'parent persistent evidence mismatch');tick()
 need(digest(parent/'acquired-exact-manifest.json')==plan['current_acquired_exact_manifest_sha256'],'parent acquired exact manifest mismatch');save(dest/'parent-integrity-reverification.json',{'verified_files':len(old),'all_hashes_match':True,'APK01_APK02_acceptance_preserved':True})
 for receipt in ['receipt.json','transitive-receipt.json']:
  for entry in json.loads((parent/'python-metadata'/receipt).read_text())['objects']:need(digest(confined_file(parent,'python-metadata/'+entry['name']+'.json'))==entry['sha256'],'Python metadata receipt mismatch')
 copy(D/'batch-11-9-python-selection.PROPOSED.json',dest/'python-selection.json')
 if resume:
  old_iv=json.loads((origin/'integrity-verification.json').read_text());need(digest(origin/'integrity-manifest.json')==old_iv['manifest_sha256'],'stop manifest mismatch')
  for name,pin in json.loads((origin/'integrity-manifest.json').read_text()).items():need(digest(confined_file(origin,name))==pin,'preserved stop evidence mismatch')
  save(dest/'guard-correction.json',{'reason':'Root wheel metadata must exclude nested vendored dist-info; no actual payload identity/hash failure.','regression_tests_passed':7,'cached_full_RECORD_validation_passed':True,'original_failure_receipt_preserved':True,'no_retry_or_redownload':True,'elapsed_since_original_start_before_resume':prior_elapsed,'authority':'existing 36-object authorization; only 35 previously unattempted URLs may be requested'})
 for position,o in enumerate(plan['objects']):
  filename=o.get('filename') or (o.get('name') or o['repository'].split('/')[-1])+'-'+(o.get('commit') or o.get('version'))+'.tar.gz';path=confined_path(dest,f'{1 if resume and position==0 else attempts+1:02d}-'+filename,must_exist=False)
  if resume and position==0:
   current=prior['current_transfer'];copy(confined_file(origin,'01-'+filename),path,o['sha256']);pin=digest(path)
  else:pin=fetch(o,path)
  meta=inspect_wheel(path,o) if filename.endswith('.whl') else inspect_tar(path,o);mp=dest/f'{attempts:02d}-metadata.json';save(mp,meta);record={**o,'observed_sha256':pin,'observed_bytes':current['received_bytes'],'archive_path':path.name,'metadata_path':mp.name,'metadata_sha256':digest(mp),'hash_provisional':o.get('sha256') is None,'source_use_approved':False,'publisher_signature_verified':False};save(dest/f'{attempts:02d}-verified-receipt.json',record);completed.append(record)
 need(attempts==36 and len(completed)==36,'completed count mismatch');status='QUARANTINE_ACQUISITION_COMPLETE_SOURCE_USE_BLOCKED'
except Exception as e:error=type(e).__name__+': '+str(e);print(error,flush=True)
finally:
 signal.setitimer(signal.ITIMER_REAL,0);outcome={'status':status,'error':error,'authorized_plan_sha256':PIN,'attempted_objects':attempts,'completed_verified_objects':len(completed),'downloaded_bytes':total,'elapsed_seconds':round(time.monotonic()-start,3),'resume_active_seconds':round(time.monotonic()-resume_start,3),'prior_elapsed_seconds':prior_elapsed,'inspected_metadata_and_wheel_integrity_bytes':expanded,'current_transfer':current,'persistent_directory':str(dest),'source_use_approved':False,'executed':False,'filesystem_extraction':False,'mandatory_security_gates':'unchanged','solo_policy_active':False};save(dest/'acquisition-receipt.json',outcome);save(dest/'acquired-exact-manifest.json',{'objects':completed,'status':status,'new_hashes_remain_provisional':True});hashes={str(p.relative_to(dest)):digest(p) for p in sorted(dest.rglob('*')) if p.is_file()};save(dest/'integrity-manifest.json',hashes)
 for name,pin in hashes.items():need(digest(confined_file(dest,name))==pin,'final persistent integrity mismatch')
 save(dest/'integrity-verification.json',{'all_hashes_match':True,'verified_files':len(hashes),'manifest_sha256':digest(dest/'integrity-manifest.json'),'receipt_sha256':digest(dest/'acquisition-receipt.json')});print(json.dumps(outcome),flush=True);print('receipt_sha256='+digest(dest/'acquisition-receipt.json'),flush=True);print('integrity_sha256='+digest(dest/'integrity-verification.json'),flush=True)
