"""Authenticated TLS-only CONNECT proxy. Opaque tunnels, no TLS interception.

Run only with an operator-enrolled policy and a workload TLS certificate. The
listener refuses plaintext. No wildcard hosts, implicit proxy or ambient creds.
"""
import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import socket
import ssl
import stat
import time


class Denied(ValueError):
    pass


CONFIG_LIMIT = 1024 * 1024


def load_config(value, *, root):
    """Read an operator JSON config. Kubernetes Secret symlinks are followed only to a
    regular, root- or service-owned target that is not writable by group/other, and the
    target is opened without following links so it cannot be swapped after validation."""
    raw = os.fspath(value)
    if (not isinstance(raw, str) or not raw.startswith('/') or '\\' in raw
            or any(ord(c) < 32 for c in raw)
            or any(part in ('', '.', '..') for part in raw[1:].split('/'))):
        raise ValueError('Absolute config path required')
    from pathlib import Path
    boundary = Path(root)
    candidate = Path(raw)

    if (not boundary.is_absolute()
            or boundary == Path("/")
            or not candidate.is_relative_to(boundary)
            or candidate == boundary):
        raise ValueError("Config outside authorized root")

    trusted = boundary.resolve(strict=True)
    if trusted != boundary or not trusted.is_dir():
        raise ValueError("Invalid config root")

    target = candidate.resolve(strict=True)
    if not target.is_relative_to(trusted):
        raise ValueError("Config target escapes authorized root")
    fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0))
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid not in (0, os.getuid())
                or info.st_mode & 0o022):
            raise ValueError('Regular owner-protected config required')
        parent = os.stat(os.path.dirname(target))
        if parent.st_mode & 0o022 and not parent.st_mode & stat.S_ISVTX:
            raise ValueError('Writable config directory denied')
        data = stream.read(CONFIG_LIMIT + 1)
    if len(data) > CONFIG_LIMIT:
        raise ValueError('Config size limit exceeded')
    return json.loads(data)


def host_name(value):
    if not isinstance(value, str) or len(value) > 253 or value != value.lower():
        raise Denied('hostname')
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?', value) or '..' in value or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',label) for label in value.split('.')):
        raise Denied('hostname')
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return value
    raise Denied('literal address')


class Policy:
    def __init__(self, config):
        if config.get('version') != 1 or not config.get('principals'):
            raise Denied('unenrolled policy')
        self.principals = config['principals']
        if not isinstance(self.principals,dict) or not 1 <= len(self.principals) <= 64:
            raise Denied('bounded principal enrollment')
        for principal, item in self.principals.items():
            if not re.fullmatch('[a-z0-9-]{1,64}', principal):
                raise Denied('principal')
            if not re.fullmatch('[0-9a-f]{64}', item['credential_sha256']) or not item['destinations']:
                raise Denied('credential enrollment')
            for host, networks in item['destinations'].items():
                host_name(host)
                if not networks:
                    raise Denied('destination networks')
                for network in networks:
                    n = ipaddress.ip_network(network, strict=True)
                    if n.prefixlen < (24 if n.version == 4 else 64) or n.is_loopback or n.is_link_local or n.is_multicast or n.is_unspecified:
                        raise Denied('unsafe destination network')
        self.global_limit = asyncio.Semaphore(32)
        self.principal_limits = {p: asyncio.Semaphore(4) for p in self.principals}

    def authenticate(self, authorization):
        if not authorization.startswith('Basic '):
            raise Denied('authentication')
        try:
            decoded = base64.b64decode(authorization[6:], validate=True).decode('ascii')
            principal, secret = decoded.split(':', 1)
        except (ValueError, UnicodeError):
            raise Denied('authentication') from None
        item = self.principals.get(principal)
        candidate = hashlib.sha256(secret.encode()).hexdigest()
        if not item or len(secret) < 32 or not hmac.compare_digest(candidate, item['credential_sha256']):
            raise Denied('authentication')
        return principal

    async def resolve(self, principal, host, port):
        if port != 443 or host not in self.principals[principal]['destinations']:
            raise Denied('destination')
        networks = [ipaddress.ip_network(n) for n in self.principals[principal]['destinations'][host]]
        result = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM), 3)
        addresses = {entry[4][0] for entry in result}
        if not addresses or len(addresses) > 16:
            raise Denied('DNS')
        # Reject the entire DNS answer if ANY result falls outside reviewed CIDRs.
        for address in addresses:
            ip = ipaddress.ip_address(address)
            if (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified
                    or (isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped)):
                raise Denied('DNS address')
            if not any(ip in n for n in networks):
                raise Denied('DNS rebinding')
        return sorted(addresses)[0] # dial literal: never resolve this hostname again


