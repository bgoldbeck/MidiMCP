"""Chord-aware checks and fixes: what chord is sounding, which notes clash with it or
with each other, and snapping notes to the scale or to chord tones.

The playbook rule this serves: "in key is not enough". A note can be in the key and
still grind against the chord or another voice held at the same time.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from midimcp.model.score import HarmonyEvent, Note, Score
from midimcp.music.theory import TheoryError, parse_note_name, parse_roman, scale_pitch_classes
from midimcp.music.timing import ticks_per_bar

_SYMBOL_RE: Final = re.compile(
    r"^(?P<root>[A-Ga-g][#b]?)(?P<qual>maj7|maj9|m7b5|mmaj7|m9|m7|m6|m|min|dim7|dim|°|o|aug|\+|"
    r"sus2|sus4|7sus4|add9|9|7|6|5)?(?:/(?P<bass>[A-Ga-g][#b]?))?$"
)
_INTERVALS: Final = {
    "": (0, 4, 7),
    "m": (0, 3, 7),
    "min": (0, 3, 7),
    "dim": (0, 3, 6),
    "°": (0, 3, 6),
    "o": (0, 3, 6),
    "aug": (0, 4, 8),
    "+": (0, 4, 8),
    "5": (0, 7),
    "6": (0, 4, 7, 9),
    "m6": (0, 3, 7, 9),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
    "mmaj7": (0, 3, 7, 11),
    "m7b5": (0, 3, 6, 10),
    "dim7": (0, 3, 6, 9),
    "9": (0, 4, 7, 10, 2),
    "maj9": (0, 4, 7, 11, 2),
    "m9": (0, 3, 7, 10, 2),
    "add9": (0, 4, 7, 2),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "7sus4": (0, 5, 7, 10),
}
_NAMES: Final = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


def parse_chord_symbol(symbol: str) -> tuple[int, ...]:
    """Pitch classes of a chord symbol such as ``Ab``, ``Fm7``, ``Bdim``, ``Gsus4``, ``C/E``."""
    match = _SYMBOL_RE.match(symbol.strip())
    if not match:
        raise TheoryError(f"cannot read chord symbol {symbol!r}")
    root = parse_note_name(match.group("root"))
    pcs = [(root + i) % 12 for i in _INTERVALS[match.group("qual") or ""]]
    if match.group("bass"):
        bass = parse_note_name(match.group("bass"))
        if bass not in pcs:
            pcs.append(bass)
    return tuple(pcs)


def chord_pitch_classes(event: HarmonyEvent, score: Score) -> tuple[int, ...]:
    """Roman numeral first (it is unambiguous in the key), else the symbol."""
    if event.roman_numeral:
        tonality = score.tonality
        try:
            chord = parse_roman(event.roman_numeral, tonality.tonic_pitch_class, tonality.mode)
            return chord.pitch_classes
        except TheoryError:
            pass
    return parse_chord_symbol(event.symbol)


def chord_at(score: Score, tick: int) -> HarmonyEvent | None:
    for event in score.harmony:
        if event.start_tick <= tick < event.start_tick + event.duration_ticks:
            return event
    return None


def pitch_name(pitch: int) -> str:
    return f"{_NAMES[pitch % 12]}{pitch // 12 - 1}"


def _position(score: Score, tick: int) -> dict:
    t = score.timeline
    bar_len = ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)
    beat_len = t.ppq * 4 // t.meter.denominator
    bar, rest = divmod(tick, bar_len)
    return {"tick": tick, "bar": bar + 1, "beat": round(1 + rest / beat_len, 3)}


# ----------------------------------------------------------------- checking


@dataclass(frozen=True)
class Clash:
    kind: Literal["NON_CHORD_TONE", "VOICE_CLASH"]
    severity: Literal["high", "medium"]
    track_id: str
    note_id: str
    pitch: int
    tick: int
    message: str
    chord: str | None = None
    other_track_id: str | None = None
    other_note_id: str | None = None

    def to_dict(self, score: Score) -> dict:
        data = {
            "kind": self.kind,
            "severity": self.severity,
            "trackId": self.track_id,
            "noteId": self.note_id,
            "pitch": self.pitch,
            "pitchName": pitch_name(self.pitch),
            **_position(score, self.tick),
            "message": self.message,
        }
        if self.chord:
            data["chord"] = self.chord
        if self.other_track_id:
            data["otherTrackId"] = self.other_track_id
            data["otherNoteId"] = self.other_note_id
        return data


def _resolves_by_step(note: Note, following: Note | None, chord: Sequence[int]) -> bool:
    return (
        following is not None
        and 1 <= abs(following.pitch - note.pitch) <= 2
        and following.pitch % 12 in chord
    )


def check_against_chords(
    score: Score,
    *,
    track_ids: Sequence[str] | None = None,
    start: int = 0,
    end: int | None = None,
) -> dict:
    """Find held non-chord tones and semitone clashes between voices.

    - NON_CHORD_TONE: a note starting on a beat, outside the chord, lasting at
      least half a beat. ``high`` when it lasts a beat or more and does not step
      into a chord tone next; otherwise ``medium`` (an appoggiatura that resolves).
    - VOICE_CLASH: two parts sounding a minor second or major seventh (or those
      plus octaves) together for at least a quarter beat, where at least one of
      the two notes is outside the chord. ``high`` if both start on the same tick.
    Percussion tracks are skipped.
    """
    end = score.timeline.total_ticks if end is None else end
    beat = score.timeline.ppq * 4 // score.timeline.meter.denominator
    pitched = [t for t in score.tracks if not t.is_percussion]
    wanted = set(track_ids) if track_ids else {t.id for t in pitched}
    unknown = wanted - {t.id for t in pitched}
    if unknown:
        raise ValueError(f"unknown or percussion track(s): {', '.join(sorted(unknown))}")
    chords: dict[int, tuple[str, tuple[int, ...]]] = {}

    def chord_for(tick: int) -> tuple[str, tuple[int, ...]] | None:
        event = chord_at(score, tick)
        if event is None:
            return None
        if event.start_tick not in chords:
            chords[event.start_tick] = (event.symbol, chord_pitch_classes(event, score))
        return chords[event.start_tick]

    clashes: list[Clash] = []
    tone_counts: dict[str, list[int]] = {}
    for track in pitched:
        if track.id not in wanted:
            continue
        ordered = sorted(track.notes, key=lambda n: (n.start_tick, n.pitch))
        counts = tone_counts.setdefault(track.id, [0, 0])
        for i, note in enumerate(ordered):
            if not start <= note.start_tick < end:
                continue
            found = chord_for(note.start_tick)
            if found is None:
                continue
            symbol, pcs = found
            counts[1] += 1
            if note.pitch % 12 in pcs:
                counts[0] += 1
                continue
            on_beat = note.start_tick % beat == 0
            if not on_beat or note.duration_ticks < beat // 2:
                continue
            following = next((x for x in ordered[i + 1 :] if x.start_tick > note.start_tick), None)
            resolves = _resolves_by_step(note, following, pcs)
            severity = "high" if note.duration_ticks >= beat and not resolves else "medium"
            clashes.append(
                Clash(
                    "NON_CHORD_TONE",
                    severity,
                    track.id,
                    note.id,
                    note.pitch,
                    note.start_tick,
                    f"{pitch_name(note.pitch)} is not in {symbol} and is held on the beat"
                    + (" (it resolves by step)" if resolves else ""),
                    chord=symbol,
                )
            )
    # voice against voice
    for a_index, a_track in enumerate(pitched):
        for b_track in pitched[a_index + 1 :]:
            if a_track.id not in wanted and b_track.id not in wanted:
                continue
            for a in a_track.notes:
                if not start <= a.start_tick < end:
                    continue
                a_end = a.start_tick + a.duration_ticks
                for b in b_track.notes:
                    b_end = b.start_tick + b.duration_ticks
                    overlap = min(a_end, b_end) - max(a.start_tick, b.start_tick)
                    if overlap < beat // 4:
                        continue
                    if abs(a.pitch - b.pitch) % 12 not in (1, 11):
                        continue
                    found = chord_for(max(a.start_tick, b.start_tick))
                    pcs = found[1] if found else ()
                    if found and a.pitch % 12 in pcs and b.pitch % 12 in pcs:
                        continue  # e.g. maj7 chords contain the clash on purpose
                    severity = "high" if a.start_tick == b.start_tick else "medium"
                    clashes.append(
                        Clash(
                            "VOICE_CLASH",
                            severity,
                            a_track.id,
                            a.id,
                            a.pitch,
                            max(a.start_tick, b.start_tick),
                            f"{pitch_name(a.pitch)} in {a_track.id} grinds a semitone against "
                            f"{pitch_name(b.pitch)} in {b_track.id}",
                            chord=found[0] if found else None,
                            other_track_id=b_track.id,
                            other_note_id=b.id,
                        )
                    )
    clashes.sort(key=lambda c: (c.tick, c.severity != "high", c.track_id))
    return {
        "clashes": [c.to_dict(score) for c in clashes],
        "counts": {
            "high": sum(c.severity == "high" for c in clashes),
            "medium": sum(c.severity == "medium" for c in clashes),
        },
        "chordToneShare": {
            tid: round(c[0] / c[1], 3) if c[1] else None for tid, c in tone_counts.items()
        },
        "hasHarmony": bool(score.harmony),
    }


# ----------------------------------------------------------------- snapping


def _nearest(pitch: int, allowed: Sequence[int], prefer_down: bool) -> int:
    if pitch % 12 in allowed:
        return pitch
    for distance in range(1, 7):
        candidates = (
            (pitch - distance, pitch + distance)
            if prefer_down
            else (
                pitch + distance,
                pitch - distance,
            )
        )
        for candidate in candidates:
            if 0 <= candidate <= 127 and candidate % 12 in allowed:
                return candidate
    return pitch


def snap_notes(
    score: Score,
    notes: Sequence[Note],
    *,
    start: int,
    end: int,
    target: Literal["scale", "chord"],
    min_duration: int = 0,
    prefer: Literal["down", "up"] = "down",
) -> tuple[list[Note], list[dict]]:
    """Move notes outside the scale (or the sounding chord) to the nearest allowed pitch.

    Notes shorter than ``min_duration`` stay, so quick passing tones survive. With
    ``target="chord"`` and no chord at a note, the scale is used.
    """
    tonality = score.tonality
    scale = scale_pitch_classes(tonality.tonic_pitch_class, tonality.mode)
    moved: list[dict] = []
    out = []
    for note in notes:
        if not start <= note.start_tick < end or note.duration_ticks < min_duration:
            out.append(note)
            continue
        allowed: Sequence[int] = scale
        if target == "chord":
            event = chord_at(score, note.start_tick)
            if event is not None:
                allowed = chord_pitch_classes(event, score)
        pitch = _nearest(note.pitch, allowed, prefer == "down")
        if pitch != note.pitch:
            moved.append(
                {
                    "noteId": note.id,
                    "from": pitch_name(note.pitch),
                    "to": pitch_name(pitch),
                    **_position(score, note.start_tick),
                }
            )
            note = note.model_copy(update={"pitch": pitch})
        out.append(note)
    return out, moved
