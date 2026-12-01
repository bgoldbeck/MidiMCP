from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path
from typing import Any

import mido
import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.midi import import_midi_bytes, score_to_midi
from midimcp.model.score import SCORE_SCHEMA_VERSION, Score
from midimcp.service import CompositionService
from midimcp.service.errors import InvalidOperation, InvalidRange
from midimcp.store import ProjectStore
from midimcp.store.errors import StoreError
from midimcp.validation import validate_score

BAR = 3840
RIFF = [
    {"pitch": 60, "startTick": 0, "durationTicks": 480, "velocity": 90},
    {"pitch": 64, "startTick": 960, "durationTicks": 480, "velocity": 80},
    {"pitch": 67, "startTick": 1920, "durationTicks": 960, "velocity": 80},
]


def _build(s: CompositionService) -> CompositionService:
    s.create_project(title="Clips", tempo_bpm=120, meter=(4, 4), tonic="C", bars=8, project_id="c")
    s.add_track(
        "c", expected_revision=1, instrument_id="retro.wooden_flute", name="A", track_id="a"
    )
    s.add_track(
        "c", expected_revision=2, instrument_id="retro.wooden_flute", name="B", track_id="b"
    )
    return s


@pytest.fixture
def svc(tmp_path: Path) -> CompositionService:
    return _build(CompositionService(ProjectStore(tmp_path)))


def _track(s: CompositionService, track_id: str):
    return s.get_project("c").score.track(track_id)


def test_place_repeat_and_edit_updates_every_copy(svc: CompositionService) -> None:
    svc.save_pattern("c", expected_revision=3, pattern_id="riff", notes=RIFF, length_ticks=BAR)
    _, ids = svc.place_pattern(
        "c", expected_revision=4, track_id="a", pattern_id="riff", start_tick=0, repeat=3
    )
    assert ids == ["p1", "p2", "p3"]
    notes = _track(svc, "a").notes
    assert [n.start_tick for n in notes] == [
        0,
        960,
        1920,
        BAR,
        BAR + 960,
        BAR + 1920,
        2 * BAR,
        2 * BAR + 960,
        2 * BAR + 1920,
    ]
    svc.place_pattern(
        "c", expected_revision=5, track_id="b", pattern_id="riff", start_tick=4 * BAR, transpose=-12
    )
    assert [n.pitch for n in _track(svc, "b").notes] == [48, 52, 55]

    new = [{**n, "pitch": n["pitch"] + 2} for n in RIFF[:2]]
    svc.save_pattern("c", expected_revision=6, pattern_id="riff", notes=new, length_ticks=BAR)
    assert [n.pitch for n in _track(svc, "a").notes] == [62, 66] * 3
    assert [n.pitch for n in _track(svc, "b").notes] == [50, 54]
    score = svc.get_project("c").score
    placed = {i for t in score.tracks for p in t.placements for i in p.note_ids}
    assert placed == {n.id for t in score.tracks for n in t.notes}
    assert validate_score(score).ok


def test_capture_from_track_and_unlink(svc: CompositionService) -> None:
    svc.replace_notes(
        "c", expected_revision=3, track_id="a", start_tick=0, end_tick=BAR, notes=RIFF
    )
    svc.save_pattern(
        "c",
        expected_revision=4,
        pattern_id="hook",
        name="Hook",
        from_track_id="a",
        start_tick=0,
        end_tick=BAR,
    )
    pattern = svc.get_project("c").score.pattern("hook")
    assert pattern.length_ticks == BAR and [n.pitch for n in pattern.notes] == [60, 64, 67]
    _, ids = svc.place_pattern(
        "c", expected_revision=5, track_id="a", pattern_id="hook", start_tick=BAR, repeat=2
    )
    svc.remove_placements("c", expected_revision=6, placement_ids=[ids[0]])
    svc.save_pattern("c", expected_revision=7, pattern_id="hook", notes=RIFF[:1], length_ticks=BAR)
    notes = _track(svc, "a").notes
    assert len([n for n in notes if BAR <= n.start_tick < 2 * BAR]) == 3  # unlinked copy kept
    assert len([n for n in notes if 2 * BAR <= n.start_tick < 3 * BAR]) == 1  # linked one changed
    svc.delete_pattern("c", expected_revision=8, pattern_id="hook", keep_notes=False)
    score = svc.get_project("c").score
    assert score.patterns == [] and len(score.track("a").notes) == 6


def test_place_refuses_bad_input(svc: CompositionService) -> None:
    svc.save_pattern("c", expected_revision=3, pattern_id="riff", notes=RIFF, length_ticks=BAR)
    with pytest.raises(InvalidOperation, match="past the song end"):
        svc.place_pattern(
            "c", expected_revision=4, track_id="a", pattern_id="riff", start_tick=6 * BAR, repeat=3
        )
    with pytest.raises(InvalidOperation, match="unknown pattern"):
        svc.place_pattern("c", expected_revision=4, track_id="a", pattern_id="nope", start_tick=0)
    svc.save_pattern(
        "c",
        expected_revision=4,
        pattern_id="high",
        notes=[{"pitch": 100, "startTick": 0, "durationTicks": 480, "velocity": 80}],
    )
    with pytest.raises(InvalidOperation, match="outside 0-127"):
        svc.place_pattern(
            "c", expected_revision=5, track_id="a", pattern_id="high", start_tick=0, transpose=48
        )
    with pytest.raises(InvalidOperation, match="starts past its length"):
        svc.save_pattern("c", expected_revision=5, pattern_id="x", notes=RIFF, length_ticks=960)


