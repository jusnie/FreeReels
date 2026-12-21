#!/usr/bin/env python3
"""Dismiss the activation dialog via a real GUI click (System Events).

Queries the Simulator window geometry, computes the screen position of the
dialog's "Thank you!" button (device pt201,553 of402x874) and clicks it twice.
All failures are printed and non-fatal (exit0).
"""
import subprocess
import time

try:
    subprocess.call(
        ["osascript", "-e", 'tell application "Simulator" to activate'],
        timeout=15,
    )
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
    r = subprocess.run(
        ["osascript", "-e", q], capture_output=True, text=True, timeout=20
    )
    print("window:", repr(r.stdout.strip()), repr(r.stderr.strip()))
    parts = [int(float(x)) for x in r.stdout.strip().split(",")]
    wx, wy, ww, wh = parts
    # device screen402x874pt; window includes a ~28px title bar
    cx = int(wx + 201 * (ww / 402.0))
    cy = int(wy + 28 + 553 * ((wh - 28) / 874.0))
    print("click at", cx, cy)
    click = 'tell application "System Events" to click at {%d, %d}' % (cx, cy)
    c = subprocess.run(
        ["osascript", "-e", click], capture_output=True, text=True, timeout=20
    )
    print("click rc", c.returncode, repr(c.stdout.strip()), repr(c.stderr.strip()))
    time.sleep(2)
    c = subprocess.run(
        ["osascript", "-e", click], capture_output=True, text=True, timeout=20
    )
    print("click2 rc", c.returncode, repr(c.stderr.strip()))
except Exception as e:  # noqa: BLE001 - best-effort fallback
    print("gui-click failed:", e)
