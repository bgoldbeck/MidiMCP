"""``mix_snapshot``: where each part sits in the mix, as numbers an agent can read.

The fast estimate works from the score alone (no render): each note becomes a
spectrum (its harmonics, tilted by the instrument family and the track's
brightness; drums by kit piece), weighted by velocity and track gain, shaped by the
track's static EQ and filter effects, and spread over the beats it sounds in. From
that come per-track placement (pan, level, height, width), energy in 31
third-octave bands ("frequency pockets"), and pairs of parts that crowd the same
bands at the same time, with a suggested fix.

Levels are relative estimates (dB against one full-velocity note at 0 dB), good for
comparing parts, not for loudness targets: the rendered measurement does that.
"""

from __future__ import annotations

import math
from typing import Any, Final

import numpy as np

from midimcp.effects import _bell, _shelf, _two_pole
from midimcp.instruments import resolve_instrument
from midimcp.model.score import (
    EqEffect,
    FilterEffect,
    ReverbEffect,
    Score,
    Track,
    WidthEffect,
)
from midimcp.music.timing import ticks_per_bar

BANDS_HZ: Final = (
    20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800,
    1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000,
)  # fmt: skip
_LOG_BANDS = np.log2(np.array(BANDS_HZ, dtype=float))

# Harmonic roll-off (amplitude of harmonic k is k ** -tilt) per GM family (program // 8).
_FAMILY_TILT: Final = (
    1.6,  # piano
    1.8,  # chromatic percussion
    1.0,  # organ
    1.4,  # guitar
    1.6,  # bass
    1.1,  # strings
    1.2,  # ensemble
    0.9,  # brass
    1.0,  # reed
    2.2,  # pipe
    0.8,  # synth lead
    1.5,  # synth pad
    1.2,  # synth effects
    1.4,  # ethnic
    1.8,  # percussive
    1.0,  # sound effects
)

# GM kit pieces: (lowest Hz, highest Hz, ring in beats).
_KICK, _SNARE, _HAT, _CYMBAL, _TOM = (
    (40, 120, 0.25),
    (150, 6000, 0.25),
    (6000, 16000, 0.2),
    (
        3000,
        16000,
        1.0,
    ),
    (80, 400, 0.4),
)
_DRUMS: Final = {
    35: _KICK, 36: _KICK, 37: (1000, 8000, 0.1), 38: _SNARE, 39: (1000, 8000, 0.2),
    40: _SNARE, 41: _TOM, 42: _HAT, 43: _TOM, 44: _HAT, 45: _TOM, 46: _HAT, 47: _TOM,
    48: _TOM, 49: _CYMBAL, 50: _TOM, 51: _CYMBAL, 52: _CYMBAL, 53: _CYMBAL,
    55: _CYMBAL, 57: _CYMBAL, 59: _CYMBAL,
}  # fmt: skip
_OTHER_DRUM: Final = (500, 8000, 0.25)

_ROLE_RANK: Final = {
    "melody": 0,
    "countermelody": 1,
    "bass": 2,
    "percussion": 3,
    "accompaniment": 4,
    "pad": 5,
    None: 4,
}


def _band_of(hz: float) -> int:
    return int(np.argmin(np.abs(_LOG_BANDS - math.log2(max(hz, 1.0)))))


def _note_spectrum(pitch: int, tilt: float) -> np.ndarray:
    spectrum = np.zeros(len(BANDS_HZ))
    f0 = 440.0 * 2 ** ((pitch - 69) / 12)
    for k in range(1, 25):
        hz = f0 * k
        if hz > 20_000:
            break
        spectrum[_band_of(hz)] += k ** (-2 * tilt)  # power
    return spectrum / spectrum.sum()


def _drum_spectrum(low: float, high: float) -> np.ndarray:
    spectrum = np.zeros(len(BANDS_HZ))
    first, last = _band_of(low), _band_of(high)
    spectrum[first : last + 1] = 1.0
    return spectrum / spectrum.sum()


def _effect_shape(track: Track) -> np.ndarray:
    """Power gain per band from the track's static EQ and filter effects."""
    f = np.array(BANDS_HZ, dtype=float)
    gain = np.ones(len(BANDS_HZ))
    for fx in track.effects:
        if isinstance(fx, EqEffect):
            db = (
                _shelf(f, fx.low_hz, fx.low_gain_db, high=False)
                + _bell(f, fx.mid_hz, fx.mid_gain_db, fx.mid_q)
                + _shelf(f, fx.high_hz, fx.high_gain_db, high=True)
            )
            amp = 10 ** (db / 20)
            if fx.low_cut_hz > 0:
                amp = amp * _two_pole("highpass", f, fx.low_cut_hz, 0.707)
            if fx.high_cut_hz > 0:
                amp = amp * _two_pole("lowpass", f, fx.high_cut_hz, 0.707)
            gain *= amp**2
        elif isinstance(fx, FilterEffect):
            gain *= _two_pole(fx.mode, f, fx.cutoff_hz, fx.resonance) ** 2
    return gain


