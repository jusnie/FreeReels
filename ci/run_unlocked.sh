#!/usr/bin/env bash
# Build the unlocked APK, install it on the CI emulator, drive the UI to a
# non-free episode and capture proof of playback.
set -u
PKG=com.freereels.app
OUT=ci/out
mkdir -p "$OUT"
exec > >(tee -a "$OUT/run.log") 2>&1
echo "=== run $(date -u) ==="

echo "=== install ==="
adb install -r FreeReels-Yasuda-unlocked.apk > "$OUT/install.txt" 2>&1
echo "install_rc=$?" | tee -a "$OUT/install.txt"
tail -3 "$OUT/install.txt"

echo "=== network ==="
: > "$OUT/network.txt"
adb root >/dev/null 2>&1 || true
sleep 4
adb shell 'ip route add default via 10.0.2.2 dev eth0 2>/dev/null; ip route add default via 10.0.2.2 dev wlan0 2>/dev/null; true' >> "$OUT/network.txt" 2>&1
adb shell 'setprop net.dns1 8.8.8.8; setprop net.dns2 1.1.1.1; true' >> "$OUT/network.txt" 2>&1
adb shell settings put global private_dns_mode off || true
adb shell ip route >> "$OUT/network.txt" 2>&1
HTTP_OK=0
for i in $(seq 1 14); do
  probe=$(adb shell 'printf "GET /generate_204 HTTP/1.0\r\nHost: connectivitycheck.gstatic.com\r\n\r\n" | toybox nc connectivitycheck.gstatic.com 80' 2>&1 | tail -c 200; echo "rc=$?")
  echo "probe $i: $probe" >> "$OUT/network.txt"
  case "$probe" in *HTTP*|*rc=0*) HTTP_OK=1; break;; esac
  sleep 5
done
echo "http_ok=$HTTP_OK" >> "$OUT/network.txt"
API_PROBE=$(adb shell 'toybox nc -w 5 apiv2.free-reels.com 443 </dev/null; echo tcp_rc=$?' 2>&1 | tail -2)
echo "api_tcp: $API_PROBE" >> "$OUT/network.txt"
DNS_PROBE=$(adb shell 'getent hosts apiv2.free-reels.com || toybox nslookup apiv2.free-reels.com' 2>&1 | head -3)
echo "api_dns: $DNS_PROBE" >> "$OUT/network.txt"
echo "api_probe: $API_PROBE" >> "$OUT/network.txt"
adb shell wm size >> "$OUT/network.txt" 2>&1
tail -12 "$OUT/network.txt"

adb shell settings put global window_animation_scale 0 || true
adb shell settings put system screen_off_timeout 1800000 || true

echo "=== launch ==="
adb shell am force-stop "$PKG" || true
adb shell pm grant "$PKG" android.permission.POST_NOTIFICATIONS 2>/dev/null || true
adb shell logcat -b crash -c || true
adb shell am start -W -n "$PKG/com.dramawave.app.MainActivity" > "$OUT/launch.txt" 2>&1 || true
adb shell logcat -d -b crash > "$OUT/crash.txt" 2>&1 || true
sleep 40
adb shell dumpsys activity activities | grep -E 'topResumedActivity|mResumedActivity' | head -3 | tee "$OUT/activity-launch.txt"

python3 - <<'PY'
import sys, time
sys.path.insert(0, 'ci')
from ui import *          # noqa: F401,F403

STEPS = f'{OUT}/steps.txt'

def note(msg):
    act = current_activity()
    print(f'--- {msg} | activity={act}')
    with open(STEPS, 'a') as f:
        f.write(f'{msg} | activity={act}\n')

def labels(nodes):
    return [n['text'] or n['desc'] for n in nodes if n['text'] or n['desc']]

screenshot('01-launch')
note('launched')
diagnostics('launch')
dismiss_dialogs(rounds=8)
screenshot('02-after-dismiss')
note('dialogs dismissed')
diagnostics('after-dismiss')

for attempt in range(3):
    nodes = dump(f'03-feed-{attempt}')
    note(f'feed dump {attempt}: {" | ".join(labels(nodes))[:400]}')

    # 1) explicit "episodes" affordance
    target = None
    for pat in (r'episode', r'all episodes', r'选集', r'全集', r'全部', r'\blist\b'):
        target = find(nodes, pat, clickable_only=True) or find(nodes, pat)
        if target:
            break
    if target:
        tap_node(target, f'episodes affordance ({attempt})')
    else:
        _, size, _ = adb('shell', 'wm', 'size')
        m = re.search(r'(\d+)x(\d+)', size or '')
        w, h = (int(m.group(1)), int(m.group(2))) if m else (1080, 2340)
        print('[wm]', w, h)
        # the title / series-info block sits bottom-left above the progress bar
        tap(int(w * 0.25), h - 320, f'bottom-left info block ({attempt})')
    time.sleep(10)
    screenshot(f'04-after-entry-{attempt}')
    nodes = dump(f'05-sheet-{attempt}')
    note(f'sheet dump {attempt}: {" | ".join(labels(nodes))[:400]}')

    digits = [n for n in nodes if n['text'].isdigit()]
    if digits:
        note(f'episode grid visible: {len(digits)} numeric tiles')
        break
    # scroll the feed and retry
    adb('shell', 'input', 'swipe', 540, 1700, 540, 600, 300)
    time.sleep(4)

# --- pick a non-free episode (3 or 4, else the highest visible digit) ------
picked = None
for want in ('3', '4', '5', '2'):
    cands = [n for n in nodes if n['text'] == want]
    if cands:
        picked = sorted(cands, key=lambda n: -n['center'][1])[0]
        break
if picked is None:
    digits = [n for n in nodes if n['text'].isdigit()]
    if digits:
        picked = sorted(digits, key=lambda n: int(n['text']))[-1]
if picked:
    tap_node(picked, f'episode "{picked["text"]}"')
    note(f'tapped episode "{picked["text"]}"')
else:
    tap(540, 1400, 'sheet fallback tap')
    note('sheet fallback tap')

time.sleep(14)
screenshot('06-after-episode-tap')
nodes = dump('07-after-episode-tap')
note(f'after tap: {" | ".join(labels(nodes))[:400]}')

playing = player_evidence()
screenshot('08-player')
note('player evidence captured')
with open(f'{OUT}/verdict.txt', 'w') as f:
    f.write(f'activity={current_activity()}\nplaying_hint={playing}\n')
print(open(f'{OUT}/verdict.txt').read())
PY

echo "=== artifacts ==="
ls -la "$OUT"
