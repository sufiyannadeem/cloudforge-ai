import importlib.util
from pathlib import Path
import struct
import unittest
spec = importlib.util.spec_from_file_location('elf_guard', Path(__file__).resolve().parents[1] / 'scripts/ci/verify-static-elf.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def fixture(pie=True, dynamic=True):
    raw = bytearray(512)
    raw[:16] = b'\x7fELF\x02\x01\x01' + bytes(9)
    struct.pack_into('<HHIQQQIHHHHHH', raw, 16, 3 if pie else 2, 62, 1, 0x400080, 64, 0, 0, 64, 56, 2 if dynamic else 1, 0, 0, 0)
    struct.pack_into('<IIQQQQQQ', raw, 64, 1, 5, 0, 0x400000, 0, 512, 512, 4096)
    if dynamic:
        struct.pack_into('<IIQQQQQQ', raw, 120, 2, 6, 256, 0x400100, 0, 32, 32, 8)
        struct.pack_into('<qQqQ', raw, 256, 0x6ffffffb, 0x8000000, 0, 0)
    return raw

class ELFGuardTests(unittest.TestCase):
    def reject(self, raw):
        with self.assertRaises(ValueError): m.validate_static_elf(raw)
    def test_static_pie_with_dynamic_segment(self): self.assertEqual(m.validate_static_elf(fixture())['elf_type'], 'static-PIE')
    def test_static_exec_without_dynamic(self): self.assertEqual(m.validate_static_elf(fixture(False, False))['elf_type'], 'static-EXEC')
    def test_interpreter(self):
        r=fixture();struct.pack_into('<I',r,120,3);self.reject(r)
    def test_needed(self):
        r=fixture();struct.pack_into('<q',r,256,1);self.reject(r)
    def test_auxiliary_dependency(self):
        r=fixture();struct.pack_into('<q',r,256,0x7ffffffd);self.reject(r)
    def test_wrong_architecture(self):
        r=fixture();struct.pack_into('<H',r,18,183);self.reject(r)
    def test_wrong_class_or_endian(self):
        for pos in (4,5):
            r=fixture();r[pos]=0;self.reject(r)
    def test_truncated_header(self): self.reject(b'\x7fELF')
    def test_truncated_program_table(self): self.reject(fixture()[:150])
    def test_segment_bounds(self):
        r=fixture();struct.pack_into('<Q',r,120+32,9999);self.reject(r)
    def test_unterminated_dynamic(self):
        r=fixture();struct.pack_into('<q',r,272,21);self.reject(r)
    def test_malformed_dynamic_size(self):
        r=fixture();struct.pack_into('<Q',r,120+32,31);self.reject(r)
    def test_unmapped_dynamic(self):
        r=fixture();struct.pack_into('<Q',r,120+16,0x500100);self.reject(r)
    def test_invalid_entry(self):
        r=fixture();struct.pack_into('<Q',r,24,0x500000);self.reject(r)
    def test_bad_program_entry_size(self):
        r=fixture();struct.pack_into('<H',r,54,55);self.reject(r)
    def test_load_memory_smaller_than_file(self):
        r=fixture();struct.pack_into('<Q',r,64+40,1);self.reject(r)

if __name__ == '__main__': unittest.main()