def _width(track: Track) -> float:
    """0 = a point, 1 = the whole stereo field (a rough estimate)."""
    width = 0.1 + 0.3 * track.reverb_send / 127 + 0.3 * track.chorus_send / 127
    for fx in track.effects:
        if isinstance(fx, WidthEffect):
            width *= fx.amount
        elif isinstance(fx, ReverbEffect):
            width += 0.4 * fx.mix
    return round(min(1.0, width), 2)


_FLOOR_DB: Final = -90.0


def _db(power: float) -> float:
    return round(10 * math.log10(power), 1) if power > 1e-12 else -120.0


def track_energy(score: Score, track: Track, lo: int, hi: int, slice_ticks: int) -> np.ndarray:
    """Energy per (slice, band) for one track over ``[lo, hi)``."""
    slices = max(1, math.ceil((hi - lo) / slice_ticks))
    energy = np.zeros((slices, len(BANDS_HZ)))
    instrument = resolve_instrument(track.instrument_id)
    percussion = track.is_percussion or instrument.is_percussion
    tilt = _FAMILY_TILT[instrument.program // 8] + (64 - track.brightness) / 64
    level = 10 ** (track.gain_db / 10)
    ppq = score.timeline.ppq
    cache: dict[int, np.ndarray] = {}
    for note in track.notes:
        start, end = note.start_tick, note.end_tick
        if percussion:
            low, high, ring = _DRUMS.get(note.pitch, _OTHER_DRUM)
            end = start + max(1, round(ring * ppq))
            spectrum = cache.get(note.pitch)
            if spectrum is None:
                spectrum = cache[note.pitch] = _drum_spectrum(low, high)
        else:
            spectrum = cache.get(note.pitch)
            if spectrum is None:
                spectrum = cache[note.pitch] = _note_spectrum(note.pitch, max(0.3, tilt))
        start, end = max(start, lo), min(end, hi)
        if end <= start:
            continue
        power = level * (note.velocity / 127) ** 2
        first = (start - lo) // slice_ticks
        last = (end - 1 - lo) // slice_ticks
        for index in range(first, last + 1):
            s_lo = lo + index * slice_ticks
            share = (min(end, s_lo + slice_ticks) - max(start, s_lo)) / slice_ticks
            energy[index] += power * share * spectrum
    return energy * _effect_shape(track)


def _mean_pitch(track: Track) -> float:
    return sum(n.pitch for n in track.notes) / len(track.notes) if track.notes else 0.0


def _suggest(
    target: Track, other: Track, band: int, bars: tuple[int, int], pans_close: bool
) -> list[dict[str, Any]]:
    hz = BANDS_HZ[band]
    name = target.name
    out = []
    if hz <= 250 and target.role not in ("bass", "percussion"):
        cut = int(round(min(hz * 1.5, 300) / 10) * 10)
        out.append(
            {
                "action": "low_cut",
                "trackId": target.id,
                "text": f"cut {name} below {cut} Hz",
                "tool": "set_effects",
                "effects": [{"type": "eq", "lowCutHz": float(cut)}],
            }
        )
    if pans_close:
        out.append(
            {
                "action": "pan",
                "trackId": target.id,
                "text": f"pan {name} 30% {'right' if target.pan >= other.pan else 'left'}",
                "tool": "update_track",
                "pan": 0.3 if target.pan >= other.pan else -0.3,
            }
        )
    if 250 < hz <= 4000:
        mine, theirs = _mean_pitch(target), _mean_pitch(other)
        if mine != theirs:
            direction = "up" if mine > theirs else "down"
        else:  # same register: supporting parts step down, leading parts up
            direction = "down" if target.role in ("pad", "accompaniment", "bass") else "up"
        out.append(
            {
                "action": "octave",
                "trackId": target.id,
                "text": f"move {name} an octave {direction} in bars {bars[0]} to {bars[1]}",
                "tool": "transpose_notes",
                "semitones": 12 if direction == "up" else -12,
                "bars": list(bars),
            }
        )
    if hz > 4000:
        out.append(
            {
                "action": "darken",
                "trackId": target.id,
                "text": f"darken {name} (brightness 40, or a high shelf cut)",
                "tool": "update_track",
                "brightness": 40,
            }
        )
    return out


def find_overlaps(
    tracks: list[Track],
    energies: dict[str, np.ndarray],
    lo: int,
    slice_ticks: int,
    bar: int,
    pans: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Pairs of tracks whose (slice, band) energy coincides, worst first. ``pans``
    overrides the tracks' pan settings (for measured audio)."""
    pan = pans or {t.id: t.pan for t in tracks}
    overlaps = []
    for i, a in enumerate(tracks):
        for b in tracks[i + 1 :]:
            ea, eb = energies[a.id], energies[b.id]
            shared = np.minimum(ea, eb)
            quieter = min(float(ea.sum()), float(eb.sum()))
            if quieter <= 0:
                continue
            separation = 1 - 0.5 * min(1.0, abs(pan[a.id] - pan[b.id]))
            score_ = float(shared.sum()) / quieter * separation
            if score_ < 0.3:
                continue
            band = int(np.argmax(shared.sum(axis=0)))
            per_bar = {}
            for index, value in enumerate(shared.sum(axis=1)):
                number = (lo + index * slice_ticks) // bar + 1
                per_bar[number] = per_bar.get(number, 0.0) + float(value)
            worst = sorted(per_bar, key=per_bar.get, reverse=True)
            peak_bar = per_bar[worst[0]]
            hot = sorted(n for n in per_bar if per_bar[n] >= 0.5 * peak_bar)
            target, other = sorted((a, b), key=lambda tr: _ROLE_RANK.get(tr.role, 4))[::-1]
            overlaps.append(
                {
                    "tracks": [a.id, b.id],
                    "severity": "high" if score_ >= 0.6 else "medium" if score_ >= 0.45 else "low",
                    "score": round(score_, 2),
                    "bandHz": BANDS_HZ[band],
                    "bars": [hot[0], hot[-1]],
                    "suggestions": _suggest(
                        target, other, band, (hot[0], hot[-1]), abs(pan[a.id] - pan[b.id]) < 0.3
                    ),
                }
            )
    overlaps.sort(key=lambda o: o["score"], reverse=True)
    return overlaps


def snapshot(score: Score, lo: int, hi: int, *, slice_ticks: int | None = None) -> dict:
    """The estimate for ``[lo, hi)``; see the module docstring."""
    t = score.timeline
    slice_ticks = slice_ticks or t.ppq  # a beat
    bar = ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)
    tracks = [tr for tr in score.tracks if score.audible(tr) and tr.notes]
    energies = {tr.id: track_energy(score, tr, lo, hi, slice_ticks) for tr in tracks}
    full = max(1.0, (hi - lo) / slice_ticks)
    placement = []
    pockets = {}
    for track in tracks:
        energy = energies[track.id]
        per_band = energy.sum(axis=0)
        total = float(per_band.sum())
        heard = [n for n in track.notes if n.start_tick < hi and n.end_tick > lo]
        pitches = [n.pitch for n in heard] if not track.is_percussion else []
        active = float(np.count_nonzero(energy.sum(axis=1) > 0)) / energy.shape[0]
        placement.append(
            {
                "trackId": track.id,
                "name": track.name,
                "role": track.role,
                "pan": track.pan,
                "levelDb": _db(total / full),
                "height": round(sum(pitches) / len(pitches), 1) if pitches else None,
                "lowest": min(pitches, default=None),
                "highest": max(pitches, default=None),
                "width": _width(track),
                "activity": round(active, 2),
                "notes": len(heard),
            }
        )
        pockets[track.id] = [max(_FLOOR_DB, _db(v / full)) for v in per_band]

    overlaps = find_overlaps(tracks, energies, lo, slice_ticks, bar)

    totals = sum(energies.values(), np.zeros((1, len(BANDS_HZ)))).sum(axis=0)
    peak = float(totals.max()) or 1.0  # empty bands are judged against the loudest
    clipped = [
        tr.id
        for tr in score.tracks
        if score.audible(tr) and any(lo <= c.start_tick < hi for c in tr.audio_clips)
    ]
    extra = (
        {
            "audioClipsNotEstimated": clipped,
            "hint": "use mode rendered to hear placed sound effects",
        }
        if clipped
        else {}
    )
    return {
        "mode": "estimate",
        "range": {"startTick": lo, "endTick": hi},
        "bandsHz": list(BANDS_HZ),
        "tracks": placement,
        "pockets": pockets,
        "overlaps": overlaps,
        "totals": {
            "levelDb": _db(float(totals.sum()) / full),
            "bands": [max(_FLOOR_DB, _db(v / full)) for v in totals],
            "emptyBandsHz": [
                hz
                for hz, v in zip(BANDS_HZ, totals, strict=True)
                if 40 <= hz <= 12_500 and (v <= 0 or v / peak < 1e-3)
            ],
        },
        **extra,
    }
