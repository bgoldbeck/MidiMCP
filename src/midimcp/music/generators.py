"""Part generators driven by the chord chart: progression suggestions, chord
voicings, arpeggios and basslines.

Everything here is deterministic: the same score, settings and ``seed`` give the
same notes. Generators return :class:`Hit` tuples; the composition service turns
them into notes with ids. Pitched parts stay at or below C6 (MIDI 84) by default
so nothing turns shrill on the General MIDI banks.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import permutations
from typing import Final, Literal

from midimcp.model.score import HarmonyEvent, Score
from midimcp.music.harmony import chord_pitch_classes
from midimcp.music.theory import TheoryError, parse_note_name, parse_roman, scale_pitch_classes
from midimcp.music.timing import ticks_per_bar

CEILING: Final = 84  # C6


class GeneratorError(ValueError):
    code = "INVALID_GENERATOR_SETTINGS"


@dataclass(frozen=True)
class Hit:
    pitch: int
    start_tick: int
    duration_ticks: int
    velocity: int


# ------------------------------------------------------------ progressions

Mood = Literal["heroic", "calm", "sad", "mysterious", "tense", "town"]
Ending = Literal["turnaround", "tonic", "free"]

_MAJOR_PHRASES: Final[dict[str, tuple[tuple[str, ...], ...]]] = {
    "heroic": (
        ("I", "V", "vi", "IV"),
        ("I", "bVII", "IV", "I"),
        ("I", "IV", "V", "I"),
        ("vi", "IV", "I", "V"),
    ),
    "calm": (
        ("I", "vi", "IV", "V"),
        ("Imaj7", "IVmaj7", "Imaj7", "IVmaj7"),
        ("I", "iii", "IV", "I"),
        ("IV", "I", "ii", "V"),
    ),
    "sad": (
        ("vi", "IV", "I", "V"),
        ("I", "iii", "vi", "IV"),
        ("IV", "iv", "I", "I"),
        ("vi", "ii", "IV", "V"),
    ),
    "mysterious": (
        ("I", "bVI", "bVII", "I"),
        ("I", "bIII", "IV", "I"),
        ("I", "II", "IV", "I"),
    ),
    "tense": (
        ("vi", "V", "IV", "V"),
        ("I", "bII", "I", "bII"),
        ("iv", "V", "iv", "V"),
    ),
    "town": (
        ("I", "IV", "I", "V"),
        ("I", "vi", "ii", "V"),
        ("I", "IV", "V", "IV"),
    ),
}
_MINOR_PHRASES: Final[dict[str, tuple[tuple[str, ...], ...]]] = {
    "heroic": (
        ("i", "bVI", "bVII", "i"),
        ("i", "iv", "bVII", "bIII"),
        ("i", "bVII", "bVI", "V"),
    ),
    "calm": (
        ("i", "bVII", "bVI", "bVII"),
        ("i", "iv", "i", "bVII"),
        ("i7", "iv7", "i7", "bVIImaj7"),
    ),
    "sad": (
        ("i", "bVI", "bIII", "bVII"),
        ("i", "iv", "v", "i"),
        ("i", "bVI", "iv", "V"),
    ),
    "mysterious": (
        ("i", "bII", "i", "bVII"),
        ("i", "ii°", "V", "i"),
        ("i", "bVI", "bII", "i"),
    ),
    "tense": (
        ("i", "bII", "bVII", "i"),
        ("i", "V", "bVI", "V"),
        ("i", "iv", "ii°", "V"),
    ),
    "town": (
        ("i", "bVII", "bVI", "bVII"),
        ("i", "iv", "bVII", "bIII"),
        ("i", "bIII", "bVII", "iv"),
    ),
}
# One colour phrase per mode, mixed into every mood so the mode is audible.
_MODE_PHRASES: Final[dict[str, tuple[str, ...]]] = {
    "dorian": ("i", "IV", "i", "IV"),
    "mixolydian": ("I", "bVII", "IV", "I"),
    "lydian": ("I", "II", "I", "II"),
    "phrygian": ("i", "bII", "i", "bII"),
}
_MAJOR_FAMILY: Final = {"ionian", "lydian", "mixolydian"}


def suggest_progression(
    score: Score,
    *,
    start_bar: int,
    bars: int,
    mood: Mood = "heroic",
    chords_per_bar: int = 1,
    ending: Ending = "turnaround",
    seed: int = 0,
) -> list[dict]:
    """A chord chart for ``bars`` bars from ``start_bar`` (1-based), in the song's key.

    Built from four-chord phrases picked (seeded) from a pool for the mood and the
    key's family, plus a colour phrase for dorian, mixolydian, lydian and
    phrygian. ``turnaround`` ends on V (or bVII) so a loop falls back into bar 1;
    ``tonic`` ends at home.
    """
    if not 1 <= bars <= 512:
        raise GeneratorError("bars must be 1-512")
    if chords_per_bar not in (1, 2):
        raise GeneratorError("chords_per_bar must be 1 or 2")
    tonality = score.tonality
    major = tonality.mode in _MAJOR_FAMILY
    pool = list((_MAJOR_PHRASES if major else _MINOR_PHRASES)[mood])
    if tonality.mode in _MODE_PHRASES:
        pool.append(_MODE_PHRASES[tonality.mode])
    rng = random.Random(f"progression:{seed}:{mood}")
    slots = bars * chords_per_bar
    numerals: list[str] = []
    last: tuple[str, ...] | None = None
    while len(numerals) < slots:
        choices = [p for p in pool if p != last] or pool
        last = rng.choice(choices)
        numerals.extend(last)
    numerals = numerals[:slots]
    if ending != "free" and slots >= 2:
        home = "I" if major else "i"
        if ending == "tonic":
            numerals[-1] = home
        elif numerals[-1] in (home, f"{home}maj7", f"{home}7"):
            numerals[-1] = "V" if major or tonality.mode == "aeolian" else "bVII"
    t = score.timeline
    bar_len = ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)
    slot_len = bar_len // chords_per_bar
    first = (start_bar - 1) * bar_len
    chart = []
    for index, numeral in enumerate(numerals):
        chord = parse_roman(numeral, tonality.tonic_pitch_class, tonality.mode)
        start = first + index * slot_len
        duration = (
            slot_len
            if index % chords_per_bar < chords_per_bar - 1
            else bar_len - ((chords_per_bar - 1) * slot_len)
        )
        chart.append(
            {
                "startTick": start,
                "durationTicks": duration,
                "symbol": chord.symbol,
                "romanNumeral": numeral,
            }
        )
    return chart


# ----------------------------------------------------------- shared helpers


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    pcs: tuple[int, ...]
    root: int
    bass: int


def _spans(score: Score, lo: int, hi: int) -> list[_Span]:
    if not score.harmony:
        raise GeneratorError(
            "the song has no chord chart: set one with set_arrangement (harmony), or get one "
            "from suggest_progression"
        )
    spans = []
    for event in sorted(score.harmony, key=lambda e: e.start_tick):
        start = max(lo, event.start_tick)
        end = min(hi, event.start_tick + event.duration_ticks, score.timeline.total_ticks)
        if end <= start:
            continue
        pcs = chord_pitch_classes(event, score)
        spans.append(_Span(start, end, pcs, pcs[0], _bass_of(event, pcs)))
    if not spans:
        raise GeneratorError("no chords in that range")
    return spans


def _bass_of(event: HarmonyEvent, pcs: tuple[int, ...]) -> int:
    if "/" in event.symbol:
        try:
            return parse_note_name(event.symbol.split("/", 1)[1].strip())
        except TheoryError:
            pass
    return pcs[0]


def _check_range(low: int, high: int, span: int = 12) -> None:
    if not 0 <= low < high <= 127:
        raise GeneratorError("need 0 <= low < high <= 127")
    if high > CEILING:
        raise GeneratorError(
            f"high must be at or below C6 (MIDI {CEILING}) so nothing turns shrill"
        )
    if high - low < span:
        raise GeneratorError(f"the range low-high must cover at least {span} semitones")


def _beat(score: Score) -> int:
    return score.timeline.ppq * 4 // score.timeline.meter.denominator


def _velocity(
    base: int, tick: int, score: Score, rng: random.Random, humanize: int, accent: int = 8
) -> int:
    t = score.timeline
    bar_len = ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)
    v = base + (accent if tick % bar_len == 0 else 0)
    if humanize:
        v += rng.randint(-humanize, humanize)
    return max(1, min(127, v))


def _onsets(span: _Span, step: int, offset: int = 0) -> list[tuple[int, int]]:
    """(tick, room) pairs on the song grid inside the span; room runs to the next onset.

    A chord that starts off the grid still sounds at its own start.
    """
    first = ((span.start - offset + step - 1) // step) * step + offset
    ticks = list(range(first, span.end, step))
    if offset == 0 and (not ticks or ticks[0] != span.start):
        ticks.insert(0, span.start)
    bounds = [*ticks[1:], span.end]
    return [(tick, min(step, nxt - tick)) for tick, nxt in zip(ticks, bounds, strict=True)]


def _nearest_pc(pc: int, target: int, low: int, high: int) -> int:
    """The pitch of pitch class ``pc`` closest to ``target`` inside [low, high]."""
    options = [p for p in range(low, high + 1) if p % 12 == pc]
    if not options:
        raise GeneratorError("the range is too narrow for this chord")
    return min(options, key=lambda p: (abs(p - target), p))


# ------------------------------------------------------------------ voicing

Rhythm = Literal["sustain", "half", "beats", "offbeats", "eighths"]


def _chord_tones(pcs: Sequence[int], voices: int) -> list[int]:
    """Pick ``voices`` pitch classes: drop the fifth (then the 9th) first, double the root."""
    tones = list(dict.fromkeys(pcs))
    root = tones[0]
    fifth = (root + 7) % 12
    while len(tones) > voices:
        if fifth in tones[1:] and len(tones) > 3:
            tones.remove(fifth)
        else:
            tones.pop()  # the highest extension
    while len(tones) < voices:
        tones.append(root)
    return tones


def _candidates(tones: Sequence[int], low: int, high: int) -> list[tuple[int, ...]]:
    """Close and open voicings of the tones (every order, stacked upward) within range."""
    found: set[tuple[int, ...]] = set()
    for order in set(permutations(tones)):
        for bottom in range(low, low + 12):
            if bottom % 12 != order[0]:
                continue
            for octave in range(0, 6):
                stack = [bottom + 12 * octave]
                for pc in order[1:]:
                    nxt = stack[-1] + 1
                    while nxt % 12 != pc:
                        nxt += 1
                    stack.append(nxt)
                if stack[-1] > high:
                    break
                if stack[-1] - stack[0] <= 19:  # within an octave and a fifth
                    found.add(tuple(stack))
    return sorted(found)


def _movement(a: Sequence[int], b: Sequence[int]) -> int:
    return sum(abs(x - y) for x, y in zip(sorted(a), sorted(b), strict=True))


def voice_chords(
    score: Score,
    *,
    start: int,
    end: int,
    low: int = 52,
    high: int = 76,
    voices: int = 3,
    rhythm: Rhythm = "sustain",
    velocity: int = 72,
    humanize: int = 0,
    seed: int = 0,
) -> list[Hit]:
    """Voice each chord in range with the smallest total movement from the last one.

    The first chord sits near the middle of the range. ``rhythm`` holds each chord
    (sustain) or restrikes it every half bar, beat, off-beat or eighth.
    """
    _check_range(low, high)
    if not 2 <= voices <= 5:
        raise GeneratorError("voices must be 2-5")
    rng = random.Random(f"voice:{seed}")
    beat = _beat(score)
    t = score.timeline
    bar_len = ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)
    centre = (low + high) / 2
    previous: tuple[int, ...] | None = None
    hits: list[Hit] = []
    for span in _spans(score, start, end):
        options = _candidates(_chord_tones(span.pcs, voices), low, high)
        if not options:
            raise GeneratorError(f"no {voices}-note voicing fits between {low} and {high}")
        if previous is None:
            chosen = min(
                options, key=lambda v: (abs(sum(v) / len(v) - centre) + (v[-1] - v[0]) / 4, v)
            )
        else:
            prev = previous
            chosen = min(
                options,
                key=lambda v: (_movement(v, prev) + (v[-1] - v[0]) / 4, abs(v[-1] - prev[-1]), v),
            )
        previous = chosen
        if rhythm == "sustain":
            slots = [(span.start, span.end - span.start)]
        else:
            step = {"half": bar_len // 2, "beats": beat, "offbeats": beat, "eighths": beat // 2}[
                rhythm
            ]
            offset = beat // 2 if rhythm == "offbeats" else 0
            length = beat // 2 if rhythm == "offbeats" else step
            slots = [(s, min(length, room)) for s, room in _onsets(span, step, offset)]
        for tick, length in slots:
            gate = max(30, round(length * 0.92))
            vel = _velocity(velocity, tick, score, rng, humanize)
            hits.extend(Hit(p, tick, gate, vel) for p in chosen)
    return hits


# -------------------------------------------------------------- arpeggiator

ArpPattern = Literal["up", "down", "updown", "downup", "random", "broken"]


def arpeggiate(
    score: Score,
    *,
    start: int,
    end: int,
    low: int = 55,
    high: int = 79,
    pattern: ArpPattern = "up",
    rate_ticks: int = 240,
    octaves: int = 1,
    gate: float = 0.85,
    velocity: int = 70,
    humanize: int = 0,
    seed: int = 0,
) -> list[Hit]:
    """Play each chord's tones one at a time on a ``rate_ticks`` grid.

    Tones run from the chord root nearest ``low`` upward across ``octaves``,
    clipped to the range. ``broken`` plays 1-3-2-4 style; ``random`` is seeded and
    never repeats a note twice in a row. The pattern restarts on each chord.
    """
    _check_range(low, high)
    if rate_ticks < 30:
        raise GeneratorError("rate_ticks must be at least 30")
    if not 1 <= octaves <= 3:
        raise GeneratorError("octaves must be 1-3")
    if not 0.1 <= gate <= 1.0:
        raise GeneratorError("gate must be 0.1-1.0")
    rng = random.Random(f"arp:{seed}")
    last = -1  # previous pitch, so random never repeats one, even across chords
    hits: list[Hit] = []
    for span in _spans(score, start, end):
        root = _nearest_pc(span.root, low, low, high)
        tones = sorted(
            p for p in range(root, min(high, root + 12 * octaves) + 1) if p % 12 in span.pcs
        )
        if len(tones) < 2:
            raise GeneratorError("the range is too narrow to arpeggiate this chord")
        order = _arp_order(pattern, len(tones))
        for i, (tick, room) in enumerate(_onsets(span, rate_ticks)):
            if pattern == "random":
                index = rng.choice([x for x in range(len(tones)) if tones[x] != last])
            else:
                index = order[i % len(order)]
            last = tones[index]
            hits.append(
                Hit(
                    tones[index],
                    tick,
                    max(20, round(room * gate)),
                    _velocity(velocity, tick, score, rng, humanize, accent=6),
                )
            )
    return hits


def _arp_order(pattern: ArpPattern, n: int) -> list[int]:
    up = list(range(n))
    if pattern == "down":
        return up[::-1]
    if pattern == "updown":
        return up + up[-2:0:-1]
    if pattern == "downup":
        return up[::-1] + up[1:-1]
    if pattern == "broken" and n >= 3:
        return [x for i in range(n - 2) for x in (i, i + 2)]
    return up


# ----------------------------------------------------------------- basslines


def _place(pc: int, previous: int, home: int, low: int, high: int) -> int:
    """Nearest to the last bass note, with a pull back toward the home register."""
    options = [p for p in range(low, high + 1) if p % 12 == pc]
    if not options:
        raise GeneratorError("the range is too narrow for this chord")
    return min(options, key=lambda p: (abs(p - previous) + 0.6 * abs(p - home), p))


BassStyle = Literal["roots", "pulse", "root_fifth", "octaves", "walking"]


def generate_bassline(
    score: Score,
    *,
    start: int,
    end: int,
    style: BassStyle = "root_fifth",
    low: int = 33,
    high: int = 55,
    velocity: int = 84,
    humanize: int = 0,
    seed: int = 0,
) -> list[Hit]:
    """A bass part from the chord chart (slash chords give their bass note).

    - roots: the bass note held for each chord;
    - pulse: the bass note on every eighth;
    - root_fifth: bass note on beat 1, fifth on the half bar;
    - octaves: eighths alternating bass note and its octave;
    - walking: quarter notes through chord and scale tones, approaching the next
      chord's root by step or half step on the last beat (seeded).
    Each new chord's root is placed nearest the previous bass note.
    """
    _check_range(low, high)
    rng = random.Random(f"bass:{seed}:{style}")
    beat = _beat(score)
    t = score.timeline
    bar_len = ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)
    spans = _spans(score, start, end)
    tonality = score.tonality
    scale = scale_pitch_classes(tonality.tonic_pitch_class, tonality.mode)
    hits: list[Hit] = []
    home = low + (high - low) // 3
    previous = home

    def add(pitch: int, tick: int, length: int, share: float = 0.9) -> None:
        hits.append(
            Hit(
                pitch,
                tick,
                max(30, round(length * share)),
                _velocity(velocity, tick, score, rng, humanize, accent=6),
            )
        )

    for i, span in enumerate(spans):
        bass = _place(span.bass, previous, home, low, high)
        fifth_pc = (span.root + 7) % 12
        if style == "roots":
            add(bass, span.start, span.end - span.start, 0.95)
        elif style == "pulse":
            for tick, room in _onsets(span, beat // 2):
                add(bass, tick, room, 0.8)
        elif style == "octaves":
            up = bass + 12 if bass + 12 <= high else bass
            down = bass if up != bass else bass - 12
            for k, (tick, room) in enumerate(_onsets(span, beat // 2)):
                add(down if k % 2 == 0 else up, tick, room, 0.75)
        elif style == "root_fifth":
            half = bar_len // 2
            fifth = _nearest_pc(fifth_pc, bass, low, high)
            for k, (tick, room) in enumerate(_onsets(span, half)):
                add(bass if k % 2 == 0 else fifth, tick, room)
        else:  # walking
            ticks = _onsets(span, beat)
            nxt = spans[i + 1] if i + 1 < len(spans) else spans[0]
            target = _place(nxt.bass, bass, home, low, high)  # where the next root lands
            current = bass
            for k, (tick, room) in enumerate(ticks):
                if k == 0:
                    pitch = bass
                elif k == len(ticks) - 1:
                    approach = [target - 1, target + 1, target - 2, target + 2]
                    approach = [p for p in approach if low <= p <= high and p != current]
                    if rng.random() < 0.5:
                        diatonic = [p for p in approach if p % 12 in scale]
                        approach = diatonic or approach
                    pitch = approach[0] if approach else current
                else:
                    tones = [
                        p
                        for p in range(max(low, current - 5), min(high, current + 5) + 1)
                        if p != current and (p % 12 in span.pcs or p % 12 in scale)
                    ]
                    chord_tones = [p for p in tones if p % 12 in span.pcs]
                    pool = chord_tones if chord_tones and rng.random() < 0.7 else tones
                    toward = [p for p in pool if (p - current) * (target - current) > 0]
                    pitch = rng.choice(toward or pool or [current])
                current = pitch
                add(pitch, tick, room, 0.88)
        previous = bass
    return hits
