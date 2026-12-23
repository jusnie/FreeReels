"""Minimal Dalvik disassembler + DEX reader for targeted patching."""
import struct

def uleb(buf, off):
    val = 0; shift = 0
    while True:
        b = buf[off]; off += 1
        val |= (b & 0x7f) << shift
        if (b & 0x80) == 0: break
        shift += 7
    return val, off

OPS = {}
def _set(a, b, names, fmt):
    for i, n in enumerate(names):
        OPS[a+i] = (n, fmt)

_set(0x00, 0x00, ['nop'], '10x')
_set(0x01, 0x01, ['move'], '12x')
_set(0x02, 0x02, ['move/from16'], '22x')
_set(0x03, 0x03, ['move/16'], '32x')
_set(0x04, 0x04, ['move-wide'], '12x')
_set(0x05, 0x05, ['move-wide/from16'], '22x')
_set(0x06, 0x06, ['move-wide/16'], '32x')
_set(0x07, 0x07, ['move-object'], '12x')
_set(0x08, 0x08, ['move-object/from16'], '22x')
_set(0x09, 0x09, ['move-object/16'], '32x')
_set(0x0a, 0x0d, ['move-result','move-result-wide','move-result-object','move-exception'], '11x')
_set(0x0e, 0x0e, ['return-void'], '10x')
_set(0x0f, 0x11, ['return','return-wide','return-object'], '11x')
_set(0x12, 0x12, ['const/4'], '11n')
_set(0x13, 0x13, ['const/16'], '21s')
_set(0x14, 0x14, ['const'], '31i')
_set(0x15, 0x15, ['const/high16'], '21h')
_set(0x16, 0x16, ['const-wide/16'], '21s')
_set(0x17, 0x17, ['const-wide/32'], '31i')
_set(0x18, 0x18, ['const-wide'], '51l')
_set(0x19, 0x19, ['const-wide/high16'], '21h')
_set(0x1a, 0x1a, ['const-string'], '21c')
_set(0x1b, 0x1b, ['const-string/jumbo'], '31c')
_set(0x1c, 0x1c, ['const-class'], '21c')
_set(0x1d, 0x1d, ['monitor-enter'], '11x')
_set(0x1e, 0x1e, ['monitor-exit'], '11x')
_set(0x1f, 0x1f, ['check-cast'], '21c')
_set(0x20, 0x20, ['instance-of'], '22c')
_set(0x21, 0x21, ['array-length'], '12x')
_set(0x22, 0x22, ['new-instance'], '21c')
_set(0x23, 0x23, ['new-array'], '22c')
_set(0x24, 0x24, ['filled-new-array'], '35c')
_set(0x25, 0x25, ['filled-new-array/range'], '3rc')
_set(0x26, 0x26, ['fill-array-data'], '31t')
_set(0x27, 0x27, ['throw'], '11x')
_set(0x28, 0x28, ['goto'], '10t')
_set(0x29, 0x29, ['goto/16'], '20t')
_set(0x2a, 0x2a, ['goto/32'], '30t')
_set(0x2b, 0x2b, ['packed-switch'], '31t')
_set(0x2c, 0x2c, ['sparse-switch'], '31t')
_set(0x2d, 0x31, ['cmpl-float','cmpg-float','cmpl-double','cmpg-double','cmp-long'], '23x')
_set(0x32, 0x37, ['if-eq','if-ne','if-lt','if-ge','if-gt','if-le'], '22t')
_set(0x38, 0x3d, ['if-eqz','if-nez','if-ltz','if-gez','if-gtz','if-lez'], '21t')
_set(0x44, 0x4a, ['aget','aget-wide','aget-object','aget-boolean','aget-byte','aget-char','aget-short'], '23x')
_set(0x4b, 0x51, ['aput','aput-wide','aput-object','aput-boolean','aput-byte','aput-char','aput-short'], '23x')
_set(0x52, 0x58, ['iget','iget-wide','iget-object','iget-boolean','iget-byte','iget-char','iget-short'], '22c')
_set(0x59, 0x5f, ['iput','iput-wide','iput-object','iput-boolean','iput-byte','iput-char','iput-short'], '22c')
_set(0x60, 0x66, ['sget','sget-wide','sget-object','sget-boolean','sget-byte','sget-char','sget-short'], '21c')
_set(0x67, 0x6d, ['sput','sput-wide','sput-object','sput-boolean','sput-byte','sput-char','sput-short'], '21c')
_set(0x6e, 0x72, ['invoke-virtual','invoke-super','invoke-direct','invoke-static','invoke-interface'], '35c')
_set(0x74, 0x78, ['invoke-virtual/range','invoke-super/range','invoke-direct/range','invoke-static/range','invoke-interface/range'], '3rc')
_set(0x7b, 0x8f, ['neg-int','not-int','neg-long','not-long','neg-float','neg-double',
                   'int-to-long','int-to-float','int-to-double','long-to-int','long-to-float','long-to-double',
                   'float-to-int','float-to-long','float-to-double','double-to-int','double-to-long','double-to-float',
                   'int-to-byte','int-to-char','int-to-short'], '12x')
