"""Bar-level arrangement edits on a whole score: insert, delete, duplicate and move.

Every function works on half-open tick ranges and returns a new score; the
input is never mutated. All tracks move together, with their automation, the
chord chart, sections and the loop, so the song stays in sync. New notes get
ids from ``new_id``.

Rules at the edges:

- A note that starts before a cut and rings into it is shortened to end at the
  cut; a note that starts before an insertion keeps its length.
- Automation lanes hold their value until the next point, so after a cut, a
  paste or an insertion the lane gets a point that restores the value that was
  in force there, and the curve after the edit sounds as before.
- A chord or section that spans an insertion point is stretched across it; one
  that spans a cut is shortened.
- Tempo changes move with the music; after a cut, the tempo in force at the end
  of the cut carries on.
- Pattern placements and point markers move with the music. One that starts in a
  cut, or under a paste, is removed (the placement's notes stay as plain notes);
  copied notes are plain notes, not new placements.
- Audio clips (placed sound effects) move like notes: one that starts in a cut or
  under a paste is removed, and a copied range copies its clips with new ids.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from midimcp.model.score import (
    AUTOMATION_LANES,
    LANE_FIELDS,
    SEND_FIELDS,
    AudioClip,
    Automation,
    ControlPoint,
    EffectPoint,
    HarmonyEvent,
    LoopRegion,
    Note,
    Score,
    Section,
    TempoChange,
    Track,
)
from midimcp.music import fx_lanes


class ArrangeError(ValueError):
    code = "INVALID_ARRANGEMENT_EDIT"


NewId = Callable[[], str]


def _resting(track: Track, lane: str) -> int:
    """A lane's value before its first point: the track's own gain, pan, sends or
    brightness for the lanes that rest there."""
    from midimcp.midi import gain_db_to_cc7, pan_to_cc10  # midi imports the model too

    if lane == "volume":
        return gain_db_to_cc7(track.gain_db)
    if lane == "pan":
        return pan_to_cc10(track.pan)
    if lane in SEND_FIELDS:
        return getattr(track, SEND_FIELDS[lane])
    return AUTOMATION_LANES[lane][3]


def _value_at(points: list[ControlPoint], tick: int) -> int | None:
    """The value in force at ``tick`` (the last point at or before it)."""
    value = None
    for point in points:
        if point.tick > tick:
            break
        value = point.value
    return value


def _clean(points: list[ControlPoint]) -> list[ControlPoint]:
    """Sort and keep one point per tick (the one added last wins)."""
    by_tick: dict[int, ControlPoint] = {}
    for point in points:
        by_tick[point.tick] = point
    return [by_tick[tick] for tick in sorted(by_tick)]


def _automation(track: Track, edit: Callable[[list[ControlPoint]], list[ControlPoint]]) -> Track:
    updates = {
        name: _clean(edit(list(getattr(track.automation, name)))) for name in LANE_FIELDS.values()
    }
    return track.model_copy(update={"automation": Automation(**updates)})


def _with_tracks(score: Score, tracks: list[Track], **updates: object) -> Score:
    return score.model_copy(update={"tracks": tracks, **updates})


# ------------------------------------------------------------------ insert


def insert_space(score: Score, at: int, length: int) -> Score:
    """Open ``length`` empty ticks at ``at``; everything at or after it moves later."""
    if length <= 0:
        raise ArrangeError("length must be positive")
    if not 0 <= at <= score.timeline.total_ticks:
        raise ArrangeError("insert point must be inside the song or at its end")

    def shift_points(points: list[ControlPoint]) -> list[ControlPoint]:
        held = _value_at(points, at - 1) if at > 0 else None
        out = [p if p.tick < at else p.model_copy(update={"tick": p.tick + length}) for p in points]
        if held is not None and any(p.tick >= at for p in points):
            out.append(ControlPoint(tick=at, value=held))  # the gap keeps the value before it
        return out

    tracks = []
    for track in score.tracks:
        notes = [
            n if n.start_tick < at else n.model_copy(update={"start_tick": n.start_tick + length})
            for n in track.notes
        ]
        placements = [
            p if p.start_tick < at else p.model_copy(update={"start_tick": p.start_tick + length})
            for p in track.placements
        ]
        clips = [
            c if c.start_tick < at else c.model_copy(update={"start_tick": c.start_tick + length})
            for c in track.audio_clips
        ]
        track = track.model_copy(
            update={"notes": notes, "placements": placements, "audio_clips": clips}
        )
        tracks.append(_automation(track, shift_points))
    markers = [
        m if m.tick < at else m.model_copy(update={"tick": m.tick + length}) for m in score.markers
    ]
    harmony = []
    for h in score.harmony:
        if h.start_tick >= at:
            h = h.model_copy(update={"start_tick": h.start_tick + length})
        elif h.start_tick + h.duration_ticks > at:
            h = h.model_copy(update={"duration_ticks": h.duration_ticks + length})
        harmony.append(h)
    sections = [_shift_section(s, at, length) for s in score.sections]
    timeline = score.timeline
    loop = timeline.loop
    loop = loop.model_copy(
        update={
            "start_tick": loop.start_tick + length if loop.start_tick >= at else loop.start_tick,
            "end_tick": loop.end_tick + length if loop.end_tick > at else loop.end_tick,
        }
    )
    tempo = [
        c if c.tick < at else c.model_copy(update={"tick": c.tick + length})
        for c in timeline.tempo_changes
    ]
    timeline = timeline.model_copy(
        update={"total_ticks": timeline.total_ticks + length, "loop": loop, "tempo_changes": tempo}
    )
    shifted = _with_tracks(
        score, tracks, harmony=harmony, sections=sections, timeline=timeline, markers=markers
    )
    return fx_lanes.edit_all(shifted, lambda lane: fx_lanes.insert(lane, at, length))


def _shift_section(section: Section, at: int, length: int) -> Section:
    start = section.start_tick + length if section.start_tick >= at else section.start_tick
    end = section.end_tick + length if section.end_tick > at else section.end_tick
    return section.model_copy(update={"start_tick": start, "end_tick": end})


# ------------------------------------------------------------------ delete


def remove_span(score: Score, lo: int, hi: int) -> Score:
    """Cut ``[lo, hi)`` out of the song; everything after it moves earlier."""
    total = score.timeline.total_ticks
    if not 0 <= lo < hi <= total:
        raise ArrangeError("range must be inside the song")
    if hi - lo >= total:
        raise ArrangeError("cannot delete the whole song")
    cut = hi - lo

    def move(tick: int) -> int:
        return tick if tick < lo else max(lo, tick - cut)

    def cut_points(points: list[ControlPoint]) -> list[ControlPoint]:
        held = _value_at(points, hi - 1)
        out = [p for p in points if p.tick < lo]
        out += [p.model_copy(update={"tick": p.tick - cut}) for p in points if p.tick >= hi]
        if (
            held is not None
            and any(lo <= p.tick < hi for p in points)
            and not any(p.tick == hi for p in points)
        ):
            out.append(ControlPoint(tick=lo, value=held))
        return out

    tracks = []
    for track in score.tracks:
        notes = []
        for n in track.notes:
            if lo <= n.start_tick < hi:
                continue
            if n.start_tick < lo:
                if n.end_tick > lo:
                    n = n.model_copy(update={"duration_ticks": lo - n.start_tick})
            else:
                n = n.model_copy(update={"start_tick": n.start_tick - cut})
            notes.append(n)
        placements = [
            p if p.start_tick < lo else p.model_copy(update={"start_tick": p.start_tick - cut})
            for p in track.placements
            if not lo <= p.start_tick < hi
        ]
        clips = [
            c if c.start_tick < lo else c.model_copy(update={"start_tick": c.start_tick - cut})
            for c in track.audio_clips
            if not lo <= c.start_tick < hi
        ]
        track = track.model_copy(
            update={"notes": notes, "placements": placements, "audio_clips": clips}
        )
        tracks.append(_automation(track, cut_points))
    markers = [
        m if m.tick < lo else m.model_copy(update={"tick": m.tick - cut})
        for m in score.markers
        if not lo <= m.tick < hi
    ]
    harmony = []
    for h in score.harmony:
        start, end = move(h.start_tick), move(h.start_tick + h.duration_ticks)
        if end > start:
            harmony.append(
                h.model_copy(update={"start_tick": start, "duration_ticks": end - start})
            )
    sections = []
    for s in score.sections:
        start, end = move(s.start_tick), move(s.end_tick)
        if end > start:
            sections.append(s.model_copy(update={"start_tick": start, "end_tick": end}))
    timeline = score.timeline
    loop = timeline.loop
    start, end = move(loop.start_tick), move(loop.end_tick)
    if loop.enabled and end <= start:
        loop = LoopRegion()
    else:
        loop = loop.model_copy(update={"start_tick": start, "end_tick": end})
    # The tempo in force at the end of the cut carries on from the cut point.
    tempo_map = timeline.tempo_map()
    after_cut = next((t for tick, t in reversed(tempo_map) if tick < hi), tempo_map[0][1])
    changes = [c for c in timeline.tempo_changes if c.tick < lo]
    before = changes[-1].tempo_us_per_quarter if changes else timeline.tempo_us_per_quarter
    start_tempo = timeline.tempo_us_per_quarter
    if after_cut != before and not any(c.tick == hi for c in timeline.tempo_changes):
        if lo == 0:
            start_tempo = after_cut
        else:
            changes.append(TempoChange(tick=lo, tempo_us_per_quarter=after_cut))
    changes += [
        c.model_copy(update={"tick": c.tick - cut}) for c in timeline.tempo_changes if c.tick >= hi
    ]
    if changes and changes[0].tick == 0:  # the cut started the song: its tempo now opens it
        start_tempo = changes.pop(0).tempo_us_per_quarter
    timeline = timeline.model_copy(
        update={
            "total_ticks": total - cut,
            "loop": loop,
            "tempo_changes": changes,
            "tempo_us_per_quarter": start_tempo,
        }
    )
    cut_score = _with_tracks(
        score, tracks, harmony=harmony, sections=sections, timeline=timeline, markers=markers
    )
    return fx_lanes.edit_all(cut_score, lambda lane: fx_lanes.remove(lane, lo, hi))


# ------------------------------------------------------------ copy / paste


@dataclass
class Clip:
    """Content of a range, with ticks relative to its start."""

    length: int
    notes: dict[str, list[Note]] = field(default_factory=dict)
    lanes: dict[str, dict[str, list[ControlPoint]]] = field(default_factory=dict)
    harmony: list[HarmonyEvent] = field(default_factory=list)
    fx: dict[tuple[str, int, str], list[EffectPoint]] = field(default_factory=dict)
    audio: dict[str, list[AudioClip]] = field(default_factory=dict)


def extract(score: Score, lo: int, hi: int) -> Clip:
    """Copy notes starting in ``[lo, hi)``, automation in force there, and the chords."""
    if not 0 <= lo < hi <= score.timeline.total_ticks:
        raise ArrangeError("range must be inside the song")
    clip = Clip(length=hi - lo, fx=fx_lanes.extract_all(score, lo, hi))
    for track in score.tracks:
        clip.notes[track.id] = [
            n.model_copy(
                update={
                    "start_tick": n.start_tick - lo,
                    "duration_ticks": min(n.duration_ticks, hi - n.start_tick)
                    if n.end_tick > hi
                    else n.duration_ticks,
                }
            )
            for n in track.notes
            if lo <= n.start_tick < hi
        ]
        clip.audio[track.id] = [
            c.model_copy(update={"start_tick": c.start_tick - lo})
            for c in track.audio_clips
            if lo <= c.start_tick < hi
        ]
        lanes = {}
        for lane, name in LANE_FIELDS.items():
            points: list[ControlPoint] = getattr(track.automation, name)
            inside = [
                p.model_copy(update={"tick": p.tick - lo}) for p in points if lo <= p.tick < hi
            ]
            held = _value_at(points, lo)
            if held is None and points:
                held = _resting(track, lane)  # the resting value, so a paste sounds the same
            if held is not None and not any(p.tick == 0 for p in inside):
                inside.insert(0, ControlPoint(tick=0, value=held))
            lanes[name] = inside
        clip.lanes[track.id] = lanes
    for h in score.harmony:
        start, end = max(lo, h.start_tick), min(hi, h.start_tick + h.duration_ticks)
        if end > start:
            clip.harmony.append(
                h.model_copy(update={"start_tick": start - lo, "duration_ticks": end - start})
            )
    return clip


def paste(score: Score, clip: Clip, at: int, new_id: NewId) -> Score:
    """Write ``clip`` over ``[at, at + length)``, replacing what starts there.

    Notes that start before ``at`` and ring into the paste are shortened to end at
    ``at`` so the copy does not sound on top of them.
    """
    end = at + clip.length
    if end > score.timeline.total_ticks:
        raise ArrangeError("paste would run past the end of the song")

    new_clip_id = clip_id_factory(score)
    tracks = []
    for track in score.tracks:
        audio = [c for c in track.audio_clips if not at <= c.start_tick < end]
        audio += [
            c.model_copy(update={"id": new_clip_id(), "start_tick": c.start_tick + at})
            for c in clip.audio.get(track.id, [])
        ]
        notes = []
        for n in track.notes:
            if at <= n.start_tick < end:
                continue
            if n.start_tick < at < n.end_tick:
                n = n.model_copy(update={"duration_ticks": at - n.start_tick})
            notes.append(n)
        notes += [
            n.model_copy(update={"id": new_id(), "start_tick": n.start_tick + at})
            for n in clip.notes.get(track.id, [])
        ]
        lanes = clip.lanes.get(track.id, {})
        updates = {
            name: _clean(
                _paste_lane(
                    list(getattr(track.automation, name)),
                    lanes.get(name, []),
                    at,
                    end,
                    score.timeline.total_ticks,
                )
            )
            for name in LANE_FIELDS.values()
        }
        tracks.append(
            track.model_copy(
                update={
                    "notes": sorted(notes, key=lambda n: (n.start_tick, n.pitch, n.id)),
                    "automation": Automation(**updates),
                    # placements overwritten by the paste end; copied notes are plain notes
                    "placements": [p for p in track.placements if not at <= p.start_tick < end],
                    "audio_clips": sorted(audio, key=lambda c: (c.start_tick, c.id)),
                }
            )
        )
    harmony = []
    for h in score.harmony:
        h_end = h.start_tick + h.duration_ticks
        if h_end <= at or h.start_tick >= end:
            harmony.append(h)
            continue
        if h.start_tick < at:  # the part before the paste
            harmony.append(h.model_copy(update={"duration_ticks": at - h.start_tick}))
        if h_end > end:  # the part after it
            harmony.append(h.model_copy(update={"start_tick": end, "duration_ticks": h_end - end}))
    harmony += [h.model_copy(update={"start_tick": h.start_tick + at}) for h in clip.harmony]
    harmony.sort(key=lambda h: h.start_tick)
    pasted = _with_tracks(score, tracks, harmony=harmony)
    return fx_lanes.paste_all(pasted, clip.fx, at, clip.length)


def clip_id_factory(score: Score) -> Callable[[], str]:
    """New audio clip ids (``clip-N``) that no track in ``score`` uses yet."""
    used = {c.id for t in score.tracks for c in t.audio_clips}
    counter = [0]

    def new_id() -> str:
        counter[0] += 1
        while f"clip-{counter[0]}" in used:
            counter[0] += 1
        used.add(f"clip-{counter[0]}")
        return f"clip-{counter[0]}"

    return new_id


def _paste_lane(
    points: list[ControlPoint], copied: list[ControlPoint], at: int, end: int, total: int
) -> list[ControlPoint]:
    """Replace the lane's points in [at, end) with ``copied`` and restore the value after."""
    after = _value_at(points, end - 1)
    out = [p for p in points if not at <= p.tick < end]
    moved = [p.model_copy(update={"tick": p.tick + at}) for p in copied]
    out += moved
    if (
        after is not None
        and (moved or any(at <= p.tick < end for p in points))
        and not any(p.tick == end for p in points)
        and end < total
    ):
        out.append(ControlPoint(tick=end, value=after))
    return out


