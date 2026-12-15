"""Read-only WPLSoft D8 / family 7 listing for the DVP28SV file profile.

The decoded program and the editor's separate Ladder grid can differ. This
reader has no serial, repair, upload or deployment entry point.
"""
from __future__ import annotations

from pathlib import Path
import struct

from .limits import FileTransformError, digest, read_bytes

_OFFSET = 0x100
_WORDS = 30_000
_END = _OFFSET + 2 * _WORDS
_BITS = {2: 'LD', 3: 'LDI', 4: 'AND', 5: 'ANI', 6: 'OR', 7: 'ORI', 12: 'OUT', 13: 'SET'}
_STACK = {0xfff8: 'ANB', 0xfff9: 'ORB', 0xfffa: 'MPS', 0xfffb: 'MRD', 0xfffc: 'MPP'}
_TIMED = {3: ('TMR', 0x81, 'T', 2), 5: ('CNT', 0x83, 'C', 2), 6: ('DCNT', 0x83, 'C', 4)}
# Opcode -> mnemonic, argument count, words per argument.
_APPS = {
    7: ('RST', 1, 2), 0x101: ('LDP', 1, 2), 0x102: ('LDF', 1, 2), 0x103: ('ANDP', 1, 2),
    0x28: ('MOV', 2, 2), 0x29: ('DMOV', 2, 4), 0x38: ('ADD', 3, 2), 0x39: ('DADD', 3, 4),
    0x3a: ('SUB', 3, 2), 0x3b: ('DSUB', 3, 4), 0x3c: ('MUL', 3, 2), 0x3f: ('DDIV', 3, 4),
    0x41: ('DINC', 1, 4), 0x44: ('WAND', 3, 2), 0x46: ('WOR', 3, 2),
    0x56: ('SFTL', 4, 2), 0x60: ('ZRST', 2, 2), 0xae: ('TO', 4, 2),
    0x1e1: ('DAND=', 2, 4), 0x1e5: ('DAND<', 2, 4), 0x1ed: ('DAND>=', 2, 4),
}
for _base, _op in ((0x1d0, 'LD'), (0x1e0, 'AND'), (0x1f0, 'OR')):
    for _code, _rel in ((0, '='), (2, '>'), (4, '<'), (8, '<>'), (10, '<='), (12, '>=')):
        _APPS[_base + _code] = (_op + _rel, 2, 2)


def _device(value: int) -> str:
    if 0x400 <= value < 0x600:
        return ('X' if value < 0x500 else 'Y') + format(value & 255, 'o')
    if 0x600 <= value < 0x700:
        return f'T{value - 0x600}'
    if 0x800 <= value < 0xe00:
        return f'M{value - 0x800}'
    raise FileTransformError('Unknown SV bit device')


def _argument(words: tuple[int, ...]) -> str:
    if all(w >> 8 == 0x80 for w in words):
        raw = bytes(w & 255 for w in words)
        return 'K' + str(int.from_bytes(raw, 'little', signed=True))
    if len(words) == 4 and words[2:] != (0x8000, 0x8000):
        raise FileTransformError('Unknown wide or indirect operand')
    a, b = words[:2]
    value = (a & 255) | ((b & 255) << 8)
    tags = a >> 8, b >> 8
    if tags == (0x86, 0x86) and value % 2 == 0:
        return f'D{value // 2}'
    if a >> 8 == 0x86 and b == 0x8402 and (a & 255) % 4 == 0 and (a & 255) <= 220:
        return f'C{200 + (a & 255) // 4}'
    if a >> 8 == 0x86 and b == 0x840e:
        return f'C{a & 255}'
    if tags == (0x84, 0x80):
        return _device(value)
    if tags == (0x84, 0x88) and 0x800 <= value < 0xe00:
        return 'K4' + _device(value)
    if tags == (0x82, 0x80) and len(words) == 2:
        return f'H{value:X}'
    raise FileTransformError('Unsupported or unaligned SV operand')


