"""Piano-roll style note edits as pure functions: quantize, swing, transpose,
velocity shaping and articulation.

Every function takes a track's notes plus a half-open tick range and returns a
new list. Notes that start outside the range are returned unchanged. Inputs are
never mutated. Errors are raised as :class:`EditError` (a ``ValueError``) with a
message an agent can act on.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from midimcp.model.score import Note

MIN_DURATION: Final = 1


class EditError(ValueError):
    code = "INVALID_EDIT"


def _in(note: Note, start: int, end: int) -> bool:
    return start <= note.start_tick < end


def _copy(note: Note, **changes: int) -> Note:
    return note.model_copy(update=changes)


# ----------------------------------------------------------------- quantize


def quantize(
    notes: Sequence[Note],
    *,
    start: int,
    end: int,
    grid: int,
    strength: float = 1.0,
    ends: bool = False,
    total_ticks: int | None = None,
) -> list[Note]:
    """Pull note starts (and optionally ends) toward the nearest grid line.

    ``strength`` 1.0 snaps exactly; 0.5 moves halfway, keeping some feel.
    """
    if grid < 1:
        raise EditError("grid must be at least 1 tick")
    if not 0.0 <= strength <= 1.0:
        raise EditError("strength must be 0-1")
    out = []
    for note in notes:
        if not _in(note, start, end):
            out.append(note)
            continue
        snapped = round(note.start_tick / grid) * grid
        new_start = round(note.start_tick + (snapped - note.start_tick) * strength)
        new_start = max(0, new_start)
        note_end = note.start_tick + note.duration_ticks
        if ends:
            snapped_end = max(snapped + grid, round(note_end / grid) * grid)
            note_end = round(note_end + (snapped_end - note_end) * strength)
        else:
            note_end = new_start + note.duration_ticks
        if total_ticks is not None:
            new_start = min(new_start, total_ticks - 1)
            note_end = min(note_end, total_ticks)
        out.append(
            _copy(
                note, start_tick=new_start, duration_ticks=max(MIN_DURATION, note_end - new_start)
            )
        )
    return out


# -------------------------------------------------------------------- swing


def swing(
    notes: Sequence[Note],
    *,
    start: int,
    end: int,
    grid: int,
    percent: float,
) -> list[Note]:
    """Delay notes on the off-grid half of each pair of ``grid`` steps.

    ``percent`` is where the off note lands inside the pair: 50 = straight,
    ~58 = light shuffle, 66.7 = triplet swing, 75 = dotted. Notes within a sixth
    of a grid step of the straight off position count as off notes. An off note
    keeps its end where possible, so it never runs into the next on-beat.
    """
    if grid < 2:
        raise EditError("grid must be at least 2 ticks")
    if not 50.0 <= percent <= 80.0:
        raise EditError("percent must be 50-80 (50 = straight, 66.7 = triplet swing)")
    pair = 2 * grid
    tolerance = grid / 6
    shift = round(pair * percent / 100) - grid
    out = []
    for note in notes:
        if not _in(note, start, end) or shift == 0:
            out.append(note)
            continue
        pos = note.start_tick % pair
        if abs(pos - grid) > tolerance:
            out.append(note)
            continue
        straight = note.start_tick - pos + grid
        new_start = straight + shift
        note_end = note.start_tick + note.duration_ticks
        duration = max(note_end - new_start, max(MIN_DURATION, note.duration_ticks // 4))
        out.append(_copy(note, start_tick=new_start, duration_ticks=duration))
    return out


# ---------------------------------------------------------------- transpose


def _diatonic_shift(pitch: int, steps: int, scale: Sequence[int]) -> int:
    """Move ``pitch`` ``steps`` scale degrees; chromatic notes keep their offset."""
    pcs = sorted(scale)
    octave, pc = divmod(pitch, 12)
    # nearest scale tone at or below the note, and the chromatic leftover
    below = max((p for p in pcs if p <= pc), default=pcs[-1] - 12)
    offset = pc - below
    index = pcs.index(below % 12) if below >= 0 else len(pcs) - 1
    base_octave = octave if below >= 0 else octave - 1
    target = index + steps
    oct_shift, idx = divmod(target, len(pcs))
    return (base_octave + oct_shift) * 12 + pcs[idx] + offset


def transpose(
    notes: Sequence[Note],
    *,
    start: int,
    end: int,
    semitones: int = 0,
    scale_steps: int = 0,
    scale: Sequence[int] | None = None,
) -> list[Note]:
    """Shift pitches by semitones, or by scale steps so the line stays in key."""
    if semitones and scale_steps:
        raise EditError("give semitones or scale_steps, not both")
    if scale_steps and not scale:
        raise EditError("scale_steps needs the song's scale")
    out = []
    for note in notes:
        if not _in(note, start, end):
            out.append(note)
            continue
        if scale_steps:
            pitch = _diatonic_shift(note.pitch, scale_steps, scale or ())
        else:
            pitch = note.pitch + semitones
        if not 0 <= pitch <= 127:
            raise EditError(
                f"note {note.id!r} would move to MIDI {pitch}, outside 0-127; "
                "transpose less or pick a smaller range"
            )
        out.append(_copy(note, pitch=pitch))
    return out


# ----------------------------------------------------------------- velocity

AccentPattern = Literal["none", "downbeats", "beats", "offbeats"]


@dataclass(frozen=True)
class VelocityShape:
    ramp_from: int | None = None
    ramp_to: int | None = None
    scale_percent: float = 100.0
    accent: AccentPattern = "none"
    accent_amount: int = 12
    floor: int = 1
    ceiling: int = 127

    def check(self) -> None:
        if (self.ramp_from is None) != (self.ramp_to is None):
            raise EditError("give both ramp_from and ramp_to, or neither")
        for value in (self.ramp_from, self.ramp_to):
            if value is not None and not 1 <= value <= 127:
                raise EditError("ramp velocities must be 1-127")
        if not 10 <= self.scale_percent <= 300:
            raise EditError("scale_percent must be 10-300")
        if not 1 <= self.floor <= self.ceiling <= 127:
            raise EditError("need 1 <= floor <= ceiling <= 127")
        if not 0 <= abs(self.accent_amount) <= 60:
            raise EditError("accent_amount must be -60 to 60")


def shape_velocity(
    notes: Sequence[Note],
    *,
    start: int,
    end: int,
    shape: VelocityShape,
    bar_ticks: int,
    beat_ticks: int,
) -> list[Note]:
    """Crescendo/decrescendo ramps, overall scaling and metric accents, in that order.

    A ramp sets velocities along the range (crescendo when ramp_to > ramp_from);
    without a ramp, existing velocities are scaled. Accents add to notes on the
    chosen pulse. Results are clamped to [floor, ceiling].
    """
    shape.check()
    inside = [n for n in notes if _in(n, start, end)]
    first = min((n.start_tick for n in inside), default=start)
    last = max((n.start_tick for n in inside), default=start)
    span = max(1, last - first)
    out = []
    for note in notes:
        if not _in(note, start, end):
            out.append(note)
            continue
        if shape.ramp_from is not None and shape.ramp_to is not None:
            x = (note.start_tick - first) / span
            velocity = shape.ramp_from + (shape.ramp_to - shape.ramp_from) * x
            velocity *= shape.scale_percent / 100
        else:
            velocity = note.velocity * shape.scale_percent / 100
        on_bar = note.start_tick % bar_ticks == 0
        on_beat = note.start_tick % beat_ticks == 0
        hit = {
            "none": False,
            "downbeats": on_bar,
            "beats": on_beat,
            "offbeats": not on_beat,
        }[shape.accent]
        if hit:
            velocity += shape.accent_amount
        velocity = min(shape.ceiling, max(shape.floor, round(velocity)))
        out.append(_copy(note, velocity=velocity))
    return out


# ------------------------------------------------------------- articulation

Articulation = Literal["legato", "tenuto", "portato", "staccato", "staccatissimo", "percent"]
_SHARE: Final = {"tenuto": 0.95, "portato": 0.75, "staccato": 0.5, "staccatissimo": 0.25}


def articulate(
    notes: Sequence[Note],
    *,
    start: int,
    end: int,
    style: Articulation,
    percent: float | None = None,
    min_ticks: int = 60,
    max_legato_ticks: int | None = None,
    total_ticks: int | None = None,
) -> list[Note]:
    """Set note lengths by articulation.

    - legato: each note lasts until the next note starts (a new chord or note at a
      later tick), capped at ``max_legato_ticks`` so long rests stay rests;
    - tenuto / portato / staccato / staccatissimo: 95 / 75 / 50 / 25% of the gap to
      the next note (or of the note's own length when it is the last);
    - percent: the given share of each note's current length.
    """
    if style == "percent" and (percent is None or not 5 <= percent <= 400):
        raise EditError("style percent needs percent 5-400")
    starts = sorted({n.start_tick for n in notes})
    out = []
    for note in notes:
        if not _in(note, start, end):
            out.append(note)
            continue
        later = [s for s in starts if s > note.start_tick]
        gap = (later[0] - note.start_tick) if later else note.duration_ticks
        if style == "legato":
            length = gap
            if max_legato_ticks is not None:
                length = min(length, max(note.duration_ticks, max_legato_ticks))
        elif style == "percent":
            length = note.duration_ticks * (percent or 100) / 100
        else:
            length = gap * _SHARE[style]
        length = max(MIN_DURATION, min_ticks if style != "legato" else 1, round(length))
        if total_ticks is not None:
            length = min(length, total_ticks - note.start_tick)
        out.append(_copy(note, duration_ticks=max(MIN_DURATION, length)))
    return out
