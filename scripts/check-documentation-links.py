#!/usr/bin/env python3
"""Check local Markdown link targets without fetching external URLs or running code."""
import argparse
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit


def check(root):
    root=Path(root).resolve()
    findings=[]
    for path in sorted(root.rglob('*.md')):
        if any(x in path.relative_to(root).parts for x in ('.git','.venv','node_modules','.next','.terraform')):
            continue
        raw=path.read_text(errors='replace')
        for line, text in enumerate(raw.splitlines(),1):
            for match in re.finditer(r'!?\[[^\]]*\]\(([^)]+)\)',text):
                value=match.group(1).split(' "',1)[0].strip('<>')
                href=urlsplit(value)
                if href.scheme or href.netloc or not href.path:
                    continue
                target=root/unquote(href.path).lstrip('/') if href.path.startswith('/') else path.parent/unquote(href.path)
                if not target.exists():
                    findings.append({'source':str(path.relative_to(root)),'line':line,'target':href.path})
    return findings


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    args=parser.parse_args();findings=check(args.root)
    print(json.dumps({'broken_links':findings,'count':len(findings)},indent=2))
    raise SystemExit(bool(findings))


if __name__=='__main__':main()
