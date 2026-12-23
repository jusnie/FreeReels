#!/usr/bin/env python3
"""FreeReels "all episodes unlocked" patch set.

Takes the FreeReels-Yasuda.apk base build and produces a repacked, re-signed APK
with the per-episode paywall removed:

  * PlayUnlockLayer.j0()Z              -> return false  (pay/VIP overlay never renders)
  * PlayUnlockLayer.b0(Episode;Z)Z     -> return true   (episode treated as playable)
  * EpisodesListFragment list adapter  -> padlock icon always GONE
  * PlayContentDetailFragment.L0(I)V   -> drop the "watch earlier episodes first"
                                          guard and the "index >= unlockedCount"
                                          paywall branch (every index takes the play path)

Only in-place, same-length Dalvik patches are used, so no offset/string/index table
in the dex moves. Every patched dex gets its SHA-1 signature + adler32 checksum
recomputed; the zip is rewritten (order/compression preserved, resources.arsc
4-byte aligned) and re-signed with APK Signature Scheme v2.

Usage:  python3 tools/unlock_patch.py [BASE.apk] [OUT.apk]
"""
import hashlib
import os
import struct
import sys
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

BASE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'FreeReels-Yasuda.apk')
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, '_work', 'FreeReels-Yasuda-unlocked.apk')

# (dex entry, code_off, unit index, original bytes, replacement bytes, label)
PATCHES = [
    ('classes7.dex', 7271200, 0, '54c0012b', '12000f00',
     'PlayUnlockLayer.j0()Z -> return false'),
    ('classes7.dex', 7269428, 0, '6e10ef770200', '12100f000000',
     'PlayUnlockLayer.b0(Episode;Z)Z -> return true'),
    ('classes7.dex', 7269428, 3, '0c00', '0000',
     'PlayUnlockLayer.b0: neutralise orphaned move-result in dead code'),
    ('classes9.dex', 6946748, 192, '34420300', '28030000',
     'episode list padlock -> GONE (goto 195)'),
    ('classes11.dex', 8026616, 0, '20c0f921', '62009b7d',
     'EmulatorNoticeDialog.B0 (security/emulator check) -> Boolean.FALSE (not blocked)'),
    ('classes11.dex', 8026616, 2, '38001100', '11000000',
     'EmulatorNoticeDialog.B0 -> return-object (chained with the sget-object above)'),
    ('classes10.dex', 7385756, 0, '6200e53f', '12100f00',
     'SignatureValidationStatus.isAllowed() -> always true (mod signature)'),
    ('classes11.dex', 8027300, 0, '1a0078c3', '0e000000',
     'EmulatorNoticeDialog.F4 -> return-void (no "use a real device" block/exit)'),
    ('classes12.dex', 8122312, 79, 'd80303ff', '280a0000',
     'PlayContentDetailFragment.L0: skip "watch earlier episodes" guard (goto 89)'),
    ('classes12.dex', 8122312, 99, '34310400', '28040000',
     'PlayContentDetailFragment.L0: every index takes the play path (goto 103)'),
]


def find_code_off(data, code_off):
    regs, ins, outs, tries, dbg, insns_sz = struct.unpack_from('<HHHHII', data, code_off)
    return code_off + 16, insns_sz


