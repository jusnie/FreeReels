#!/usr/bin/env bash
# Launch FreeReels on the CI Android emulator and capture evidence.
# NOTE: intentionally no `set -e` - every phase records its output, verdict decides exit.
set -u
PKG=com.freereels.app
OUT=ci/out
mkdir -p "$OUT"

adb wait-for-device
echo "=== device abilist ==="
adb shell getprop ro.product.cpu.abilist | tee "$OUT/abilist.txt"
adb shell getprop ro.build.version.sdk | tee "$OUT/sdk.txt"
adb shell ls /system/lib64/ 2>/dev/null | grep -iE 'ndk_translation|houdini' | tee "$OUT/translation.txt" || echo "no ARM translation lib found" | tee "$OUT/translation.txt"

echo "=== install (stdout+stderr) ==="
adb install -r FreeReels-Yasuda.apk > "$OUT/install.txt" 2>&1
echo "install_rc=$?" | tee -a "$OUT/install.txt"
cat "$OUT/install.txt"

echo "=== package info ==="
adb shell dumpsys package "$PKG" > "$OUT/pkginfo.txt" 2>&1 || true
grep -E 'versionName|versionCode|firstInstallTime|codePath' "$OUT/pkginfo.txt" | head -6 | tee -a "$OUT/pkginfo.txt" || true

echo "=== launch ==="
adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1 > "$OUT/launch.txt" 2>&1 || true
cat "$OUT/launch.txt"

sleep 25

echo "=== state ==="
adb shell pidof "$PKG" > "$OUT/pid.txt" 2>&1 || true
cat "$OUT/pid.txt" || true
adb shell dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity' | head -5 > "$OUT/activity.txt" 2>&1 || true
cat "$OUT/activity.txt" || true

echo "=== logs ==="
adb logcat -d -v time > "$OUT/logcat.txt" 2>&1 || true
adb logcat -b crash -d -v time > "$OUT/crash.txt" 2>&1 || true

echo "=== screenshot ==="
adb shell screencap -p /sdcard/freereels.png && adb pull /sdcard/freereels.png "$OUT/screenshot.png" > "$OUT/screencap.txt" 2>&1 || true

if [ -s "$OUT/pid.txt" ]; then
  echo "VERDICT: APP RUNNING (pid $(cat "$OUT/pid.txt"))" | tee "$OUT/verdict.txt"
  grep -qi 'freereels' "$OUT/activity.txt" 2>/dev/null && echo "FOREGROUND: yes" >> "$OUT/verdict.txt" || echo "FOREGROUND: not confirmed" >> "$OUT/verdict.txt"
  exit 0
else
  echo "VERDICT: APP NOT RUNNING after25s" | tee "$OUT/verdict.txt"
  echo "--- crash buffer tail ---"
  tail -40 "$OUT/crash.txt" || true
  echo "--- logcat fatal tail ---"
  grep -E 'FATAL|AndroidRuntime|INSTALL' "$OUT/logcat.txt" | tail -40 || true
  exit 1
fi
