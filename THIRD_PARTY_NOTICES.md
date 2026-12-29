# Third-party notices

## Persian speech model and fixture

No model or voice dataset is stored in Git. The optional managed downloader uses
`vosk-model-small-fa-0.42`, identified by its upstream distribution as
Apache-2.0. The pinned source archive is
`omid3098/Parspeak` commit `188bdf502aab87852c89c1cff9eb4c82c1dd4234`; its
model files are independently checked against the manifest in
`esmairo_core/persian_model.py`. The official release archive hash is also
recorded there.

The actual license text is included as
`licenses/Vosk-Persian-Model-LICENSE.txt` and as package data beside
`esmairo_core/persian_model.py`. Its SHA-256 is
`c95bae1d1ce0235ecccd3560b772ec1efb97f348a79f0fbe0a634f0c2ccefe2c`, matching
the release's published license-asset digest. The small Persian WAV fixture is
fetched only for the opt-in test and is not redistributed in the repository.
Model quality metrics published by upstream are not ESMAIRO test results.

## Runtime and build dependencies

Runtime dependencies are declared in `pyproject.toml` and `requirements.txt`:
NumPy, SciPy, PyCryptodome, jdatetime, and hijridate. The optional desktop ASR
backend is Vosk. Android uses Chaquopy, the official Vosk Android AAR, JNA,
Android/AGP tooling, and the Python packages pinned in `android/app/build.gradle.kts`.
Windows packaging uses PyInstaller and sounddevice. Android omits SciPy and uses
ESMAIRO's tested NumPy fallbacks for the small set of operations listed in
`esmairo_core/_scipy_compat.py`; desktop installations retain SciPy. Their
respective licenses, notices, and redistribution terms apply; consult the installed distribution
metadata and upstream projects before redistributing binaries.

The Gradle wrapper is pinned to Gradle 9.6.0. Chaquopy and Vosk are build/runtime
dependencies, not ESMAIRO-owned code. No third-party project is represented as
an ESMAIRO affiliation or information-sharing dependency.

## Test doubles

Test doubles in `tests/` are only for deterministic algorithm/platform tests.
They are not production integrations and are not used by the core at runtime.
The real Persian ASR test uses the actual local Vosk library, verified model,
and verified WAV fixture.
