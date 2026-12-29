"""Real Persian ASR tests; fixtures/models are opt-in because they are large."""
from __future__ import annotations

import os
from pathlib import Path
import unittest
from unittest.mock import patch

from esmairo_core.audio import load_wav
from esmairo_core.persian_model import (
    ARCHIVE_SHA256,
    ModelInstallError,
    ensure_persian_model,
    sha256_file,
    validate_model_directory,
    validate_model_license,
    _safe_member,
)
from esmairo_core.speech import VoskPersianRecognizer


MODEL = Path(os.environ.get("ESMAIRO_PERSIAN_MODEL", "/tmp/parspeak-model/Parspeak-main/models/vosk-model-small-fa-0.42"))
AUDIO = Path(os.environ.get("ESMAIRO_PERSIAN_AUDIO", str(MODEL / "test/test.wav")))


@unittest.skipUnless(os.environ.get("ESMAIRO_REAL_ASR") == "1", "set ESMAIRO_REAL_ASR=1 with a local model and WAV")
class RealPersianASRTest(unittest.TestCase):
    def test_real_persian_wav_at_native_48khz(self):
        recognizer = VoskPersianRecognizer(MODEL)
        result = recognizer.recognize_file(AUDIO)
        self.assertEqual(result.language, "fa")
        self.assertTrue(result.offline)
        # Normalize only Arabic/Persian presentation differences, not words.
        normalized = result.text.replace("ي", "ی").replace("ك", "ک")
        self.assertIn("این", normalized)
        self.assertIn("ندار", normalized)
        self.assertGreaterEqual(len(result.text.split()), 4)

    def test_real_persian_wav_with_minimal_numpy_fallback(self):
        with patch("esmairo_core.audio.wavfile", None), patch(
                "esmairo_core._scipy_compat._scipy_resample_poly", None), patch(
                "esmairo_core._scipy_compat._scipy_dct", None), patch(
                "esmairo_core._scipy_compat._scipy_logsumexp", None):
            clip = load_wav(AUDIO)
            result = VoskPersianRecognizer(MODEL).recognize(clip)
        normalized = result.text.replace("ي", "ی").replace("ك", "ک")
        self.assertIn("این", normalized)
        self.assertIn("ندار", normalized)

    def test_model_files_are_checksum_verified(self):
        validate_model_directory(MODEL)


class ManagedModelTest(unittest.TestCase):
    def test_invalid_model_is_rejected(self):
        with self.assertRaises(ModelInstallError):
            validate_model_directory("/definitely/not/a/model")

    def test_archive_checksum_is_enforced(self):
        # The local source archive is a fixture used only when explicitly supplied.
        archive = Path("/tmp/parspeak-commit.zip")
        if archive.exists():
            self.assertEqual(sha256_file(archive), ARCHIVE_SHA256)

    def test_license_hash_is_enforced(self):
        validate_model_license()

    def test_archive_members_cannot_traverse_on_windows_or_posix(self):
        self.assertIsNone(_safe_member("../outside"))
        self.assertIsNone(_safe_member("..\\outside"))
        self.assertIsNone(_safe_member("C:/outside"))
        self.assertIsNone(_safe_member("/absolute"))


if __name__ == "__main__":
    unittest.main()
