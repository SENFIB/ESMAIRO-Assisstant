# Security and privacy notes

## Owner-only activation

The wake phrase is **اسمایرو**. Activation requires all of the following in
order: phrase detection, calibrated owner speaker verification, and liveness
checks. There is no public fallback. If verification fails, the core does not
produce a spoken acknowledgement. Android/Windows front ends also revoke the
previous UI session after denied or failed audio activation, so an old session
cannot be reused after another speaker is rejected.

The speaker implementation is an application-level GMM/UBM verifier trained
from numerical MFCC features. Enrollment requires varied owner samples and
negative/background samples so a threshold can be calibrated. An uncalibrated
or overlapping profile fails closed. This is not a certified biometric system;
real-world false-accept/false-reject rates must be measured on the target
microphone and Persian speaker population before deployment.

## Replay and synthesis

Passive checks cover silence, clipping, stationary/replay-like signals, and
near-exact matches to known references. They cannot detect every recording,
deepfake, or replay. For sensitive operations, use a fresh challenge and official
OS re-authentication (PIN/biometric). Voice alone must never unlock a device,
approve a payment, send a public message, or start a vehicle.

## Authentication and confirmations

- PINs are salted PBKDF2-HMAC-SHA256 hashes, never plaintext.
- PIN verification has attempt limiting and a lockout.
- Biometric and device-lock adapters are separate from speaker verification.
- Confirmation tokens are random, short-lived, single-use capabilities.
- Gmail refresh tokens and personal context are encrypted at rest; passwords
  are never requested or stored.
- Audit events exclude PINs, audio, message bodies, and confirmation codes.

## Platform limits

Android secure locking in the source front end requires an explicitly
user-enabled `DevicePolicyManager` device-admin receiver with only `force-lock`;
it is not a device-owner bypass and has not been device-tested. Accessibility
Services require user consent and have platform restrictions. Windows commands
use allow-listed executables and official COM/PowerShell interfaces. No adapter
bypasses OS security or vehicle anti-theft systems.

## Deployment checklist

1. Evaluate false acceptance with other speakers saying the exact wake phrase.
2. Evaluate replay, recorded audio, synthetic speech, noise, cold/fatigued voice.
3. Test loss of internet and model unavailability; core must remain fail-closed.
4. Move local keys to OS keychain and encrypt backups.
5. Obtain official API credentials/consent for each external service.
6. Perform native Android/Windows security and accessibility reviews.
