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
: > "$OUT/mitmdump.log"
start_proxy() {
  PYTHONUNBUFFERED=1 nohup mitmdump --set block_global=false --set connection_strategy=lazy \
    --listen-host 0.0.0.0 --listen-port 8080 -s ci/mitm_log.py \
    >> "$OUT/mitmdump.log" 2>&1 &
  echo $! > "$OUT/mitm.pid"
}
PROXY_OK=0
for attempt in 1 2 3; do
  start_proxy
  sleep 8
  PID=$(cat "$OUT/mitm.pid")
  alive=$(kill -0 "$PID" 2>/dev/null && echo yes || echo no)
  code=$(curl -s -m 15 -x http://127.0.0.1:8080 http://example.com -o /dev/null -w '%{http_code}' || true)
  echo "attempt $attempt pid=$PID alive=$alive proxy_http=$code" | tee -a "$OUT/proxy.txt"
  if [ "$code" = "200" ]; then PROXY_OK=1; break; fi
  kill "$PID" 2>/dev/null || true
  sleep 3
done
echo "proxy_ok=$PROXY_OK" | tee -a "$OUT/proxy.txt"
pgrep -af mitmdump | tee -a "$OUT/proxy.txt" || true
tail -6 "$OUT/mitmdump.log"
[ -f "$HOME/.mitmproxy/mitmproxy-ca-cert.pem" ] || { echo "ca: MISSING"; exit 1; }
echo "ca: present"

echo "=== trust CA (Android 14 keeps the store in the conscrypt apex) ==="
HASH=$(openssl x509 -inform PEM -subject_hash_old -in "$HOME/.mitmproxy/mitmproxy-ca-cert.pem" | head -1)
echo "ca_hash=$HASH"
adb root >/dev/null 2>&1 || true
sleep 5
adb shell id | tee "$OUT/root.txt"
adb shell 'rm -rf /data/local/tmp/cacerts; mkdir -p /data/local/tmp/cacerts' || true
adb shell 'cp /apex/com.android.conscrypt/cacerts/* /data/local/tmp/cacerts/ 2>/dev/null; ls /data/local/tmp/cacerts | wc -l'
adb push "$HOME/.mitmproxy/mitmproxy-ca-cert.pem" "/data/local/tmp/cacerts/$HASH.0" 2>&1 | tail -1
adb shell "chmod 644 /data/local/tmp/cacerts/*"
adb shell 'mount -t tmpfs tmpfs /apex/com.android.conscrypt/cacerts' 2>&1 | tee -a "$OUT/root.txt"
adb shell 'cp /data/local/tmp/cacerts/* /apex/com.android.conscrypt/cacerts/ && chmod 644 /apex/com.android.conscrypt/cacerts/* && echo mounted_ok' | tee -a "$OUT/root.txt"
adb shell 'ls /apex/com.android.conscrypt/cacerts | wc -l'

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
sleep 60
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
