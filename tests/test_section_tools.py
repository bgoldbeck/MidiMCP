from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.music import arrange
from midimcp.service import CompositionService
from midimcp.service.errors import InvalidOperation
from midimcp.store import ProjectStore
from midimcp.store.errors import StoreError

BAR = 3840


@pytest.fixture
def svc(tmp_path: Path) -> CompositionService:
    return _build(CompositionService(ProjectStore(tmp_path)))


def _build(s: CompositionService) -> CompositionService:
    """8 bars: section A = bars 1-4, B = bars 5-8; one note per bar with pitch 60 + bar index,
    a chord per bar, expression stepping down per bar, loop over the whole song."""
    s.create_project(title="Form", tempo_bpm=120, meter=(4, 4), tonic="C", bars=8, project_id="f")
    s.set_arrangement(
        "f",
        expected_revision=1,
        sections=[
            {"id": "a", "label": "A", "startTick": 0, "endTick": 4 * BAR},
            {"id": "b", "label": "B", "startTick": 4 * BAR, "endTick": 8 * BAR},
        ],
        harmony=[
            {"startTick": i * BAR, "durationTicks": BAR, "symbol": s}
            for i, s in enumerate(["C", "F", "G", "C", "Am", "F", "G", "C"])
        ],
        loop_enabled=True,
        loop_start_bar=1,
        loop_end_bar=8,
    )
    s.add_track(
        "f", expected_revision=2, instrument_id="retro.wooden_flute", name="L", track_id="l"
    )
    s.replace_notes(
        "f",
        expected_revision=3,
        track_id="l",
        start_tick=0,
        end_tick=8 * BAR,
        notes=[
            {"pitch": 60 + i, "startTick": i * BAR, "durationTicks": 1920, "velocity": 80}
            for i in range(8)
        ],
    )
    s.set_automation(
        "f",
        expected_revision=4,
        track_id="l",
        lane="expression",
        start_tick=0,
        end_tick=8 * BAR,
        points=[{"tick": i * BAR, "value": 120 - i * 10} for i in range(8)],
    )
    return s


def _score(s: CompositionService):
    return s.get_project("f").score


def _pitches(s: CompositionService) -> list[int]:
    return [n.pitch for n in _score(s).track("l").notes]


def _expr(score, tick: int) -> int | None:
    return arrange._value_at(list(score.track("l").automation.expression), tick)


def test_insert_bars_moves_everything_later(svc: CompositionService) -> None:
    svc.insert_bars("f", expected_revision=5, at_tick=4 * BAR, length_ticks=2 * BAR)
    score = _score(svc)
    assert score.timeline.total_ticks == 10 * BAR
    starts = [n.start_tick for n in score.track("l").notes]
    assert starts == [0, BAR, 2 * BAR, 3 * BAR] + [i * BAR for i in range(6, 10)]
    assert _expr(score, 4 * BAR) == 90 and _expr(score, 6 * BAR) == 80  # gap holds the value
    assert [(s.id, s.start_tick, s.end_tick) for s in score.sections] == [
        ("a", 0, 4 * BAR),
        ("b", 6 * BAR, 10 * BAR),
    ]
    assert score.harmony[4].start_tick == 6 * BAR
    assert (score.timeline.loop.start_tick, score.timeline.loop.end_tick) == (0, 10 * BAR)


def test_delete_bars_closes_the_gap_and_keeps_automation(svc: CompositionService) -> None:
    svc.delete_bars("f", expected_revision=5, start_tick=2 * BAR, end_tick=4 * BAR)
    score = _score(svc)
    assert score.timeline.total_ticks == 6 * BAR
    assert _pitches(svc) == [60, 61, 64, 65, 66, 67]
    assert _expr(score, 2 * BAR) == 80  # bar 5's value now starts at bar 3
    assert [(s.start_tick, s.end_tick) for s in score.sections] == [
        (0, 2 * BAR),
        (2 * BAR, 6 * BAR),
    ]
    assert [h.symbol for h in score.harmony] == ["C", "F", "Am", "F", "G", "C"]
    with pytest.raises(InvalidOperation, match="whole song"):
        svc.delete_bars("f", expected_revision=6, start_tick=0, end_tick=6 * BAR)


def test_delete_shortens_a_note_ringing_into_the_cut(svc: CompositionService) -> None:
    svc.replace_notes(
        "f",
        expected_revision=5,
        track_id="l",
        start_tick=0,
        end_tick=BAR,
        notes=[{"pitch": 48, "startTick": 0, "durationTicks": 3 * BAR, "velocity": 80}],
    )
    svc.delete_bars("f", expected_revision=6, start_tick=BAR, end_tick=3 * BAR)
    first = _score(svc).track("l").notes[0]
    assert (first.pitch, first.duration_ticks) == (48, BAR)


