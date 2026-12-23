#!/usr/bin/env python3
"""Find the methods that touch a given dex string or API reference.

    python3 tools/scan.py APK 'sign='
    python3 tools/scan.py APK 'PackageManager;->getPackageInfo'

Extracts the dex files to a temp dir, then disassembles every method that has
code and reports the ones whose instruction stream mentions the pattern.
"""
import os
import re
import sys
import tempfile
import struct
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from dalvik import Dex  # noqa: E402


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    apk, pat = sys.argv[1], re.compile(sys.argv[2])
    tmp = tempfile.mkdtemp(prefix='frscan-')
    hits = 0
    with zipfile.ZipFile(apk) as z:
        for name in [n for n in z.namelist() if n.startswith('classes') and n.endswith('.dex')]:
            path = os.path.join(tmp, name)
            with open(path, 'wb') as f:
                f.write(z.read(name))
            dex = Dex(path)
            d = dex.data
            for i in range(dex.class_defs_size):
                off = dex.class_defs_off + i * 32
                cls_idx, _acc, sup, ifaces, src, annos, cdata_off, static_vals = \
                    struct.unpack_from('<IIIIIIII', d, off)
                if not cdata_off:
                    continue
                _fields, methods = dex.class_data(cdata_off)
                for _kind, m_idx, _flags, code_off in methods:
                    if not code_off:
                        continue
                    md = dex.get_method(m_idx)
                    try:
                        for _u, text, _n in dex.disasm(code_off):
                            if pat.search(text) or pat.search(md):
                                print(f'{name} code_off={code_off} {md}')
                                hits += 1
                                break
                    except (struct.error, IndexError, ValueError):
                        continue
    print(f'# {hits} hits', file=sys.stderr)


if __name__ == '__main__':
    main()
