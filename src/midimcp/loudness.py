"""Loudness and peak measurement on rendered audio (ITU-R BS.1770-4 / EBU R 128).

* Integrated loudness: K-weighting, 400 ms blocks every 100 ms, the -70 LUFS
  absolute gate and the -10 LU relative gate.
* Short-term (3 s) and momentary (400 ms) maxima.
* True peak: 4x oversampling (band-limited, by FFT per block), in dBTP.
* Band energy in the same 31 third-octave bands as ``mix_snapshot``.

K-weighting applies the standard's two 48 kHz biquads by their exact magnitude
response through a linear-phase FIR (phase does not change a mean-square level), so
NumPy is enough. Signals are float frames (``(n, 2)``, full scale 1.0).
"""

from __future__ import annotations

import itertools
import math
from typing import Final

import numpy as np

from midimcp.effects import _apply_fir, _fir
from midimcp.mixmap import BANDS_HZ

# BS.1770-4 K-weighting at 48 kHz: high shelf (stage 1) and RLB high-pass (stage 2).
_STAGE1: Final = (
    (1.53512485958697, -2.69169618940638, 1.19839281085285),
    (1.0, -1.69065929318241, 0.73248077421585),
)
_STAGE2: Final = ((1.0, -2.0, 1.0), (1.0, -1.99004745483398, 0.99007225036621))
SILENCE: Final = -120.0


def _biquad_magnitude(coeffs, freqs: np.ndarray, rate: int) -> np.ndarray:
    (b0, b1, b2), (a0, a1, a2) = coeffs
    z1 = np.exp(-1j * 2 * np.pi * freqs / rate)
    z2 = z1 * z1
    return np.abs((b0 + b1 * z1 + b2 * z2) / (a0 + a1 * z1 + a2 * z2))


def k_weight(signal: np.ndarray, rate: int) -> np.ndarray:
    if rate != 48_000:
        raise ValueError("K-weighting coefficients are for 48 kHz")
    impulse = _fir(
        lambda f: _biquad_magnitude(_STAGE1, f, rate) * _biquad_magnitude(_STAGE2, f, rate), rate
    )
    return _apply_fir(signal, impulse)


def _block_powers(weighted: np.ndarray, rate: int, seconds: float, hop: float) -> np.ndarray:
    """Mean-square (summed over channels) of each block."""
    size, step = round(seconds * rate), round(hop * rate)
    squares = np.sum(weighted**2, axis=1)
    if len(squares) < size:
        return np.array([squares.mean() * len(squares) / size]) if len(squares) else np.zeros(0)
    cumulative = np.concatenate([[0.0], np.cumsum(squares)])
    starts = np.arange(0, len(squares) - size + 1, step)
    return (cumulative[starts + size] - cumulative[starts]) / size


def _lufs(power: float) -> float:
    return round(-0.691 + 10 * math.log10(power), 2) if power > 0 else SILENCE


def integrated_lufs(powers: np.ndarray) -> float:
    gated = powers[powers > 10 ** ((-70 + 0.691) / 10)]
    if not len(gated):
        return SILENCE
    relative = -0.691 + 10 * math.log10(gated.mean()) - 10
    kept = gated[gated > 10 ** ((relative + 0.691) / 10)]
    return _lufs(float(kept.mean())) if len(kept) else SILENCE


def true_peak(signal: np.ndarray, *, factor: int = 4, block: int = 1 << 16) -> float:
    """Highest absolute sample after band-limited ``factor``x oversampling."""
    frames = signal.shape[0]
    if frames == 0:
        return 0.0
    margin = 256
    peak = float(np.max(np.abs(signal)))
    for start in range(0, frames, block):
        lo, hi = max(0, start - margin), min(frames, start + block + margin)
        chunk = signal[lo:hi]
        spectrum = np.fft.rfft(chunk, axis=0)
        up = np.fft.irfft(spectrum, len(chunk) * factor, axis=0) * factor
        keep = up[(start - lo) * factor : (min(frames, start + block) - lo) * factor]
        if len(keep):
            peak = max(peak, float(np.max(np.abs(keep))))
    return peak


