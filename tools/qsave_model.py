"""Persisted play queue format model (patch/qsave.c, docs/modules/queue.md "Persisted queue").

Matches the MIPS little-endian binary layout of:
  - /mnt/mmc/.m1plus/queue      (qsave_hdr_t + optional orig[n] + n track entries)
  - /mnt/mmc/.m1plus/queue-pos  (qsave_pos_t: 16-byte checkpoint)
"""
import struct

MAGIC = 0x3151314D   # "M1Q1" little-endian
VERSION = 1
MAX_TRACKS = 4096
PATH_MAX = 1024
HDR_FMT = '<9I'
HDR_SIZE = struct.calcsize(HDR_FMT)
POS_FMT = '<4I'
POS_SIZE = struct.calcsize(POS_FMT)


def fnv1a(data: bytes, seed: int = 2166136261) -> int:
    h = seed
    for b in data:
        h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return h


def local_type(t: int) -> bool:
    return t == 1 or ((t & 0xF000) == 0xF000 and t <= 0xFFFF)


def encode_snapshot(tracks, pos=0, elapsed=0, play_type=0xF001, orig=None):
    """Encode tracks [(path, cue_start, cue_end), ...] into an M1Q1 snapshot blob."""
    n = len(tracks)
    has_orig = 1 if orig is not None else 0
    body = bytearray()
    if has_orig:
        assert len(orig) == n
        body += struct.pack(f'<{n}I', *orig)
    for path, cs, ce in tracks:
        raw = path.encode('utf-8') + b'\0'
        body += struct.pack('<Iii', len(raw), cs, ce) + raw
    size = HDR_SIZE + len(body)
    hdr0 = struct.pack(HDR_FMT, MAGIC, VERSION, size, 0, n, pos, elapsed, play_type, has_orig)
    buf = bytearray(hdr0 + body)
    checksum = fnv1a(buf)
    struct.pack_into('<I', buf, 12, checksum)
    return bytes(buf), checksum


def decode_snapshot(data: bytes):
    """Decode and validate an M1Q1 snapshot blob; raises ValueError on any corruption."""
    if len(data) < HDR_SIZE:
        raise ValueError('short header')
    magic, ver, size, checksum, n, pos, elapsed, play_type, has_orig = struct.unpack_from(HDR_FMT, data, 0)
    if magic != MAGIC or ver != VERSION:
        raise ValueError('bad magic/version')
    if not (1 <= n <= MAX_TRACKS) or pos >= n or not local_type(play_type) or has_orig not in (0, 1) or elapsed > 0x7FFFFFFF:
        raise ValueError('bad header field')
    if size != len(data):
        raise ValueError('size mismatch')
    check_buf = bytearray(data)
    struct.pack_into('<I', check_buf, 12, 0)
    if fnv1a(check_buf) != checksum:
        raise ValueError('bad checksum')
    off = HDR_SIZE
    orig = None
    if has_orig:
        if off + 4 * n > len(data):
            raise ValueError('short orig')
        orig = list(struct.unpack_from(f'<{n}I', data, off))
        if sorted(orig) != list(range(n)):
            raise ValueError('orig not a permutation')
        off += 4 * n
    tracks = []
    for _ in range(n):
        if off + 12 > len(data):
            raise ValueError('short track header')
        plen, cs, ce = struct.unpack_from('<Iii', data, off)
        off += 12
        if plen < 2 or plen > PATH_MAX or off + plen > len(data):
            raise ValueError('bad path length')
        raw = data[off:off + plen]
        if raw[0:1] != b'/' or raw[-1:] != b'\0' or b'\0' in raw[:-1]:
            raise ValueError('bad path bytes')
        tracks.append((raw[:-1].decode('utf-8'), cs, ce))
        off += plen
    if off != len(data):
        raise ValueError('trailing bytes')
    return {
        'magic': magic, 'version': ver, 'size': size, 'checksum': checksum,
        'n': n, 'pos': pos, 'elapsed': elapsed, 'type': play_type,
        'orig': orig, 'tracks': tracks,
    }


def encode_pos(snapshot_sum: int, pos: int, elapsed: int) -> bytes:
    payload = struct.pack('<3I', snapshot_sum, pos, elapsed)
    return struct.pack('<I', fnv1a(payload)) + payload


def decode_pos(data: bytes):
    if len(data) != POS_SIZE:
        raise ValueError('bad pos size')
    checksum, snap, pos, elapsed = struct.unpack(POS_FMT, data)
    if fnv1a(data[4:]) != checksum or elapsed > 0x7FFFFFFF:
        raise ValueError('bad pos checksum')
    return {'checksum': checksum, 'snapshot': snap, 'pos': pos, 'elapsed': elapsed}
