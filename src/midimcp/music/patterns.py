"""Reusable note patterns (clips): capture, place, edit everywhere, remove.

A :class:`~midimcp.model.score.Pattern` holds notes relative to its start. Placing
it on a track stamps real notes and records a
:class:`~midimcp.model.score.Placement` with the ids it wrote. Changing the
pattern rewrites the notes of every placement, so one edit updates each repeat;
hand edits to placed notes are replaced at that point. Removing a placement or
the pattern can keep its notes as plain notes.

Pure functions: scores in, new scores out. Ids come from callables.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from midimcp.model.score import Note, Pattern, PatternNote, Placement, Score, Track

NewId = Callable[[], str]


class PatternError(ValueError):
    code = "INVALID_PATTERN"


def capture(
    score: Score, *, pattern_id: str, name: str, track_id: str, start: int, end: int
) -> Pattern:
    """A pattern from the notes of a track that start in ``[start, end)``."""
    track = _track(score, track_id)
    notes = [
        PatternNote(
            pitch=n.pitch,
            start_tick=n.start_tick - start,
            duration_ticks=n.duration_ticks,
            velocity=n.velocity,
        )
        for n in track.notes
        if start <= n.start_tick < end
    ]
    if not notes:
        raise PatternError(f"track {track_id!r} has no notes in that range")
    return Pattern(id=pattern_id, name=name, length_ticks=end - start, notes=notes)


def _track(score: Score, track_id: str) -> Track:
    track = score.track(track_id)
    if track is None:
        raise PatternError(f"unknown track {track_id!r}")
    return track


def _stamp(
    pattern: Pattern, placement: Placement, total: int, new_id: NewId
) -> tuple[list[Note], list[str]]:
    notes = []
    for pn in pattern.notes:
        tick = placement.start_tick + pn.start_tick
        if tick >= total:
            continue  # past the song end: the placement is cut short
        pitch = pn.pitch + placement.transpose
        if not 0 <= pitch <= 127:
            raise PatternError(
                f"transposing pattern {pattern.id!r} by {placement.transpose} puts a note at "
                f"MIDI {pitch}, outside 0-127"
            )
        notes.append(
            Note(
                id=new_id(),
                pitch=pitch,
                start_tick=tick,
                duration_ticks=min(pn.duration_ticks, total - tick),
                velocity=pn.velocity,
            )
        )
    return notes, [n.id for n in notes]


def _replace_track(score: Score, track: Track) -> Score:
    return score.model_copy(
        update={"tracks": [track if t.id == track.id else t for t in score.tracks]}
    )


def save(score: Score, pattern: Pattern, new_id: NewId) -> Score:
    """Add the pattern, or replace it and rewrite every placement of it."""
    patterns = [p for p in score.patterns if p.id != pattern.id]
    patterns.append(pattern)
    score = score.model_copy(update={"patterns": sorted(patterns, key=lambda p: p.id)})
    total = score.timeline.total_ticks
    for track in score.tracks:
        if not any(p.pattern_id == pattern.id for p in track.placements):
            continue
        notes = list(track.notes)
        placements = []
        for placement in track.placements:
            if placement.pattern_id != pattern.id:
                placements.append(placement)
                continue
            old = set(placement.note_ids)
            notes = [n for n in notes if n.id not in old]
            stamped, ids = _stamp(pattern, placement, total, new_id)
            notes += stamped
            placements.append(placement.model_copy(update={"note_ids": ids}))
        score = _replace_track(
            score, track.model_copy(update={"notes": notes, "placements": placements})
        )
    return score


def place(
    score: Score,
    *,
    track_id: str,
    pattern_id: str,
    start: int,
    transpose: int = 0,
    repeat: int = 1,
    replace: bool = True,
    new_id: NewId,
    new_placement_id: NewId,
) -> tuple[Score, list[str]]:
    """Stamp the pattern ``repeat`` times back to back from ``start``.

    ``replace`` first clears the track's notes that start under the placements.
    Returns the new score and the placement ids.
    """
    pattern = score.pattern(pattern_id)
    if pattern is None:
        known = ", ".join(p.id for p in score.patterns) or "none"
        raise PatternError(f"unknown pattern {pattern_id!r} (patterns: {known})")
    if not 1 <= repeat <= 256:
        raise PatternError("repeat must be 1-256")
    total = score.timeline.total_ticks
    end = start + pattern.length_ticks * repeat
    if not 0 <= start < total or end > total:
        raise PatternError(
            f"the placement runs to tick {end}, past the song end {total}; add bars first"
        )
    track = _track(score, track_id)
    notes = [n for n in track.notes if not (replace and start <= n.start_tick < end)]
    placements = list(track.placements)
    created = []
    for i in range(repeat):
        placement = Placement(
            id=new_placement_id(),
            pattern_id=pattern_id,
            start_tick=start + i * pattern.length_ticks,
            transpose=transpose,
        )
        stamped, ids = _stamp(pattern, placement, total, new_id)
        notes += stamped
        placements.append(placement.model_copy(update={"note_ids": ids}))
        created.append(placement.id)
    placements.sort(key=lambda p: (p.start_tick, p.id))
    track = track.model_copy(update={"notes": notes, "placements": placements})
    return _replace_track(score, track), created


def remove_placements(
    score: Score, placement_ids: Sequence[str], *, keep_notes: bool = True
) -> Score:
    """Remove placements; their notes stay as plain notes unless ``keep_notes`` is false."""
    wanted = set(placement_ids)
    found = {p.id for t in score.tracks for p in t.placements} & wanted
    missing = wanted - found
    if missing:
        raise PatternError(f"unknown placement(s): {', '.join(sorted(missing))}")
    for track in score.tracks:
        gone = [p for p in track.placements if p.id in wanted]
        if not gone:
            continue
        drop = {i for p in gone for i in p.note_ids} if not keep_notes else set()
        track = track.model_copy(
            update={
                "notes": [n for n in track.notes if n.id not in drop],
                "placements": [p for p in track.placements if p.id not in wanted],
            }
        )
        score = _replace_track(score, track)
    return score


def delete(score: Score, pattern_id: str, *, keep_notes: bool = True) -> Score:
    """Delete a pattern and all of its placements."""
    if score.pattern(pattern_id) is None:
        raise PatternError(f"unknown pattern {pattern_id!r}")
    ids = [p.id for t in score.tracks for p in t.placements if p.pattern_id == pattern_id]
    if ids:
        score = remove_placements(score, ids, keep_notes=keep_notes)
    return score.model_copy(update={"patterns": [p for p in score.patterns if p.id != pattern_id]})


def placement_id_factory(score: Score) -> NewId:
    """Ids ``p1``, ``p2``... not used by any placement in the score."""
    used = {p.id for t in score.tracks for p in t.placements}
    counter = [0]

    def next_id() -> str:
        while True:
            counter[0] += 1
            candidate = f"p{counter[0]}"
            if candidate not in used:
                used.add(candidate)
                return candidate

    return next_id
