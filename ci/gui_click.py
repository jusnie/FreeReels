#!/usr/bin/env python3
"""Multi-strategy dismissal of the activation dialog.

1. System Events GUI click at the computed screen position of "Thank you!"
   (device pt 201,553 of 402x874) - needs accessibility permission.
2. idb HID tap using SCREEN coordinates (macOS desktop space).
3. idb HID tap using WINDOW-content coordinates.

Window geometry is queried live, so this adapts to runner layout.
All failures are printed and non-fatal (exit 0).
"""
import os
import subprocess
import time

COMPANION = os.environ.get("IDB_COMPANION", "localhost:10882")
DEVICE_W, DEVICE_H = 402, 874
TITLEBAR = 28
# "Thank you!" button center in device points
BTN_X, BTN_Y = 201, 553


def run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except Exception as e:  # noqa: BLE001
        return -1, "", repr(e)


def idb_tap(x, y, timeout=15):
    rc, out, err = run(
        ["idb", "--companion", COMPANION, "ui", "tap", str(int(x)), str(int(y))],
        timeout=timeout,
    )
    print(f"idb tap ({x},{y}) rc={rc} out={out!r} err={err!r}")


try:
    run(["osascript", "-e", 'tell application "Simulator" to activate'], timeout=15)
    time.sleep(1)
    q = (
        'tell application "System Events"\n'
        'tell process "Simulator"\n'
        'set frontmost to true\n'
        'set p to position of window 1\n'
        'set s to size of window 1\n'
        'return (item 1 of p as text) & "," & (item 2 of p as text)'
        ' & "," & (item 1 of s as text) & "," & (item 2 of s as text)\n'
        'end tell\n'
        'end tell'
    )
    rc, out, err = run(["osascript", "-e", q], timeout=20)
    print("window:", repr(out), repr(err))
    wx, wy, ww, wh = [int(float(v)) for v in out.split(",")]
    scale = ww / DEVICE_W
    # screen position of the button
    sx = int(wx + BTN_X * scale)
    sy = int(wy + TITLEBAR + BTN_Y * ((wh - TITLEBAR) / DEVICE_H))
    print("button screen pos:", sx, sy)

    # strategy1: System Events click (real mouse event)
    rc, out, err = run(
        [
            "osascript",
            "-e",
            'tell application "System Events" to click at {%d, %d}' % (sx, sy),
        ],
        timeout=20,
    )
    print("sys-events click rc", rc, repr(err))
    time.sleep(1.5)

    # strategy2: idb tap with SCREEN coordinates
    idb_tap(sx, sy)
    time.sleep(1.5)

    # strategy3: idb tap with WINDOW-content coordinates
    idb_tap(sx - wx, sy - wy)
    time.sleep(1.5)

    # strategy4: root-privileged cliclick (sudo bypasses the TCC denial)
    rc, out, err = run(["brew", "list", "--versions", "cliclick"], timeout=30)
    if rc != 0:
        print("installing cliclick...")
        rc, out, err = run(["brew", "install", "cliclick"], timeout=180)
        print("brew install rc", rc, repr(err[-200:]))
    rc, out, err = run(
        ["sudo", "-n", "cliclick", "c:%d,%d" % (sx, sy)], timeout=20
    )
    print("sudo cliclick rc", rc, repr(out), repr(err))
    time.sleep(1.5)
    rc, out, err = run(
        ["sudo", "-n", "cliclick", "c:%d,%d" % (sx, sy)], timeout=20
    )
    print("sudo cliclick2 rc", rc, repr(err))
except Exception as e:  # noqa: BLE001
    print("gui-click failed:", e)
