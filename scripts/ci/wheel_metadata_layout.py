"""Select only a wheel's own top-level metadata; vendored metadata is ordinary data."""
from pathlib import PurePosixPath

def wheel_metadata_paths(names, filename):
    fields=filename.split('-')
    if len(fields)<5 or not filename.endswith('.whl'):
        raise ValueError('invalid wheel filename')
    prefix=fields[0]+'-'+fields[1]+'.dist-info/'
    roots=set()
    for name in names:
        parts=PurePosixPath(name).parts
        if len(parts)>1 and parts[0].endswith('.dist-info'):
            roots.add(parts[0]+'/')
    if roots!={prefix}:
        raise ValueError('unexpected top-level wheel metadata directory')
    required=[prefix+x for x in ['METADATA','WHEEL','RECORD']]
    if any(names.count(path)!=1 for path in required):
        raise ValueError('missing/duplicate top-level wheel metadata')
    return tuple(required)
