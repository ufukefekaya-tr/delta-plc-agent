"""Neutral D8 and AS pointer fixtures. No vendor software or serial target."""
from hashlib import sha256
from pathlib import Path
import struct
import tempfile
import unittest

from universal_plc.delta_files import DeltaFileAdapter, FileTransformError, containers
from universal_plc.delta_files.wpl_sv import SVFileAdapter
from universal_plc.models import PLCError
from universal_plc.service import Service
from tests.delta_files.test_as_container import fixture, SOURCE

SV = dict(vendor='delta', family='DVP', model='DVP28SV', toolchain='wplsoft', project_format='.dvp')
AS = dict(vendor='delta', family='AS', model='AS228P-A', toolchain='ispsoft')


def native(words):
    header = bytearray(256)
    header[:3] = b'W\x01\x01'
    struct.pack_into('<H', header, 12, 15000)
    struct.pack_into('<HH', header, 74, 7, 216)
    payload = struct.pack(f'<{len(words)}H', *words)
    checksum = sum((w >> 8) + ((w & 255) << 8) for w in words)
    struct.pack_into('<H', header, 86, checksum & 65535)
    header[94] = 51
    tail = bytearray(72)
    tail[:20] = (bytes(range(8)) + bytes(2)) * 2
    struct.pack_into('<H4sH', tail, 22, 4, bytes(range(4)), 16)
    struct.pack_into('<H', tail, 46, 24)
    return header + bytes(b ^ 51 for b in payload.ljust(60000, b'\xff')) + tail


def isp(prefix=b'\x08\x00sentinel', source=SOURCE.replace('AS228T', 'AS228P')):
    data = bytearray(fixture(source, prefix))
    struct.pack_into('<I', data, 16, 3011)
    struct.pack_into('<I', data, 0x88, 3 if prefix else 2)
    return bytes(data)


