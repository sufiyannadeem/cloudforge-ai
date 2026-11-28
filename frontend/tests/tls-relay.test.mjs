import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import https from 'node:https';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { keypair, relay } from '../runtime/tls-relay.mjs';
const dir=mkdtempSync(join(tmpdir(),'cloudforge-test-tls-'));
execFileSync('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost','-keyout',join(dir,'tls.key'),'-out',join(dir,'tls.crt')],{stdio:'ignore'});
const ca=readFileSync(join(dir,'tls.crt'));
const listen=server=>new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const close=server=>new Promise(resolve=>{server.close(resolve);server.closeAllConnections();});
function request(server,options={},body) { return new Promise((resolve,reject)=>{
 const r=https.request({hostname:'127.0.0.1',servername:'localhost',port:server.address().port,ca,path:'/login',...options},res=>{
  let text='';res.on('data',x=>text+=x);res.on('end',()=>resolve({status:res.statusCode,text,headers:res.headers}));res.on('error',reject);
 });r.on('error',reject);r.end(body);
}); }
test.after(()=>rmSync(dir,{recursive:true,force:true}));
test('TLS health and original host/authorization/cookies survive fixed local forwarding',async()=>{
 const upstream=http.createServer((req,res)=>{assert.equal(req.headers.host,'cloudforge.nadeemsufiyan.in');assert.equal(req.headers.authorization,'fixture');res.setHeader('set-cookie','fixture=1; Secure; HttpOnly');res.end('login');});
 await listen(upstream);const server=relay(keypair(dir),{upstreamPort:upstream.address().port});await listen(server);
 try {const result=await request(server,{headers:{host:'cloudforge.nadeemsufiyan.in',authorization:'fixture'}});assert.equal(result.status,200);assert.equal(result.text,'login');assert.match(result.headers['set-cookie'][0],/Secure/);}
 finally {await close(server);await close(upstream);}
});
test('unavailable backend returns sanitized failure and no DSN or credentials',async()=>{
 const server=relay(keypair(dir),{upstreamPort:1});await listen(server);
 try {const r=await request(server);assert.equal(r.status,502);assert.equal(r.text,'Transport unavailable');}
 finally {await close(server);}
});
test('actual chunked bytes are bounded before buffering and deadline kills slow upstream',async()=>{
 const upstream=http.createServer(req=>req.resume());await listen(upstream);
 const server=relay(keypair(dir),{upstreamPort:upstream.address().port,deadline:100});await listen(server);
 try {assert.equal((await request(server,{method:'POST'},Buffer.alloc(2*1024*1024+1))).status,413);assert.equal((await request(server)).status,504);}
 finally {await close(server);await close(upstream);}
});
test('no arbitrary destination forwarding or missing/corrupt key fallback',async()=>{
 const server=relay(keypair(dir));await listen(server);
 try {assert.equal((await request(server,{path:'https://attacker.invalid/'})).status,400);assert.equal((await request(server,{path:'//attacker.invalid/'})).status,400);assert.equal((await request(server,{path:String.raw`/\attacker.invalid/`})).status,400);assert.throws(()=>keypair(join(dir,'missing')));const bad=join(dir,'bad');writeFileSync(bad,'not a certificate');const original=readFileSync(join(dir,'tls.crt'));writeFileSync(join(dir,'tls.crt'),'invalid');assert.throws(()=>keypair(dir));writeFileSync(join(dir,'tls.crt'),original);}
 finally {await close(server);}
});
test('expired certificate is rejected and response stream cannot exceed its byte budget',async()=>{
 const realNow=Date.now;
 try {Date.now=()=>realNow()+2*86400000;assert.throws(()=>keypair(dir),/Backend TLS unavailable/);}
 finally {Date.now=realNow;}
 const upstream=http.createServer((_,res)=>res.end(Buffer.alloc(16*1024*1024+1)));await listen(upstream);
 const running=relay(keypair(dir),{upstreamPort:upstream.address().port});await listen(running);
 try {await assert.rejects(request(running));}
 finally {await close(running);await close(upstream);}
});
test('Next.js routes, query strings, cookies and authorization survive; SSRF targets are rejected without reaching upstream',async()=>{
 const seen=[];
 const upstream=http.createServer((req,res)=>{
  seen.push({method:req.method,url:req.url,cookie:req.headers.cookie,auth:req.headers.authorization,remote:req.socket.remoteAddress});
  res.end('ok');
 });
 await listen(upstream);
 const server=relay(keypair(dir),{upstreamPort:upstream.address().port});await listen(server);
 try {
  for (const path of ['/_next/static/chunks/main.js','/api/proxy/deployment-service/api/v1/projects?limit=10&next=%2Fhome','/incidents/inc-1?email=a@b.com']) {
   const ok=await request(server,{path,headers:{cookie:'cf_session=abc',authorization:'Bearer tok'}});
   assert.equal(ok.status,200);
  }
  assert.equal(seen.length,3);
  assert.equal(seen[0].url,'/_next/static/chunks/main.js');
  assert.equal(seen[1].url,'/api/proxy/deployment-service/api/v1/projects?limit=10&next=%2Fhome');
  assert.equal(seen[2].cookie,'cf_session=abc');
  assert.equal(seen[2].auth,'Bearer tok');
  assert.ok(seen.every(entry=>entry.remote==='127.0.0.1'));
  for (const bad of [
   'http://169.254.169.254/latest/meta-data/',
   'https://attacker.invalid/steal',
   '//attacker.invalid/path',
   '///attacker.invalid/path',
   '/@attacker.invalid/path',
   '/%40attacker.invalid/path',
   '/login#fragment',
   '/%2e%2e/etc/passwd',
   '/%5cattacker.invalid',
   '/login%0d%0aX-Injected:%201',
   '/bad%ZZencoding',
   '/path//double',
   '/',
  ]) {
   const r=await request(server,{path:bad});
   assert.equal(r.status,bad==='/'?200:400,`unexpected status for ${bad}`);
  }
  const trace=await request(server,{method:'TRACE',path:'/login'});
  assert.equal(trace.status,400);
  assert.equal(seen.length,4);
  assert.throws(()=>relay(keypair(dir),{upstreamPort:0}),RangeError);
  assert.throws(()=>relay(keypair(dir),{upstreamPort:70000}),RangeError);
 } finally {
  await close(server);await close(upstream);
 }
});
