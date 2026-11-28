"""Immutable semantic image entry point; never chooses a default embedding backend."""
import hashlib
import json
import os
from pathlib import Path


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


if __name__=='__main__':
    configure()
    from app.knowledge_config import load_knowledge
    load_knowledge()  # Hash, model/index and corpus checks must pass before serving.
    import uvicorn
    maximum=int(os.getenv('CLOUDFORGE_HTTP_MAX_CONCURRENCY','16'))
    if not 1<=maximum<=16:raise ValueError('Invalid HTTP concurrency bound')
    uvicorn.run('app.main:app',host='0.0.0.0',port=8090,limit_concurrency=maximum,
                timeout_keep_alive=5,timeout_graceful_shutdown=20)
