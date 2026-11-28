// Fixed-destination pod-local transport adapter, not an Ingress controller.
// No Kubernetes/AWS API access, route configuration or request buffering.
import https from 'node:https';
import http from 'node:http';
import tls from 'node:tls';
import { createConnection, isIPv4 } from 'node:net';
import { X509Certificate } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { Transform } from 'node:stream';
import { pathToFileURL } from 'node:url';

function bounded(maximum) {
  let count = 0;
  return new Transform({ transform(chunk, encoding, done) {
    count += chunk.length;
    done(count > maximum ? new Error('Transport byte limit') : null, count > maximum ? undefined : chunk);
  } });
}
function headers(input) {
  const excluded = new Set(['connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te', 'trailer', 'transfer-encoding', 'upgrade']);
  for (const name of String(input.connection || '').split(',')) excluded.add(name.trim().toLowerCase());
  return Object.fromEntries(Object.entries(input).filter(([name]) => !excluded.has(name.toLowerCase())));
}
export function keypair(directory) {
  const cert = readFileSync(`${directory}/tls.crt`), key = readFileSync(`${directory}/tls.key`);
  const leaf = new X509Certificate(cert), now = Date.now();
  if (!(Date.parse(leaf.validFrom) <= now && now < Date.parse(leaf.validTo))) throw new Error('Backend TLS unavailable');
  tls.createSecureContext({ cert, key, minVersion: 'TLSv1.2' }); // rejects key mismatch/corruption
  return { cert, key, minVersion: 'TLSv1.2' };
}
const LOOPBACK_HOST = '127.0.0.1';
const ALLOWED_METHODS = new Set(['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS']);

function validatedTarget(requestTarget) {
  if (typeof requestTarget !== 'string' || requestTarget.length === 0 || requestTarget.length > 8192) return null;
  if (!requestTarget.startsWith('/') || requestTarget.startsWith('//')) return null;
  if (!/^\/[\x21-\x7E]*$/.test(requestTarget) || requestTarget.includes('\\') || requestTarget.includes('#')) return null;
  if (/%(?![0-9A-Fa-f]{2})/.test(requestTarget) || /%(?:0[0-9a-f]|1[0-9a-f]|7f|5c)/i.test(requestTarget)) return null;
  const queryIndex = requestTarget.indexOf('?');
  const rawPath = queryIndex === -1 ? requestTarget : requestTarget.slice(0, queryIndex);
  if (rawPath.includes('//') || rawPath.includes('@') || /%40/i.test(rawPath)) return null;
  for (const segment of rawPath.slice(1).split('/')) {
    let decoded;
    try { decoded = decodeURIComponent(segment); }
    catch { return null; }
    if (decoded === '.' || decoded === '..' || decoded.includes('\\')) return null;
  }
  let parsed;
  try { parsed = new URL(requestTarget, `http://${LOOPBACK_HOST}`); }
  catch { return null; }
  if (parsed.origin !== `http://${LOOPBACK_HOST}` || parsed.protocol !== 'http:'
      || parsed.hostname !== LOOPBACK_HOST || parsed.port !== '' || parsed.username || parsed.password || parsed.hash) return null;
  return requestTarget;
}
export function relay(credentials, { upstreamPort = 3000, deadline = 45000 } = {}) {
  if (!Number.isInteger(upstreamPort) || upstreamPort < 1 || upstreamPort > 65535) {
    throw new RangeError('Invalid upstream loopback port');
  }
  if (!Number.isFinite(deadline) || deadline <= 0) {
    throw new RangeError('Invalid relay deadline');
  }
  const destination = Object.freeze({
    protocol: 'http:',
    host: LOOPBACK_HOST,
    hostname: LOOPBACK_HOST,
    family: 4,
    port: upstreamPort,
  });
  const socketOptions = Object.freeze({ host: LOOPBACK_HOST, port: upstreamPort, family: 4 });
  const server = https.createServer({ ...credentials, minVersion: 'TLSv1.2', handshakeTimeout: 5000, maxHeaderSize: 16384 }, (req, res) => {
    // Never forward CONNECT, upgrades or absolute-form requests to a user destination.
    const method = String(req.method || '').toUpperCase();
    const target = validatedTarget(req.url);
    if (!target || !ALLOWED_METHODS.has(method)) {
      res.writeHead(400, { 'content-type': 'text/plain' }); res.end('Invalid request'); return;
    }
    const input = bounded(2 * 1024 * 1024), output = bounded(16 * 1024 * 1024);
    const upstream = http.request({
      ...destination,
      path: target,
      method,
      headers: headers(req.headers),
      createConnection: () => createConnection(socketOptions),
    });
    let ended = false;
    const timer = setTimeout(() => fail(504), deadline);
    function fail(status = 502) {
      if (ended) return; ended = true; clearTimeout(timer);
      upstream.destroy(); input.destroy(); output.destroy(); req.unpipe(input);
      if (!res.headersSent) { res.writeHead(status, { 'content-type': 'text/plain', connection: 'close' }); res.end('Transport unavailable'); }
      else res.destroy();
    }
    input.on('error', () => fail(413)); output.on('error', () => fail(502));
    req.on('aborted', () => fail()); req.on('error', () => fail()); upstream.on('error', () => fail());
    upstream.on('response', response => {
      response.on('error', () => fail()); response.on('aborted', () => fail());
      res.writeHead(response.statusCode || 502, headers(response.headers));
      response.pipe(output).pipe(res);
    });
    res.on('finish', () => { ended = true; clearTimeout(timer); });
    res.on('close', () => { clearTimeout(timer); upstream.destroy(); input.destroy(); output.destroy(); });
    req.pipe(input).pipe(upstream);
  });
  server.requestTimeout = 15000; server.headersTimeout = 10000; server.keepAliveTimeout = 5000; server.maxConnections = 128;
  server.on('upgrade', (_, socket) => socket.destroy()); server.on('connect', (_, socket) => socket.destroy());
  return server;
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const directory = '/etc/cloudforge/frontend-tls';
  const server = relay(keypair(directory));
  const sockets = new Set();
  server.on('connection', socket => { sockets.add(socket); socket.on('close', () => sockets.delete(socket)); });
  // Projected Secret rotations are read atomically by Kubernetes; transient mismatch
  // fails closed instead of silently continuing with an expired/corrupt certificate.
  const rotation = setInterval(() => {
    try { server.setSecureContext(keypair(directory)); }
    catch { clearInterval(rotation); server.close(); for (const socket of sockets) socket.destroy(); process.exitCode = 1; }
  }, 10000);
  const address = process.env.CLOUDFORGE_FRONTEND_POD_IP;
  if (!isIPv4(address) || address === '0.0.0.0') throw new Error('Frontend TLS requires a concrete pod IP');
  server.listen(30443, address);
  process.on('SIGTERM', () => {
    clearInterval(rotation); server.close();
    setTimeout(() => { for (const socket of sockets) socket.destroy(); }, 45000).unref();
  });
}
