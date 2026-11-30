#!/usr/bin/env python3
"""Authorized APK02 continuation and authenticated native declaration discovery."""
import runpy,sys,base64,hashlib,io,json,os,shutil,signal,struct,subprocess,tarfile,time,urllib.request,zlib
from pathlib import Path
from decimal import Decimal
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acquisition_urls import alpine_package_url
ROOT=Path(__file__).resolve().parents[2]
PLAN=ROOT/'deploy/readiness/batch-11-9-reacquisition.PROPOSED.json'
APPROVED='5e90a54d463448798d03a2d8e6f3177b364d5a8d604bb80bcbf0f5bb9c7c748d'
sha=lambda b:hashlib.sha256(b).hexdigest()
def require(ok,msg):
 if not ok:raise ValueError(msg)
def save(p,d):
 with p.open('x') as f:json.dump(d,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
def copy(src,dst,pin):
 raw=src.read_bytes();require(sha(raw)==pin,'source pin mismatch: '+str(src))
 with dst.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 require(sha(dst.read_bytes())==pin,'copy mismatch');return dst
NEXT=ROOT/'deploy/readiness/batch-11-9-apk02-continuation.PROPOSED.json'
NEXT_SHA='26fb0ce95f974c6dbf9f08b0c890b3b5ca1a9a614708acc51fa9322437aea32f'
require(sha(NEXT.read_bytes())==NEXT_SHA,'continuation authorization hash mismatch');continuation=json.loads(NEXT.read_text())
raw=PLAN.read_bytes();require(sha(raw)==APPROVED,'original plan mismatch');plan=json.loads(raw)
prior=Path(continuation['persistent_parent'])
require(prior.is_dir() and not prior.is_symlink() and prior.stat().st_uid==os.getuid() and prior.stat().st_mode&0o077==0,'private persistent storage required')
require(shutil.disk_usage(prior).free>=2*1024**3,'insufficient persistent storage')
os.umask(0o077)
dest=prior/continuation['new_child'];dest.mkdir(mode=0o700)
start=time.monotonic();phase_start=start;phase_limit=590;prior_seconds=216.814
count=87;total=530819645;stages=[];transfers=[];resume=True
def expired(signum,frame):raise TimeoutError('authorized wall budget expired')
signal.signal(signal.SIGALRM,expired)
signal.setitimer(signal.ITIMER_REAL,phase_limit)
clean={'PATH':'/usr/bin:/bin','HOME':str(dest),'LC_ALL':'C'}
def remaining():return min(1500-prior_seconds-(time.monotonic()-start),590-(time.monotonic()-start))
def tick():require(remaining()>0,'wall budget exceeded')
def run(args,data=None):
 tick();p=subprocess.run(args,input=data,capture_output=True,env=clean,timeout=max(0.1,min(120,remaining())))
 with (dest/'commands.log').open('ab') as f:f.write((json.dumps(args)+'\n').encode()+p.stdout+p.stderr+b'\n');f.flush();os.fsync(f.fileno())
 require(p.returncode==0,'command failed: '+str(args));return p.stdout
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
def fetch(url,size,path):
 global count,total
 tick();url=alpine_package_url(url)
 require(count<134 and total+size<=701560790,'transfer budget exceeded');count+=1
 item={'url':url,'expected_bytes':size,'path':str(path),'received_bytes':0,'status':'STARTED'};transfers.append(item)
 save(dest/f'transfer-{count:03d}-start.json',item)
 req=urllib.request.Request(url,headers={'User-Agent':'CloudForge-authorized-evidence/11.9','Accept-Encoding':'identity'})
 with opener.open(req,timeout=max(0.1,min(120,remaining()))) as response:
  require(response.status==200,'HTTP status mismatch');require(response.geturl()==url,'redirect denied')
  item['headers']=dict(response.headers);length=response.headers.get('Content-Length');require(length is None or int(length)==size,'HTTP size mismatch')
  with path.open('xb') as f:
   while True:
    tick();chunk=response.read(min(1024*1024,size-item['received_bytes']+1))
    if not chunk:break
    total+=len(chunk);item['received_bytes']+=len(chunk)
    require(item['received_bytes']<=size and total<=701560790,'byte budget violation');f.write(chunk)
   f.flush();os.fsync(f.fileno())
 require(item['received_bytes']==size,'short transfer');item['status']='COMPLETE';item['sha256']=sha(path.read_bytes());save(dest/f'transfer-{count:03d}-complete.json',item)
 return path.read_bytes()
def members(raw):
 with tarfile.open(fileobj=io.BytesIO(raw),mode='r:') as t:
  return {m.name:t.extractfile(m).read() for m in t.getmembers() if m.isfile()}
def split(raw):
 chunks=[]
 while raw:
  dec=zlib.decompressobj(31);expanded=dec.decompress(raw);require(dec.eof,'incomplete gzip stream');used=len(raw)-len(dec.unused_data);chunks.append((raw[:used],expanded));raw=dec.unused_data
 return chunks
def verify_signature(signature,data,label):
 sig=dest/(label+'.signature');sig.write_bytes(signature)
 run(['openssl','dgst','-sha1','-verify',str(key),'-signature',str(sig)],data)
def control(raw,label):
 chunks=split(raw);require(len(chunks)==3,'APK v2 segments mismatch');s=members(chunks[0][1]);require(list(s)==['.SIGN.RSA.alpine-devel@lists.alpinelinux.org-6165ee59.rsa.pub'],'unexpected APK signing key')
 verify_signature(next(iter(s.values())),chunks[1][0],label)
 c=members(chunks[1][1]);require('.PKGINFO' in c,'missing native metadata');info={}
 for line in c['.PKGINFO'].decode().splitlines():
  if not line or line.startswith('#'):continue
  k,v=line.split(' = ',1);info.setdefault(k,[]).append(v)
 def field(k):require(len(info.get(k,[]))==1,'ambiguous native field '+k);return info[k][0]
 require(field('datahash')==sha(chunks[2][0]),'signed datahash mismatch')
 return {'name':field('pkgname'),'version':field('pkgver'),'native_architecture':field('arch'),'index_checksum':'Q1'+base64.b64encode(hashlib.sha1(chunks[1][0], usedforsecurity=False).digest()).decode(),'datahash':field('datahash')},chunks
try:
 copy(PLAN,dest/'authorized-plan.json',APPROVED)
 copy(NEXT,dest/'authorized-continuation.json',NEXT_SHA)
 integrity_raw=(prior/'integrity-verification.json').read_bytes();require(sha(integrity_raw)==continuation['prior_integrity_sha256'],'prior integrity receipt mismatch');integrity=json.loads(integrity_raw)
 require(sha((prior/'integrity-manifest.json').read_bytes())==integrity['manifest_sha256'],'prior manifest mismatch');manifest=json.loads((prior/'integrity-manifest.json').read_text())
 for name,pin in manifest.items():
  path=prior/name
  require('..' not in Path(name).parts and not Path(name).is_absolute() and not path.is_symlink() and path.is_file(),'unsafe prior evidence')
  require(sha(path.read_bytes())==pin,'prior evidence mismatch: '+name);tick()
 require(sha((prior/'outcome.json').read_bytes())==continuation['prior_outcome_sha256'],'prior outcome mismatch')
 require(sha((prior/'APK01/receipt.json').read_bytes())=='83a41729bcdaa411f130dba57a9d3f2d1b5b84588104aa2dd23a341b7ebc7ce0','APK01 acceptance receipt mismatch')
 previous=json.loads((prior/'outcome.json').read_text());require(previous['download_attempts']==87 and previous['downloaded_bytes']==530819645 and Decimal(str(previous['cumulative_elapsed_seconds']))==Decimal('216.814'),'unexpected cumulative usage')
 save(dest/'prior-integrity-reverification.json',{'verified_files':len(manifest),'all_hashes_match':True,'APK01_acceptance_preserved':True,'prior_outcome_sha256':sha((prior/'outcome.json').read_bytes())})
 for source in ['scripts/ci/continue-apk02-batch-11-9.py','scripts/ci/verify-static-elf.py']:
  path=ROOT/source;copy(path,dest/path.name,sha(path.read_bytes()))
 key=copy(ROOT/'deploy/readiness/batch-11-8d-inputs/alpine-signing-key.pem',dest/'alpine-devel@lists.alpinelinux.org-6165ee59.rsa.pub',plan['trust']['key_sha256'])
 keys=dest/'keys';keys.mkdir(mode=0o700);copy(key,keys/key.name,plan['trust']['key_sha256'])
 records={}
 for repo in ['main','community']:
  idx=copy(ROOT/f'deploy/readiness/batch-11-8d-inputs/alpine-{repo}.APKINDEX.tar.gz',dest/f'{repo}.APKINDEX.tar.gz',plan['trust'][repo+'_index_sha256']);segments=split(idx.read_bytes());require(len(segments)==2,'index gzip segments mismatch');s=members(segments[0][1]);require(list(s)==['.SIGN.RSA.alpine-devel@lists.alpinelinux.org-6165ee59.rsa.pub'],'index key mismatch');verify_signature(next(iter(s.values())),segments[1][0],repo+'-index')
  for b in members(segments[1][1])['APKINDEX'].decode().split('\n\n'):
   if b.strip():
    v=dict(line.split(':',1) for line in b.splitlines());identity=(repo,v['P'],v['V']);require(identity not in records,'duplicate signed index identity');records[identity]=v
 b=plan['bootstrap'];archive=dest/'apk-tools-static-3.0.9-r0.apk';raw=copy(prior/archive.name,archive,b['archive_sha256']).read_bytes() if resume else fetch(b['url'],b['archive_bytes'],archive);require(sha(raw)==b['archive_sha256'],'bootstrap archive SHA256 mismatch')
 meta,chunks=control(raw,'bootstrap');record=records[('main','apk-tools-static','3.0.9-r0')]
 require(meta['index_checksum']==record['C']==b['control_checksum'] and int(record['S'])==len(raw) and record['A']==meta['native_architecture']=='x86_64','bootstrap signed identity mismatch')
 require(meta['datahash']==b['signed_payload_sha256'],'bootstrap data hash mismatch')
 files=members(chunks[2][1]);executables=[v for k,v in files.items() if k in ['sbin/apk.static','./sbin/apk.static']];require(len(executables)==1,'bootstrap executable path mismatch');elf=executables[0];require(sha(elf)==b['verifier_sha256'],'verifier pin mismatch')
 elf_inspection=runpy.run_path(str(ROOT/'scripts/ci/verify-static-elf.py'))['validate_static_elf'](elf)
 save(dest/'elf-inspection.json',elf_inspection)
 apk=dest/'apk.static';apk.write_bytes(elf);apk.chmod(0o500)
 version=run([str(apk),'--version']).decode().strip();run([str(apk),'--keys-dir',str(keys),'--no-network','verify',str(archive)])
 save(dest/'bootstrap-receipt.json',{'accepted':True,'sha256':sha(raw),'verifier_sha256':sha(elf),'native_version':version,'metadata':meta,'elapsed_seconds':round(time.monotonic()-start,3)})
 for stage in plan['stages'][1:]:
  phase_start=time.monotonic();signal.setitimer(signal.ITIMER_REAL,max(0.1,remaining()));folder=dest/stage['stage'];folder.mkdir(mode=0o700)
  local=copy(ROOT/stage['plan_path'],folder/'plan.json',stage['plan_sha256']);p=json.loads(local.read_text());pins={x['filename']:x for x in stage.get('prior_payload_pins',[])};receipts=[];native_unreviewed=[]
  require(len(p['objects'])==stage['objects'] and sum(x['bytes'] for x in p['objects'])==stage['expected_bytes'],'stage inventory mismatch')
  cached={x['filename']:x['sha256'] for x in continuation['cached_packages']}
  for obj in p['objects']:
   tick();r=records[(obj['repository'],obj['name'],obj['version'])];require(r['A']=='x86_64' and r['C']==obj['index_checksum'] and int(r['S'])==obj['bytes'],'signed repository identity mismatch')
   path=folder/obj['filename'];raw=copy(prior/'APK02'/obj['filename'],path,cached[obj['filename']]).read_bytes() if obj['filename'] in cached else fetch(obj['url'],obj['bytes'],path);pin=sha(raw)
   require(len(raw)==obj['bytes'],'cached size mismatch')
   if pins:require(pin==pins[obj['filename']]['sha256'],'APK01 prior pin mismatch')
   run([str(apk),'--keys-dir',str(keys),'--no-network','verify',str(path)])
   meta,_=control(raw,stage['stage']+'-'+obj['name'])
   require(meta['name']==obj['name'] and meta['version']==obj['version'] and meta['index_checksum']==obj['index_checksum'],'native signed identity mismatch')
   save(folder/(obj['filename']+'.native-observation.json'),{**meta,'repository_architecture':r['A'],'sha256':pin,'native_signature_verified':True})
   require(meta['native_architecture'] in ['x86_64','noarch'],'unexpected native architecture')
   if meta['name']=='ncurses-terminfo-base':
    require({**meta,'repository_architecture':r['A'],'sha256':pin,'native_signature_verified':True}==continuation['approved_native_correction_requested'],'accepted ncurses correction exact identity mismatch')
   if meta['native_architecture']!=r['A']:
    native_unreviewed.append({'name':obj['name'],'version':obj['version'],'repository_architecture':r['A'],'native_architecture':meta['native_architecture'],'sha256':pin,'owner_accepted':meta['name']=='ncurses-terminfo-base'})
   receipts.append({**obj,**meta,'repository_architecture':r['A'],'sha256':pin,'native_signature_verified':True});path.chmod(0o400)
   save(folder/(obj['filename']+'.receipt.json'),receipts[-1])
  index=folder/'native-index.tar.gz';run([str(apk),'--keys-dir',str(keys),'--no-network','index','--output',str(index)]+[str(folder/x['filename']) for x in p['objects']])
  native_plan={**p,'objects':[{**obj,'architecture':rec['native_architecture']} for obj,rec in zip(p['objects'],receipts,strict=True)]}
  runpy.run_path(str(ROOT/'scripts/ci/prepare-input-staging.py'))['index_check'](native_plan,index)
  elapsed=time.monotonic()-phase_start;tick();receipt={'stage':stage['stage'],'accepted':False,'acquisition_completed':True,'owner_acceptance_required':True,'scope':'authenticated exact discovery manifest; native declarations pending owner acceptance; no executable lock/release approval','plan_sha256':stage['plan_sha256'],'objects':receipts,'package_count':len(receipts),'bytes':sum(x['bytes'] for x in receipts),'elapsed_seconds':round(elapsed,3),'native_index_sha256':sha(index.read_bytes()),'unreviewed_native_architectures':native_unreviewed}
  save(folder/'receipt.json',receipt);save(dest/'apk02-final-exact-manifest.json',receipt);stages.append({'stage':stage['stage'],'accepted':False,'acquisition_completed':True,'packages':len(receipts),'bytes':receipt['bytes'],'elapsed_seconds':receipt['elapsed_seconds'],'receipt_sha256':sha((folder/'receipt.json').read_bytes())});print(json.dumps(stages[-1]),flush=True)
 require(count==134 and total==701560790,'final count/byte mismatch')
 status='ACQUISITION_COMPLETE_OWNER_MANIFEST_ACCEPTANCE_PENDING';error=None
except Exception as e:
 status='STOPPED';error=type(e).__name__+': '+str(e);print(error,flush=True)
finally:
 signal.setitimer(signal.ITIMER_REAL,0)
 outcome={'status':status,'error':error,'authorized_plan_sha256':APPROVED,'authorized_continuation_sha256':NEXT_SHA,'APK01_accepted':True,'download_attempts':count,'downloaded_bytes':total,'elapsed_seconds':round(time.monotonic()-start,3),'cumulative_elapsed_seconds':round(prior_seconds+time.monotonic()-start,3),'prior_download_objects':87,'prior_downloaded_bytes':530819645,'persistent_directory':str(dest),'stages':stages,'transfers':transfers,'installation_allowed':False,'policy_active':False}
 save(dest/'outcome.json',outcome)
 manifest={str(p.relative_to(dest)):sha(p.read_bytes()) for p in sorted(dest.rglob('*')) if p.is_file()}
 save(dest/'integrity-manifest.json',manifest)
 for name,digest in manifest.items():require(sha((dest/name).read_bytes())==digest,'persistent integrity mismatch: '+name)
 save(dest/'integrity-verification.json',{'verified_files':len(manifest),'manifest_sha256':sha((dest/'integrity-manifest.json').read_bytes()),'outcome_sha256':sha((dest/'outcome.json').read_bytes()),'all_hashes_match':True})
 print(json.dumps({k:v for k,v in outcome.items() if k!='transfers'}),flush=True);print('integrity_verification_sha256='+sha((dest/'integrity-verification.json').read_bytes()),flush=True)