async def relay(reader, writer, budget, idle_timeout=30):
    while True:
        data = await asyncio.wait_for(reader.read(65536), idle_timeout)
        if not data:
            return
        budget[0] += len(data)
        if budget[0] > 128*1024*1024:
            raise Denied('byte limit')
        writer.write(data)
        await asyncio.wait_for(writer.drain(), 10)


class ConnectProxy:
    def __init__(self, policy, audit):
        self.policy, self.audit = policy, audit
        self.active = 0

    async def handle(self, reader, writer):
        if self.active >= 32:
            writer.close()
            return
        self.active += 1
        upstream = None
        established = False
        principal, outcome = 'unauthenticated', 'denied'
        started = time.monotonic()
        try:
            if not writer.get_extra_info('ssl_object'):
                raise Denied('TLS required')
            header = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 5)
            if len(header) > 8192:
                raise Denied('header limit')
            lines = header.decode('ascii').split('\r\n')
            match = re.fullmatch(r'CONNECT ([a-z0-9.-]+):443 HTTP/1\.[01]', lines[0])
            if not match:
                raise Denied('CONNECT only')
            host = host_name(match.group(1))
            fields = {}
            for line in lines[1:-2]:
                key, value = line.split(':', 1)
                key = key.lower()
                if key in fields or key not in {'host', 'proxy-authorization', 'proxy-connection', 'user-agent'}:
                    raise Denied('ambiguous header')
                fields[key] = value.strip()
            if fields.get('host', host+':443') != host+':443':
                raise Denied('authority mismatch')
            principal = self.policy.authenticate(fields.get('proxy-authorization', ''))
            # Bound semaphore WAIT too: overload cannot leave unbounded queued sockets.
            async with asyncio.timeout(2):
                await self.policy.global_limit.acquire()
            try:
                async with asyncio.timeout(2):
                    await self.policy.principal_limits[principal].acquire()
                try:
                    address = await self.policy.resolve(principal, host, 443)
                    remote_reader, upstream = await asyncio.wait_for(asyncio.open_connection(address, 443), 5)
                    established = True
                    writer.write(b'HTTP/1.1 200 Connection Established\r\n\r\n')
                    await writer.drain()
                    # No authentication headers are sent to the destination.
                    async with asyncio.timeout(300):
                        tasks = [asyncio.create_task(relay(reader, upstream, [0])), asyncio.create_task(relay(remote_reader, writer, [0]))]
                        try:
                            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                            for task in done:
                                task.result()
                        finally:
                            for task in tasks:
                                task.cancel()
                            await asyncio.gather(*tasks, return_exceptions=True)
                    outcome = 'closed'
                finally:
                    self.policy.principal_limits[principal].release()
            finally:
                self.policy.global_limit.release()
        except (ValueError, OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            if not established:
                writer.write(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
        finally:
            # Never log request, hostname, headers, tokens, payload or exception text.
            self.audit({'principal':principal, 'outcome':outcome, 'duration_ms':int((time.monotonic()-started)*1000)})
            for stream in [upstream, writer]:
                if stream:
                    stream.close()
                    try:
                        await asyncio.wait_for(stream.wait_closed(), 3)
                    except (OSError, TimeoutError):
                        pass
            self.active -= 1


async def serve(config, certificate, key, host='0.0.0.0', port=8443):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certificate, key)
    policy = Policy(config)
    proxy = ConnectProxy(policy, lambda record: print(json.dumps(record), flush=True))
    # Reserve a slot BEFORE accept/TLS handshake. start_server alone would only
    # cap authenticated handlers and leave unauthenticated TLS handshakes unbounded.
    loop = asyncio.get_running_loop()
    listener = socket.socket(socket.AF_INET6 if ':' in host else socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.setblocking(False)
    listener.bind((host, port));listener.listen(32)
    slots = asyncio.Semaphore(32)
    tasks = set()
    async def accepted(connection):
        try:
            reader = asyncio.StreamReader(limit=8192)
            protocol = asyncio.StreamReaderProtocol(reader)
            transport, _ = await loop.connect_accepted_socket(lambda:protocol, connection,
                ssl=context, ssl_handshake_timeout=5, ssl_shutdown_timeout=3)
            writer = asyncio.StreamWriter(transport, protocol, reader, loop)
            await proxy.handle(reader, writer)
        except (OSError, TimeoutError):
            connection.close()
        finally:
            slots.release()
    try:
        while True:
            await slots.acquire()
            try:
                connection, _ = await loop.sock_accept(listener)
            except BaseException:
                slots.release();raise
            task=asyncio.create_task(accepted(connection));tasks.add(task);task.add_done_callback(tasks.discard)
    finally:
        listener.close()
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)



if __name__ == '__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--policy',required=True);p.add_argument('--cert',required=True);p.add_argument('--key',required=True)
    a=p.parse_args()
    config = load_config(a.policy, root="/etc/policy")
    asyncio.run(serve(config,a.cert,a.key))
