#!/usr/bin/env python3
"""Repackage the unpacked APK and sign it with APK Signature Scheme v2 (RSA, CN=Yasuda).

Spec refs (AOSP apksig / source.android.com v2 page):
  content digest: per 1MiB chunk  H(0xa5 || u32le(len) || chunk)
                  top-level       H(0x5a || u32le(total_chunks) || leaves...)
                  sections: [0, cd_off) | CD | EOCD (CD-offset field read as block start)
  signing block:  u64(size) + pairs[u64(len of id+value) + u32 id + value] + u64(size) + "APK Sig Block 42"
  v2 value:       lp(seq of lp(signer)); signer = lp(signedData) + lp(signatures) + lp(pubkey)
                  signedData = lp(digests) + lp(certs) + lp(attrs)
                  digest/sig alg id 0x0103 = RSASSA-PKCS1-v1_5 over SHA2-256
"""
import os, io, sys, struct, hashlib, zipfile, time
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'FreeReels-Yasuda.apk')
KEY_DIR = os.path.join(ROOT, 'tools')
CERT_PEM = os.path.join(KEY_DIR, 'yasuda_cert.pem')
KEY_PEM = os.path.join(KEY_DIR, 'yasuda_key.pem')

EXCLUDE_TOP = {'.git', '.gitignore', 'tools', 'README.md', '.diag.txt', 'FreeReels-Yasuda.apk',
               'StoryReel-Yasuda.ipa', 'ios', 'google_drive', 'ci', '.github'}
SIG_STRIP = ('META-INF/MANIFEST.MF',)
MAGIC = b'APK Sig Block 42'
V2_ID = 0x7109871a
ALG_ID = 0x0103  # RSASSA-PKCS1-v1_5 SHA2-256
CHUNK = 1024 * 1024


def lp(b: bytes) -> bytes:
    return struct.pack('<I', len(b)) + b


def collect_entries():
    entries = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel_dir = os.path.relpath(dirpath, ROOT)
        top = rel_dir.split(os.sep)[0]
        if rel_dir == '.' and top in EXCLUDE_TOP:
            continue
        # skip excluded top-level dirs anywhere they appear as first component
        dirnames[:] = [d for d in dirnames if not (rel_dir == '.' and (d in EXCLUDE_TOP or d.startswith('.')))]
        for fn in filenames:
            if rel_dir == '.' and (fn in EXCLUDE_TOP or fn.endswith('.ipa') or fn.startswith('.')):
                continue
            rel = os.path.relpath(os.path.join(dirpath, fn), ROOT).replace(os.sep, '/')
            if rel in EXCLUDE_TOP:
                continue
            if rel.startswith('tools/') or rel == 'README.md':
                continue
            if rel.startswith('META-INF/') and '/' not in rel[len('META-INF/'):]:
                up = fn.upper()
                if up == 'MANIFEST.MF' or up.endswith(('.SF', '.RSA', '.DSA', '.EC')) or up.startswith('SIG-'):
                    continue  # stale v1 signature files from the previous signer
            entries.append(rel)
    entries.sort()
    return entries


def ensure_key():
    if os.path.exists(KEY_PEM) and os.path.exists(CERT_PEM):
        key = serialization.load_pem_private_key(open(KEY_PEM, 'rb').read(), password=None)
        cert = x509.load_pem_x509_certificate(open(CERT_PEM, 'rb').read())
        return key, cert
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Yasuda'),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'FreeReels Distributor')])
    now = datetime_now()
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now)
            .not_valid_after(now.replace(year=now.year + 20))
            .sign(key, hashes.SHA256()))
    open(KEY_PEM, 'wb').write(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    open(CERT_PEM, 'wb').write(cert.public_bytes(serialization.Encoding.PEM))
    return key, cert


def datetime_now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)


