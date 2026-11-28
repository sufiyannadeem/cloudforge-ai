"""Immutable semantic image entry point; never chooses a default embedding backend."""
import hashlib
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import socket
from contextlib import ExitStack


def configure(root=Path('/semantic')):
    raw=(root/'runtime.json').read_bytes()
    expected=os.environ.get('SEMANTIC_RUNTIME_SHA256','')
    if len(expected)!=64 or hashlib.sha256(raw).hexdigest()!=expected:
        raise ValueError('Semantic runtime contract mismatch')
    config=json.loads(raw)
    required={'AI_EMBEDDING_MODE','AI_EMBEDDING_ARTIFACT_DIR','AI_KNOWLEDGE_DIR',
        'AI_KNOWLEDGE_INDEX_FILE','AI_EMBEDDING_MANIFEST_SHA256',
        'AI_KNOWLEDGE_MANIFEST_SHA256','AI_KNOWLEDGE_INDEX_SHA256'}
    if set(config)!=required or config['AI_EMBEDDING_MODE']!='pretrained-onnx':
        raise ValueError('Exact pretrained runtime required')
    fixed={'AI_EMBEDDING_ARTIFACT_DIR':'/semantic/model','AI_KNOWLEDGE_DIR':'/semantic/corpus',
           'AI_KNOWLEDGE_INDEX_FILE':'/semantic/index.json'}
    if any(config[k]!=v for k,v in fixed.items()):
        raise ValueError('Semantic paths differ from immutable image')
    if any(k in os.environ and os.environ[k]!=v for k,v in config.items()):
        raise ValueError('Semantic configuration override denied')
    os.environ.update(config)
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    return config


def listener_addresses():
    address = IPv4Address(socket.gethostbyname(socket.gethostname()))
    if address.is_unspecified:
        raise ValueError('Semantic service requires a concrete container address')
    return tuple(dict.fromkeys(('127.0.0.1', str(address))))


def serve():
    configure()
    from app.knowledge_config import load_knowledge
    load_knowledge()  # Hash, model/index and corpus checks must pass before serving.
    import uvicorn
    maximum=int(os.getenv('CLOUDFORGE_HTTP_MAX_CONCURRENCY','16'))
    if not 1<=maximum<=16:raise ValueError('Invalid HTTP concurrency bound')
    cert = os.getenv('UVICORN_SSL_CERTFILE')
    key = os.getenv('UVICORN_SSL_KEYFILE')
    if bool(cert) != bool(key):
        raise ValueError('Semantic TLS requires both certificate and private key')
    server = uvicorn.Server(uvicorn.Config('app.main:app', limit_concurrency=maximum,
                                         ssl_certfile=cert, ssl_keyfile=key,
                                         timeout_keep_alive=5, timeout_graceful_shutdown=20))
    with ExitStack() as stack:
        listeners = [stack.enter_context(socket.create_server((host, 8090)))
                     for host in listener_addresses()]
        server.run(sockets=listeners)


if __name__=='__main__':
    serve()