def patch_dex(data, dex_name):
    data = bytearray(data)
    applied = []
    for entry, code_off, unit, old_hex, new_hex, label in PATCHES:
        if entry != dex_name:
            continue
        insns, size = find_code_off(data, code_off)
        at = insns + unit * 2
        cur = bytes(data[at:at + len(old_hex) // 2]).hex()
        if cur != old_hex:
            raise SystemExit(f'{dex_name}: unexpected bytes at unit {unit} of {label}: {cur} != {old_hex}')
        data[at:at + len(new_hex) // 2] = bytes.fromhex(new_hex)
        applied.append(label)
    if not applied:
        return bytes(data), []
    # dex header: signature = SHA-1 over data[32:], checksum = adler32 over data[12:]
    data[12:32] = hashlib.sha1(bytes(data[32:])).digest()
    struct.pack_into('<I', data, 8, zlib.adler32(bytes(data[12:])) & 0xFFFFFFFF)
    return bytes(data), applied


def dos_time(t):
    y, mo, d, h, mi, s = t
    return ((h << 11) | (mi << 5) | (s // 2)), (((y - 1980) << 9) | (mo << 5) | d)


def align_extra(name, offset, compress_type):
    """Pad the local extra field so stored payloads stay aligned (zipalign rules)."""
    if compress_type != zipfile.ZIP_STORED:
        return b''
    want = 4096 if name.startswith('lib/') and name.endswith('.so') else 4
    base = offset + 30 + len(name.encode()) + 4  # +4: 2-byte extra id/len header we always add
    pad = (-base) % want
    return struct.pack('<HH', 0x0000, pad) + b'\x00' * pad


def rebuild(src, dst, patched):
    zin = zipfile.ZipFile(src)
    out = open(dst, 'wb')
    written = 0
    cd = []  # (name_bytes, extra, dt, dst_, method, flags, crc, csize, usize, local_off)
    try:
        for zi in zin.infolist():
            data = patched.get(zi.filename)
            if data is None:
                data = zin.read(zi.filename)
            name = zi.filename.encode()
            extra = align_extra(zi.filename, written, zi.compress_type)
            crc = zlib.crc32(data) & 0xFFFFFFFF
            if zi.compress_type == zipfile.ZIP_STORED:
                payload = data
            else:
                co = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
                payload = co.compress(data) + co.flush()
            csize, usize = len(payload), len(data)
            dt, dst_ = dos_time(zi.date_time)
            flags = 0x0800  # UTF-8 names
            local = struct.pack('<IHHHHHIIIHH', 0x04034B50, 20, flags, zi.compress_type,
                                dt, dst_, crc, csize, usize, len(name), len(extra))
            local_off = written
            out.write(local)
            out.write(name)
            out.write(extra)
            out.write(payload)
            written += len(local) + len(name) + len(extra) + len(payload)
            cd.append((name, extra, dt, dst_, zi.compress_type, flags, crc, csize, usize, local_off))
        cd_off = written
        for name, extra, dt, dst_, method, flags, crc, csize, usize, local_off in cd:
            hdr = struct.pack('<IHHHHHHIIIHHHHHII', 0x02014B50, 20, 20, flags, method,
                              dt, dst_, crc, csize, usize, len(name), len(extra),
                              0, 0, 0, 0o644 << 16, local_off)
            out.write(hdr)
            out.write(name)
            out.write(extra)
            written += len(hdr) + len(name) + len(extra)
        out.write(struct.pack('<IHHHHIIH', 0x06054B50, 0, 0, len(cd), len(cd),
                              written - cd_off, cd_off, 0))
    finally:
        out.close()


def main():
    if not os.path.exists(BASE):
        raise SystemExit(f'base apk not found: {BASE}')
    if os.path.dirname(OUT):
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
    zin = zipfile.ZipFile(BASE)
    names = [n for n in zin.namelist() if n.startswith('classes') and n.endswith('.dex')]
    patched = {}
    log = []
    for n in names:
        data, applied = patch_dex(zin.read(n), n)
        if applied:
            patched[n] = data
            log.extend(f'{n}: {a}' for a in applied)
    tmp = OUT + '.unsigned'
    rebuild(BASE, tmp, patched)

    import package_sign as ps
    key, cert = ps.ensure_key()
    raw = open(tmp, 'rb').read()
    eocd = raw.rfind(b'PK\x05\x06')
    cd_off = struct.unpack_from('<I', raw, eocd + 16)[0]
    signed, digest, block = ps.sign_v2(raw, cd_off, eocd, key, cert)
    open(OUT, 'wb').write(signed)
    os.remove(tmp)
    ps.verify_v2(signed)
    print('\n'.join(log))
    print(f'wrote {OUT} ({len(signed)} bytes, v2 digest {digest.hex()[:16]}…, verify OK)')


if __name__ == '__main__':
    main()
