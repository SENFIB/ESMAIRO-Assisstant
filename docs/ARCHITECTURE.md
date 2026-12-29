# ESMAIRO architecture

## Security invariant

`AssistantCore.activate` has one activation path and no anonymous fallback:

1. `WakeWordEngine` must recognize the configured phrase **اسمایرو**.
2. `SpeakerVerifier` must accept the clip against an explicitly enrolled,
   calibrated owner profile.
3. `AntiSpoofingEngine` must pass its passive replay/liveness checks.
4. Only then is a short-lived `VoiceSession` created and **بله قربان؟** returned.

A failed step returns `activated=False` and `response=None`. Command execution
requires a valid, unexpired session. There is deliberately no “any voice” or
“guest” mode.

## Module map

| Module | Responsibility | Deployment status |
|---|---|---|
| `audio.py`, `features.py` | WAV, resampling, VAD, MFCC/DTW | Implemented and tested |
| `wake_word.py` | Offline enrolled-template keyword spotting | Implemented; real-microphone evaluation required |
| `speaker.py` | Diagonal-GMM owner + UBM verification | Implemented and tested on synthetic signals |
| `anti_spoof.py` | Passive heuristics and one-time challenges | Implemented; not proof of human liveness |
| `speech.py`, `persian_model.py` | Local Vosk ASR, managed model/license verification | Backend and real WAV fixture tested; model not stored in Git |
| `android_platform.py`, `windows_platform.py` | Native front-end boundaries and fail-closed sessions | Source implemented; device/build validation pending |
| `nlu.py`, `text.py` | Offline Persian normalization, intents, entities | Implemented and tested |
| `calendar_engine.py` | Jalali/Gregorian/Hijri and schedules | Implemented and tested |
| `task.py`, `reasoning.py` | Multi-step planning, confirmation, recovery | Implemented and tested |
| `runtime.py` | Default intent-to-adapter wiring with strict preconditions | Implemented and tested with test adapters |
| `automation.py`, `media.py` | Windows/Android adapter boundaries and media state | Adapters implemented; device testing required |
| `plugins.py`, `gmail.py` | Official API plugins and multi-account Gmail OAuth | Implemented; credentials/device APIs required |
| `security.py`, `storage.py` | PIN/biometric boundary, audit, encrypted local state | Implemented and tested |
| `automotive.py` | Official vehicle adapter, safety and one-time authorization | Implemented; no real vehicle tested |
| `models.py` | Offline model registry, license/checksum metadata | Implemented; no model bundled |
| `dashboard.py` | UI-neutral status snapshot | Implemented |

The shared core is platform independent. The Android and Windows source front
ends supply microphone capture, enrollment UI, and selected native adapters;
media backends, OS authentication, and official application/vehicle adapters
remain platform-specific and must be explicitly configured. A Python core test
is not an APK or Windows EXE build.

## Data flow

```text
microphone (native front end)
  -> AudioClip -> wake phrase -> owner GMM/UBM -> liveness
  -> VoiceSession -> Persian NLU -> TaskExecutor
  -> registered platform handler -> result/status
```

Raw audio is not persisted by core enrollment or `LocalStore`; profiles, UBM,
and wake references contain numerical features only. The Android enrollment UI
uses a private temporary WAV cache and deletes it after enrollment/destruction.
Sensitive JSON and Gmail refresh tokens are encrypted with AES-GCM. The local
key should be moved to the OS keychain in a production deployment.

## Trust boundaries

- A wake-word match is not identity proof.
- A speaker score is not OS authentication.
- Passive anti-spoofing is not a guarantee against all replay/synthesis.
- A plugin/Gmail/vehicle handler is never invented by the core; missing handlers
  fail the task instead of reporting success.
- Public actions require a short-lived, single-use confirmation capability.
- Vehicle controls additionally require explicit official safety status.