def _db(value: float) -> float:
    return round(20 * math.log10(value), 2) if value > 1e-9 else SILENCE


def band_powers(signal: np.ndarray, rate: int, size: int = 8192) -> np.ndarray:
    """Mean power in each third-octave band (Welch average of the mono sum)."""
    mono = signal.mean(axis=1) if signal.ndim == 2 else signal
    if len(mono) < size:
        mono = np.concatenate([mono, np.zeros(size - len(mono))])
    window = np.hanning(size)
    norm = (window**2).sum()
    spectrum = np.zeros(size // 2 + 1)
    count = 0
    for start in range(0, len(mono) - size + 1, size // 2):
        spectrum += np.abs(np.fft.rfft(mono[start : start + size] * window)) ** 2
        count += 1
    spectrum = spectrum / max(count, 1) / norm / size * 2  # one-sided mean power per bin
    freqs = np.fft.rfftfreq(size, 1 / rate)
    edges = [hz / 2 ** (1 / 6) for hz in BANDS_HZ] + [BANDS_HZ[-1] * 2 ** (1 / 6)]
    return np.array(
        [spectrum[(freqs >= a) & (freqs < b)].sum() for a, b in itertools.pairwise(edges)]
    )


def measure(signal: np.ndarray, rate: int) -> dict:
    """Loudness, peaks and band levels of one stereo signal."""
    weighted = k_weight(signal, rate)
    momentary = _block_powers(weighted, rate, 0.4, 0.1)
    short = _block_powers(weighted, rate, 3.0, 1.0)
    bands = band_powers(signal, rate)
    return {
        "integratedLufs": integrated_lufs(momentary),
        "shortTermMaxLufs": _lufs(float(short.max())) if len(short) else SILENCE,
        "momentaryMaxLufs": _lufs(float(momentary.max())) if len(momentary) else SILENCE,
        "samplePeakDbfs": _db(float(np.max(np.abs(signal))) if len(signal) else 0.0),
        "truePeakDbtp": _db(true_peak(signal)),
        "bandsDb": [max(-90.0, round(10 * math.log10(p), 1)) if p > 0 else -90.0 for p in bands],
    }


def slice_band_energy(signal: np.ndarray, bounds: list[int], rate: int) -> np.ndarray:
    """Band energy of the mono sum in each ``[bounds[i], bounds[i + 1])`` frame slice."""
    mono = signal.mean(axis=1)
    edges = [hz / 2 ** (1 / 6) for hz in BANDS_HZ] + [BANDS_HZ[-1] * 2 ** (1 / 6)]
    out = np.zeros((len(bounds) - 1, len(BANDS_HZ)))
    for index, (a, b) in enumerate(itertools.pairwise(bounds)):
        chunk = mono[a:b]
        if len(chunk) < 2:
            continue
        power = np.abs(np.fft.rfft(chunk)) ** 2 / len(chunk) ** 2 * 2
        freqs = np.fft.rfftfreq(len(chunk), 1 / rate)
        band = np.searchsorted(edges, freqs) - 1
        valid = (band >= 0) & (band < len(BANDS_HZ))
        out[index] = np.bincount(band[valid], weights=power[valid], minlength=len(BANDS_HZ))
    return out


def stereo_image(signal: np.ndarray) -> tuple[float, float]:
    """(pan -1..1 from the left/right balance, width 0..1 from side vs mid energy)."""
    left, right = float(np.sum(signal[:, 0] ** 2)), float(np.sum(signal[:, 1] ** 2))
    if left + right <= 0:
        return 0.0, 0.0
    mid = (signal[:, 0] + signal[:, 1]) / 2
    side = (signal[:, 0] - signal[:, 1]) / 2
    m, s = float(np.sum(mid**2)), float(np.sum(side**2))
    width = min(1.0, 2 * math.sqrt(s / (m + s))) if m + s > 0 else 0.0
    return round((right - left) / (right + left), 2), round(width, 2)
