# ESMAIRO

ESMAIRO is an offline-first, owner-only personal voice assistant with a shared
Python core and Android/Windows front-end source projects. The most important
rule is enforced in code:

> **اسمایرو** activates ESMAIRO only when the phrase is detected, the speaker is
> verified against the enrolled owner profile, and the liveness checks pass.
> There is no guest mode and no anonymous activation fallback.

This repository contains tested Python algorithms and native front-end source.
Native binaries are produced by GitHub Actions rather than stored in Git. CI run
`52485615863` successfully built and uploaded the Android APK, Windows EXE, and
per-user Windows installer; physical-device and desktop verification remain
separate acceptance checks.

## Implemented now

- WAV loading/resampling, VAD, MFCC features and normalized DTW.
- Offline keyword spotting from enrolled numerical reference templates.
- Diagonal-GMM owner speaker model + background UBM, calibrated with negative
  speech; uncalibrated/overlapping profiles fail closed.
- Passive replay/liveness heuristics and expiring challenge-response helpers.
- Central activation gate and expiring owner sessions (`esmairo_core/core.py`).
- Offline Persian normalization, intent/entity extraction, multi-step commands,
  ambiguity clarification and context handling.
- Jalali, Gregorian and Hijri conversion, Persian date/time parsing, alarms and
  recurring reminders.
- Confirmation-aware autonomous task executor with permissions, stop, retry,
  clarification replacement and duplicate-step protection.
- Default runtime wiring from intents to real app/media/calendar/security
  adapters and explicitly gated Gmail/plugin/vehicle handlers.
- AES-GCM local storage for numerical voice models, personal context and Gmail
  refresh tokens; raw audio is not persisted by the store.
- Security Center with salted PBKDF2 PINs, attempt limiting, biometric and
  device-lock adapter boundaries, permissions and audit events.
- Windows/Android application adapter contracts, media engine, official-API
  plugin system, multi-account Gmail OAuth manager, and automotive safety/
  authorization module.
- Managed Persian Vosk model installation with archive/file SHA-256 checks,
  path-traversal protection, and verified Apache-2.0 license packaging.
- Real file-based Persian ASR with 48 kHz-to-16 kHz resampling and an opt-in
  checksum-pinned WAV integration test.
- Android Chaquopy/Vosk source project with microphone capture, owner
  enrollment, native app/volume/device-admin boundaries, and a Gradle wrapper.
- Windows Tkinter/PyInstaller front-end source with local WAV enrollment,
  microphone capture, verified sessions, and allow-listed OS actions.
- GitHub Actions definitions for core tests, real ASR, Android APK, and Windows
  EXE/installer builds; remote run `52485615863` completed all five jobs.

## Security order

```text
wake phrase
  -> owner speaker verification
  -> replay/liveness checks
  -> owner session
  -> Persian command planning
  -> registered platform handler
```

A failed activation returns no spoken response. Voice verification is **not** a
replacement for Android/Windows PIN or biometric authentication. Sending,
publishing, deleting, locking and vehicle actions have explicit confirmation or
re-authentication boundaries. See [docs/SECURITY.md](docs/SECURITY.md).

## Install and test

Python 3.10+ is required.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest -q
```

The default suite uses deterministic **synthetic audio** and test doubles only
for platform/network boundaries. It does not claim real-world speaker-recognition
accuracy. No model or voice dataset is stored in Git. The optional real-audio
test downloads a pinned model and WAV fixture, verifies their hashes, and runs
locally without a cloud ASR service:

```bash
python scripts/fetch_persian_model.py --destination .artifacts/model --source archive
python scripts/fetch_asr_fixture.py --destination .artifacts/asr-fixture
ESMAIRO_REAL_ASR=1 \
ESMAIRO_PERSIAN_MODEL=.artifacts/model \
ESMAIRO_PERSIAN_AUDIO=.artifacts/asr-fixture/test.wav \
python -m pytest -q
```

The fixture test is file-based evidence only; it is not a microphone, noisy-room,
or real-speaker evaluation.

### CLI examples

Parse a command without any network service:

```bash
esmairo nlu "تلگرام رو باز کن"
esmairo nlu "آهنگ رو سی ثانیه عقب ببر"
esmairo calendar "فردا ساعت هفت بیدارم کن" --now 2026-12-28T12:00:00+00:00
```

Enroll varied owner phrases and negative/background phrases. Repeat the owner
and negative options for multiple recordings:

```bash
esmairo enroll \
  --store-dir ./local-state --owner-id owner \
  --owner-wav ./recordings/owner-1.wav \
  --owner-wav ./recordings/owner-2.wav \
  --negative-wav ./recordings/negative-1.wav \
  --negative-wav ./recordings/negative-2.wav

esmairo activate --store-dir ./local-state --wav ./recordings/check.wav
```

Enrollment stores numerical models, not the source recordings. Negative samples
are necessary to calibrate a safe threshold; if owner and negative scores
overlap, enrollment fails instead of enabling activation.

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the module map and trust
boundaries, and [docs/PLATFORMS.md](docs/PLATFORMS.md) for native integration
requirements. The main entry points are:

```python
from esmairo_core import AssistantCore, EnrollmentService
```

Platform front ends provide microphone capture, OS authentication, media
backends, and registered application handlers. `TaskExecutor` fails a run when
a handler is missing rather than returning a simulated success.

## Explicitly not completed yet

The following are not represented as finished capabilities:

- Physical-device execution of the CI-built APK/EXE/installer. The binaries are
  remote CI artifacts, not files in this checkout; device and desktop testing
  have not been performed in this environment.
- Device-tested microphone capture, the complete specified UI page set, and
  Android Accessibility-based UI automation. The front ends currently provide
  their own enrollment/command screens, not every requested page.
- A model bundled in Git or a production microphone/noisy-environment ASR
  evaluation. The managed downloader and real WAV fixture test are implemented;
  distribution must package and evaluate the verified model separately.
- Real-microphone speaker-verification accuracy, anti-deepfake coverage, and
  false-accept/false-reject testing with real people.
- Live Telegram/Instagram/YouTube/LinkedIn/WhatsApp credentials and policy
  review, live Gmail account testing, and vehicle-device testing.
- Platform media-session scheduling and OS alarm/reminder delivery in the new
  front ends. Missing backends fail explicitly; they are not simulated.
- Android secure lock on a physical device. The source requires an explicitly
  enabled device-admin receiver and has not been device-tested.
- Online AI reasoning/search; the core intentionally makes no hidden network
  calls.

## CI and reports

`.github/workflows/ci.yml` defines core tests on Ubuntu/Windows, a real Persian
ASR job, an Android APK build, and Windows EXE/installer builds. Remote run
[`52485615863`](https://github.com/SENFIB/ESMAIRO-Assisstant/actions/runs/52485615863)
completed successfully. Its uploaded artifact ZIPs are:

- `esmairo-android-apk` (artifact `18130311286`, 105,947,827 bytes);
- `esmairo-windows-executable` (artifact `18128849637`, 114,960,839 bytes);
- `esmairo-windows-installer` (artifact `18130205919`, 116,966,860 bytes);
- `esmairo-real-asr-report` (artifact `18128798187`, 528 bytes).

Sizes above are artifact ZIP sizes, not raw binary sizes. The current local
report is in [docs/TEST_REPORT.md](docs/TEST_REPORT.md). Third-party/model
licensing notes are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
