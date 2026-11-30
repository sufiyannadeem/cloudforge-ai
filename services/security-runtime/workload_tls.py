"""Per-workload mTLS TCP bridge with explicit peer identity and atomic rotation.

Each generation directory contains ca.crt, tls.crt, tls.key. Operator atomically
replaces the `current` symlink. Contexts are rebuilt for every new connection;
old streams expire after at most one hour. No catch-and-fallback to old credentials.
All application HTTP is confined to loopback by the accompanying pod contract.
"""
import asyncio
from pathlib import Path
import ssl
import time
from connect_proxy import relay, Denied


class Credentials:
    def __init__(self, directory):
        self.directory = Path(directory)

    def context(self, server=False):
        # Resolve exactly one immutable generation to avoid mixing files on rotation.
        projected = self.directory/'..data'
        generation = (projected if projected.is_symlink() else self.directory).resolve(strict=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
        context.options |= ssl.OP_NO_TICKET
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.verify_mode = ssl.CERT_REQUIRED
        if not server:
            context.check_hostname = True
        context.load_verify_locations(str(generation/'ca.crt'))
        context.load_cert_chain(str(generation/'tls.crt'), str(generation/'tls.key'))
        return context


def peer_identity(certificate, allowed):
    names = {value for kind, value in certificate.get('subjectAltName', []) if kind == 'DNS'}
    matched = names.intersection(allowed)
    if len(matched) != 1:
        raise Denied('workload peer identity')
    return matched.pop()


class Bridge:
    def __init__(self, credentials, allowed_peers, backend_port):
        self.credentials, self.allowed_peers, self.backend_port = credentials, set(allowed_peers), backend_port
        self.active = 0

    def server_context(self):
        context = self.credentials.context(server=True)
        # New contexts replace trust as well as certificates: removed roots do not accumulate.
        def select(ssl_socket, name, initial):
            try:
                ssl_socket.context = self.credentials.context(server=True)
            except (OSError, ssl.SSLError):
                return ssl.ALERT_DESCRIPTION_INTERNAL_ERROR
        context.sni_callback = select
        return context

    async def tunnel(self, left_reader, left_writer, right_reader, right_writer):
        tasks = []
        try:
            async with asyncio.timeout(3600):
                tasks = [asyncio.create_task(relay(left_reader,right_writer,[0],idle_timeout=3600)),asyncio.create_task(relay(right_reader,left_writer,[0],idle_timeout=3600))]
                done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
        finally:
            for task in tasks:task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            for writer in [left_writer,right_writer]:
                writer.close()

    async def incoming(self, reader, writer):
        if self.active >= 16:
            writer.close();return
        self.active += 1
        try:
            peer_identity(writer.get_extra_info('peercert') or {},self.allowed_peers)
            remote,upstream=await asyncio.wait_for(asyncio.open_connection('127.0.0.1',self.backend_port),3)
            await self.tunnel(reader,writer,remote,upstream)
        except (ValueError,OSError,TimeoutError):
            writer.close()
        finally:
            self.active -= 1

    async def outgoing(self, reader, writer, host, identity, port=8443):
        # Local listeners are always 127.0.0.1; no cross-pod plaintext listener.
        if self.active >= 16:
            writer.close();return
        self.active += 1
        try:
            context=self.credentials.context()
            remote,upstream=await asyncio.wait_for(asyncio.open_connection(host,port,ssl=context,server_hostname=identity,ssl_handshake_timeout=5),8)
            await self.tunnel(reader,writer,remote,upstream)
        except (ValueError,OSError,TimeoutError):
            writer.close()
        finally:
            self.active -= 1


async def serve(config):
    import ipaddress
    credentials=Credentials(config['credentials'])
    bridge=Bridge(credentials,config['allowed_peers'],config['backend_port'])
    servers=[await asyncio.start_server(bridge.incoming,'0.0.0.0',8443,ssl=bridge.server_context(),ssl_handshake_timeout=5,backlog=16)]
    for target in config['outbound']:
        async def handle(reader,writer,target=target):
            await bridge.outgoing(reader,writer,target['host'],target['identity'])
        servers.append(await asyncio.start_server(handle,'127.0.0.1',target['local_port'],backlog=16))
    try:
        await asyncio.gather(*(server.serve_forever() for server in servers))
    finally:
        for server in servers:server.close()


if __name__=='__main__':
    import argparse
    from connect_proxy import load_config
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);a=p.parse_args()
    config=load_config(a.config, root="/etc/runtime")
    asyncio.run(serve(config))
