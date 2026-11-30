"""Deterministic NumPy synth for sound effect patches.

Everything is vectorised NumPy in float64 at 48 kHz. Time-varying filters run as
short-time spectral filters (Hann windows, 75% overlap), which keeps sweeps
smooth without per-sample Python loops. Reverb is a convolution with a seeded,
exponentially decaying noise impulse. Each layer's random numbers come from its
own PCG64 stream derived from the patch seed and the layer id, so editing one
layer never changes the noise of another.
"""

from __future__ import annotations

import hashlib
import io
import wave
from dataclasses import dataclass
from typing import Final

import numpy as np

from midimcp.sfx.model import SAMPLE_RATE, Effects, Envelope, Filter, Layer, SfxPatch

ENGINE_VERSION: Final = "sfx-engine-2"
_FRAME: Final = 1024
_HOP: Final = 256
BANDS_HZ: Final = (31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)


@dataclass(frozen=True)
class Rendered:
    """Stereo float samples in [-1, 1] plus the 16-bit PCM they encode to."""

    samples: np.ndarray  # shape (frames, 2)
    clipped_samples: int

    @property
    def pcm(self) -> bytes:
        clipped = np.clip(self.samples, -1.0, 1.0)
        return np.round(clipped * 32767.0).astype("<i2").tobytes()

    def wav_bytes(self) -> bytes:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as writer:
            writer.setnchannels(2)
            writer.setsampwidth(2)
            writer.setframerate(SAMPLE_RATE)
            writer.writeframes(self.pcm)
        return buffer.getvalue()

    def pcm_sha256(self) -> str:
        return hashlib.sha256(self.pcm).hexdigest()


def layer_rng(seed: int, layer_id: str) -> np.random.Generator:
    digest = hashlib.sha256(f"{seed}:{layer_id}".encode()).digest()
    return np.random.default_rng(int.from_bytes(digest[:8], "little"))


# ----------------------------------------------------------------- envelopes


def amplitude_envelope(env: Envelope, frames: int) -> np.ndarray:
    t = np.arange(frames) / SAMPLE_RATE
    out = np.zeros(frames)
    a, h, d, s_time, r = env.attack, env.hold, env.decay, env.sustain_time, env.release
    k = env.curve
    edges = np.cumsum([a, h, d, s_time, r])
    # attack: rises with a gentle curve (inverse of the decay shape)
    if a > 0:
        m = t < edges[0]
        out[m] = 1.0 - (1.0 - t[m] / a) ** k
    m = (t >= edges[0]) & (t < edges[1])
    out[m] = 1.0
    if d > 0:
        m = (t >= edges[1]) & (t < edges[2])
        x = (t[m] - edges[1]) / d
        out[m] = env.sustain + (1.0 - env.sustain) * (1.0 - x) ** k
    m = (t >= edges[2]) & (t < edges[3])
    out[m] = env.sustain
    level = env.sustain if (d > 0 or s_time > 0) else 1.0
    if r > 0:
        m = (t >= edges[3]) & (t < edges[4])
        x = (t[m] - edges[3]) / r
        out[m] = level * (1.0 - x) ** k
    return out


def _curve(points: list[tuple[float, float]], t: np.ndarray, step: bool) -> np.ndarray:
    times = np.array([p[0] for p in points])
    values = np.array([p[1] for p in points])
    order = np.argsort(times, kind="stable")
    times, values = times[order], values[order]
    if step:
        idx = np.searchsorted(times, t, side="right") - 1
        return values[np.clip(idx, 0, len(values) - 1)]
    return np.interp(t, times, values)


