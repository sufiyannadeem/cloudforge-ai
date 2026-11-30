"""Source-reviewed model identity contract; no environment or provider overrides."""
import json
from datetime import datetime, timezone
from pathlib import Path
import re

CONTRACT_PATH = Path(__file__).with_name('gemini-model-contract.json')
IDENTITY = re.compile(r'[a-z0-9][a-z0-9._-]{0,127}', re.ASCII)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field')
        result[key] = value
    return result


def approved_contract() -> dict:
    # Approval requires a reviewed source change, not a runtime environment toggle.
    with CONTRACT_PATH.open('rb') as stream:
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError('Model contract exceeds limit')
    contract = json.loads(raw, object_pairs_hook=unique_object)
    fields = {'schema_version', 'approved', 'reviewed_by', 'approved_until', 'request_model', 'response_versions'}
    if (not isinstance(contract, dict) or set(contract) != fields
            or type(contract['schema_version']) is not int or contract['schema_version'] != 1
            or contract['approved'] is not True
            or not isinstance(contract['reviewed_by'], str) or not contract['reviewed_by'].strip()
            or not isinstance(contract['approved_until'], str)):
        raise ValueError('Provider/model approval pending or malformed')
    expiry = datetime.fromisoformat(contract['approved_until'].replace('Z', '+00:00'))
    if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
        raise ValueError('Model contract expired')
    model, versions = contract['request_model'], contract['response_versions']
    if (not isinstance(model, str) or not IDENTITY.fullmatch(model)
            or not isinstance(versions, list) or not 1 <= len(versions) <= 16
            or any(not isinstance(v, str) or not IDENTITY.fullmatch(v) for v in versions)
            or len(set(versions)) != len(versions)):
        raise ValueError('Exact model and returned versions required')
    return contract


def validate_response_identity(response: dict, contract: dict) -> str:
    version = response.get('modelVersion')
    if (not isinstance(version, str) or not IDENTITY.fullmatch(version)
            or version not in contract['response_versions']):
        raise ValueError('Missing or unapproved returned model identity')
    # Some envelopes may also supply a model field. Never tolerate contradictory identities.
    if 'model' in response and response['model'] != contract['request_model']:
        raise ValueError('Substituted model identity')
    return version
