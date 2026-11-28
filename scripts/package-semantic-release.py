#!/usr/bin/env python3
"""Prepare local, hash-approved semantic inputs. No network, approval or publication."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy

ROOT = Path(__file__).resolve().parents[1]
ACQUIRE = runpy.run_path(str(ROOT/'scripts/ci/acquire-integration-inputs.py'))
WORKSPACE = runpy.run_path(str(ROOT/'scripts/review_workspace.py'))


def sha(path):
    with WORKSPACE['open_review_file'](path) as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validate(root, lock, expected_source):
    """Archive hash is checked by prepare BEFORE extraction; validate inner bindings too."""
    if not re.fullmatch('[0-9a-f]{40}', expected_source):
        raise ValueError('Exact semantic preparation source required')
    provenance = json.loads((root/'provenance.json').read_bytes())
    if (provenance.get('source_sha') != expected_source
            or provenance.get('repository') != 'sufiyannadeem/cloudforge-ai'
            or provenance.get('acquisition_lock_sha256') != sha(ROOT/'ci/integration-acquisition.json')
            or provenance.get('corpus_source_sha256') != lock['semantic']['preparation']['corpus_source_sha256']):
        raise ValueError('Semantic provenance mismatch')
    config = json.loads((root/'configuration.json').read_bytes())
    if config.get('AI_EMBEDDING_MODE') != 'pretrained-onnx' or config.get('AIOPS_GLIBC_BASE') != lock['semantic']['glibc_base']:
        raise ValueError('Pretrained glibc profile required; no fallback')
    bindings = {'RAG_EMBEDDING_LOCK_SHA256':'wheels/requirements-embeddings.lock',
        'AI_EMBEDDING_MANIFEST_SHA256':'model/manifest.json',
        'AI_KNOWLEDGE_MANIFEST_SHA256':'corpus/manifest.json',
        'AI_KNOWLEDGE_INDEX_SHA256':'index.json'}
    for key, name in bindings.items():
        if config.get(key) != sha(root/name):
            raise ValueError('Semantic component integrity mismatch')
    manifest = json.loads((root/'model/manifest.json').read_bytes())
    if (manifest.get('model_id') != lock['semantic']['preparation']['model_id']
            or manifest.get('revision') != lock['semantic']['preparation']['revision']):
        raise ValueError('Model identity mismatch')
    for name, item in lock['semantic']['preparation']['files'].items():
        if sha(root/'model'/name) != item['sha256'] or manifest['files'][name] != item['sha256']:
            raise ValueError('Model source mismatch')
    source = json.loads((ROOT/'ci/semantic-corpus/source-manifest.json').read_bytes())
    corpus = json.loads((root/'corpus/manifest.json').read_bytes())
    if corpus.get('schema_version') != 2 or set(corpus['documents']) != set(source['files']):
        raise ValueError('Corpus inventory mismatch')
    for name, digest in source['files'].items():
        if sha(root/'corpus'/name) != digest or corpus['documents'][name]['sha256'] != digest:
            raise ValueError('Corpus integrity mismatch')
    index = json.loads((root/'index.json').read_bytes())
    if index.get('model_manifest_sha256') != config['AI_EMBEDDING_MANIFEST_SHA256']:
        raise ValueError('Index/model mismatch')
    # Exact archive SHA also binds wheels and every index vector. Resolution remains
    # a mandatory offline pip --require-hashes check during the actual image build.
    return config


def prepare(archive, output, expected_source, expected_candidate=None):
    expected = (expected_candidate or os.getenv('SEMANTIC_CANDIDATE_SHA256') or '').strip()
    output = WORKSPACE['checked_path'](output)
    lock = json.loads((ROOT/'ci/integration-acquisition.json').read_bytes())
    with WORKSPACE['open_review_file'](archive, extra_roots=(Path('/opt/cloudforge'),)) as stream:
        if (not re.fullmatch(r'[0-9a-f]{64}', expected) or expected == '0' * 64
                or os.fstat(stream.fileno()).st_size > 400*1024*1024
                or hashlib.file_digest(stream, 'sha256').hexdigest() != expected):
            raise ValueError('Approved candidate archive unavailable or corrupt')
        stream.seek(0)
        ACQUIRE['unpack'](None, output, 'tar.gz', archive_stream=stream)
    config = validate(output, lock, expected_source)
    # Build context contains no dependencies, wheel tools or operational knowledge
    # outside the explicit semantic contexts. UID 10001 can read all packaged files.
    for path in output.rglob('*'):
        path.chmod(0o755 if path.is_dir() else 0o644)
    env = {'AI_EMBEDDING_MODE':'pretrained-onnx',
        'AI_EMBEDDING_ARTIFACT_DIR':'/semantic/model',
        'AI_KNOWLEDGE_DIR':'/semantic/corpus', 'AI_KNOWLEDGE_INDEX_FILE':'/semantic/index.json',
        **{key:config[key] for key in ['AI_EMBEDDING_MANIFEST_SHA256','AI_KNOWLEDGE_MANIFEST_SHA256','AI_KNOWLEDGE_INDEX_SHA256']}}
    (output/'runtime.json').write_text(json.dumps(env,sort_keys=True)+'\n')
    (output/'release-binding.json').write_text(json.dumps(dict(candidate_sha256=expected,
        preparation_source=expected_source, acquisition_sha256=sha(ROOT/'ci/integration-acquisition.json'),
        configuration_sha256=sha(output/'configuration.json'),provenance_sha256=sha(output/'provenance.json'),
        runtime_sha256=sha(output/'runtime.json')),sort_keys=True)+'\n')
    return config


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--preparation-source',required=True)
    parser.add_argument('--expected-candidate')
    args=parser.parse_args()
    prepare(args.archive,args.output,args.preparation_source,args.expected_candidate)
