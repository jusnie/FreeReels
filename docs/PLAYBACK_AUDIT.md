# FreeReels mod — can we play full episodes of every series?

Audit date: 2026-12-23
Build audited: `FreeReels-Yasuda.apk` on `arena/73579097-freereels` (PR #1, head `a408225`)
Method: Dalvik disassembly of the patched `classes*.dex` with `tools/dalvik.py` + review of the
CI evidence branches `ci/apk-evidence` / `ci/ios-evidence`.

## Verdict

**No — not yet.** Free episodes play, but every episode past the series' free window still hits
the pay/unlock gate. The Android build never patched the per-episode unlock path; it only patched
ads, the LEEAPK popup, the VIP flag and HD downloads. There is also **no end-to-end proof of
playback** on either platform, because both CI harnesses are stopped at a login/anti-emulator gate.

| | Android (`FreeReels-Yasuda.apk`) | iOS (`StoryReel-Yasuda.ipa`) |
|---|---|---|
| Ads | patched off (A1–A4, P1–P6) | patched off |
| VIP flag | forced true (client only) | forced true |
| HD / 720p–1080p download | unlocked (`DownloadResolutionRewardState`) | subscription hidden |
| LEEAPK / crack popup | `mainDialog` → `return-void` | iOSGods stub stripped |
| **Per-episode unlock gate** | **untouched** | patched (`checkUnlockCount=0`, `e4a103d` / `cab1a8d`) |
| Playback proven in CI | no — "use a real device to log in" notice | no — iOSGods activation dialog |

## What the Android client actually does with a locked episode

1. **Free window is server-driven and still enforced in the UI.**
   `feature/home/detail/adapter/h.q()` shows the padlock for every episode index ≥ the free count
   passed into `E(currentIndex, freeCount, episodes)` (padlock = `HomeEpisodesItemBinding.ivLock`,
   `visibility = GONE` only while `index < freeCount`).

2. **The episode model still carries the lock state.** `shared/models/Episode` (Series.kt) has
   `unlock`, `userUnlocked`, `free`, `couponUnlock`, `needDiamond`, `episodePrice`, `payMode`
   (Series), `multiUnlockInfo`, `vipLockDays`. `VideoSource$a.d()` — i.e. `Episode.isValid()` — is
   `hasUrl && !isLocked()`, and only `Episode.isLocked()` was neutralised (`const/4 v0,#0; return v0`
   at classes11 code_off 8693368). The `unlock` / `userUnlocked` / `free` flags are **not** patched.

3. **The pay/ads overlay is fully intact.** `feature/home/layer/PlayUnlockLayer` (classes7, not
   touched by any commit in the branch) still decides whether to show the coin/VIP/ad panel:
   `j0()` → `b0(Episode, boolean)` (`code_off` 7269428) returns "playable without unlock" only for
   `episode.index == 1`, for a data-check miss, or when `DataCheckListener.u2()` is true; otherwise
   the `LayerPayUnlockBinding` "pay unlock" content is shown over the player.

4. **The free "watch an ad to unlock" route is dead in this build.**
   `PlayDetailFragment.x7(Episode)` (classes.dex, `code_off` 6820936) is the ad-unlock eligibility
   check and explicitly requires `!WalletBean.isVip()`. VIP is forced true by the mod, so it now
   always returns `false`; on top of that every rewarded-ad gate was forced to return `false`
   (A1–A4), so `AdViewModel.w(episodeId)` (`AdViewModel->t0` hook, default `false`) can never be
   satisfied either. Net effect: locked episodes degrade to "buy coins / buy VIP" only — strictly
   *worse* than the stock app, which at least let you watch an ad.

5. **VIP being forced does not buy playback.** `PlayUnlockLayer` only reads
   `WalletBean.U()` (isVip) to pick the "VIP unlocked" success dialog after an unlock already
   succeeded — it is never used to skip the paywall. Media URLs and the AES playback credential
   (`AesPlaybackCredential*`, `/drama/hls-key`) are issued by the server, so a client-side VIP flag
   cannot unlock paid media anyway.

## Evidence from the CI harnesses

* `ci/apk-evidence` (run 50903680098, success): app launched, `topResumedActivity` reached
  `com.dramawave.feature.home.detail.DramaSeriesActivity`, then the screenshot shows
  *"Dear user, for your account security and better experience, please use a real device to log in"*
  — the emulator is refused by the app, so no episode could be played or asserted.
* `ci/ios-evidence` (run 50916583077, success): app installs and launches, frames show the
  **iOSGods** "You must login to your iOSGods account to activate this cheat" dialog. The iOS
  unlock patches are therefore shipped but equally unproven.

## What would make full episodes play (next patch set, Android)

Target the unlock state instead of the UI, in this order:

1. `shared/models/Episode->h0()Z` (classes11, `code_off` 8692212, reads field `n0` = `unlock`) →
   `const/4 v0,#1; return v0` so every episode reports "unlocked".
2. `shared/models/Episode->i0()Z` (reads `u0` = `userUnlocked`) and `d0()/o0()` (coupon/needDiamond
   style flags) → same forced-true treatment, so `x7()` and the episode-list badge agree.
3. `feature/home/layer/PlayUnlockLayer->b0(...)` (`code_off` 7269428) → `const/4 v0,#1; return v0`
   and `j0()` (`code_off` 7271200) → hide the pay content unconditionally, so the panel can never
   cover the player even if a new event path appears.

Then rebuild + re-sign (`tools/package_sign.py`) and verify on a **physical device** (emulator is
blocked by the anti-emulator login check). Server-side reality remains: if the CDN/`/drama/hls-key`
refuses a paid episode, the player will spin on a locked rendition no matter what the client flags say.

## Reproduce

```bash
python3 tools/dalvik.py            # disassembler used for every offset above
# dump a method:
python3 - <<'PY'
import sys; sys.path.insert(0,'tools')
from dalvik import Dex
d = Dex('classes11.dex')
d.dump_method('Lcom/dramawave/shared/models/Episode;', 'isLocked')
PY
```