# --------------------------------------------------------------- operations

Mode = Literal["insert", "overwrite"]


def duplicate(score: Score, lo: int, hi: int, to: int, mode: Mode, new_id: NewId) -> Score:
    """Copy ``[lo, hi)`` to ``to``: insert (push later music back) or overwrite.

    Overwrite past the song end grows the song.
    """
    clip = extract(score, lo, hi)
    if mode == "insert":
        score = insert_space(score, to, clip.length)
    else:
        if not 0 <= to <= score.timeline.total_ticks:
            raise ArrangeError("destination must be inside the song or at its end")
        grow = to + clip.length - score.timeline.total_ticks
        if grow > 0:
            score = insert_space(score, score.timeline.total_ticks, grow)
    return paste(score, clip, to, new_id)


def move(score: Score, lo: int, hi: int, to: int, new_id: NewId) -> Score:
    """Move ``[lo, hi)`` so it starts at ``to`` (a position in the song before the move).

    The song length stays the same: the gap closes and the music opens up at ``to``.
    """
    if lo < to < hi:
        raise ArrangeError("destination is inside the range being moved")
    if to in (lo, hi):
        return score
    clip = extract(score, lo, hi)
    score = remove_span(score, lo, hi)
    target = to if to < lo else to - clip.length
    score = insert_space(score, target, clip.length)
    return paste(score, clip, target, new_id)
