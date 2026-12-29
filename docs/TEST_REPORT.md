# ESMAIRO test report

- Date: 2026-12-28 (UTC)
- Default command: `python -m pytest -o addopts='' -q`
- Default result: **66 passed, 3 skipped**
- Real-audio command: `ESMAIRO_REAL_ASR=1 ESMAIRO_PERSIAN_MODEL=.artifacts/model ESMAIRO_PERSIAN_AUDIO=.artifacts/asr-fixture/test.wav python -m pytest -o addopts='' -q`
- Real-audio result: **69 passed**
- Package installation: `python -m pip install -e '.[test,asr]' pyyaml` — passed
- Package compilation: `python -m compileall -q esmairo_core windows scripts tests` — passed
- Workflow YAML parse: all four jobs (`test`, `real-persian-asr`, `android`, `windows`) — passed
- Minimal Android import check with `scipy` imports blocked — passed
- `git diff --check` — passed
- The three default skips are the opt-in real model/WAV tests (including the SciPy-disabled fallback case). They are run, not silently omitted, in the real-audio job/report above.

## Real Persian ASR evidence

The managed fetch scripts downloaded the pinned source archive and fixture in
this workspace. Validation covered:

- pinned commit archive SHA-256 `25885c76be6da4e869fde5d6acf24c33115af8663619e59947201cb6e59d994d`;
- all 15 required model-file SHA-256 values;
- Apache-2.0 license SHA-256 `c95bae1d1ce0235ecccd3560b772ec1efb97f348a79f0fbe0a634f0c2ccefe2c`;
- WAV SHA-256 `4a656d803a1e07eb3707365433dccdac7cf2f055d0e0aeae2084d4f6dd255bc3`.

The native 48 kHz fixture was resampled to 16 kHz by the integrated recognizer
and produced `من عرضه این کار رو ندارم` (presentation-character normalization
is handled by the test). This is **file-based ASR evidence only**. It is not a
microphone, noisy-room, real-speaker, replay-attack, or population evaluation.

## Covered by executable tests

- WAV round-trip/resampling, MFCC determinism, DTW, and VAD.
- NumPy fallback equivalence for DCT-II, log-sum-exp, Fourier resampling, and
  stdlib PCM WAV I/O; a real Persian WAV test also runs with SciPy disabled.
- Owner acceptance, different-speaker rejection, short/silent input rejection,
  uncalibrated-profile fail-closed behavior, overlapping calibration rejection,
  profile serialization, and background-model binding.
- Real template wake-word detection and the central activation sequence.
- Rejection of another speaker even when a test wake detector matches, exact
  reference replay rejection, and absence of a spoken response on failure.
- Verified-session enforcement and revocation of a previous platform session
  after denied/failed audio activation.
- Persian normalization, requested app/media/Gmail/calendar/multi-step examples,
  context handling, ambiguous dates, Jalali/Hijri round-trips, and recurring
  schedule due tracking.
- Sensitive-step confirmation, one-time tokens, payload binding, permission
  pauses, missing-handler failure, clarification replacement, retry, and stop.
- PIN verification/rate limiting, encrypted persistence, audit redaction, and
  personal-context consent/export/delete.
- Android target validation, application permissions, media state transitions,
  plugin confirmation, Gmail account wraparound/search/send, and vehicle safety/
  operation authorization.
- Offline model checksum/license validation, missing-model errors, safe archive
  member rejection, dashboard status, and PCM/front-end serialization boundaries.
- Runtime intent-to-adapter execution, confirmed device lock, Gmail send and
  social publish delegation, and missing-service failure.
- Silence/replay heuristics, challenge expiry and single use, OAuth CSRF state,
  Windows executable/URL allow-listing, volume and lock commands.

## Test-double boundary

Synthetic harmonic signals are used for deterministic algorithm tests. Fake
platform, OAuth, Gmail transport, media, plugin, and vehicle adapters are used
only inside `tests/` to verify control flow without external side effects. They
are not production integrations and are not used by the runtime core. The real
Vosk fixture test uses the actual local Vosk library and model files.

## Not covered / not claimed

No physical Android device, Windows desktop session, microphone array, real
Persian speaker population, replay/deepfake attack corpus, official social API,
live Gmail account, or vehicle was available in this environment. No JDK,
Android SDK, Gradle distribution, .NET/MSBuild, or Windows packaging toolchain
was available locally. Therefore this report does **not** claim:

- an APK, EXE, installer, or other native build artifact;
- a remote GitHub Actions run or remote test report;
- real-device microphone, accessibility, secure-lock, or OS-integration behavior;
- production biometric accuracy or real-speaker verification accuracy;
- live service integration, media-session delivery, or OS alarm/reminder delivery.

The Android and Windows source projects and CI definitions are present, but
their build outputs remain unverified until an actual runner succeeds.
