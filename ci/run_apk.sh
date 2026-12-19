#!/usr/bin/env bash
# Launch FreeReels on the CI Android emulator and capture evidence.
set -u
PKG=com.freereels.app
OUT=ci/out
mkdir -p "$OUT"

adb wait-for-device
echo "=== install ==="
adb install -r FreeReels-Yasuda.apk | tee "$OUT/install.txt"

echo "=== package info ==="
adb shell dumpsys package "$PKG" | grep -E 'versionName|versionCode|firstInstallTime' | head -5 | tee "$OUT/pkginfo.txt"

echo "=== launch ==="
adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1 2>&1 | tee "$OUT/launch.txt"

sleep 25

echo "=== state ==="
adb shell pidof "$PKG" | tee "$OUT/pid.txt" || true
adb shell dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity' | head -5 | tee "$OUT/activity.txt" || true

echo "=== logs ==="
adb logcat -d -v time > "$OUT/logcat.txt" 2>&1 || true
adb logcat -b crash -d -v time > "$OUT/crash.txt" 2>&1 || true

echo "=== screenshot ==="
adb shell screencap -p /sdcard/freereels.png && adb pull /sdcard/freereels.png "$OUT/screenshot.png" | tee "$OUT/screencap.txt" || true

if [ -s "$OUT/pid.txt" ]; then
  echo "VERDICT: APP RUNNING (pid $(cat "$OUT/pid.txt"))" | tee "$OUT/verdict.txt"
  # extra: is it in foreground?
  grep -qi 'freereels' "$OUT/activity.txt" 2>/dev/null && echo "FOREGROUND: yes" >> "$OUT/verdict.txt" || echo "FOREGROUND: not confirmed" >> "$OUT/verdict.txt"
  exit 0
else
  echo "VERDICT: APP NOT RUNNING after25s" | tee "$OUT/verdict.txt"
  echo "--- crash buffer tail ---"
  tail -40 "$OUT/crash.txt" || true
  echo "--- logcat fatal tail ---"
  grep -E 'FATAL|AndroidRuntime' "$OUT/logcat.txt" | tail -40 || true
  exit 1
fi