def _wander(rng: np.random.Generator, frames: int, depth: float, rate: float) -> np.ndarray:
    """Smooth random wander in [-depth, depth], changing about ``rate`` times a second."""
    step = max(1, int(SAMPLE_RATE / rate))
    knots = rng.uniform(-1.0, 1.0, size=frames // step + 2) * depth
    x = np.arange(frames) / step
    lo = np.floor(x).astype(np.int64)
    frac = x - lo
    smooth = frac * frac * (3 - 2 * frac)  # smoothstep between knots
    return knots[lo] * (1 - smooth) + knots[lo + 1] * smooth


def frequency_curve(layer: Layer, frames: int, seed: int = 0) -> np.ndarray:
    t = np.arange(frames) / SAMPLE_RATE
    semis = np.zeros(frames)
    if layer.pitch:
        semis = _curve(
            [(p.time, p.semitones) for p in layer.pitch], t, step=layer.pitch_mode == "step"
        )
    if layer.vibrato_rate > 0 and layer.vibrato_depth > 0:
        semis = semis + layer.vibrato_depth * np.sin(2 * np.pi * layer.vibrato_rate * t)
    if layer.jitter > 0:
        # its own stream, so adding wander never changes the layer's noise
        rng = layer_rng(seed, f"{layer.id}:jitter")
        semis = semis + _wander(rng, frames, layer.jitter, layer.jitter_rate)
    return np.clip(layer.frequency * 2.0 ** (semis / 12.0), 1.0, SAMPLE_RATE / 2 - 1)


# ----------------------------------------------------------------- sources


def _phase(freq: np.ndarray) -> np.ndarray:
    """Cycles (not radians) accumulated sample by sample."""
    return np.cumsum(freq) / SAMPLE_RATE


def _colored_noise(rng: np.random.Generator, frames: int, color: str) -> np.ndarray:
    white = rng.standard_normal(frames)
    if color == "white":
        return white / 3.0
    if color == "brown":
        brown = np.cumsum(white)
        # leak away the drift so the noise stays centred
        brown -= np.convolve(brown, np.ones(2049) / 2049, mode="same")
        peak = np.max(np.abs(brown)) or 1.0
        return brown / peak
    spectrum = np.fft.rfft(white)
    f = np.fft.rfftfreq(frames, 1 / SAMPLE_RATE)
    f[0] = f[1] if len(f) > 1 else 1.0
    pink = np.fft.irfft(spectrum / np.sqrt(f), n=frames)
    peak = np.max(np.abs(pink)) or 1.0
    return pink / peak


def _chip_noise(rng: np.random.Generator, freq: np.ndarray) -> np.ndarray:
    """1-bit noise whose value changes once per clock period, like 8-bit sound chips."""
    clock = np.floor(_phase(freq)).astype(np.int64)
    clock -= clock[0]
    bits = rng.integers(0, 2, size=int(clock[-1]) + 1) * 2.0 - 1.0
    return bits[clock] * 0.8


def _click_kernel(ms: float) -> np.ndarray:
    n = max(2, int(ms * 1e-3 * SAMPLE_RATE * 5))
    return np.exp(-np.arange(n) / (ms * 1e-3 * SAMPLE_RATE))


def _normalise(x: np.ndarray) -> np.ndarray:
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    return x / peak if peak > 1e-12 else x


def _crackle(rng: np.random.Generator, frames: int, density: float) -> np.ndarray:
    """Sparse random clicks of random size: fire crackle, gravel, dry leaves."""
    count = int(rng.poisson(density * frames / SAMPLE_RATE))
    out = np.zeros(frames)
    if count:
        where = rng.integers(0, frames, size=count)
        sizes = rng.exponential(1.0, size=count) * rng.choice([-1.0, 1.0], size=count)
        np.add.at(out, where, sizes)
    burst = rng.standard_normal(len(_click_kernel(0.25))) * _click_kernel(0.25)
    return _normalise(np.convolve(out, burst)[:frames])


def _modes(layer: Layer, freq: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Modal synthesis: each mode rings at its own ratio and dies at its own rate."""
    frames = len(freq)
    t = np.arange(frames) / SAMPLE_RATE
    out = np.zeros(frames)
    base_cycles = _phase(freq)
    for mode in layer.modes:
        if layer.frequency * mode.ratio >= SAMPLE_RATE / 2 - 100:
            continue
        amp = 10 ** (mode.gain_db / 20) * np.exp(-6.9 * t / mode.decay)
        phase = rng.uniform(0, 1)
        if layer.detune > 0:
            # two close partials beat against each other like a real bar or bell
            split = layer.detune / 2 * t
            pair = np.sin(2 * np.pi * (base_cycles * mode.ratio + split + phase))
            pair += np.sin(2 * np.pi * (base_cycles * mode.ratio - split + phase * 1.7))
            out += amp * pair * 0.5
        else:
            out += amp * np.sin(2 * np.pi * (base_cycles * mode.ratio + phase))
    return _normalise(out)


def _droplets(rng: np.random.Generator, freq: np.ndarray, density: float) -> np.ndarray:
    """Random short sine chirps that rise in pitch, like bubbles and water drops."""
    frames = len(freq)
    count = int(rng.poisson(density * frames / SAMPLE_RATE))
    out = np.zeros(frames)
    for _ in range(min(count, 4000)):
        start = int(rng.integers(0, frames))
        length = int(rng.uniform(0.006, 0.04) * SAMPLE_RATE)
        end = min(frames, start + length)
        n = end - start
        if n < 8:
            continue
        local = np.arange(n) / SAMPLE_RATE
        f0 = freq[start] * 2 ** rng.normal(0, 0.45)
        rise = rng.uniform(0.5, 2.5)
        f = np.clip(f0 * (1 + rise * local / (length / SAMPLE_RATE)), 20, SAMPLE_RATE / 2 - 100)
        env = np.exp(-local / (length / SAMPLE_RATE / 3)) * (1 - np.exp(-local / 0.0008))
        out[start:end] += (
            rng.exponential(1.0) * env * np.sin(2 * np.pi * np.cumsum(f) / SAMPLE_RATE)
        )
    return _normalise(out)


def _impulses(rng: np.random.Generator, freq: np.ndarray) -> np.ndarray:
    """One click per cycle of ``freq`` with uneven strength: stick-slip creaks, rattles."""
    clock = np.floor(_phase(freq)).astype(np.int64)
    ticks = np.flatnonzero(np.diff(clock, prepend=clock[0])) if len(clock) else []
    out = np.zeros(len(freq))
    out[ticks] = rng.uniform(0.3, 1.0, size=len(ticks))
    return _normalise(np.convolve(out, _click_kernel(0.15))[: len(freq)])


def oscillator(layer: Layer, frames: int, rng: np.random.Generator, seed: int = 0) -> np.ndarray:
    if frames == 0:
        return np.zeros(0)
    freq = frequency_curve(layer, frames, seed)
    source = layer.source
    if source == "noise":
        if layer.noise_color == "chip":
            return _chip_noise(rng, freq)
        if layer.noise_color == "crackle":
            return _crackle(rng, frames, layer.density)
        return _colored_noise(rng, frames, layer.noise_color)
    if source == "modes":
        return _modes(layer, freq, rng)
    if source == "droplets":
        return _droplets(rng, freq, layer.density)
    if source == "impulses":
        return _impulses(rng, freq)
    cycles = _phase(freq)
    frac = cycles % 1.0
    if source == "sine":
        return np.sin(2 * np.pi * cycles)
    if source == "square":
        return np.where(frac < 0.5, 1.0, -1.0) * 0.6
    if source == "pulse":
        return np.where(frac < layer.pulse_width, 1.0, -1.0) * 0.6
    if source == "triangle":
        return (4.0 * np.abs(frac - 0.5) - 1.0) * 0.9
    if source == "saw":
        return (2.0 * frac - 1.0) * 0.6
    # fm: a sine carrier whose phase is pushed by a sine modulator
    fm = layer.fm
    assert fm is not None
    t = np.arange(frames) / SAMPLE_RATE
    index = np.full(frames, fm.index)
    if fm.index_decay > 0:
        index = fm.index * np.exp(-t / fm.index_decay)
    modulator = np.sin(2 * np.pi * cycles * fm.ratio)
    return np.sin(2 * np.pi * cycles + index * modulator)


# ----------------------------------------------------------------- filters


def _magnitude(kind: str, f: np.ndarray, fc: float, q: float) -> np.ndarray:
    """|H| of an RBJ-style analog 2-pole prototype at frequencies ``f``."""
    x = f / max(fc, 1.0)
    denom = np.sqrt((1.0 - x**2) ** 2 + (x / q) ** 2)
    if kind == "lowpass":
        return 1.0 / denom
    if kind == "highpass":
        return x**2 / denom
    return (x / q) / denom  # bandpass, unity at fc


def spectral_filter(signal: np.ndarray, flt: Filter, start_time: float = 0.0) -> np.ndarray:
    """Time-varying filter by short-time spectra; cutoff follows the filter's points."""
    frames = len(signal)
    if frames == 0:
        return signal
    pad = _FRAME
    x = np.concatenate([np.zeros(pad), signal, np.zeros(pad)])
    window = np.hanning(_FRAME + 1)[:-1]
    f = np.fft.rfftfreq(_FRAME, 1 / SAMPLE_RATE)
    starts = np.arange(0, len(x) - _FRAME + 1, _HOP)
    centres = (starts + _FRAME / 2 - pad) / SAMPLE_RATE + start_time
    points = [(p.time, np.log(p.hz)) for p in flt.cutoff]
    cutoffs = np.exp(_curve(points, np.clip(centres - start_time, 0, None), step=False))
    out = np.zeros(len(x))
    norm = np.zeros(len(x))
    for start, fc in zip(starts, cutoffs, strict=True):
        chunk = x[start : start + _FRAME] * window
        spec = np.fft.rfft(chunk) * _magnitude(flt.type, f, float(fc), flt.resonance)
        out[start : start + _FRAME] += np.fft.irfft(spec, n=_FRAME) * window
        norm[start : start + _FRAME] += window**2
    norm[norm < 1e-9] = 1.0
    return (out / norm)[pad : pad + frames]


def resonate(signal: np.ndarray, layer: Layer) -> np.ndarray:
    """Sum of parallel band-passes: a fixed body (wood panel, hollow, room)."""
    n = len(signal)
    spec = np.fft.rfft(signal)
    f = np.fft.rfftfreq(n, 1 / SAMPLE_RATE)
    gain = np.zeros_like(f)
    for formant in layer.formants:
        gain += 10 ** (formant.gain_db / 20) * _magnitude("bandpass", f, formant.hz, formant.q)
    return np.fft.irfft(spec * gain, n=n)


def _static_curve(signal: np.ndarray, low_cut: float, high_cut: float) -> np.ndarray:
    """Zero-phase 2-pole low and high cuts over the whole sound."""
    n = signal.shape[0]
    spec = np.fft.rfft(signal, axis=0)
    f = np.fft.rfftfreq(n, 1 / SAMPLE_RATE)
    gain = np.ones_like(f)
    if low_cut > 0:
        gain *= _magnitude("highpass", f, low_cut, 0.707)
    if high_cut > 0:
        gain *= _magnitude("lowpass", f, high_cut, 0.707)
    return np.fft.irfft(spec * gain[:, None], n=n, axis=0)


# ----------------------------------------------------------------- effects


def _bitcrush(signal: np.ndarray, bits: int, rate: float) -> np.ndarray:
    step = max(1, round(SAMPLE_RATE / rate))
    held = np.repeat(signal[::step], step, axis=0)[: signal.shape[0]]
    levels = 2 ** (bits - 1)
    return np.round(held * levels) / levels


def _delay(signal: np.ndarray, time: float, feedback: float, mix: float) -> np.ndarray:
    d = max(1, round(time * SAMPLE_RATE))
    wet = np.zeros_like(signal)
    gain = 1.0
    shift = d
    while gain > 1e-3 and shift < signal.shape[0]:
        wet[shift:] += gain * signal[:-shift]
        gain *= feedback
        shift += d
        if feedback == 0:
            break
    return signal + mix * wet


def reverb_impulse(decay: float, damping: float, predelay: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    length = int(decay * SAMPLE_RATE)
    t = np.arange(length) / SAMPLE_RATE
    noise = rng.standard_normal((length, 2))
    tail = noise * np.exp(-6.9 * t / decay)[:, None]  # -60 dB at ``decay``
    if damping > 0:
        # darker later: blend toward a low-passed copy as the tail ages
        kernel = np.ones(9) / 9
        dark = np.stack([np.convolve(tail[:, c], kernel, mode="same") for c in (0, 1)], 1)
        blend = np.clip(damping * t / max(decay * 0.5, 1e-3), 0, 1)[:, None]
        tail = tail * (1 - blend) + dark * blend * 3.0
    gap = np.zeros((int(predelay * SAMPLE_RATE), 2))
    impulse = np.concatenate([gap, tail])
    energy = np.maximum(np.sqrt(np.sum(impulse**2, axis=0)), 1e-9)
    return impulse / energy


def _convolve(signal: np.ndarray, impulse: np.ndarray) -> np.ndarray:
    n = signal.shape[0] + impulse.shape[0] - 1
    size = 1 << (n - 1).bit_length()
    out = np.fft.irfft(
        np.fft.rfft(signal, size, axis=0) * np.fft.rfft(impulse, size, axis=0), size, axis=0
    )
    return out[: signal.shape[0]]


def apply_effects(mix: np.ndarray, fx: Effects, seed: int) -> np.ndarray:
    if fx.drive > 0:
        amount = 1.0 + 9.0 * fx.drive
        mix = np.tanh(mix * amount) / np.tanh(amount)
    if fx.bitcrush is not None:
        mix = _bitcrush(mix, fx.bitcrush.bits, fx.bitcrush.sample_rate)
    if fx.low_cut > 0 or fx.high_cut > 0:
        mix = _static_curve(mix, fx.low_cut, fx.high_cut)
    if fx.delay is not None:
        mix = _delay(mix, fx.delay.time, fx.delay.feedback, fx.delay.mix)
    if fx.reverb is not None and fx.reverb.mix > 0:
        rv = fx.reverb
        wet = _convolve(mix, reverb_impulse(rv.decay, rv.damping, rv.predelay, seed))
        mix = mix * (1 - rv.mix * 0.5) + wet * rv.mix
    return mix


# ----------------------------------------------------------------- render


def render_layer(layer: Layer, seed: int) -> np.ndarray:
    """Mono samples for one layer (its own length, starting at 0)."""
    frames = round(layer.envelope.length * SAMPLE_RATE)
    rng = layer_rng(seed, layer.id)
    signal = oscillator(layer, frames, rng, seed) * amplitude_envelope(layer.envelope, frames)
    if layer.formants and frames:
        signal = resonate(signal, layer)
    if layer.filter is not None:
        signal = spectral_filter(signal, layer.filter)
    return signal * 10 ** (layer.gain_db / 20)


def render_patch(patch: SfxPatch) -> Rendered:
    total = max(1, round(patch.duration * SAMPLE_RATE))
    mix = np.zeros((total, 2))
    for layer in patch.layers:
        mono = render_layer(layer, patch.seed)
        offset = round(layer.start * SAMPLE_RATE)
        end = min(total, offset + len(mono))
        if end <= offset:
            continue
        angle = (layer.pan + 1) * np.pi / 4  # equal-power pan
        mix[offset:end, 0] += mono[: end - offset] * np.cos(angle)
        mix[offset:end, 1] += mono[: end - offset] * np.sin(angle)
    mix = apply_effects(mix, patch.effects, patch.seed)
    mix *= 10 ** (patch.gain_db / 20)
    if patch.effects.normalize_db is not None:
        peak = float(np.max(np.abs(mix)))
        if peak > 1e-9:
            mix *= 10 ** (patch.effects.normalize_db / 20) / peak
    # short fade so the file never ends on a click
    fade = min(total, round(0.005 * SAMPLE_RATE))
    mix[total - fade :] *= np.linspace(1.0, 0.0, fade)[:, None]
    clipped = int(np.count_nonzero(np.abs(mix) > 1.0))
    return Rendered(samples=mix, clipped_samples=clipped)


# ----------------------------------------------------------------- analysis


def _db(value: float) -> float:
    return round(20 * np.log10(value), 2) if value > 1e-9 else -120.0


def analyse(rendered: Rendered) -> dict:
    """Numbers an agent can read back instead of listening."""
    x = rendered.samples
    mono = x.mean(axis=1)
    frames = len(mono)
    peak = float(np.max(np.abs(x))) if frames else 0.0
    rms = float(np.sqrt(np.mean(x**2))) if frames else 0.0
    spec = np.abs(np.fft.rfft(mono)) ** 2
    f = np.fft.rfftfreq(frames, 1 / SAMPLE_RATE)
    total = float(spec.sum()) or 1.0
    bands = []
    for centre in BANDS_HZ:
        lo, hi = centre / np.sqrt(2), centre * np.sqrt(2)
        share = float(spec[(f >= lo) & (f < hi)].sum()) / total
        bands.append({"hz": centre, "share": round(share, 4)})
    centroid = float((f * spec).sum() / total)
    # attack: time for the 10 ms envelope to first reach 90% of its peak
    win = max(1, int(0.01 * SAMPLE_RATE))
    env = np.convolve(np.abs(mono), np.ones(win) / win, mode="same")
    attack = float(np.argmax(env >= 0.9 * env.max()) / SAMPLE_RATE) if env.max() > 0 else 0.0
    above = np.nonzero(env >= env.max() * 0.001)[0] if env.max() > 0 else np.array([0])
    return {
        "durationSeconds": round(frames / SAMPLE_RATE, 4),
        "audibleSeconds": round(float(above[-1]) / SAMPLE_RATE, 4),
        "peakDbfs": _db(peak),
        "rmsDbfs": _db(rms),
        "attackSeconds": round(attack, 4),
        "spectralCentroidHz": round(centroid, 1),
        "bands": bands,
        "clippedSamples": rendered.clipped_samples,
    }
