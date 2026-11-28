"""Keep Trivy finding identities and severity while discarding credential excerpts."""
import json
from pathlib import Path
import sys

FIELDS = {
    'Secrets': ('RuleID', 'Category', 'Severity', 'StartLine', 'EndLine'),
    'Misconfigurations': ('ID', 'AVDID', 'Severity', 'Status'),
    'Vulnerabilities': ('VulnerabilityID', 'PkgName', 'InstalledVersion', 'FixedVersion', 'Severity', 'Status'),
}


def redact(raw):
    report = {'Results': [], 'Metadata': {}}
    if 'ImageID' in raw.get('Metadata', {}):
        report['Metadata']['ImageID'] = raw['Metadata']['ImageID']
    for result in raw['Results']:
        safe = {key: result[key] for key in ('Target', 'Class', 'Type') if key in result}
        for category, fields in FIELDS.items():
            if category in result:
                safe[category] = [{key: finding[key] for key in fields if key in finding}
                                  for finding in result[category] or []]
        report['Results'].append(safe)
    return report


if __name__ == '__main__':
    source, target = map(Path, sys.argv[1:])
    target.write_text(json.dumps(redact(json.loads(source.read_text())), indent=2) + '\n')
