"""Effect automation lanes: interpolation and the bar edits that move them.

A lane's value glides in a straight line between points (``cutoffHz`` glides evenly
in pitch, that is in log frequency) and holds before the first and after the last
point. Bar edits keep the sound of the untouched music: they add boundary points so
the curve on either side of an edit is unchanged.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable

from midimcp.model.score import Bus, EffectLane, EffectPoint, Score, Track

LOG_PARAMS = frozenset({"cutoffHz"})


def value_at(lane: EffectLane, tick: float) -> float:
    points = lane.points
    if tick <= points[0].tick:
        return points[0].value
    if tick >= points[-1].tick:
        return points[-1].value
    for a, b in itertools.pairwise(points):
        if a.tick <= tick <= b.tick:
            share = (tick - a.tick) / (b.tick - a.tick)
            if lane.param in LOG_PARAMS:
                return math.exp(math.log(a.value) + share * (math.log(b.value) - math.log(a.value)))
            return a.value + share * (b.value - a.value)
    return points[-1].value  # pragma: no cover


def _point(tick: int, value: float) -> EffectPoint:
    return EffectPoint(tick=tick, value=round(value, 6))


def _rebuild(lane: EffectLane, points: list[EffectPoint]) -> EffectLane:
    by_tick = {p.tick: p for p in points}
    return lane.model_copy(update={"points": [by_tick[t] for t in sorted(by_tick)]})


def insert(lane: EffectLane, at: int, length: int) -> EffectLane:
    """Open a gap at ``at`` that holds the value there."""
    if all(p.tick < at for p in lane.points):
        return lane
    held = value_at(lane, at)
    points = [p for p in lane.points if p.tick < at]
    if any(p.tick < at for p in lane.points):
        points.append(_point(at, held))
    points.append(_point(at + length, held))
    points += [p.model_copy(update={"tick": p.tick + length}) for p in lane.points if p.tick > at]
    return _rebuild(lane, points)


def remove(lane: EffectLane, lo: int, hi: int) -> EffectLane:
    """Cut ``[lo, hi)``: the curve before ``lo`` and from ``hi`` on is kept."""
    cut = hi - lo
    points = [p for p in lane.points if p.tick < lo]
    if lo > 0 and points:
        points.append(_point(lo - 1, value_at(lane, lo - 1)))
    if any(p.tick >= lo for p in lane.points):
        points.append(_point(lo, value_at(lane, hi)))
    points += [p.model_copy(update={"tick": p.tick - cut}) for p in lane.points if p.tick > hi]
    return _rebuild(lane, points)


def extract(lane: EffectLane, lo: int, hi: int) -> list[EffectPoint]:
    """The curve over ``[lo, hi)`` with ticks relative to ``lo``."""
    inside = [p.model_copy(update={"tick": p.tick - lo}) for p in lane.points if lo < p.tick < hi]
    return [_point(0, value_at(lane, lo)), *inside, _point(hi - 1 - lo, value_at(lane, hi - 1))]


def paste(
    lane: EffectLane, clip: list[EffectPoint], at: int, length: int, total: int
) -> EffectLane:
    """Write ``clip`` over ``[at, at + length)``, keeping the curve on both sides."""
    end = at + length
    points = [p for p in lane.points if p.tick < at]
    if at > 0:
        points.append(_point(at - 1, value_at(lane, at - 1)))
    points += [p.model_copy(update={"tick": p.tick + at}) for p in clip]
    if end < total:
        points.append(_point(end, value_at(lane, end)))
    points += [p for p in lane.points if p.tick > end]
    return _rebuild(lane, points)


Edit = Callable[[EffectLane], EffectLane]


def edit_all(score: Score, edit: Edit) -> Score:
    """Apply ``edit`` to every effect lane of every track and bus."""
    if not any(t.effect_automation for t in score.tracks) and not any(
        b.effect_automation for b in score.buses
    ):
        return score

    def apply(owner: Track | Bus) -> Track | Bus:
        if not owner.effect_automation:
            return owner
        return owner.model_copy(
            update={"effect_automation": [edit(lane) for lane in owner.effect_automation]}
        )

    return score.model_copy(
        update={
            "tracks": [apply(t) for t in score.tracks],
            "buses": [apply(b) for b in score.buses],
        }
    )


def extract_all(score: Score, lo: int, hi: int) -> dict[tuple[str, int, str], list[EffectPoint]]:
    return {
        (owner.id, lane.effect, lane.param): extract(lane, lo, hi)
        for owner in [*score.tracks, *score.buses]
        for lane in owner.effect_automation
    }


def paste_all(
    score: Score, clips: dict[tuple[str, int, str], list[EffectPoint]], at: int, length: int
) -> Score:
    def edit_owner(owner: Track | Bus) -> Track | Bus:
        lanes = []
        for lane in owner.effect_automation:
            clip = clips.get((owner.id, lane.effect, lane.param))
            total = score.timeline.total_ticks
            lanes.append(paste(lane, clip, at, length, total) if clip else lane)
        return owner.model_copy(update={"effect_automation": lanes})

    return score.model_copy(
        update={
            "tracks": [edit_owner(t) for t in score.tracks],
            "buses": [edit_owner(b) for b in score.buses],
        }
    )