def build_unsigned(entries, out_path):
    """Write the unsigned APK; return (bytes-paths, cd_off)."""
    stored = {'resources.arsc'}
    with zipfile.ZipFile(out_path, 'w') as zf:
        for rel in entries:
            data = open(os.path.join(ROOT, rel), 'rb').read()
            zi = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED if rel in stored else zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            if rel in stored:
                # Android R+ (targetSdk>=30) rejects the install (-124) unless
                # resources.arsc is stored AND its data offset is4-byte aligned.
                # Pad the local extra field so (header_start +30 + name + extra) %4 ==0.
                base = zf.fp.tell() + 30 + len(rel.encode('utf-8'))
                k = base % 4
                if k:
                    extra_len = (4 - k) + 4  # >=4 (field header) and (base+extra_len)%4==0
                    zi.extra = struct.pack('<HH', 0x0000, extra_len - 4) + b'\x00' * (extra_len - 4)
            zf.writestr(zi, data)
    raw = open(out_path, 'rb').read()
    eocd = raw.rfind(b'PK\x05\x06')
    if eocd < 0:
        raise RuntimeError('EOCD not found')
    cd_off = struct.unpack_from('<I', raw, eocd + 16)[0]
    comment_len = struct.unpack_from('<H', raw, eocd + 20)[0]
    if eocd + 22 + comment_len != len(raw):
        raise RuntimeError('trailing data after EOCD')
    return raw, cd_off, eocd


def content_digest(raw, cd_off, eocd, block_start=None, cd_off_field=None):
    """Compute the v2 content digest. If block_start given, treat EOCD CD-offset field
    as block_start (verify mode on a signed file)."""
    if block_start is None:
        sec1 = raw[0:cd_off]
        sec3 = raw[cd_off:eocd]
        sec4 = bytearray(raw[eocd:])
    else:
        sec1 = raw[0:block_start]
        # signed file: CD starts at block_start + block_size; find via EOCD field (unpatched value = real CD)
        cd_signed = struct.unpack_from('<I', raw, eocd + 16)[0]
        sec3 = raw[cd_signed:eocd]
        sec4 = bytearray(raw[eocd:])
        struct.pack_into('<I', sec4, 16, block_start)
    leaves = []
    count = 0
    for sec in (sec1, bytes(sec3), bytes(sec4)):
        for i in range(0, len(sec), CHUNK):
            chunk = sec[i:i + CHUNK]
            h = hashlib.sha256()
            h.update(b'\xa5' + struct.pack('<I', len(chunk)) + chunk)
            leaves.append(h.digest())
            count += 1
    agg = hashlib.sha256()
    agg.update(b'\x5a' + struct.pack('<I', count) + b''.join(leaves))
    return agg.digest()


def sign_v2(raw, cd_off, eocd, key, cert):
    digest = content_digest(raw, cd_off, eocd)
    # AOSP: each digest/sig item = u32(8+len) | u32(algId) | u32(len) | bytes
    digest_item = struct.pack('<I', 8 + len(digest)) + struct.pack('<I', ALG_ID) + lp(digest)
    signed_data = (lp(digest_item)
                   + lp(lp(cert.public_bytes(serialization.Encoding.DER)))
                   + lp(b''))
    signature = key.sign(signed_data, padding.PKCS1v15(), hashes.SHA256())
    spki = key.public_key().public_bytes(serialization.Encoding.DER,
                                         serialization.PublicFormat.SubjectPublicKeyInfo)
    sig_item = struct.pack('<I', 8 + len(signature)) + struct.pack('<I', ALG_ID) + lp(signature)
    signer = lp(signed_data) + lp(sig_item) + lp(spki)
    signers = lp(lp(signer))
    pair = struct.pack('<Q', 4 + len(signers)) + struct.pack('<I', V2_ID) + signers
    size = len(pair) + 8 + len(MAGIC)
    block = struct.pack('<Q', size) + pair + struct.pack('<Q', size) + MAGIC
    # insert before CD, patch EOCD cd offset
    new_raw = bytearray(raw)
    eocd_new = eocd + len(block)
    new_raw[cd_off:cd_off] = block
    struct.pack_into('<I', new_raw, eocd_new + 16, cd_off + len(block))
    return bytes(new_raw), digest, block


