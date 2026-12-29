"""Small NumPy fallbacks for the SciPy operations used by ESMAIRO.

Desktop installations keep SciPy's optimized implementations.  Android can omit
SciPy and use these fallbacks; they are intentionally limited to the operations
in this package rather than pretending to be a general SciPy replacement.
"""
from __future__ import annotations

import numpy as np

try:
    from scipy.fft import dct as _scipy_dct
except ImportError:  # Android minimal build
    _scipy_dct = None
try:
    from scipy.special import logsumexp as _scipy_logsumexp
except ImportError:
    _scipy_logsumexp = None
try:
    from scipy.signal import resample_poly as _scipy_resample_poly
except ImportError:
    _scipy_resample_poly = None


def dct(values, type=2, axis=-1, norm=None):
    if _scipy_dct is not None:
        return _scipy_dct(values, type=type, axis=axis, norm=norm)
    if type != 2 or norm != "ortho":
        raise NotImplementedError("the minimal Android DCT fallback supports DCT-II/ortho")
    array = np.asarray(values, dtype=np.float64)
    array = np.moveaxis(array, axis, -1)
    n = array.shape[-1]
    if n == 0:
        return np.moveaxis(array, -1, axis)
    k = np.arange(n)[:, None]
    sample = np.arange(n)[None, :]
    cosine = np.cos(np.pi * k * (2 * sample + 1) / (2 * n))
    result = 2.0 * (array @ cosine.T)
    result[..., 0] *= np.sqrt(1.0 / (4.0 * n))
    if n > 1:
        result[..., 1:] *= np.sqrt(1.0 / (2.0 * n))
    return np.moveaxis(result, -1, axis)


def logsumexp(values, axis=None, keepdims=False):
    if _scipy_logsumexp is not None:
        return _scipy_logsumexp(values, axis=axis, keepdims=keepdims)
    array = np.asarray(values, dtype=np.float64)
    if array.size == 0:
        raise ValueError("logsumexp of an empty array is undefined")
    maximum = np.max(array, axis=axis, keepdims=True)
    # Avoid NaN when every input to a slice is -inf.
    safe_maximum = np.where(np.isfinite(maximum), maximum, 0.0)
    summed = np.sum(np.exp(array - safe_maximum), axis=axis, keepdims=True)
    result = safe_maximum + np.log(summed)
    if not keepdims:
        result = np.squeeze(result, axis=axis)
    return result


def _fft_resample(values: np.ndarray, output_length: int) -> np.ndarray:
    """Band-limited real-FFT resampling, including Nyquist-bin handling."""
    values = np.asarray(values, dtype=np.float64)
    if len(values) == 0 or output_length <= 0:
        return np.empty(output_length, dtype=np.float64)
    if output_length == len(values):
        return values.copy()
    input_length = len(values)
    relevant = min(input_length, output_length)
    bins = relevant // 2 + 1
    spectrum = np.fft.rfft(values)[:bins].copy()
    if relevant % 2 == 0:
        # An even-length output has one unpaired Nyquist bin.  scipy's
        # real-FFT resampling doubles it when downsampling and halves it when
        # upsampling; omitting this creates a DC/offset error.
        spectrum[relevant // 2] *= 2.0 if output_length < input_length else 0.5
    scale = input_length / output_length
    return np.fft.irfft(spectrum / scale, n=output_length)


def resample_poly(values, up: int, down: int):
    if _scipy_resample_poly is not None:
        return _scipy_resample_poly(values, up, down)
    if up <= 0 or down <= 0:
        raise ValueError("resampling factors must be positive")
    values = np.asarray(values, dtype=np.float64)
    output_length = int(np.ceil(len(values) * up / down))
    # The ratios used by the core are small integer ratios (for example 1/3
    # for 48 kHz -> 16 kHz).  Fourier resampling supplies the required
    # band-limiting without a SciPy native dependency.
    return _fft_resample(values, output_length)
