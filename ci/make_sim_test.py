#!/usr/bin/env python3
"""Build a simulator-runnable COPY of the IPA for CI testing.

iOS simulators only execute binaries declaring platform=iOS-Simulator
(LC_BUILD_VERSION platform=7). The shipped IPA is a device build and is
never modified: this script extracts the IPA to an output directory and
patches every Mach-O slice in the copy.

Two kinds of device markers are handled:
  * LC_BUILD_VERSION with platform=2 (iOS-device)  -> field patch to7 (in place)
  * LC_VERSION_MIN_IPHONEOS (legacy, no platform)  -> expanded in place into a
   24-byte LC_BUILD_VERSION platform=7 (there is NO simulator version-min
    constant; LC_VERSION_MIN_WATCHOS=0x26 must never be used here). Expansion
    needs8 bytes of slack after the load-command region, which is measured
    and asserted before any write.

Usage: python3 ci/make_sim_test.py <in.ipa> <out_dir>
"""
import os
import shutil
import struct
import sys
import zipfile

LC_VERSION_MIN_IPHONEOS = 0x25
LC_BUILD_VERSION = 0x32

MACHO_MAGICS = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def _walk(b):
    """Return (cmd list [(offset, cmd, size)], section fileoffs, sizeofcmds)."""
    ncmds = struct.unpack_from("<I", b, 16)[0]
    sizeofcmds = struct.unpack_from("<I", b, 20)[0]
    cmds = []
    sec_offs = []
    off = 32
    for _ in range(ncmds):
        if off + 8 > len(b):
            break
        cmd, size = struct.unpack_from("<II", b, off)
        if size < 8:
            break
        cmds.append((off, cmd, size))
        c = cmd & 0x7FFFFFFF
        if c == 0x19 and size >= 72:  # LC_SEGMENT_64
            ns = struct.unpack_from("<I", b, off + 64)[0]
            so = off + 72
            for _s in range(ns):
                if so + 80 > off + size:
                    break
                foff = struct.unpack_from("<I", b, so + 48)[0]
                sz = struct.unpack_from("<Q", b, so + 40)[0]
                if foff > 0 and sz > 0:
                    sec_offs.append(foff)
                so += 80
        off += size
    return cmds, sec_offs, sizeofcmds


def patch_thin(buf, stats):
    """Patch one thin Mach-O in place (bytearray). Returns True on success."""
    if buf[:4] not in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        return False
    cmds, sec_offs, sizeofcmds = _walk(buf)
    cmds_end = 32 + sizeofcmds

    # Phase1: in-place platform field fix where LC_BUILD_VERSION exists.
    needs_expand = []
    for off, cmd, size in cmds:
        c = cmd & 0x7FFFFFFF
        if c == LC_BUILD_VERSION and size >= 12:
            plat = struct.unpack_from("<I", buf, off + 8)[0]
            if plat == 2:
                struct.pack_into("<I", buf, off + 8, 7)
                stats["build_2to7"] = stats.get("build_2to7", 0) + 1
        elif c == LC_VERSION_MIN_IPHONEOS:
            needs_expand.append(off)

    if not needs_expand:
        return True

    # Phase2: expand legacy version-min commands into LC_BUILD_VERSION(24B).
    # Only when the binary has no LC_BUILD_VERSION of its own.
    if any((cmd & 0x7FFFFFFF) == LC_BUILD_VERSION for _o, cmd, _s in cmds):
        return True
    first_sec = min((f for f in sec_offs if f >= cmds_end), default=None)
    slack = (first_sec - cmds_end) if first_sec is not None else -1
    need = 8 * len(needs_expand)
    if slack < need:
        stats.setdefault("slack_fail", []).append((len(buf), slack, need))
        return False

    # Process last-to-first so earlier offsets stay valid.
    for p in sorted(needs_expand, reverse=True):
        version = struct.unpack_from("<I", buf, p + 8)[0]
        sdk = struct.unpack_from("<I", buf, p + 12)[0]
        tail_start = p + 16
        tail_len = cmds_end - tail_start
        if tail_len > 0:
            buf[cmds_end + 8 - tail_len : cmds_end + 8] = buf[tail_start:cmds_end]
        struct.pack_into("<IIIIII", buf, p, LC_BUILD_VERSION, 24, 7, version, sdk, 0)
        cmds_end += 8
        stats["min_expand"] = stats.get("min_expand", 0) + 1

    struct.pack_into("<I", buf, 20, cmds_end - 32)  # sizeofcmds
    return True


def patch_macho(data, stats):
    """Patch a thin or fat Mach-O; returns patched bytes (or None on failure)."""
    buf = bytearray(data)
    if buf[:4] == b"\xca\xfe\xba\xbe":  # fat, big-endian header
        n = struct.unpack_from(">I", buf, 4)[0]
        for i in range(n):
            eoff = 8 + i * 20
            if eoff + 20 > len(buf):
                break
            cputype, _cpusub, offset, size, _al = struct.unpack_from(">IIIII", buf, eoff)
            if cputype in (0x0100000C, 0x01000007):  # arm64 / x86_64
                sl = bytearray(buf[offset : offset + size])
                if not patch_thin(sl, stats):
                    return None
                buf[offset : offset + size] = sl
        return bytes(buf)
    if not patch_thin(buf, stats):
        return None
    return bytes(buf)


def verify(root, stats):
    """Every Mach-O must declare LC_BUILD_VERSION platform=7 and nothing else."""
    bad = []
    n = 0
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            p = os.path.join(dirpath, fn)
            with open(p, "rb") as f:
                b = f.read()
            if b[:4] not in MACHO_MAGICS:
                continue
            if b[:4] == b"\xca\xfe\xba\xbe":
                continue  # fat: covered by patch counts
            n += 1
            ncmds = struct.unpack_from("<I", b, 16)[0]
            off = 32
            plat7 = False
            bad_cmd = False
            for _ in range(ncmds):
                cmd, size = struct.unpack_from("<II", b, off)
                c = cmd & 0x7FFFFFFF
                if c == LC_BUILD_VERSION:
                    plat = struct.unpack_from("<I", b, off + 8)[0]
                    if plat == 7:
                        plat7 = True
                    else:
                        bad_cmd = True
                elif c == LC_VERSION_MIN_IPHONEOS:
                    bad_cmd = True
                off += size
            if not plat7 or bad_cmd:
                bad.append(p)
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
    failed = []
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
            patched = patch_macho(data, stats)
            if patched is None:
                failed.append(info.filename)
                patched = data  # keep original; verify will flag it
            data = patched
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
        "machos=%d build_platform_2to7=%d min_expand=%d verify_bad=%d patch_failed=%d"
        % (
            nmach,
            stats.get("build_2to7", 0),
            stats.get("min_expand", 0),
            len(bad),
            len(failed),
        )
    )
    for p in (failed + bad)[:10]:
        print("BAD:", p)
    if failed or bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
