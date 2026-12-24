"""Dump Retrofit/annotation metadata for a class: endpoints and params.

    python3 tools/annots.py classes2.dex 'Lcom/dramawave/service/api/a;'

Prints each method with its annotations (@GET/@POST path, @Query and @Body on
the parameters), which is how the API surface and its required fields were
recovered without guessing.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dalvik import Dex, uleb  # noqa: E402


def read_value(dex, off):
    d = dex.data
    hdr = d[off]; off += 1
    vt, va = hdr & 0x1f, hdr >> 5
    if vt == 0x1c:                      # array
        n, off = uleb(d, off)
        arr = []
        for _ in range(n):
            v, off = read_value(dex, off)
            arr.append(v)
        return arr, off
    if vt == 0x1d:                      # nested annotation
        return read_annotation(dex, off)
    if vt == 0x1e:
        return None, off
    if vt == 0x1f:
        return bool(va), off
    n = va + 1
    raw = int.from_bytes(d[off:off + n], 'little'); off += n
    if vt == 0x17:
        return dex.get_str(raw), off
    return raw, off


def read_annotation(dex, off):
    d = dex.data
    t, off = uleb(d, off)
    size, off = uleb(d, off)
    elems = {}
    for _ in range(size):
        name, off = uleb(d, off)
        val, off = read_value(dex, off)
        elems[dex.get_str(name)] = val
    return {'type': dex.get_type(t), 'elems': elems}, off


def annots_of(dex, cls_name):
    c = dex.find_class(cls_name)
    if not c:
        print('class not found'); return
    d = dex.data
    ann_off = struct.unpack_from('<I', d, c['def_off'] + 20)[0]
    if not ann_off:
        print('no annotations dir'); return
    _cls_ann, fields_sz, meths_sz, params_sz = struct.unpack_from('<IIII', d, ann_off)
    off = ann_off + 16 + fields_sz * 8
    for _ in range(meths_sz):
        midx, aset_off = struct.unpack_from('<II', d, off); off += 8
        n, = struct.unpack_from('<I', d, aset_off)
        anns = []
        for i in range(n):
            a_off, = struct.unpack_from('<I', d, aset_off + 4 + i * 4)
            a, _ = read_annotation(dex, a_off + 1)
            if a['type'].startswith('Ldalvik/annotation/Signature;'):
                continue
            anns.append((a['type'].rsplit('/', 1)[-1], a['elems']))
        print(dex.get_method(midx))
        for t, e in anns:
            print('   ', t, e)


if __name__ == '__main__':
    annots_of(Dex(sys.argv[1]), sys.argv[2])
