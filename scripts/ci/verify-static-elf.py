"""Validate ELF64 little-endian x86-64 static executables, including static PIE."""
import struct

def validate_static_elf(raw):
    def need(ok, message):
        if not ok:
            raise ValueError(message)
    need(len(raw) >= 64, 'truncated ELF header')
    need(raw[:7] == b'\x7fELF\x02\x01\x01', 'unsupported ELF format')
    kind, machine, version = struct.unpack_from('<HHI', raw, 16)
    need(kind in (2, 3) and machine == 62 and version == 1, 'unexpected ELF type/architecture/version')
    entry, phoff, shoff = struct.unpack_from('<QQQ', raw, 24)
    ehsize, phsize, phnum, shsize, shnum, shstr = struct.unpack_from('<HHHHHH', raw, 52)
    need(ehsize == 64 and phsize == 56 and 0 < phnum < 65535, 'invalid program header layout')
    need(phoff >= 64 and phoff + phsize * phnum <= len(raw), 'program headers out of bounds')
    if shnum:
        need(shsize == 64 and shoff >= 64 and shoff + shsize * shnum <= len(raw), 'section headers out of bounds')
        need(shstr < shnum, 'invalid section string index')
    else:
        need(shoff == 0 and shstr == 0, 'unsupported extended/malformed sections')
    headers = [struct.unpack_from('<IIQQQQQQ', raw, phoff + i * phsize) for i in range(phnum)]
    loads = [h for h in headers if h[0] == 1]
    need(loads, 'no loadable segments')
    for h in headers:
        typ, flags, offset, vaddr, _, filesz, memsz, align = h
        need(offset <= len(raw) and filesz <= len(raw) - offset, 'segment out of bounds')
        need(align in (0, 1) or align & (align - 1) == 0, 'invalid segment alignment')
        if typ == 1:
            need(filesz <= memsz and vaddr + memsz < 2**64, 'invalid load segment')
            need(align in (0, 1) or (vaddr - offset) % align == 0, 'misaligned load segment')
        need(typ != 3, 'external ELF interpreter denied')
    need(any(h[1] & 1 and h[3] <= entry < h[3] + h[5] for h in loads), 'entry outside executable file-backed segment')
    dynamics = [h for h in headers if h[0] == 2]
    need(len(dynamics) <= 1, 'multiple dynamic segments')
    for h in dynamics:
        offset, filesz = h[2], h[5]
        need(filesz > 0 and filesz % 16 == 0 and filesz <= h[6], 'malformed dynamic segment')
        need(any(l[2] <= offset and offset + filesz <= l[2] + l[5] and h[3] - l[3] == offset - l[2] for l in loads), 'dynamic segment not mapped')
        terminated = False
        for pos in range(offset, offset + filesz, 16):
            tag, value = struct.unpack_from('<qQ', raw, pos)
            need(tag not in (1, 0x7ffffffd, 0x7fffffff, 0x7ffffefb, 0x7ffffefc), 'external dynamic dependency denied')
            if tag == 0:
                terminated = True
                break
        need(terminated, 'unterminated dynamic segment')
    return {'architecture': 'x86_64', 'elf_type': 'static-PIE' if kind == 3 else 'static-EXEC',
            'external_interpreter': False, 'DT_NEEDED': 0, 'dynamic_segment': bool(dynamics)}
