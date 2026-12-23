#!/usr/bin/env python3
"""Tiny adb/UI driver for the FreeReels emulator test.

Every helper prints what it does so the CI log is the audit trail; screenshots and
uiautomator dumps are written to ci/out so a run can be inspected frame by frame.
"""
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

OUT = os.environ.get('OUT', 'ci/out')
os.makedirs(OUT, exist_ok=True)


def sh(args, timeout=120, check=False):
    cmd = args if isinstance(args, list) else ['bash', '-lc', args]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f'[timeout] {cmd}')
        return 124, '', 'timeout'
    if check and r.returncode != 0:
        print(f'[rc={r.returncode}] {cmd}\n{r.stdout[-800:]}\n{r.stderr[-400:]}')
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def adb(*args, timeout=120):
    return sh(['adb', *map(str, args)], timeout=timeout)


def screenshot(name):
    path = f'{OUT}/{name}.png'
    rc, _, err = sh(['bash', '-c', f'adb exec-out screencap -p > {path}'], timeout=90)
    size = os.path.getsize(path) if os.path.exists(path) else 0
    print(f'[shot] {name} rc={rc} bytes={size} {err[:120]}')
    return path


def dump(tag):
    """Return list of dicts: text, desc, cls, clickable, bounds."""
    adb('shell', 'uiautomator', 'dump', '/sdcard/ui.xml', timeout=90)
    local = f'{OUT}/{tag}.xml'
    rc, _, err = sh(['bash', '-c', f'adb pull /sdcard/ui.xml {local} >/dev/null 2>&1'])
    if rc != 0 or not os.path.exists(local):
        print(f'[dump] {tag} failed: {err[:200]}')
        return []
    try:
        root = ET.parse(local).getroot()
    except ET.ParseError as e:
        print(f'[dump] {tag} parse error {e}')
        return []
    nodes = []
    for n in root.iter('node'):
        a = n.attrib
        m = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', a.get('bounds', ''))
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        nodes.append({
            'text': a.get('text', ''),
            'desc': a.get('content-desc', ''),
            'cls': a.get('class', ''),
            'id': a.get('resource-id', ''),
            'clickable': a.get('clickable') == 'true',
            'bounds': (x1, y1, x2, y2),
            'center': ((x1 + x2) // 2, (y1 + y2) // 2),
        })
    with open(f'{OUT}/{tag}.txt', 'w') as f:
        for n in nodes:
            if n['text'] or n['desc'] or n['clickable']:
                f.write(f"{n['bounds']} click={int(n['clickable'])} "
                        f"cls={n['cls'].split('.')[-1]} text={n['text']!r} desc={n['desc']!r} id={n['id']}\n")
    labels = [f"{n['text'] or n['desc']}" for n in nodes if n['text'] or n['desc']]
    print(f"[dump] {tag}: {len(nodes)} nodes; labels={labels[:40]}")
    return nodes


def tap(x, y, label=''):
    print(f'[tap] {label} ({x},{y})')
    adb('shell', 'input', 'tap', x, y)
    time.sleep(1.2)


def tap_node(n, label=''):
    x, y = n['center']
    tap(x, y, label or n['text'] or n['desc'] or n['cls'])


def find(nodes, pattern, clickable_only=False):
    rx = re.compile(pattern, re.I)
    for n in nodes:
        if clickable_only and not n['clickable']:
            continue
        if rx.search(n['text']) or rx.search(n['desc']):
            return n
    return None


def find_clickable_area(nodes, y_min, y_max, min_w=200, min_h=200):
    """Biggest clickable node fully inside a vertical band (feed card / video surface)."""
    best = None
    for n in nodes:
        x1, y1, x2, y2 = n['bounds']
        if y1 < y_min or y2 > y_max or (x2 - x1) < min_w or (y2 - y1) < min_h:
            continue
        if not n['clickable']:
            continue
        area = (x2 - x1) * (y2 - y1)
        if best is None or area > best[0]:
            best = (area, n)
    return best[1] if best else None


def current_activity():
    _, out, _ = adb('shell', 'dumpsys', 'activity', 'activities')
    for line in out.splitlines():
        if 'topResumedActivity' in line or 'mResumedActivity' in line:
            m = re.search(r'([\w.]+/[\w.$]+)', line)
            if m:
                return m.group(1)
    return ''


def dismiss_dialogs(rounds=5):
    """Tap common consent/notice buttons; fall back to BACK."""
    labels = (r'^(ok|okay|got it|i agree|agree|accept|allow|allow all the time|'
              r'while using the app|only this time|continue|confirm|thank you!?|'
              r'知道了|确定|同意|继续|允许)$')
    for i in range(rounds):
        nodes = dump(f'dismiss-{i}')
        if not nodes:
            time.sleep(2)
            continue
        target = find(nodes, labels, clickable_only=True) or find(nodes, labels)
        if target:
            act = current_activity()
            tap_node(target, f'dismiss round {i} [{act}]')
            time.sleep(2.0)
            continue
        return


def diagnostics(tag):
    """Network + app-log snapshot, so a black screen can be explained."""
    lines = []
    for cmd in (['ping', '-c', '2', '-W', '3', '8.8.8.8'],
                ['getprop', 'net.dns1'],
                ['settings', 'get', 'global', 'airplane_mode_on'],
                ['dumpsys', 'connectivity']):
        _, out, err = adb('shell', *cmd, timeout=45)
        first = (out or err or '').strip().splitlines()
        lines.append(f'$ adb shell {" ".join(cmd)} -> {first[:2]}')
    _, pid, _ = adb('shell', 'pidof', 'com.freereels.app')
    lines.append(f'pid={pid}')
    _, apppid, _ = adb('shell', 'pidof', 'com.freereels.app')
    pids = apppid.strip().split()
    if pids:
        _, applog, _ = adb('shell', 'logcat', '-d', '-v', 'threadtime', '--pid', pids[0],
                           timeout=120)
        with open(f'{OUT}/applog-{tag}.txt', 'w') as f:
            f.write(applog)
    for cmd in (['dumpsys', 'activity', 'top'],
                ['dumpsys', 'gfxinfo', 'com.freereels.app']):
        _, out, err = adb('shell', *cmd, timeout=90)
        lines.append(f'$ adb shell {" ".join(cmd)}\n{(out or err)[:4000]}')
    _, crash, _ = adb('shell', 'logcat', '-d', '-b', 'crash', '-v', 'brief', timeout=60)
    lines.append(f'$ adb shell logcat -b crash\n{crash[-4000:]}')
    _, logcat, _ = adb('shell', 'logcat', '-d', '-v', 'brief', timeout=90)
    keep = [l for l in logcat.splitlines()
            if re.search(r'(freereels|dramawave|okhttp|SSL|Exception|FATAL|sign|'
                         r'ability|login|feed|retrofit|Connect)', l, re.I)]
    lines.extend(keep[-250:])
    with open(f'{OUT}/diag-{tag}.txt', 'w') as f:
        f.write('\n'.join(lines))
    print(f'[diag] {tag}: {len(lines)} lines -> ci/out/diag-{tag}.txt')


def player_evidence():
    """Collect the bits of device state that prove a video decoder is running."""
    ev = {}
    _, ev['media_session'], _ = adb('shell', 'dumpsys', 'media_session', timeout=60)
    _, ev['surface_list'], _ = adb('shell', 'dumpsys', 'SurfaceFlinger', '--list', timeout=60)
    _, apppid, _ = adb('shell', 'pidof', 'com.freereels.app')
    pids = apppid.strip().split()
    if pids:
        _, applog, _ = adb('shell', 'logcat', '-d', '-v', 'threadtime', '--pid', pids[0],
                           timeout=120)
        with open(f'{OUT}/applog-{tag}.txt', 'w') as f:
            f.write(applog)
    for cmd in (['dumpsys', 'activity', 'top'],
                ['dumpsys', 'gfxinfo', 'com.freereels.app']):
        _, out, err = adb('shell', *cmd, timeout=90)
        lines.append(f'$ adb shell {" ".join(cmd)}\n{(out or err)[:4000]}')
    _, crash, _ = adb('shell', 'logcat', '-d', '-b', 'crash', '-v', 'brief', timeout=60)
    lines.append(f'$ adb shell logcat -b crash\n{crash[-4000:]}')
    _, logcat, _ = adb('shell', 'logcat', '-d', '-v', 'brief', timeout=90)
    keep = [l for l in logcat.splitlines()
            if re.search(r'(ThumbPlayer|TXVodPlayer|ExoPlayer|MediaCodec|dramawave\.player|VideoEvent|PlayCore)', l, re.I)]
    ev['logcat_player'] = '\n'.join(keep[-400:])
    for k in ('media_session', 'surface_list', 'logcat_player'):
        with open(f'{OUT}/evidence-{k}.txt', 'w') as f:
            f.write(ev[k] or '')
    playing = bool(re.search(r'(MediaCodec.*(configure|started)|TXVodPlayer|state=|isPlaying=true)', ev['logcat_player'], re.I))
    print(f'[player] playing_hint={playing} surfaces={len(ev["surface_list"].splitlines())}')
    return playing