def _instruction(words: tuple[int, ...], pc: int) -> tuple[int, str]:
    op = words[pc]
    if op in _STACK:
        return pc + 1, _STACK[op]
    if op >> 12 in _BITS:
        return pc + 1, _BITS[op >> 12] + ' ' + _device(op & 0xfff)
    if op in _TIMED:
        name, tag, letter, width = _TIMED[op]
        end = pc + 2 + width
        if end > len(words) or words[pc + 1] >> 8 != tag:
            raise FileTransformError('Invalid timer/counter operand')
        return end, f'{name} {letter}{words[pc + 1] & 255} ' + _argument(words[pc + 2:end])
    if op not in _APPS:
        raise FileTransformError(f'Unsupported SV opcode {op:04X} at word {pc}')
    name, count, width = _APPS[op]
    end = pc + 1 + count * width
    if end > len(words):
        raise FileTransformError('Truncated SV instruction')
    args = [_argument(words[i:i + width]) for i in range(pc + 1, end, width)]
    return end, ' '.join([name, *args])


def _listing(data: bytes) -> tuple[list[dict], int, int]:
    if (len(data) < _END + 72 or data[:3] != b'W\x01\x01' or
            struct.unpack_from('<HH', data, 0x4a) != (7, 0xd8) or
            struct.unpack_from('<H', data, 12)[0] * 4 != 2 * _WORDS):
        raise FileTransformError('Expected D8 family 7 with a 30000-word program area')
    tail = data[_END:_END + 72]
    blank = bytes(range(8)) + b'\0\0'
    if (data[0x52] or tail[:20] != blank * 2 or tail[20:22] != b'\0\0' or
            tail[24:28] != bytes(range(4)) or
            [struct.unpack_from('<H', tail, n)[0] for n in (22, 28, 46)] != [4, 16, 24]):
        raise FileTransformError('Protected or unsupported D8 metadata')
    image = bytes(value ^ data[0x5e] for value in data[_OFFSET:_END])
    words = struct.unpack(f'<{_WORDS}H', image)
    rows = []
    pc = 0
    while pc < _WORDS:
        if words[pc] == 15:
            rows.append(dict(step=pc, instruction='END'))
            checksum = sum(struct.unpack_from(f'>{pc + 1}H', image)) & 0xffff
            if checksum != struct.unpack_from('<H', data, 0x56)[0]:
                raise FileTransformError('SV program checksum mismatch')
            return rows, pc + 1, checksum
        end, text = _instruction(words, pc)
        rows.append(dict(step=pc, instruction=text))
        pc = end
    raise FileTransformError('Missing aligned END in SV program')


class SVFileAdapter:
    def capabilities(self) -> list[dict]:
        return [dict(operation='wpl.inspect', implementation='available', qualification='software',
                     description='Read an unprotected DVP28SV D8 program. Use input_path and optional start, limit (1..256).')]

    def invoke(self, operation: str, arguments: dict) -> dict:
        if operation != 'wpl.inspect' or not isinstance(arguments, dict):
            raise FileTransformError('Only wpl.inspect is available')
        if set(arguments) - {'universal_target', 'input_path', 'start', 'limit'}:
            raise FileTransformError('Unexpected SV inspection argument')
        target = arguments.get('universal_target')
        if (not isinstance(target, dict) or target.get('vendor') != 'delta' or
                target.get('family') != 'DVP' or target.get('model') != 'DVP28SV' or
                target.get('toolchain') not in (None, 'wplsoft') or
                target.get('project_format') not in (None, '.dvp')):
            raise FileTransformError('Expected a DVP28SV WPLSoft file target')
        path = arguments.get('input_path')
        if not isinstance(path, str) or Path(path).suffix.lower() != '.dvp':
            raise FileTransformError('Expected a .dvp input_path')
        start, limit = arguments.get('start', 0), arguments.get('limit', 128)
        if type(start) is not int or start < 0 or type(limit) is not int or not 1 <= limit <= 256:
            raise FileTransformError('Invalid instruction page')
        data = read_bytes(path)
        rows, count, checksum = _listing(data)
        if start >= len(rows):
            raise FileTransformError('Start exceeds instruction listing')
        stop = min(start + limit, len(rows))
        return dict(ok=True, operation=operation, toolchain='wplsoft', evidence_kind='FILE_INSPECTION',
                    input_sha256=digest(data), vendor_compile=False, live_execution=False,
                    family_code=7, format_version='D8', exact_cpu_verified=False,
                    word_count=count, checksum=f'{checksum:04X}', checksum_valid=True,
                    instruction_count=len(rows), instructions=rows[start:stop],
                    next_start=stop if stop < len(rows) else None,
                    scope='Active program through END only. Ladder grid and comments are not verified.')