_set(0x90, 0x9a, ['add-int','sub-int','mul-int','div-int','rem-int','and-int','or-int','xor-int','shl-int','shr-int','ushr-int'], '23x')
_set(0x9b, 0xa5, ['add-long','sub-long','mul-long','div-long','rem-long','and-long','or-long','xor-long','shl-long','shr-long','ushr-long'], '23x')
_set(0xa6, 0xaa, ['add-float','sub-float','mul-float','div-float','rem-float'], '23x')
_set(0xab, 0xaf, ['add-double','sub-double','mul-double','div-double','rem-double'], '23x')
_set(0xb0, 0xba, ['add-int/2addr','sub-int/2addr','mul-int/2addr','div-int/2addr','rem-int/2addr','and-int/2addr','or-int/2addr','xor-int/2addr','shl-int/2addr','shr-int/2addr','ushr-int/2addr'], '12x')
_set(0xbb, 0xbf, ['add-long/2addr','sub-long/2addr','mul-long/2addr','div-long/2addr','rem-long/2addr'], '12x')
_set(0xc0, 0xc5, ['and-long/2addr','or-long/2addr','xor-long/2addr','shl-long/2addr','shr-long/2addr','ushr-long/2addr'], '12x')
_set(0xc6, 0xca, ['add-float/2addr','sub-float/2addr','mul-float/2addr','div-float/2addr','rem-float/2addr'], '12x')
_set(0xcb, 0xcf, ['add-double/2addr','sub-double/2addr','mul-double/2addr','div-double/2addr','rem-double/2addr'], '12x')
_set(0xd0, 0xd7, ['add-int/lit16','rsub-int/lit16','mul-int/lit16','div-int/lit16','rem-int/lit16','and-int/lit16','or-int/lit16','xor-int/lit16'], '22s')
_set(0xd8, 0xe2, ['add-int/lit8','rsub-int/lit8','mul-int/lit8','div-int/lit8','rem-int/lit8','and-int/lit8','or-int/lit8','xor-int/lit8','shl-int/lit8','shr-int/lit8','ushr-int/lit8'], '22b')
OPS[0xfa] = ('invoke-custom', '35c')
OPS[0xfb] = ('invoke-custom/range', '3rc')
OPS[0xfc] = ('const-method-handle', '21c')
OPS[0xfd] = ('const-method-type', '21c')
OPS[0xfe] = ('invoke-polymorphic', '45cc')
OPS[0xff] = ('invoke-polymorphic/range', '4rcc')

