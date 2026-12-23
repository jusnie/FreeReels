#!/usr/bin/env python3
"""Build a control APK: the emulator/signature gate bypass only.

The shipped `FreeReels-Yasuda-unlocked.apk` carries the paywall patches *and*
the gate bypass. This tool takes that APK and reverts just the paywall group
(PlayUnlockLayer, the episode-list padlock, PlayContentDetailFragment.L0),
keeping the two EmulatorNoticeDialog patches, then re-signs the archive.

It exists to answer one question on the emulator: when the app still answers
every content request with "Authentication failed or unauthorized", is that
caused by the paywall patches? If the control build is rejected the same way,
the 401 is the server refusing the client, not something we broke.

Usage: python3 tools/unpatch_guard.py [IN.apk] [OUT.apk]
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import unlock_patch as up  # noqa: E402  (reuses rebuild/patch_dex plumbing)

SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'FreeReels-Yasuda-unlocked.apk')
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, '_work', 'FreeReels-guardonly.apk')

# everything that is not part of the security/emulator bypass
PAYWALL_MARKERS = ('PlayUnlockLayer', 'padlock', 'PlayContentDetailFragment')


def main():
    if not os.path.exists(SRC):
        raise SystemExit(f'apk not found: {SRC}')
    os.makedirs(os.path.dirname(OUT) or '.', exist_ok=True)

    # reverse the paywall patches: swap old/new bytes
    reversed_patches = []
    for entry, code_off, unit, old_hex, new_hex, label in up.PATCHES:
        if any(m in label for m in PAYWALL_MARKERS):
            reversed_patches.append((entry, code_off, unit, new_hex, old_hex,
                                     'revert ' + label))
    if not reversed_patches:
        raise SystemExit('no paywall patches found to revert')

    up.PATCHES = reversed_patches
    import zipfile
    zin = zipfile.ZipFile(SRC)
    patched, log = {}, []
    for n in [x for x in zin.namelist() if x.startswith('classes') and x.endswith('.dex')]:
        data, applied = up.patch_dex(zin.read(n), n)
        if applied:
            patched[n] = data
            log.extend(f'{n}: {a}' for a in applied)

    tmp = OUT + '.unsigned'
    up.rebuild(SRC, tmp, patched)
    import struct
    import package_sign as ps
    key, cert = ps.ensure_key()
    raw = open(tmp, 'rb').read()
    eocd = raw.rfind(b'PK\x05\x06')
    cd_off = struct.unpack_from('<I', raw, eocd + 16)[0]
    signed, digest, _ = ps.sign_v2(raw, cd_off, eocd, key, cert)
    open(OUT, 'wb').write(signed)
    os.remove(tmp)
    ps.verify_v2(signed)
    print('\n'.join(log))
    print(f'wrote {OUT} ({len(signed)} bytes, v2 digest {digest.hex()[:16]}…, verify OK)')


if __name__ == '__main__':
    main()