def verify_v2(signed):
    eocd = signed.rfind(b'PK\x05\x06')
    cd_off_real = struct.unpack_from('<I', signed, eocd + 16)[0]
    magic = signed.rfind(MAGIC)
    if magic < 0:
        raise RuntimeError('no signing block')
    block_end = magic + len(MAGIC)
    size2 = struct.unpack_from('<Q', signed, magic - 8)[0]
    block_start = block_end - 8 - size2
    size1 = struct.unpack_from('<Q', signed, block_start)[0]
    assert size1 == size2, 'size mismatch'
    assert cd_off_real == block_end, 'CD not immediately after block'
    # parse pairs
    p = block_start + 8
    v2 = None
    while p < magic - 8:
        plen = struct.unpack_from('<Q', signed, p)[0]
        pid = struct.unpack_from('<I', signed, p + 8)[0]
        if pid == V2_ID:
            v2 = signed[p + 12:p + 8 + plen]
        p += 8 + plen
    if v2 is None:
        raise RuntimeError('v2 pair missing')
    # signers: outer lp = sequence content, which itself starts with lp(signer)
    o = 0
    slen = struct.unpack_from('<I', v2, o)[0]; o += 4
    signer_seq = v2[o:o + slen]
    ilen = struct.unpack_from('<I', signer_seq, 0)[0]
    signer = signer_seq[4:4 + ilen]
    so = 0
    sd_len = struct.unpack_from('<I', signer, so)[0]; so += 4
    signed_data = signer[so:so + sd_len]; so += sd_len
    sigs_len = struct.unpack_from('<I', signer, so)[0]; so += 4
    sigs = signer[so:so + sigs_len]; so += sigs_len
    pk_len = struct.unpack_from('<I', signer, so)[0]; so += 4
    spki = signer[so:so + pk_len]
    # digest from signedData: blob = u32(seq_len) [u32(item_len) u32(alg) u32(len) bytes]...
    d_o = 0
    dseq_len = struct.unpack_from('<I', signed_data, d_o)[0]; d_o += 4
    item_len = struct.unpack_from('<I', signed_data, d_o)[0]; d_o += 4
    alg = struct.unpack_from('<I', signed_data, d_o)[0]; d_o += 4
    dlen = struct.unpack_from('<I', signed_data, d_o)[0]; d_o += 4
    stored_digest = signed_data[d_o:d_o + dlen]; d_o += dlen
    assert item_len == 8 + dlen, 'digest item framing'
    # signature blob: same item framing
    s_o = 0
    item_len2 = struct.unpack_from('<I', sigs, s_o)[0]; s_o += 4
    alg2 = struct.unpack_from('<I', sigs, s_o)[0]; s_o += 4
    slen2 = struct.unpack_from('<I', sigs, s_o)[0]; s_o += 4
    sig = sigs[s_o:s_o + slen2]
    assert item_len2 == 8 + slen2, 'sig item framing'
    assert alg == alg2 == ALG_ID, f'alg mismatch {alg:#x} {alg2:#x}'
    # recompute digest from signed file (EOCD field := block_start)
    recompute = content_digest(signed, None, eocd, block_start=block_start)
    assert recompute == stored_digest, 'content digest mismatch'
    # verify signature over signedData content
    pub = serialization.load_der_public_key(spki)
    pub.verify(sig, signed_data, padding.PKCS1v15(), hashes.SHA256())
    # cert sanity: cert pubkey == spki
    cert_der_len = struct.unpack_from('<I', signed_data, d_o)[0]  # certs seq len
    c_o = d_o + 4
    cert_len = struct.unpack_from('<I', signed_data, c_o)[0]
    cert_der = signed_data[c_o + 4:c_o + 4 + cert_len]
    cert = x509.load_der_x509_certificate(cert_der)
    assert cert.public_key().public_bytes(serialization.Encoding.DER,
                                          serialization.PublicFormat.SubjectPublicKeyInfo) == spki
    return cert, stored_digest


def main():
    t0 = time.time()
    entries = collect_entries()
    print(f'entries: {len(entries)}')
    if len(entries) != 5789:
        print('WARNING: expected 5789 entries!')
    key, cert = ensure_key()
    print(f'signer CN={cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value}')
    unsigned_path = os.path.join(KEY_DIR, 'unsigned.apk')
    raw, cd_off, eocd = build_unsigned(entries, unsigned_path)
    print(f'unsigned: {len(raw)} bytes, cd_off={cd_off}, eocd={eocd}  ({time.time()-t0:.1f}s)')
    signed, digest, block = sign_v2(raw, cd_off, eocd, key, cert)
    print(f'signed: {len(signed)} bytes, block={len(block)} bytes, digest={digest.hex()[:32]}...  ({time.time()-t0:.1f}s)')
    open(OUT, 'wb').write(signed)
    os.remove(unsigned_path)
    cert2, d2 = verify_v2(signed)
    print(f'VERIFY OK: content digest re-match + RSA sig valid, cert CN='
          f'{cert2.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value}')
    print(f'output: {OUT} ({os.path.getsize(OUT)} bytes, {time.time()-t0:.1f}s total)')


if __name__ == '__main__':
    main()