class OfflineFormats(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.service = Service(self.root / 'state', read_roots=[self.root])
        self.path = self.root / 'sample.dvp'

    def inspect_sv(self, data, **args):
        self.path.write_bytes(data)
        return SVFileAdapter().invoke('wpl.inspect', dict(input_path=str(self.path), universal_target=SV, **args))

    def test_catalog_does_not_add_serial_or_cross_model_fallback(self):
        self.assertEqual(self.service.resolve(SV, 'wpl.inspect')['adapter_id'], 'delta.wplsoft.sv')
        for op in ('target.connect', 'project.build', 'wpl.write_dvp', 'deployment.execute'):
            with self.assertRaises(PLCError):
                self.service.resolve(SV, op)
        for model in ('DVP14SS211R', 'DVP28SV11T', 'DVP28SV2'):
            with self.assertRaises(PLCError):
                self.service.resolve(dict(SV, model=model), 'wpl.inspect')
        with self.assertRaises(PLCError):
            self.service.resolve(dict(SV, toolchain='dvpserial', project_format=None))

    def test_workspace_page_integrity_evidence_and_octal_devices(self):
        data = native([0x240a, 0xc508, 15])
        self.path.write_bytes(data)
        digest = sha256(data).hexdigest()
        ws = self.service.workspace_create(SV, str(self.path), digest)

        def page(**args):
            return self.service.invoke(ws['workspace_id'], 'wpl.inspect',
                                       {'input_path': 'baseline.dvp', **args}, ws['context_digest'])

        first = page(limit=2)
        result = first['result']
        self.assertEqual(result['input_sha256'], digest)
        self.assertEqual(result['next_start'], 2)
        self.assertEqual([r['instruction'] for r in result['instructions']], ['LD X12', 'OUT Y10'])
        last = page(start=2)['result']
        self.assertEqual(last['instructions'], [{'step': 2, 'instruction': 'END'}])
        self.assertIsNone(last['next_start'])
        self.assertFalse(result['vendor_compile'] or result['live_execution'] or result['exact_cpu_verified'])
        self.assertEqual(self.service.evidence_read(ws['workspace_id'], first['evidence_id'])['result'], result)
        for args in (dict(limit=0), dict(start=True), dict(start=3), dict(limit=257),
                     dict(output_path='unsafe.dvp'), dict(input_path='../sample.dvp')):
            with self.assertRaises(PLCError):
                page(**args)
        self.assertEqual(self.path.read_bytes(), data)

    def test_counters_comparisons_branches_and_signed_operands(self):
        words = [0x101, 0x8402, 0x8008, 0xfffa, 3, 0x8107, 0x800f, 0x8000,
                 5, 0x8302, 0x8604, 0x8600, 6, 0x83c9, 0x8004, 0x8000, 0x8000, 0x8000,
                 7, 0x86c9, 0x840e, 0x1e1, 0x8604, 0x8402, 0x8000, 0x8000,
                 0x80ff, 0x80ff, 0x80ff, 0x80ff, 0xfffc, 0x1da, 0x8400, 0x8808, 0x820f, 0x8000, 15]
        result = self.inspect_sv(native(words))
        self.assertEqual(result['word_count'], len(words))
        self.assertEqual([r['instruction'] for r in result['instructions']],
                         ['LDP M2', 'MPS', 'TMR T7 K15', 'CNT C2 D2', 'DCNT C201 K4', 'RST C201',
                          'DAND= C201 K-1', 'MPP', 'LD<= K4M0 HF', 'END'])

    def test_invalid_header_protection_and_checksum(self):
        good = native([0x2801, 15])
        for pos in (0, 12, 74, 76, 82, 86, 256, 60256, 60266, 60276, 60278, 60280, 60284, 60302):
            data = good.copy()
            data[pos] ^= 1
            with self.subTest(pos=pos), self.assertRaises(FileTransformError):
                self.inspect_sv(data)
        with self.assertRaises(FileTransformError):
            self.inspect_sv(good[:-1])

    def test_reject_unsupported_instructions_even_beyond_requested_page(self):
        for suffix in ([0x1234, 15], [0x2000, 15], [7, 0x8601, 0x8600, 15],
                       [3, 0x8302, 0x8001, 0x8000, 15], [7, 15], [0xffff],
                       [0x41, 0x8602, 0x8600, 0x8000, 0x8001, 15]):
            with self.subTest(suffix=suffix), self.assertRaises(FileTransformError):
                self.inspect_sv(native([0x2802, *suffix]), limit=1)
        with self.assertRaisesRegex(FileTransformError, 'Missing aligned END'):
            self.inspect_sv(native([0x2802] * 30000))

    def test_as3011_unchanged_keeps_prefix_edits_are_source_only(self):
        for prefix in (b'', b'\x08\x00', b'\x08\x00opaque-prefix'):
            data = isp(prefix)
            c = containers.decode(data)
            self.assertEqual(c.offset, 0xaa + len(prefix))
            same = containers.decode(c.rebuild(c.source))
            self.assertEqual(same.data[0xa4:c.offset-6], prefix)
            changed = c.source.replace(b'Value + 1', b'Value + 5')
            self.assertNotEqual(changed, c.source)
            new = containers.decode(c.rebuild(changed))
            self.assertEqual(new.source, changed)
            self.assertEqual(new.offset, 0xaa)
            self.assertEqual(struct.unpack_from('<III', new.data, 0x98), (0xa4, 0, 0))
            self.assertEqual(struct.unpack_from('<I', new.data, 0x88)[0], 2)

    def test_as3011_bad_pointer_lengths_crc_or_protection_refused(self):
        for prefix in (b'', b'prefix'):
            for pos in [12, 0x7c, 0x94, 0x98, 0x9c, 0xa4+len(prefix), 0xa6+len(prefix)]:
                data = bytearray(isp(prefix))
                data[pos] ^= 1
                with self.subTest(prefix=prefix, pos=pos), self.assertRaises(FileTransformError):
                    containers.decode(bytes(data))
        for content in (SOURCE, SOURCE.replace('AS228T', 'AS228P').replace('FALSE', 'TRUE'),
                        SOURCE.replace('AS228T', 'AS228P\r\nPrj_DT=AS228T')):
            with self.assertRaises(FileTransformError):
                containers.decode(isp(source=content))

    def test_as3011_pack_and_target_binding(self):
        original = self.root / 'neutral.isp'
        original.write_bytes(isp())
        path = self.root / 'export'
        result = self.root / 'packed.isp'
        adapter = DeltaFileAdapter('ispsoft')
        args = dict(input_path=str(original), universal_target=AS)
        with self.assertRaises(FileTransformError):
            adapter.invoke('isp.inspect', {**args, 'universal_target': dict(AS, model='AS228T-A')})
        info = adapter.invoke('isp.unpack', dict(args, output_dir=str(path)))
        self.assertEqual(info['format_version'], 3011)
        editable = path / 'project-source.txt'
        editable.write_text(editable.read_text('utf-8').replace('Value + 1', 'Value + 8'), 'utf-8')
        packed = adapter.invoke('isp.pack', dict(input_dir=str(path), output_path=str(result), universal_target=AS))
        self.assertFalse(packed['source_equal'] or packed['vendor_compile'])
        self.assertIn(b'Value + 8', containers.read_container(result).source)
        self.assertEqual(original.read_bytes(), isp())
