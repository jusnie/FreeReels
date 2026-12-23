#!/usr/bin/env bash
# Why does every content call come back "Authentication failed or unauthorized"?
#
# Boots the emulator with a writable system image, trusts the mitmproxy CA,
# points the device at the proxy and records the app's real requests: URLs,
# query parameters, headers and the server's response body. That tells us
# whether the server is rejecting a missing login token, a signature parameter,
# or the re-signed APK itself.
set -u
PKG=com.freereels.app
OUT=ci/out/mitm
mkdir -p "$OUT"
exec > >(tee -a "$OUT/run.log") 2>&1
echo "=== mitm probe $(date -u) ==="

PROXY=10.0.2.2:8080

echo "=== start mitmproxy ==="
export MITM_LOG="$PWD/$OUT/flows.txt"
: > "$MITM_LOG"
nohup mitmdump --set block_global=false --listen-host 0.0.0.0 --listen-port 8080 \
  -s ci/mitm_log.py > "$OUT/mitmdump.log" 2>&1 &
sleep 8
tail -3 "$OUT/mitmdump.log"
if [ -f "$HOME/.mitmproxy/mitmproxy-ca-cert.pem" ]; then
  echo "ca: present"
else
  echo "ca: MISSING"; exit 1
fi

echo "=== trust CA in the system store ==="
HASH=$(openssl x509 -inform PEM -subject_hash_old -in "$HOME/.mitmproxy/mitmproxy-ca-cert.pem" | head -1)
echo "ca_hash=$HASH"
adb root >/dev/null 2>&1 || true
sleep 3
adb remount >/dev/null 2>&1 || adb shell mount -o rw,remount /system || true
adb push "$HOME/.mitmproxy/mitmproxy-ca-cert.pem" "/system/etc/security/cacerts/$HASH.0" 2>&1 | tail -1
adb shell "chmod 644 /system/etc/security/cacerts/$HASH.0" || true
adb shell "ls -l /system/etc/security/cacerts/$HASH.0" || true

echo "=== reboot so the CA is picked up ==="
adb reboot || true
adb wait-for-device
for i in $(seq 1 60); do
  boot=$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')
  [ "$boot" = "1" ] && break
  sleep 5
done
echo "boot_completed=$(adb shell getprop sys.boot_completed | tr -d '\r')"

echo "=== network ==="
adb root >/dev/null 2>&1 || true
sleep 3
adb shell 'ip route add default via 10.0.2.2 dev eth0 2>/dev/null; ip route add default via 10.0.2.2 dev wlan0 2>/dev/null; true' || true
adb shell 'setprop net.dns1 8.8.8.8; setprop net.dns2 1.1.1.1; true' || true
adb shell ip route | tee "$OUT/network.txt"
adb shell settings put global http_proxy "$PROXY"
adb shell settings get global http_proxy

echo "=== install + launch ==="
adb install -r FreeReels-Yasuda-unlocked.apk > "$OUT/install.txt" 2>&1
tail -1 "$OUT/install.txt"
adb shell am force-stop "$PKG" || true
adb shell am start -W -n "$PKG/com.dramawave.app.MainActivity" > "$OUT/launch.txt" 2>&1 || true
sleep 45
adb shell dumpsys activity activities | grep -E 'topResumedActivity' | head -1 | tee "$OUT/activity.txt"
adb exec-out screencap -p > "$OUT/feed.png"

echo "=== clear proxy ==="
adb shell settings put global http_proxy :0 || true

echo "=== flow summary ==="
{
  echo "lines=$(wc -l < "$MITM_LOG")"
  grep -c '^>>>' "$MITM_LOG" 2>/dev/null || echo 0
  grep '^<<<' "$MITM_LOG" | awk '{print $2}' | sort | uniq -c | sort -rn | head -10
} | tee "$OUT/summary.txt"
grep -E '^<(<<|    resp)' "$MITM_LOG" 2>/dev/null | grep -i 'auth\|401\|sign' | head -20
