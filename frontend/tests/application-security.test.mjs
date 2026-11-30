import assert from "node:assert/strict";
import test from "node:test";
import { boundedBody, BodyLimitError } from "../src/lib/bounded-body.ts";
import { loginBucket } from "../src/lib/login-admission.ts";
import { browserSecurityHeaders } from "../src/lib/security-headers.ts";

function stream(...chunks) { return new ReadableStream({ start(c) { for (const s of chunks) c.enqueue(new TextEncoder().encode(s)); c.close(); } }); }

test("stream limits reject forged lengths and oversized chunked bodies", async () => {
  for (const length of [null, "1"]) await assert.rejects(boundedBody(stream("1234", "5678"), length, 4, 100), e => e instanceof BodyLimitError && e.status === 413);
  for (const length of ["no", "-1", "1,1", "9007199254740992"]) await assert.rejects(boundedBody(stream("a"), length, 4, 100));
  await assert.rejects(boundedBody(stream("ab"), "1", 4, 100), /mismatch/);
  await assert.rejects(boundedBody(null, "1", 4, 100), /mismatch/);
  assert.equal(new TextDecoder().decode(await boundedBody(stream("ab", "cd"), null, 4, 100)), "abcd");
});

test("absolute read deadline cancels a slow or stalled stream", async () => {
  let cancelled = false;
  const slow = new ReadableStream({ start(c) { c.enqueue(new Uint8Array([1])); }, cancel() { cancelled = true; return new Promise(() => {}); } });
  const start = Date.now();
  await assert.rejects(boundedBody(slow, null, 100, 20), e => e.status === 408);
  assert.ok(cancelled);
  assert.ok(Date.now() - start < 1000);
  await assert.rejects(boundedBody(stream("12345"), null, 4, 100), e => e.status === 413); // response path uses same bound
});

test("proxy identity is opt-in, validated and bounded, including IPv6 spellings", t => {
  const old = process.env.CLOUDFORGE_TRUSTED_PROXY_HOPS;
  t.after(() => { if (old === undefined) delete process.env.CLOUDFORGE_TRUSTED_PROXY_HOPS; else process.env.CLOUDFORGE_TRUSTED_PROXY_HOPS = old; });
  delete process.env.CLOUDFORGE_TRUSTED_PROXY_HOPS;
  assert.equal(loginBucket(new Headers({"x-forwarded-for":"spoofed"})), 1);
  process.env.CLOUDFORGE_TRUSTED_PROXY_HOPS = "2";
  for (const v of ["", "192.0.2.1", "spoofed, 192.0.2.1", "192.0.2.1, 192.0.2.2, 192.0.2.3", "a".repeat(300)]) assert.throws(() => loginBucket(new Headers({"x-forwarded-for":v})));
  const bucket = v => loginBucket(new Headers({"x-forwarded-for":`${v}, 192.0.2.2`}));
  assert.equal(bucket("2001:db8::1"), bucket("2001:0db8:0:0:0:0:0:1"));
  for (let i=0;i<256;i++) { const b=bucket(`192.0.2.${i}`); assert.ok(b>=1 && b<=4096); }
});

test("production CSP permits nonce hydration, forbids framing/eval and enables HSTS", () => {
  const h = browserSecurityHeaders("syntheticNonce", true), csp=h["Content-Security-Policy"];
  assert.match(csp, /script-src 'self' 'nonce-syntheticNonce' 'strict-dynamic'/);
  assert.doesNotMatch(csp, /unsafe-eval/);
  assert.match(csp, /frame-ancestors 'none'/);
  assert.match(csp, /object-src 'none'/);
  assert.equal(h["X-Frame-Options"], "DENY");
  assert.equal(h["Strict-Transport-Security"], "max-age=31536000");
  assert.match(browserSecurityHeaders("dev", false)["Content-Security-Policy"], /unsafe-eval/);
  assert.equal(browserSecurityHeaders("dev", false)["Strict-Transport-Security"], undefined);
});

test("real proxy rejects oversized authenticated requests before signing or fetch", async t => {
  const { readFileSync } = await import("node:fs");
  const { createRequire } = await import("node:module");
  const { default: ts } = await import("typescript");
  const require=createRequire(import.meta.url);
  let signed=0, fetched=0;
  const aliases={
    "@/lib/bounded-body":{boundedBody,BodyLimitError},
    "@/lib/service-identity":{serviceAssertion:()=>{signed++;return "fixture";}},
    "@/lib/server-config":{serviceConfig:{infrastructure:"https://fixture.invalid"}},
    "@/lib/auth":{SESSION_COOKIE:"s",CSRF_COOKIE:"c",verifySessionToken:async()=>({role:"developer",csrf:"c"})},
    "@/lib/csrf":{originMatchesRequest:()=>true,matchesCSRF:()=>true},
  };
  const code=ts.transpileModule(readFileSync(new URL("../src/app/api/proxy/[service]/[...path]/route.ts",import.meta.url),"utf8"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
  const exports={};Function("require","exports",code)(id=>aliases[id]??require(id),exports);
  t.mock.method(globalThis,"fetch",async()=>{fetched++;throw Error("must not fetch");});
  const request={method:"POST",headers:new Headers({"content-length":"1"}),body:stream("x".repeat(65537)),cookies:{get:()=>({value:"fixture"})},nextUrl:new URL("https://fixture.invalid"),url:"https://fixture.invalid"};
  const response=await exports.POST(request,{params:Promise.resolve({service:"infrastructure",path:["api","v1","resources"]})});
  assert.equal(response.status,413);assert.equal(signed,0);assert.equal(fetched,0);
  let cancelled=false;
  t.mock.method(console,"error",()=>{});
  t.mock.method(globalThis,"fetch",async()=>new Response(new ReadableStream({start(c){c.enqueue(new Uint8Array(8*1024*1024+1));},cancel(){cancelled=true;}})));
  const result=await exports.GET({...request,method:"GET",body:null}, {params:Promise.resolve({service:"infrastructure",path:["api","v1","resources"]})});
  assert.equal(result.status,503);assert.ok(cancelled);

  const get = (path) => exports.GET({...request,method:"GET",body:null},
    {params:Promise.resolve({service:"infrastructure",path})});
  let upstream = 0;
  t.mock.method(globalThis,"fetch",async()=>{upstream++;return new Response("<script>fixture()</script>",
    {headers:{"content-type":"text/html","set-cookie":"fixture=1"}});});
  for (const path of [["api","..","debug"], ["api","%2e%2e"], ["api","a/b"], ["api","a\\b"]]) {
    assert.equal((await get(path)).status,400);
  }
  assert.equal(upstream,0);
  const html=await get(["api","v1","resources"]);
  assert.equal(html.status,502);
  assert.doesNotMatch(await html.text(), /fixture/);
  t.mock.method(globalThis,"fetch",async()=>new Response('{"ok":true}',
    {headers:{"content-type":"application/json","set-cookie":"fixture=1"}}));
  const json=await get(["api","v1","resources"]);
  assert.deepEqual(await json.json(),{ok:true});
  assert.equal(json.headers.get("set-cookie"),null);
  assert.equal(json.headers.get("x-content-type-options"),"nosniff");
});
