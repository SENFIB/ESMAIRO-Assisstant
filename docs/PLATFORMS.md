# Platform integration guide

## Shared core and trust boundary

The `esmairo_core` package is platform independent and offline by default. A
front end must:

1. Capture PCM audio and construct `AudioClip` at 16 kHz mono (the recognizer
   resamples other rates explicitly).
2. Run `AssistantCore.activate`; never expose a guest activation route.
3. Keep the returned `VoiceSession` secret and expire/revoke it.
4. Register real handlers with `TaskExecutor` for each supported intent.
5. Use `SecurityCenter` for PIN/biometric re-authentication on sensitive actions.

The Android and Windows adapters return only safe step/status metadata to their
UIs. Raw audio, account message bodies, tokens, and voice profiles are not
serialized into front-end results.

## Windows source front end

`windows/esmairo_windows.py` is a Tkinter application using the same core. It
provides local WAV enrollment with varied owner and negative samples,
`sounddevice` microphone capture, owner-verified text sessions, and fixed
allow-listed application/URL actions. `WindowsAutomationAdapter` uses
allow-listed executables, Microsoft.VisualBasic audio volume through
PowerShell, and the official `LockWorkStation` API. Gmail and YouTube open only
fixed official HTTPS destinations.

`windows/build_windows.py` builds a one-file EXE with PyInstaller. On Windows:

```powershell
python -m pip install -e '.[test,asr]'
python -m pip install -r requirements-windows.txt
python scripts/fetch_persian_model.py `
  --destination windows/model/vosk-model-small-fa-0.42 --source archive
python windows/build_windows.py --require-model
```

The expected output is `windows/dist/ESMAIRO.exe`. It is not stored in this
checkout. CI run `52485615863` built it and uploaded `esmairo-windows-executable`
(artifact `18128849637`); the per-user installer was uploaded separately as
`esmairo-windows-installer` (artifact `18130205919`). Neither binary has been
executed on a Windows desktop in this environment. Media-session control and OS
alarm/reminder delivery are not implemented by this front end and therefore fail
explicitly rather than returning simulated success.

## Android source front end

`android/` is a Gradle/Chaquopy project using Python 3.11, Chaquopy 17.2.0,
AGP 9.5.3, Gradle 9.6.0, and the official `com.alphacephei:vosk-android:0.3.75`
AAR. The Java side captures microphone PCM, unpacks the model from private app
assets, and exposes native operations through Chaquopy's `jclass` bridge.
`MainActivity` starts Chaquopy with `AndroidPlatform` exactly once. SciPy is
intentionally omitted from the Android package set; the shared core's tested
NumPy fallbacks cover its DCT, log-sum-exp, resampling, and PCM WAV operations.

The app provides temporary WAV enrollment for varied owner and negative samples,
owner-only audio activation, verified text sessions, allow-listed app launch
intents, media volume, and an explicitly enabled device-admin lock flow. Raw
enrollment WAVs are copied only to a private cache and deleted after enrollment
or activity destruction. No ADB or shell command is used by the production app.

Build on a machine with JDK 17 and Android SDK platform 37:

```bash
python scripts/fetch_persian_model.py --source archive
cd android
./gradlew :app:assembleDebug
```

The expected output is `android/app/build/outputs/apk/debug/app-debug.apk`. It is
not stored in this checkout. CI run `52485615863` built it and uploaded
`esmairo-android-apk` (artifact `18130311286`). Device, microphone, permission,
Play Store, and secure-lock behavior still require physical testing.

Android Accessibility-based arbitrary UI automation is not implemented. Media
session control is not registered without the platform permission/backend, and
secure lock requires the user-enabled device-admin receiver; neither is faked.

## Offline ASR and model management

Install the optional desktop ASR extra and fetch a local model:

```bash
python -m pip install -e '.[asr]'
python scripts/fetch_persian_model.py --destination .artifacts/model --source archive
```

`esmairo_core.persian_model` verifies the pinned archive SHA-256, every required
model-file SHA-256, safe extraction paths, and the packaged Apache-2.0 license
SHA-256. The official release URL is also supported; `auto` tries it before the
pinned source archive. The model and WAV fixture are not stored in Git.

Construct `VoskPersianRecognizer(model_path)` for desktop, or use
`AndroidSpeechRecognizer` with the Android AAR. Recognition is local and fails
explicitly if the model/dependency is missing; no cloud fallback exists. The
real fixture test is file-based evidence, not a microphone or population study.

## External services and safety

Gmail uses Google's official OAuth and Gmail API endpoints. Social plugins use
configured official API endpoints and owner-provided tokens. No credentials are
stored in source code or chat. Public actions require payload-bound, single-use
confirmation. Vehicle control requires an official adapter and explicit safety
status; no anti-theft, immobilizer, safety, or security-control bypass exists.
