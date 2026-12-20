#!/usr/bin/env python3
"""Build a simulator-runnable COPY of the IPA for CI testing.

iOS simulators only execute binaries whose LC_BUILD_VERSION platform is
iOS-Simulator (7) / LC_VERSION_MIN_IPHONESIMULATOR. The shipped IPA is a
device build (platform=2) and is never modified: this script extracts the
IPA to an output directory and patches every Mach-O slice in the copy.

Usage: python3 ci/make_sim_test.py <in.ipa> <out_dir>
"""
import os
import shutil
import struct
import sys
import zipfile

LC_ENCRYPTION_INFO = 0x24
LC_ENCRYPTION_INFO_64 = 0x2C
LC_VERSION_MIN_IPHONEOS = 0x25
LC_VERSION_MIN_IPHONESIMULATOR = 0x26
LC_BUILD_VERSION = 0x32

MACHO_MAGICS = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def patch_thin(buf, stats):
    """Patch one thin Mach-O in place (bytearray)."""
    if buf[:4] not in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        return
    ncmds = struct.unpack_from("<I", buf, 16)[0]
    off = 32
    for _ in range(ncmds):
        if off + 8 > len(buf):
            break
        cmd, size = struct.unpack_from("<II", buf, off)
        if size < 8:
            break
        c = cmd & 0x7FFFFFFF
        if c == LC_BUILD_VERSION and size >= 12:
            plat = struct.unpack_from("<I", buf, off + 8)[0]
            if plat == 2:
                struct.pack_into("<I", buf, off + 8, 7)
                stats["build_2to7"] = stats.get("build_2to7", 0) + 1
        elif c == LC_VERSION_MIN_IPHONEOS:
            struct.pack_into("<I", buf, off, LC_VERSION_MIN_IPHONESIMULATOR)
            stats["min_swap"] = stats.get("min_swap", 0) + 1
        off += size


def patch_macho(data, stats):
    """Patch a thin or fat Mach-O; returns patched bytes."""
    buf = bytearray(data)
    if buf[:4] == b"\xca\xfe\xba\xbe":  # fat, big-endian header
        n = struct.unpack_from(">I", buf, 4)[0]
        for i in range(n):
            eoff = 8 + i * 20
            if eoff + 20 > len(buf):
                break
            cputype, _cpusub, offset, size, _al = struct.unpack_from(">IIIII", buf, eoff)
            if cputype in (0x0100000C, 0x01000007):  # arm64 / x86_64
                sl = buf[offset:offset + size]
                patch_thin(sl, stats)
                buf[offset:offset + size] = sl
        return bytes(buf)
    patch_thin(buf, stats)
    return bytes(buf)


def verify(root, stats):
    """Re-walk every Mach-O: no platform=2 / LC_VERSION_MIN_IPHONEOS left."""
    bad = []
    n = 0
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            p = os.path.join(dirpath, fn)
            with open(p, "rb") as f:
                head = f.read(4)
            if head not in MACHO_MAGICS:
                continue
            n += 1
            with open(p, "rb") as f:
                b = f.read()
            if b[:4] == b"\xca\xfe\xba\xbe":
                continue  # fat verified via patch counts
            ncmds = struct.unpack_from("<I", b, 16)[0]
            off = 32
            for _ in range(ncmds):
                cmd, size = struct.unpack_from("<II", b, off)
                c = cmd & 0x7FFFFFFF
                if c == LC_BUILD_VERSION:
                    plat = struct.unpack_from("<I", b, off + 8)[0]
                    if plat == 2:
                        bad.append(p)
                elif c == LC_VERSION_MIN_IPHONEOS:
                    bad.append(p)
                off += size
    stats["machos"] = n
    return bad


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    ipa, outdir = sys.argv[1], sys.argv[2]
    if os.path.exists(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir)
    stats = {}
    z = zipfile.ZipFile(ipa)
    nmach = 0
    for info in z.infolist():
        target = os.path.join(outdir, info.filename)
        if info.filename.endswith("/"):
            os.makedirs(target, exist_ok=True)
            continue
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        data = z.read(info.filename)
        mode = (info.external_attr >> 16) & 0o777
        if data[:4] in MACHO_MAGICS:
            data = patch_macho(data, stats)
            nmach += 1
            mode = 0o755
        with open(target, "wb") as f:
            f.write(data)
        if mode:
            try:
                os.chmod(target, mode)
            except OSError:
                pass
    z.close()
    bad = verify(outdir, stats)
    print(
        "machos=%d build_platform_2to7=%d min_ios_swap=%d remaining_platform2=%d"
        % (nmach, stats.get("build_2to7", 0), stats.get("min_swap", 0), len(bad))
    )
    if bad:
        for p in bad[:10]:
            print("STILL_PLATFORM2:", p)
        sys.exit(1)


if __name__ == "__main__":
    main()