LEN = {'10x':1,'12x':1,'11n':1,'11x':1,'10t':1,'20t':2,'22x':2,'21t':2,'21s':2,'21h':2,'21c':2,
       '23x':2,'22b':2,'22t':2,'22s':2,'22c':2,'30t':3,'32x':3,'31i':3,'31t':3,'31c':3,
       '35c':3,'3rc':3,'51l':5,'45cc':4,'4rcc':4}

class Dex:
    def __init__(self, path):
        with open(path,'rb') as f: self.data = f.read()
        d = self.data
        (self.string_ids_size, self.string_ids_off) = struct.unpack_from('<II', d, 56)
        (self.type_ids_size, self.type_ids_off) = struct.unpack_from('<II', d, 64)
        (self.proto_ids_size, self.proto_ids_off) = struct.unpack_from('<II', d, 72)
        (self.field_ids_size, self.field_ids_off) = struct.unpack_from('<II', d, 80)
        (self.method_ids_size, self.method_ids_off) = struct.unpack_from('<II', d, 88)
        (self.class_defs_size, self.class_defs_off) = struct.unpack_from('<II', d, 96)

    def get_str(self, idx):
        off = struct.unpack_from('<I', self.data, self.string_ids_off + idx*4)[0]
        _, off = uleb(self.data, off)
        end = self.data.index(b'\x00', off)
        return self.data[off:end].decode('utf-8', errors='replace')

    def get_type(self, idx):
        return self.get_str(struct.unpack_from('<I', self.data, self.type_ids_off + idx*4)[0])

    def get_proto(self, idx):
        shorty_idx, ret_idx, params_off = struct.unpack_from('<III', self.data, self.proto_ids_off + idx*12)
        ret = self.get_type(ret_idx)
        params = []
        if params_off:
            sz = struct.unpack_from('<I', self.data, params_off)[0]
            for i in range(sz):
                t = struct.unpack_from('<H', self.data, params_off+4+i*2)[0]
                params.append(self.get_type(t))
        return f'({"".join(params)}){ret}'

    def get_method(self, idx):
        c, p, n = struct.unpack_from('<HHI', self.data, self.method_ids_off + idx*8)
        return f'{self.get_type(c)}->{self.get_str(n)}{self.get_proto(p)}'

    def get_field(self, idx):
        c, t, n = struct.unpack_from('<HHI', self.data, self.field_ids_off + idx*8)
        return f'{self.get_type(c)}->{self.get_str(n)}:{self.get_type(t)}'

    def class_data(self, data_off):
        d = self.data; off = data_off
        sf, off = uleb(d, off); iff, off = uleb(d, off)
        dm, off = uleb(d, off); vm, off = uleb(d, off)
        fields = []
        for count in (sf, iff):
            f = 0
            for _ in range(count):
                x, off = uleb(d, off); f += x
                a, off = uleb(d, off)
                fields.append((f, a))
        methods = []
        for kind, sz in (('direct', dm), ('virtual', vm)):
            m = 0
            for _ in range(sz):
                x, off = uleb(d, off); m += x
                a, off = uleb(d, off)
                co, off = uleb(d, off)
                methods.append((kind, m, a, co))
        return fields, methods

    def find_class(self, name):
        for i in range(self.class_defs_size):
            c_off = self.class_defs_off + i*32
            cls_idx, access, sup, int_off, src, ann, doff, svo = struct.unpack_from('<IIIIIIII', self.data, c_off)
            if self.get_type(cls_idx) == name:
                return dict(cls_idx=cls_idx, access=access, superclass=self.get_type(sup) if sup != 0xffffffff else None,
                            source=self.get_str(src) if src != 0xffffffff else None,
                            data_off=doff, static_values_off=svo, annotations_off=ann, def_off=c_off, interfaces_off=int_off)
        return None

    def disasm(self, code_off):
        """Yield (unit_offset, mnemonic_str, unit_length)."""
        d = self.data
        regs, ins, outs, tries, dbg, insns_sz = struct.unpack_from('<HHHHII', d, code_off)
        raw = d[code_off+16 : code_off+16+insns_sz*2]
        u = 0
        while u < insns_sz:
            op = raw[u*2]
            if op == 0x00 and u+1 < insns_sz and raw[u*2+1] != 0:
                ident = raw[u*2+1]
                try:
                    if ident == 0x01 and u+4 <= insns_sz:
                        esz, = struct.unpack_from('<H', raw, u*2+2); size, = struct.unpack_from('<I', raw, u*2+4)
                        plen = 4 + (size*esz+1)//2
                        if u + plen <= insns_sz:
                            yield u, f'payload fill-array-data element_width={esz} size={size}', plen
                            u += plen; continue
                    if ident == 0x02 and u+2 <= insns_sz:
                        size, = struct.unpack_from('<H', raw, u*2+2)
                        plen = 2 + size*4 + 2
                        if u + plen <= insns_sz:
                            yield u, f'payload packed-switch size={size}', plen
                            u += plen; continue
                    if ident == 0x03 and u+2 <= insns_sz:
                        size, = struct.unpack_from('<H', raw, u*2+2)
                        plen = 2 + size*4
                        if u + plen <= insns_sz:
                            yield u, f'payload sparse-switch size={size}', plen
                            u += plen; continue
                except struct.error:
                    pass
            name_fmt = OPS.get(op)
            if not name_fmt:
                yield u, f'UNKNOWN opcode 0x{op:02x}', 1
                u += 1; continue
            name, fmt = name_fmt
            n = LEN[fmt]
            if u + n > insns_sz:
                yield u, f'{name} <truncated>', insns_sz - u
                break
            units = struct.unpack_from('<' + 'H'*n, raw, u*2)
            s = self._fmt(name, fmt, units, u, insns_sz, raw)
            yield u, s, n
            u += n

    def _fmt(self, name, fmt, units, u, insns_sz, raw):
        u0 = units[0]
        if fmt == '10x':
            return name
        if fmt == '11x':
            return f'{name} v{u0 >> 8}'
        if fmt == '12x':
            return f'{name} v{(u0 >> 8) & 0xf}, v{(u0 >> 12) & 0xf}'
        if fmt == '11n':
            a = (u0 >> 8) & 0xf
            lit = (u0 >> 12) & 0xf
            if lit >= 8: lit -= 16
            return f'{name} v{a}, #{lit}'
        if fmt == '10t':
            off = u0 >> 8
            if off >= 128: off -= 256
            return f'{name} {u + off}  (+{off})'
        if fmt == '20t':
            off = units[1]
            if off >= 32768: off -= 65536
            return f'{name} {u + off}  (+{off})'
        if fmt == '30t':
            off = units[1] | (units[2] << 16)
            if off >= 1 << 31: off -= 1 << 32
            return f'{name} {u + off}  (+{off})'
        if fmt == '22x':
            return f'{name} v{u0 >> 8}, v{units[1]}'
        if fmt == '32x':
            return f'{name} v{units[1]}, v{units[2]}'
        if fmt == '21s':
            lit = units[1]
            if lit >= 32768: lit -= 65536
            return f'{name} v{u0 >> 8}, #{lit}'
        if fmt == '21h':
            lit = units[1] << 16
            if lit >= 1 << 31: lit -= 1 << 32
            return f'{name} v{u0 >> 8}, #{lit}'
        if fmt == '31i':
            lit = units[1] | (units[2] << 16)
            if lit >= 1 << 31: lit -= 1 << 32
            return f'{name} v{u0 >> 8}, #{lit}'
        if fmt == '51l':
            return f'{name} v{u0 >> 8}, #{units[1] | (units[2] << 16) | (units[3] << 32) | (units[4] << 48)}'
        if fmt == '21c':
            idx = units[1]
            if name.startswith('const-string'):
                ref = repr(self.get_str(idx))
            elif name in ('new-instance', 'check-cast', 'const-class'):
                ref = self.get_type(idx)
            elif name.startswith('sget') or name.startswith('sput'):
                ref = self.get_field(idx)
            else:
                ref = f'#{idx}'
            return f'{name} v{u0 >> 8}, {ref}'
        if fmt == '31c':
            return f'{name} v{u0 >> 8}, {self.get_str(units[1] | (units[2] << 16))!r}'
        if fmt == '22c':
            a = (u0 >> 8) & 0xf
            b = (u0 >> 12) & 0xf
            if name == 'instance-of' or name == 'new-array':
                ref = self.get_type(units[1])
            elif name.startswith('iget') or name.startswith('iput'):
                ref = self.get_field(units[1])
            else:
                ref = f'#{units[1]}'
            return f'{name} v{a}, v{b}, {ref}'
        if fmt == '23x':
            return f'{name} v{u0 >> 8}, v{units[1] & 0xff}, v{units[1] >> 8}'
        if fmt == '22b':
            lit = units[1] & 0xff
            if lit >= 128: lit -= 256
            return f'{name} v{u0 >> 8}, v{units[1] >> 8}, #{lit}'
        if fmt == '22t':
            a = (u0 >> 8) & 0xf
            b = (u0 >> 12) & 0xf
            off = units[1]
            if off >= 32768: off -= 65536
            return f'{name} v{a}, v{b}, {u + off}  (+{off})'
        if fmt == '21t':
            off = units[1]
            if off >= 32768: off -= 65536
            return f'{name} v{u0 >> 8}, {u + off}  (+{off})'
        if fmt == '22s':
            a = (u0 >> 8) & 0xf
            b = (u0 >> 12) & 0xf
            lit = units[1]
            if lit >= 32768: lit -= 65536
            return f'{name} v{a}, v{b}, #{lit}'
        if fmt == '35c':
            cnt = (u0 >> 12) & 0xf
            g = (u0 >> 8) & 0xf
            meth = units[1]
            regs_n = [units[2] & 0xf, (units[2] >> 4) & 0xf, (units[2] >> 8) & 0xf, (units[2] >> 12) & 0xf, g]
            vs = ','.join('v' + str(r) for r in regs_n[:cnt])
            ref = self.get_method(meth)
            return f'{name} {{{vs}}}, {ref}'
        if fmt == '3rc':
            cnt = u0 >> 8
            meth = units[1]
            start = units[2]
            vs = f'v{start}..v{start + cnt - 1}' if cnt > 1 else f'v{start}'
            ref = self.get_method(meth)
            return f'{name} {{{vs}}}, {ref}'
        if fmt == '31t':
            off = units[1] | (units[2] << 16)
            if off >= 1 << 31: off -= 1 << 32
            return f'{name} v{u0 >> 8}, {u + off}  (+{off})'
        return f'{name} {units}'

    def code_item(self, code_off):
        regs, ins, outs, tries, dbg, insns_sz = struct.unpack_from('<HHHHII', self.data, code_off)
        return dict(regs=regs, ins=ins, outs=outs, tries=tries, dbg=dbg, insns_sz=insns_sz)

    def dump_method(self, cls_name, method_name=None, proto_suffix=None):
        info = self.find_class(cls_name)
        if not info:
            print(f'class {cls_name} not found'); return
        fields, methods = self.class_data(info['data_off'])
        for kind, m, acc, co in methods:
            full = self.get_method(m)
            short = full.split('->')[1]
            if method_name and not short.startswith(method_name): continue
            if proto_suffix and proto_suffix not in full: continue
            print(f'\n=== {full} [{kind}] access=0x{acc:x} code_off={co} ===')
            if co == 0:
                print('  (abstract/native)'); continue
            ci = self.code_item(co)
            print(f'  regs={ci["regs"]} ins={ci["ins"]} outs={ci["outs"]} tries={ci["tries"]} insns_sz={ci["insns_sz"]}')
            for u, s, n in self.disasm(co):
                print(f'    {u:4d}: {s}')
