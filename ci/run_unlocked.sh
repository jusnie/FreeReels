#!/usr/bin/env bash
# Build the unlocked APK, install it on the CI emulator, drive the UI to a
# non-free episode and capture proof of playback.
set -u
PKG=com.freereels.app
OUT=ci/out
mkdir -p "$OUT"
exec > >(tee -a "$OUT/run.log") 2>&1
echo "=== run $* $(date -u) ==="

echo "=== install ==="
adb install -r FreeReels-Yasuda-unlocked.apk > "$OUT/install.txt" 2>&1
echo "install_rc=$?" | tee -a "$OUT/install.txt"
tail -3 "$OUT/install.txt"

adb shell settings put global window_animation_scale 0 || true
adb shell settings put system screen_off_timeout 1800000 || true

echo "=== launch ==="
adb shell am force-stop "$PKG" || true
adb shell pm grant "$PKG" android.permission.POST_NOTIFICATIONS 2>/dev/null || true
adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1 > "$OUT/launch.txt" 2>&1 || true
sleep 20
adb shell dumpsys activity activities | grep -E 'topResumedActivity|mResumedActivity' | head -3 | tee "$OUT/activity-launch.txt"

python3 - <<'PY'
import sys, time
sys.path.insert(0, 'ci')
from ui import *          # noqa: F401,F403

def note(msg):
    print(f'--- {msg} | activity={current_activity()}')
    with open(f'{OUT}/steps.txt', 'a') as f:
        f.write(f'{msg} | activity={current_activity()}\n')

screenshot('01-launch')
note('launched')
dismiss_dialogs(rounds=8)
screenshot('02-after-dismiss')
note('dialogs dismissed')
nodes = dump('03-feed')

# --- open an episode list -------------------------------------------------
opened = False
for pat in (r'episode', r'all episodes', r'全集', r'选集', r'全部', r'list'):
    n = find(nodes, pat, clickable_only=True) or find(nodes, pat)
    if n:
        tap_node(n, f'episode-entry {pat}')
        opened = True
        break
if not opened:
    _, size, _ = adb('shell', 'wm', 'size')
    m = re.search(r'(\d+)x(\d+)', size or '')
    w, h = (int(m.group(1)), int(m.group(2))) if m else (1080, 2340)
    print('[wm]', w, h)
    tap(w // 4, h - 260, 'bottom-left title area')
time.sleep(6)
screenshot('04-episode-sheet')
note('after episode entry tap')
nodes = dump('05-episode-sheet')

# --- pick a non-free episode (index >= 3) ---------------------------------
picked = None
for want in ('3', '4', '2'):
    cands = [n for n in nodes if n['text'] == want]
    if cands:
        picked = sorted(cands, key=lambda n: -n['center'][1])[0]
        break
if picked:
    tap_node(picked, f'episode {picked["text"]}')
    note(f'tapped episode {picked["text"]}')
else:
    tap(540, 1400, 'sheet fallback tap')
    note('sheet fallback tap')
time.sleep(12)
screenshot('06-after-episode-tap')
dump('07-after-episode-tap')
note('after episode tap, waiting for player')

playing = player_evidence()
screenshot('08-player')
note('player evidence captured')
with open(f'{OUT}/verdict.txt', 'w') as f:
    f.write(f'activity={current_activity()}\nplaying_hint={playing}\n')
print(open(f'{OUT}/verdict.txt').read())
PY

echo "=== artifacts ==="
ls -la "$OUT"
