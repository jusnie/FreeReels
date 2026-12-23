#!/usr/bin/env bash
# Build the unlocked APK, install it on the CI emulator, drive the UI to a
# non-free episode and capture proof of playback.
set -u
PKG=com.freereels.app
OUT=ci/out
mkdir -p "$OUT"

echo "=== install ==="
adb install -r FreeReels-Yasuda-unlocked.apk > "$OUT/install.txt" 2>&1
echo "install_rc=$?" | tee -a "$OUT/install.txt"
tail -3 "$OUT/install.txt"

adb shell settings put global window_animation_scale 0 || true
adb shell settings put system screen_off_timeout 1800000 || true

echo "=== launch ==="
adb shell am force-stop "$PKG" || true
adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1 > "$OUT/launch.txt" 2>&1 || true
sleep 25
adb shell dumpsys activity activities | grep -E 'topResumedActivity|mResumedActivity' | head -3 | tee "$OUT/activity-launch.txt"

python3 - <<'PY'
import sys, time
sys.path.insert(0, 'ci')
from ui import *          # noqa: F401,F403

screenshot('01-launch')
dismiss_dialogs(rounds=6)
screenshot('02-after-dismiss')
nodes = dump('03-feed')

# --- open the episode list of the series currently in the feed -------------
opened = False
for pat in (r'episode', r'全集', r'全部', r'all episodes', r'选集', r'list'):
    n = find(nodes, pat)
    if n:
        tap_node(n, f'episode-entry {pat}')
        opened = True
        break
if not opened:
    # fall back: the bottom-right info button of the feed card
    w, h = 1080, 2340
    _, size, _ = adb('shell', 'wm', 'size')
    print('[wm]', size)
    tap(w - 60, h - 200, 'bottom-right icon')
time.sleep(6)
screenshot('04-episode-sheet')
nodes = dump('05-episode-sheet')

# --- pick a non-free episode (index >= 3) ---------------------------------
picked = None
for want in ('3', '4', '5'):
    for n in nodes:
        if n['text'] == want and n['clickable']:
            picked = n
            break
        if n['text'] == want and not picked:
            picked = n
    if picked:
        break
if picked:
    tap_node(picked, f'episode {picked["text"]}')
else:
    tap(540, 1200, 'sheet fallback tap')
time.sleep(10)
screenshot('06-after-episode-tap')
dump('07-after-episode-tap')

playing = player_evidence()
screenshot('08-player')
with open(f'{OUT}/verdict.txt', 'w') as f:
    f.write(f'activity={current_activity()}\nplaying_hint={playing}\n')
print(open(f'{OUT}/verdict.txt').read())

adb shell dumpsys activity activities > "$OUT/activity-final.txt" 2>&1 || true
adb logcat -d -v time > "$OUT/logcat.txt" 2>&1 || true
PY

echo "=== artifacts ==="
ls -la "$OUT"