def test_duplicate_section_inserts_a_copy_with_new_ids(svc: CompositionService) -> None:
    svc.duplicate_bars("f", expected_revision=5, start_tick=0, end_tick=4 * BAR, to_tick=4 * BAR)
    score = _score(svc)
    assert score.timeline.total_ticks == 12 * BAR
    assert _pitches(svc) == [60, 61, 62, 63, 60, 61, 62, 63, 64, 65, 66, 67]
    ids = [n.id for n in score.track("l").notes]
    assert len(set(ids)) == 12
    assert [(s.id, s.label, s.start_tick) for s in score.sections] == [
        ("a", "A", 0),
        ("a-2", "A", 4 * BAR),
        ("b", "B", 8 * BAR),
    ]
    assert [h.symbol for h in score.harmony][:8] == ["C", "F", "G", "C"] * 2
    assert _expr(score, 4 * BAR) == 120 and _expr(score, 8 * BAR) == 80


def test_duplicate_overwrite_replaces_and_restores_the_curve(svc: CompositionService) -> None:
    svc.duplicate_bars(
        "f",
        expected_revision=5,
        start_tick=0,
        end_tick=BAR,
        to_tick=5 * BAR,
        mode="overwrite",
    )
    score = _score(svc)
    assert score.timeline.total_ticks == 8 * BAR
    assert _pitches(svc) == [60, 61, 62, 63, 64, 60, 66, 67]
    assert [h.symbol for h in score.harmony][5] == "C"
    assert _expr(score, 5 * BAR) == 120 and _expr(score, 6 * BAR) == 60
    assert len(score.sections) == 2  # overwrite leaves the form alone


def test_overwrite_past_the_end_grows_the_song(svc: CompositionService) -> None:
    svc.duplicate_bars(
        "f", expected_revision=5, start_tick=0, end_tick=2 * BAR, to_tick=7 * BAR, mode="overwrite"
    )
    score = _score(svc)
    assert score.timeline.total_ticks == 9 * BAR
    assert _pitches(svc)[-2:] == [60, 61]


def test_move_section_keeps_length(svc: CompositionService) -> None:
    svc.move_bars("f", expected_revision=5, start_tick=0, end_tick=4 * BAR, to_tick=8 * BAR)
    score = _score(svc)
    assert score.timeline.total_ticks == 8 * BAR
    assert _pitches(svc) == [64, 65, 66, 67, 60, 61, 62, 63]
    assert [h.symbol for h in score.harmony] == ["Am", "F", "G", "C", "C", "F", "G", "C"]
    assert _expr(score, 0) == 80 and _expr(score, 4 * BAR) == 120
    with pytest.raises(InvalidOperation, match="inside the range"):
        svc.move_bars("f", expected_revision=6, start_tick=0, end_tick=4 * BAR, to_tick=2 * BAR)


def test_locked_material_cannot_be_shifted(svc: CompositionService) -> None:
    svc.lock("f", expected_revision=5, track_id="l", start_tick=6 * BAR, end_tick=8 * BAR)
    with pytest.raises(StoreError):
        svc.insert_bars("f", expected_revision=6, at_tick=0, length_ticks=BAR)
    # inserting after the locked range is fine
    svc.insert_bars("f", expected_revision=6, at_tick=8 * BAR, length_ticks=BAR)


def test_pure_functions_do_not_mutate(svc: CompositionService) -> None:
    score = _score(svc)
    before = score.to_json_dict()
    arrange.duplicate(score, 0, BAR, 0, "insert", iter(f"x{i}" for i in range(99)).__next__)
    arrange.move(score, 0, BAR, 3 * BAR, iter(f"y{i}" for i in range(99)).__next__)
    assert score.to_json_dict() == before


# ----------------------------------------------------------------------- MCP


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_section_tools(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    ctx_svc = _build(ctx.service)

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            r = await _call(
                client, "duplicate_bars", project_id="f", expected_revision=5, section_id="b"
            )
            r = await _call(
                client,
                "insert_bars",
                project_id="f",
                expected_revision=r["revision"],
                at_bar=1,
                bars=2,
            )
            r = await _call(
                client,
                "move_bars",
                project_id="f",
                expected_revision=r["revision"],
                start_bar=1,
                end_bar=2,
                to_bar=15,
            )
            r = await _call(
                client,
                "delete_bars",
                project_id="f",
                expected_revision=r["revision"],
                section_id="a",
            )
            assert r["revision"] == 9
            bad = await client.call_tool(
                "delete_bars", {"project_id": "f", "expected_revision": 9, "section_id": "zz"}
            )
            assert bad.is_error and "SECTION_NOT_FOUND" in bad.content[0].text

    asyncio.run(scenario())
    score = ctx_svc.get_project("f").score
    assert score.timeline.total_ticks == 10 * BAR
    assert [s.id for s in score.sections] == ["b", "b-2"]
    assert [n.pitch for n in score.track("l").notes] == [64, 65, 66, 67] * 2
