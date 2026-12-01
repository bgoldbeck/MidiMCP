"""Per-track audio effects: deterministic NumPy DSP on a rendered stem.

Signals are float arrays of shape ``(frames, 2)`` at the render sample rate, with
full scale at 1.0. Every effect is pure arithmetic on the input (the reverb's noise
impulse is seeded), so the same stem and chain always give the same samples.
Filtering uses linear-phase FIR filters built from the wanted magnitude response
and applied by block convolution, so long songs stay within modest memory.

Bump ``EFFECTS_VERSION`` whenever the output of any effect changes: it is part of
the render cache key.
"""

from __future__ import annotations

import zlib
from collections.abc import Callable, Sequence
from typing import Final

import numpy as np

from midimcp.model.score import (
    BitcrushEffect,
    CompressorEffect,
    DelayEffect,
    DistortionEffect,
    Effect,
    EqEffect,
    FilterEffect,
    ReverbEffect,
    WidthEffect,
)

EFFECTS_VERSION: Final = "track-fx-2"
_FIR_SIZE: Final = 8192
_BLOCK: Final = 1 << 16


# ------------------------------------------------------------ building blocks


def _next_pow2(n: int) -> int:
    return 1 << max(0, n - 1).bit_length()


def convolve(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """Full linear convolution of 1-D ``x`` and ``h`` by overlap-add (len n + m - 1)."""
    n, m = len(x), len(h)
    if n == 0 or m == 0:
        return np.zeros(max(0, n + m - 1))
    block = max(_BLOCK, _next_pow2(m))
    size = _next_pow2(block + m - 1)
    spectrum = np.fft.rfft(h, size)
    out = np.zeros(n + m - 1)
    for start in range(0, n, block):
        segment = x[start : start + block]
        length = len(segment) + m - 1
        out[start : start + length] += np.fft.irfft(np.fft.rfft(segment, size) * spectrum, size)[
            :length
        ]
    return out


def _fir(magnitude: Callable[[np.ndarray], np.ndarray], rate: int) -> np.ndarray:
    """Linear-phase FIR (``_FIR_SIZE`` taps, centred) with the given magnitude response."""
    freqs = np.fft.rfftfreq(_FIR_SIZE, 1 / rate)
    impulse = np.fft.irfft(magnitude(freqs), _FIR_SIZE)
    impulse = np.roll(impulse, _FIR_SIZE // 2) * np.blackman(_FIR_SIZE)
    return impulse


def _apply_fir(signal: np.ndarray, impulse: np.ndarray) -> np.ndarray:
    """Filter each channel, removing the FIR's delay so the output stays aligned."""
    delay = _FIR_SIZE // 2
    frames = signal.shape[0]
    out = np.empty_like(signal)
    for channel in range(signal.shape[1]):
        out[:, channel] = convolve(signal[:, channel], impulse)[delay : delay + frames]
    return out


def _two_pole(kind: str, f: np.ndarray, fc: float, q: float) -> np.ndarray:
    """|H| of a 2-pole analog prototype (the RBJ cookbook shapes)."""
    x = f / max(fc, 1.0)
    denom = np.sqrt((1.0 - x**2) ** 2 + (x / q) ** 2)
    if kind == "lowpass":
        return 1.0 / denom
    if kind == "highpass":
        return x**2 / denom
    return (x / q) / denom  # bandpass, unity at fc


def _shelf(f: np.ndarray, corner: float, gain_db: float, high: bool) -> np.ndarray:
    """Smooth shelf in dB: half the gain at the corner, about 1 octave wide."""
    octaves = np.log2(np.maximum(f, 1.0) / corner)
    step = 1.0 / (1.0 + np.exp(-3.0 * octaves))
    return gain_db * (step if high else 1.0 - step)


def _bell(f: np.ndarray, centre: float, gain_db: float, q: float) -> np.ndarray:
    octaves = np.log2(np.maximum(f, 1.0) / centre)
    width = 1.0 / q  # about the bandwidth in octaves
    return gain_db * np.exp(-0.5 * (octaves / (0.5 * width)) ** 2)


def _mix(dry: np.ndarray, wet: np.ndarray, mix: float) -> np.ndarray:
    return dry * (1.0 - mix) + wet * mix


# -------------------------------------------------------------------- effects


def eq(signal: np.ndarray, fx: EqEffect, rate: int) -> np.ndarray:
    def magnitude(f: np.ndarray) -> np.ndarray:
        db = (
            _shelf(f, fx.low_hz, fx.low_gain_db, high=False)
            + _bell(f, fx.mid_hz, fx.mid_gain_db, fx.mid_q)
            + _shelf(f, fx.high_hz, fx.high_gain_db, high=True)
        )
        gain = 10 ** (db / 20)
        if fx.low_cut_hz > 0:
            gain = gain * _two_pole("highpass", f, fx.low_cut_hz, 0.707)
        if fx.high_cut_hz > 0:
            gain = gain * _two_pole("lowpass", f, fx.high_cut_hz, 0.707)
        return gain

    return _apply_fir(signal, _fir(magnitude, rate))


def filter_(
    signal: np.ndarray, fx: FilterEffect, rate: int, cutoff: np.ndarray | None = None
) -> np.ndarray:
    """Static filter, or with ``cutoff`` (Hz per frame) a sweep by short-time spectra."""
    if cutoff is None:
        impulse = _fir(lambda f: _two_pole(fx.mode, f, fx.cutoff_hz, fx.resonance), rate)
        return _apply_fir(signal, impulse)
    return _sweep(signal, fx, rate, cutoff)


_STFT: Final = 2048
_STFT_HOP: Final = 512


def _sweep(signal: np.ndarray, fx: FilterEffect, rate: int, cutoff: np.ndarray) -> np.ndarray:
    frames = signal.shape[0]
    pad = _STFT
    x = np.concatenate([np.zeros((pad, 2)), signal, np.zeros((pad, 2))])
    window = np.hanning(_STFT + 1)[:-1]
    freqs = np.fft.rfftfreq(_STFT, 1 / rate)
    out = np.zeros_like(x)
    norm = np.zeros(len(x))
    for start in range(0, len(x) - _STFT + 1, _STFT_HOP):
        centre = min(max(start + _STFT // 2 - pad, 0), frames - 1)
        gain = _two_pole(fx.mode, freqs, float(cutoff[centre]), fx.resonance)
        chunk = x[start : start + _STFT] * window[:, None]
        spectrum = np.fft.rfft(chunk, axis=0) * gain[:, None]
        out[start : start + _STFT] += np.fft.irfft(spectrum, _STFT, axis=0) * window[:, None]
        norm[start : start + _STFT] += window**2
    norm[norm < 1e-9] = 1.0
    return (out / norm[:, None])[pad : pad + frames]


_DETECT_BLOCK: Final = 32  # samples per level reading (0.67 ms at 48 kHz)


def compressor_gain_db(
    level_db: np.ndarray, threshold: float, ratio: float, knee: float
) -> np.ndarray:
    """Static curve: dB of gain reduction (<= 0) for each input level, soft knee."""
    over = level_db - threshold
    slope = 1.0 / ratio - 1.0
    gain = np.where(over > knee / 2, slope * over, 0.0)
    if knee > 0:
        inside = np.abs(over) <= knee / 2
        gain = np.where(inside, slope * (over + knee / 2) ** 2 / (2 * knee), gain)
    return gain


def compressor(
    signal: np.ndarray, fx: CompressorEffect, rate: int, key: np.ndarray | None = None
) -> np.ndarray:
    """Feed-forward peak compressor; ``key`` is the detector input (sidechain)."""
    detect = signal if key is None else key
    frames = signal.shape[0]
    if frames == 0:
        return signal
    blocks = -(-frames // _DETECT_BLOCK)
    padded = np.zeros((blocks * _DETECT_BLOCK, detect.shape[1]))
    padded[: detect.shape[0]] = detect[:frames]
    peaks = np.abs(padded).reshape(blocks, _DETECT_BLOCK, -1).max(axis=(1, 2))
    level = 20 * np.log10(np.maximum(peaks, 1e-6))
    target = compressor_gain_db(level, fx.threshold_db, fx.ratio, fx.knee_db)
    step = _DETECT_BLOCK / rate
    attack = np.exp(-step / (fx.attack_ms / 1000))
    release = np.exp(-step / (fx.release_ms / 1000))
    smoothed = np.empty(blocks)
    current = 0.0
    for i, value in enumerate(target.tolist()):
        coeff = attack if value < current else release
        current = coeff * current + (1 - coeff) * value
        smoothed[i] = current
    centres = (np.arange(blocks) + 0.5) * _DETECT_BLOCK
    gain_db = np.interp(np.arange(frames), centres, smoothed) + fx.makeup_db
    return signal * (10 ** (gain_db / 20))[:, None]


def delay(
    signal: np.ndarray, fx: DelayEffect, rate: int, tempo_us: int, mix: np.ndarray | None = None
) -> np.ndarray:
    seconds = fx.beats * tempo_us / 1_000_000 if fx.beats is not None else fx.time_ms / 1000
    gap = max(1, round(seconds * rate))
    frames = signal.shape[0]
    wet = np.zeros_like(signal)
    gain, shift, echo = 1.0, gap, 1
    while gain > 1e-3 and shift < frames:
        source = signal[:-shift]
        if fx.ping_pong and echo % 2:
            source = source[:, ::-1]
        wet[shift:] += gain * source
        if fx.feedback == 0:
            break
        gain *= fx.feedback
        shift += gap
        echo += 1
    return signal + (fx.mix if mix is None else mix[:, None]) * wet


def reverb_impulse(fx: ReverbEffect, rate: int, seed: int) -> np.ndarray:
    """Seeded stereo noise tail, -60 dB at ``decay``, darkening with ``damping``."""
    rng = np.random.default_rng(seed)
    length = max(1, int(fx.decay * rate))
    t = np.arange(length) / rate
    tail = rng.standard_normal((length, 2)) * np.exp(-6.9 * t / fx.decay)[:, None]
    if fx.damping > 0:
        kernel = np.ones(9) / 9
        dark = np.stack([np.convolve(tail[:, c], kernel, mode="same") for c in (0, 1)], 1)
        blend = np.clip(fx.damping * t / max(fx.decay * 0.5, 1e-3), 0, 1)[:, None]
        tail = tail * (1 - blend) + dark * blend * 3.0
    impulse = np.concatenate([np.zeros((int(fx.predelay_ms / 1000 * rate), 2)), tail])
    return impulse / np.maximum(np.sqrt(np.sum(impulse**2, axis=0)), 1e-9)


def reverb(
    signal: np.ndarray, fx: ReverbEffect, rate: int, seed: int, mix: np.ndarray | None = None
) -> np.ndarray:
    impulse = reverb_impulse(fx, rate, seed)
    frames = signal.shape[0]
    wet = np.empty_like(signal)
    for channel in range(2):
        wet[:, channel] = convolve(signal[:, channel], impulse[:, channel])[:frames]
    amount = fx.mix if mix is None else mix[:, None]
    return signal * (1 - amount * 0.5) + wet * amount


def distortion(
    signal: np.ndarray,
    fx: DistortionEffect,
    drive: np.ndarray | None = None,
    mix: np.ndarray | None = None,
) -> np.ndarray:
    amount = 1.0 + 9.0 * (fx.drive if drive is None else drive[:, None])
    wet = np.tanh(signal * amount) / np.tanh(amount)
    return _mix(signal, wet, fx.mix if mix is None else mix[:, None])


def bitcrush(
    signal: np.ndarray, fx: BitcrushEffect, rate: int, mix: np.ndarray | None = None
) -> np.ndarray:
    step = max(1, round(rate / fx.sample_rate))
    held = np.repeat(signal[::step], step, axis=0)[: signal.shape[0]]
    levels = 2 ** (fx.bits - 1)
    return _mix(signal, np.round(held * levels) / levels, fx.mix if mix is None else mix[:, None])


_HAAS_MS: Final = 11.0


def width(
    signal: np.ndarray, fx: WidthEffect, rate: int, amount: np.ndarray | None = None
) -> np.ndarray:
    """Mid/side width. Above 1 also adds a short delayed copy of the mid to the side
    (the Haas trick), so a mono part widens too."""
    spread = fx.amount if amount is None else amount
    mid = (signal[:, 0] + signal[:, 1]) / 2
    side = (signal[:, 0] - signal[:, 1]) / 2 * spread
    extra = np.maximum(np.asarray(spread, dtype=float) - 1, 0)
    if np.any(extra > 0):
        shift = round(_HAAS_MS / 1000 * rate)
        late = np.concatenate([np.zeros(shift), mid[:-shift]]) if shift < len(mid) else 0 * mid
        side = side + extra * 0.35 * late
    return np.stack([mid + side, mid - side], axis=1)


# ---------------------------------------------------------------------- chain


def effect_seed(track_id: str, index: int) -> int:
    return zlib.crc32(f"{track_id}:{index}".encode())


def apply_chain(
    signal: np.ndarray,
    chain: Sequence[Effect],
    *,
    rate: int,
    tempo_us: int,
    track_id: str,
    keys: dict[int, np.ndarray] | None = None,
    curves: dict[tuple[int, str], np.ndarray] | None = None,
) -> np.ndarray:
    """Run ``signal`` through ``chain`` in order. ``keys`` maps a compressor's chain
    index to its sidechain detector signal; ``curves`` maps (index, param) to that
    parameter's value at every frame (effect automation)."""
    curves = curves or {}
    for index, fx in enumerate(chain):

        def curve(param: str, index: int = index) -> np.ndarray | None:
            return curves.get((index, param))

        if isinstance(fx, EqEffect):
            signal = eq(signal, fx, rate)
        elif isinstance(fx, CompressorEffect):
            signal = compressor(signal, fx, rate, (keys or {}).get(index))
        elif isinstance(fx, DelayEffect):
            signal = delay(signal, fx, rate, tempo_us, curve("mix"))
        elif isinstance(fx, ReverbEffect):
            signal = reverb(signal, fx, rate, effect_seed(track_id, index), curve("mix"))
        elif isinstance(fx, DistortionEffect):
            signal = distortion(signal, fx, curve("drive"), curve("mix"))
        elif isinstance(fx, BitcrushEffect):
            signal = bitcrush(signal, fx, rate, curve("mix"))
        elif isinstance(fx, FilterEffect):
            signal = filter_(signal, fx, rate, curve("cutoffHz"))
        elif isinstance(fx, WidthEffect):
            signal = width(signal, fx, rate, curve("amount"))
        else:  # pragma: no cover - the model's union is closed
            raise TypeError(f"unknown effect {fx!r}")
    return signal


def lane_curve(points: Sequence[tuple[int, float]], frames: int, log: bool) -> np.ndarray:
    """Per-frame values of a lane given (frame, value) points: straight lines between
    points (in log for frequencies), held before the first and after the last."""
    xs = np.array([f for f, _ in points], dtype=float)
    ys = np.array([v for _, v in points], dtype=float)
    if log:
        ys = np.log(ys)
    values = np.interp(np.arange(frames), xs, ys)
    return np.exp(values) if log else values


# -------------------------------------------------------------------- presets

PRESETS: Final[dict[str, tuple[str, list[dict]]]] = {
    "small-room": (
        "Short, natural room: puts a part in a space without washing it out",
        [{"type": "reverb", "decay": 0.8, "damping": 0.4, "predelayMs": 8.0, "mix": 0.2}],
    ),
    "retro-hall": (
        "The warm 90s console hall: pads, strings, slow melodies",
        [{"type": "reverb", "decay": 2.4, "damping": 0.6, "predelayMs": 20.0, "mix": 0.3}],
    ),
    "cathedral": (
        "Long, distant stone space: choirs, organs, shrine themes",
        [{"type": "reverb", "decay": 5.0, "damping": 0.5, "predelayMs": 40.0, "mix": 0.35}],
    ),
    "vocal-gentle": (
        "Gentle levelling for a lead line, with low rumble removed",
        [
            {"type": "eq", "lowCutHz": 120.0, "midGainDb": 1.5, "midHz": 2500.0},
            {
                "type": "compressor",
                "thresholdDb": -20.0,
                "ratio": 2.5,
                "attackMs": 15.0,
                "releaseMs": 200.0,
                "makeupDb": 2.0,
            },
        ],
    ),
    "punchy-drums": (
        "Slow-attack compression that lets hits snap, plus a little low end",
        [
            {"type": "eq", "lowGainDb": 2.0, "lowHz": 120.0},
            {
                "type": "compressor",
                "thresholdDb": -16.0,
                "ratio": 4.0,
                "attackMs": 20.0,
                "releaseMs": 120.0,
                "makeupDb": 3.0,
            },
        ],
    ),
    "tight-bass": (
        "Removes sub rumble and evens out the bass level",
        [
            {"type": "eq", "lowCutHz": 35.0},
            {"type": "compressor", "thresholdDb": -18.0, "ratio": 4.0, "makeupDb": 2.0},
        ],
    ),
    "warm": (
        "Softer top, fuller body",
        [{"type": "eq", "lowGainDb": 2.0, "lowHz": 200.0, "highGainDb": -4.0, "highHz": 5000.0}],
    ),
    "bright": (
        "More air and presence, less mud",
        [{"type": "eq", "lowCutHz": 80.0, "highGainDb": 4.0, "highHz": 6000.0}],
    ),
    "lo-fi": (
        "Narrow, crunchy, old-tape colour",
        [
            {"type": "bitcrush", "bits": 10, "sampleRate": 16000.0, "mix": 0.8},
            {"type": "eq", "lowCutHz": 200.0, "highCutHz": 6000.0},
        ],
    ),
    "chip-crush": (
        "Hard 8-bit crunch for chiptune parts",
        [{"type": "bitcrush", "bits": 6, "sampleRate": 8000.0, "mix": 1.0}],
    ),
    "slapback": (
        "One quick echo: a lively, close lead",
        [{"type": "delay", "timeMs": 110.0, "feedback": 0.1, "mix": 0.3}],
    ),
    "dotted-echo": (
        "Dotted-eighth echoes bouncing left and right, synced to the tempo",
        [{"type": "delay", "beats": 0.75, "feedback": 0.4, "mix": 0.25, "pingPong": True}],
    ),
    "telephone": (
        "Thin, boxy band-pass: radio voices, music from another room",
        [
            {"type": "filter", "mode": "bandpass", "cutoffHz": 1500.0, "resonance": 0.8},
            {"type": "distortion", "drive": 0.2, "mix": 0.6},
        ],
    ),
    "underwater": (
        "Muffled and wet: caves, lakes, dreams",
        [
            {"type": "filter", "mode": "lowpass", "cutoffHz": 500.0, "resonance": 1.5},
            {"type": "reverb", "decay": 1.5, "damping": 0.8, "mix": 0.35},
        ],
    ),
    "overdrive": (
        "Warm saturation with the fizz cut",
        [
            {"type": "distortion", "drive": 0.5, "mix": 1.0},
            {"type": "eq", "highCutHz": 7000.0},
        ],
    ),
    "wide-pad": (
        "Spreads a pad across the stereo field with a soft hall",
        [
            {"type": "width", "amount": 1.6},
            {"type": "reverb", "decay": 3.0, "damping": 0.6, "mix": 0.3},
        ],
    ),
}
