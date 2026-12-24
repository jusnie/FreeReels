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

## Is the 401 caused by our re-signed APK?

Two independent checks say no.

**Control build.** `tools/unpatch_guard.py` rebuilds an APK that keeps only the
two `EmulatorNoticeDialog` patches (dialog + gate) and reverts every paywall
patch. It is installed and driven by `ci/run_guardonly.sh`. Result: the control
build still logs the same rejections (`auth_failures=18`, empty feed, no crash),
so the paywall patches are not what the server is objecting to.

**The request signature has nothing to do with the APK certificate.** The login
flow builds it in `Lcom/dramawave/feature/login/viewmodel/d;->invokeSuspend`
(classes10.dex, code_off 6972960):

```
const-string v8, '8IAcbWyCsVhYv82S2eofRqK1DF3nNDAv'   # fixed app salt
new StringBuilder(v8).append(<device id>)
sign = Lcom/dramawave/core/common/toolkit/y;->a(Ljava/lang/String;)Ljava/lang/String;
```

and `toolkit/y;->b([B)` (classes5.dex, code_off 7166512) is a plain
`MessageDigest.getInstance("MD5")` rendered as lowercase hex. So the value sent
as `sign` (field of `Ltb/z;` with `deviceId`, `deviceName`, `sign`) is
`md5(salt + deviceId)` — a hardcoded salt plus a device identifier. Replaying
the original APK's signing-certificate digest therefore cannot change anything
the server sees; that was the hypothesis to test and it is ruled out.

**Interception attempt.** `ci/run_mitm.sh` + `ci/mitm_log.py` boot the emulator
with a writable system image, bind-mount mitmproxy's CA into the conscrypt apex
(root: `uid=0`, 135 certs in the store, verified in `ci/out/mitm/root.txt`) and
set the global HTTP proxy. The proxy is confirmed listening (a runner-side
`curl` through it returns 200) but the app produces **zero** proxied requests —
it ignores the system proxy, so its headers/body were not observable this way.
A transparent redirect or a device-side capture is needed for that.

## What the API itself says

`ci/probe_api.py` (workflow `probe-api.yml`, no emulator needed) calls the
gateway directly. Findings:

* the gateway prefix is `/frv2-api`; `/health` answers
  `{"code":200,...}` and, e.g.,
  `GET https://apiv2.free-reels.com/frv2-api/drama/info_v2?drama_id=1`
  answers **HTTP 200** with `{"code":401,"message":"Authentication failed or
  unauthorized"}` — the same text the app logs.
* `/frv2-api/user/login` is a `POST` whose body is
  `Lcom/dramawave/service/api/model/LoginModel;` with the fields
  **`deviceId`, `deviceName`, `infos`, `smDeviceId`, `type`, `ydToken`**
  (read from the dex annotations with `tools/annots.py`; the `@Body` marker is
  on that parameter).
* sending that body — with every combination of `type` 0/1/2/3, with and
  without `infos`/`smDeviceId`/`ydToken` — is answered
  `{"code":400,"message":"Invalid parameters"}`. Everything else stays 401:
  `/user/profilev2`, `/user/short_token`, `/user/risk/check`, `/user/config`,
  `/drama/info_v2`.

`smDeviceId` is the Shumei (数美) device fingerprint — the APK bundles
`com/ishumei/...` (463 class references) — and `ydToken` is a Yidun (易盾) risk
token, matching the `/risk/yidun/check` and `/frv2-api/risk/sm/proxy` endpoints.
Those tokens are produced by the anti-fraud SDKs and validated **server side**,
which is exactly what the "for your account security and better experience,
please use a real device to log in" dialog is about.

Conclusion: without a risk-checked login there is no session token, so every
content call is 401 and no episode — free or paid — can be fetched. This is
server-side and cannot be reached by patching the client.

## Options from here

1. **Real device, real login** — the app is built to require one, and now we
   know exactly why (Shumei/Yidun risk tokens). A device plus an account would
   let the same unlocked APK show paid episodes actually playing; that is the
   only path that can prove the server-fed part.
2. **Speak the API ourselves.** With the signing scheme recovered
   (`md5("8IAcbWyCsVhYv82S2eofRqK1DF3nNDAv" + deviceId)`) the device-registration
   and content calls can be reproduced from a script, which would show the exact
   JSON error behind the 401 and whether a session token is all that is missing.
3. **Accept client-side evidence** — padlock removal + play-path patch are
   verifiable statically and the gate bypass is verifiable at runtime, but that
   is weaker than "episodes actually play".

## iOS

`ci/gui_click.py` (simulator driving for the iOS build) is still unverified: the
iOS build stops on the iOSGods activation dialog before the app UI appears, so
no playback evidence exists for iOS yet.