def test_locks_block_rewriting_placed_notes(svc: CompositionService) -> None:
    svc.save_pattern("c", expected_revision=3, pattern_id="riff", notes=RIFF, length_ticks=BAR)
    svc.place_pattern("c", expected_revision=4, track_id="a", pattern_id="riff", start_tick=0)
    svc.lock("c", expected_revision=5, track_id="a", start_tick=0, end_tick=BAR)
    with pytest.raises(StoreError):
        svc.save_pattern("c", expected_revision=6, pattern_id="riff", notes=RIFF[:1])


def test_bar_edits_move_placements_and_markers(svc: CompositionService) -> None:
    svc.save_pattern("c", expected_revision=3, pattern_id="riff", notes=RIFF, length_ticks=BAR)
    svc.place_pattern(
        "c", expected_revision=4, track_id="a", pattern_id="riff", start_tick=0, repeat=2
    )
    svc.set_markers(
        "c",
        expected_revision=5,
        markers=[
            {"id": "boss", "tick": 4 * BAR, "label": "Boss enters"},
            {"id": "start", "tick": 0, "label": "Start"},
        ],
    )
    svc.insert_bars("c", expected_revision=6, at_tick=BAR, length_ticks=BAR)
    score = svc.get_project("c").score
    assert [p.start_tick for p in score.track("a").placements] == [0, 2 * BAR]
    assert [(m.id, m.tick) for m in score.markers] == [("start", 0), ("boss", 5 * BAR)]
    svc.delete_bars("c", expected_revision=7, start_tick=0, end_tick=BAR)
    score = svc.get_project("c").score
    assert [p.start_tick for p in score.track("a").placements] == [BAR]
    assert [m.id for m in score.markers] == ["boss"]
    svc.save_pattern("c", expected_revision=8, pattern_id="riff", notes=RIFF[:1], length_ticks=BAR)
    notes = svc.get_project("c").score.track("a").notes
    assert [n.start_tick for n in notes] == [BAR]  # only the surviving placement


def test_markers_validate_and_export_as_cue_points(svc: CompositionService) -> None:
    with pytest.raises(InvalidRange, match="past the song end"):
        svc.set_markers(
            "c", expected_revision=3, markers=[{"id": "end", "tick": 8 * BAR, "label": "End"}]
        )
    svc.set_arrangement(
        "c",
        expected_revision=3,
        sections=[{"id": "a", "label": "A", "startTick": 0, "endTick": 8 * BAR}],
    )
    svc.set_markers(
        "c",
        expected_revision=4,
        markers=[{"id": "door", "tick": 2 * BAR, "label": "Door opens"}],
    )
    midi = score_to_midi(svc.get_project("c").score)
    tick, labels = 0, []
    for message in midi.tracks[0]:
        tick += message.time
        if message.type in ("marker", "cue_marker"):
            labels.append((tick, message.type, message.text))
    assert labels == [(0, "marker", "A"), (2 * BAR, "cue_marker", "Door opens")]
    buffer = io.BytesIO()
    midi.save(file=buffer)
    back = import_midi_bytes(buffer.getvalue(), project_id="back")
    assert [(m.tick, m.label) for m in back.markers] == [(2 * BAR, "Door opens")]


def test_scores_without_patterns_export_unchanged(svc: CompositionService) -> None:
    svc.replace_notes(
        "c", expected_revision=3, track_id="a", start_tick=0, end_tick=BAR, notes=RIFF
    )
    score = svc.get_project("c").score
    data = score.to_json_dict()
    assert data["schemaVersion"] == SCORE_SCHEMA_VERSION
    legacy = json.loads(json.dumps(data))
    legacy["schemaVersion"] = "1.3.0"
    for key in ("patterns", "markers"):
        del legacy[key]
    for track in legacy["tracks"]:
        for key in ("placements", "solo"):
            del track[key]
        for lane in ("volume", "pan"):
            del track["automation"][lane]
    old = Score.model_validate(legacy)
    assert old.patterns == [] and old.markers == []
    a, b = score_to_midi(score), score_to_midi(old)
    assert [list(t) for t in a.tracks] == [list(t) for t in b.tracks]
    assert isinstance(a, mido.MidiFile)


# ----------------------------------------------------------------------- MCP


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_pattern_and_marker_tools(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    _build(ctx.service)

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            r = await _call(
                client,
                "save_pattern",
                project_id="c",
                expected_revision=3,
                pattern_id="groove",
                notes=RIFF,
                length_ticks=BAR,
            )
            r = await _call(
                client,
                "place_pattern",
                project_id="c",
                expected_revision=r["revision"],
                track_id="b",
                pattern_id="groove",
                at_bar=3,
                repeat=2,
                transpose=5,
            )
            assert r["placementIds"] == ["p1", "p2"]
            r = await _call(
                client,
                "set_markers",
                project_id="c",
                expected_revision=r["revision"],
                markers=[{"id": "climax", "tick": 6 * BAR, "label": "Climax"}],
            )
            r = await _call(
                client,
                "remove_placements",
                project_id="c",
                expected_revision=r["revision"],
                placement_ids=["p2"],
                keep_notes=False,
            )
            assert r["revision"] == 7

    asyncio.run(scenario())
    score = ctx.service.get_project("c").score
    assert [n.pitch for n in score.track("b").notes] == [65, 69, 72]
    assert score.track("b").notes[0].start_tick == 2 * BAR
    assert score.markers[0].label == "Climax"
