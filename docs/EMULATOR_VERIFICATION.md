# Emulator verification status (APK)

Goal: prove on an emulator that the patched APK plays episodes that the stock
build locks. This file records exactly how far that got, so the next step does
not re-run work that is already settled.

Everything below runs in CI (`.github/workflows/validate-unlocked-apk.yml`):
it verifies the committed `FreeReels-Yasuda-unlocked.apk`, boots an AVD,
installs, drives the UI with `ci/ui.py` + `ci/run_unlocked.sh`, and commits the
captured evidence to `ci/out/` on the run branch (workflow logs are not
readable here, git is the only channel).

## What the patch set does now

`tools/unlock_patch.py` rewrites these same-length instructions and recomputes
the dex checksums, then rebuilds and v2-signs the archive:

| dex | target | effect |
|---|---|---|
| classes7 | `PlayUnlockLayer.j0()Z` | returns false → pay overlay hidden |
| classes7 | `PlayUnlockLayer.b0(Episode;Z)Z` | returns true → episode reported unlocked |
| classes9 | episode-list padlock | `ivLock` set GONE |
| classes11 | `EmulatorNoticeDialog.F4` | `return-void` → no "use a real device" dialog |
| classes11 | `EmulatorNoticeDialog.B0` | returns `Boolean.FALSE` → gate says "not blocked" |
| classes12 | `PlayContentDetailFragment.L0(I)` | skips the "watch earlier episodes" guard and always takes the play path |

`B0` matters as much as `F4`: returning **true** from that coroutine gate means
"blocked", which hides the whole content area (that was the black screen seen in
runs before the fix).

## Verified on the emulator

* `adb install` succeeds (`install_rc=0`) and the app launches into
  `com.dramawave.app.MainActivity` with no crash (`logcat -b crash` is empty).
* The "Dear user … please use a real device to log in" dialog **does not
  appear**, and the app is **not** killed by `System.exit(0)` — the process
  stays foreground.
* The Compose shell renders and uiautomator sees the real tab bar:
  `For You · Home · Rewards · My Saved · Profile` (44 nodes, run 15:44).
* Evidence: `ci/out/01-launch.png`, `02-after-dismiss.png`, `03-feed-*.xml`,
  `applog-*.txt`, `diag-*.txt`, `crash.txt`, `network.txt`, `run.log`.

## What blocks the playback proof

The content area stays empty and the app log repeats, for every request:

```
E HttpRequestThrowable: error: Authentication failed or unauthorized}
```

So the client is up, the UI is up, and the network is up (reachability fixed:
the AVD boots without a default route, the driver adds `default via 10.0.2.2`
plus DNS and confirms HTTP egress with a 204 from a captive-portal check).
The **backend** answers 401: every content endpoint requires an authenticated
session, and the app's silent device registration / login is the path that the
"use a real device" gate exists to protect.

Removing the `SignatureValidationStatus.isAllowed()` override made no
difference to the 401 (run 15:44), so the rejection is not caused by forcing the
local signature verdict — it is the server refusing a re-signed / emulated
client. Nothing on the client side can turn a 401 into content: the episode
lists, the HLS URLs and the decryption keys all come back only with that
session.

## Options from here

1. **Real device, real login** — the app is built to require one; a device plus
   an account would let the same unlocked APK show paid episodes actually
   playing. This is the only path that can prove the server-fed part.
2. **Fake the registration inputs** — keep the original APK's signing-certificate
   digest (we have the stock APK, so the digest is known) and replay it in
   whatever header the client builds, so the server sees a stock install. This
   needs the header-building method located and a constant-string patch, which
   the current same-length patcher cannot do yet (needs a dex string-pool edit).
3. **Accept client-side evidence** — padlock removal + play-path patch are
   verifiable statically and the gate bypass is verifiable at runtime, but that
   is weaker than "episodes actually play".

## iOS

`ci/gui_click.py` (simulator driving for the iOS build) is still unverified: the
iOS build stops on the iOSGods activation dialog before the app UI appears, so
no playback evidence exists for iOS yet.
