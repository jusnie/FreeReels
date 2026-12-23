#!/usr/bin/env bash
# Control run: is the "Authentication failed or unauthorized" wall caused by our
# paywall patches, or does the server reject the client either way?
#
# Runs right after ci/run_unlocked.sh on the same emulator. It builds a
# gate-bypass-only APK (tools/unpatch_guard.py), swaps it in, and records the
# same evidence so the two can be compared.
set -u
PKG=com.freereels.app
OUT=ci/out/guard
mkdir -p "$OUT"
exec > >(tee -a "$OUT/run.log") 2>&1
echo "=== guard-only control run $(date -u) ==="

echo "=== build ==="
python3 tools/unpatch_guard.py FreeReels-Yasuda-unlocked.apk _work/guardonly.apk | tail -3

echo "=== install ==="
adb shell am force-stop "$PKG" || true
adb uninstall "$PKG" > "$OUT/install.txt" 2>&1 || true
adb install -r _work/guardonly.apk >> "$OUT/install.txt" 2>&1
echo "install_rc=$?" | tee -a "$OUT/install.txt"
tail -2 "$OUT/install.txt"

echo "=== network ==="
adb root >/dev/null 2>&1 || true
sleep 4
adb shell 'ip route add default via 10.0.2.2 dev eth0 2>/dev/null; ip route add default via 10.0.2.2 dev wlan0 2>/dev/null; true' || true
adb shell 'setprop net.dns1 8.8.8.8; setprop net.dns2 1.1.1.1; true' || true
adb shell ip route > "$OUT/network.txt" 2>&1
for i in $(seq 1 10); do
  probe=$(adb shell 'printf "GET /generate_204 HTTP/1.0\r\nHost: connectivitycheck.gstatic.com\r\n\r\n" | toybox nc connectivitycheck.gstatic.com 80' 2>&1 | head -1)
  echo "probe $i: $probe" >> "$OUT/network.txt"
  case "$probe" in *HTTP*) break;; esac
  sleep 4
done
tail -2 "$OUT/network.txt"

echo "=== launch ==="
adb shell logcat -c || true
adb shell am start -W -n "$PKG/com.dramawave.app.MainActivity" > "$OUT/launch.txt" 2>&1 || true
sleep 35
adb shell dumpsys activity activities | grep -E 'topResumedActivity' | head -2 | tee "$OUT/activity.txt"
adb exec-out screencap -p > "$OUT/feed.png"
adb shell uiautomator dump /sdcard/g.xml >/dev/null 2>&1 || true
adb shell cat /sdcard/g.xml > "$OUT/feed.xml" 2>/dev/null || true
adb shell logcat -d -b crash > "$OUT/crash.txt" 2>&1 || true

{
  echo "--- labels ---"
  grep -o 'text="[^"]*"' "$OUT/feed.xml" 2>/dev/null | sed 's/text="//;s/"$//' | grep -v '^$' | sort -u | head -40
  echo "--- auth failures ---"
  adb shell logcat -d -v brief | grep -c 'HttpRequestThrowable' || echo 0
} | tee "$OUT/summary.txt"

{
  echo "activity=$(cat "$OUT/activity.txt" | head -1)"
  echo "auth_failures=$(adb shell logcat -d -v brief | grep -c 'HttpRequestThrowable')"
  echo "png_bytes=$(stat -c %s "$OUT/feed.png" 2>/dev/null || echo 0)"
  echo "crash=$(wc -c < "$OUT/crash.txt" 2>/dev/null || echo 0) bytes"
} > "$OUT/verdict.txt"
cat "$OUT/verdict.txt"
