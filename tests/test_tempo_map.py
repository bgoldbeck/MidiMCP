from __future__ import annotations

import asyncio
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.midi import export_midi_bytes, import_midi_bytes, score_to_midi
from midimcp.music.timing import (
    bpm_to_tempo_us,
    map_microseconds,
    map_seconds,
    map_seconds_to_ticks,
    tempo_at,
)
from midimcp.render import scale_tempo, tick_to_frame
from midimcp.service import CompositionService
from midimcp.service.errors import InvalidOperation, InvalidRange
from midimcp.store import ProjectStore
from midimcp.views import timing

BAR = 3840
Q120, Q60 = 500_000, 1_000_000


def test_map_math() -> None:
    tempo_map = [(0, Q120), (BAR, Q60)]
    assert map_microseconds(BAR, 960, tempo_map) == Fraction(2_000_000)
    assert map_seconds(2 * BAR, 960, tempo_map) == 6.0
    assert map_seconds(2 * BAR, 960, tempo_map, speed=2.0) == 3.0
    assert map_seconds_to_ticks(2.0, 960, tempo_map) == BAR
    assert map_seconds_to_ticks(4.0, 960, tempo_map) == BAR + 1920
    assert tempo_at(BAR - 1, tempo_map) == Q120 and tempo_at(BAR, tempo_map) == Q60
    # a single tempo matches the constant-tempo formula exactly
    assert map_microseconds(1234, 960, [(0, Q120)]) == Fraction(1234 * Q120, 960)


@pytest.fixture
def svc(tmp_path: Path) -> CompositionService:
    s = CompositionService(ProjectStore(tmp_path))
    s.create_project(title="Tempo", tempo_bpm=120, meter=(4, 4), tonic="C", bars=4, project_id="t")
    s.add_track(
        "t", expected_revision=1, instrument_id="retro.wooden_flute", name="L", track_id="l"
    )
    s.replace_notes(
        "t",
        expected_revision=2,
        track_id="l",
        start_tick=0,
        end_tick=4 * BAR,
        notes=[
            {"pitch": 60, "startTick": i * BAR, "durationTicks": 960, "velocity": 80}
            for i in range(4)
        ],
    )
    return s


def test_set_tempo_map_steps_and_ramps(svc: CompositionService) -> None:
    svc.set_tempo_map(
        "t",
        expected_revision=3,
        points=[
            {"tick": BAR, "bpm": 90},
            {"tick": 2 * BAR, "bpm": 120, "rampToNext": True},
            {"tick": 3 * BAR, "bpm": 60},
        ],
    )
    t = svc.get_project("t").score.timeline
    assert t.tempo_us_per_quarter == Q120
    steps = [(c.tick, c.tempo_us_per_quarter) for c in t.tempo_changes]
    assert steps[0] == (BAR, bpm_to_tempo_us(90))
    assert steps[1] == (2 * BAR, Q120)
    assert [tick for tick, _ in steps[2:]] == [2 * BAR + 960 * i for i in range(1, 4)] + [3 * BAR]
    assert steps[-1] == (3 * BAR, Q60)
    bpms = [60_000_000 / tempo for _, tempo in steps[1:]]
    assert bpms == sorted(bpms, reverse=True)  # a steady ritardando
    view = timing(svc.get_project("t").score)
    assert view["tempoMap"][0] == {"tick": 0, "tempoUsPerQuarter": Q120, "quarterNoteBpm": 120.0}
    assert view["durationSeconds"] > 8.0  # slower than 4 bars at 120
    svc.set_tempo_map("t", expected_revision=4, points=[{"tick": 0, "bpm": 100}])
    t = svc.get_project("t").score.timeline
    assert t.tempo_changes == [] and t.tempo_us_per_quarter == bpm_to_tempo_us(100)


def test_set_tempo_map_refuses_bad_points(svc: CompositionService) -> None:
    for points, match in (
        ([{"tick": BAR, "bpm": 5}], "bpm"),
        ([{"tick": 4 * BAR, "bpm": 90}], "tick"),
        ([{"tick": BAR, "bpm": 90, "rampToNext": True}], "ramp"),
        ([{"tick": BAR, "bpm": 90}, {"tick": BAR, "bpm": 80}], "share"),
    ):
        with pytest.raises((InvalidOperation, InvalidRange), match=match):
            svc.set_tempo_map("t", expected_revision=3, points=points)


def test_midi_round_trip_and_render_timing(svc: CompositionService) -> None:
    svc.set_tempo_map("t", expected_revision=3, points=[{"tick": 2 * BAR, "bpm": 60}])
    score = svc.get_project("t").score
    midi = score_to_midi(score)
    tick, tempos = 0, []
    for message in midi.tracks[0]:
        tick += message.time
        if message.type == "set_tempo":
            tempos.append((tick, message.tempo))
    assert tempos == [(0, Q120), (2 * BAR, Q60)]
    back = import_midi_bytes(export_midi_bytes(score), project_id="back")
    assert back.timeline.tempo_map() == [(0, Q120), (2 * BAR, Q60)]
    # 2 bars at 120 = 4 s, then 1 bar at 60 = 4 s
    assert tick_to_frame(3 * BAR, score, 1.0, 48_000) == 8 * 48_000
    assert tick_to_frame(3 * BAR, score, 2.0, 48_000) == 4 * 48_000
    fast = scale_tempo(score, 1.25).timeline
    assert fast.tempo_map() == [(0, 400_000), (2 * BAR, 800_000)]


def test_import_starts_at_120_until_the_first_tempo() -> None:
    import io

    import mido

    midi = mido.MidiFile(type=1, ticks_per_beat=960)
    track = mido.MidiTrack()
    track.append(mido.MetaMessage("set_tempo", tempo=Q60, time=BAR))
    track.append(mido.Message("note_on", note=60, velocity=80, time=0))
    track.append(mido.Message("note_off", note=60, velocity=0, time=960))
    midi.tracks.append(track)
    buffer = io.BytesIO()
    midi.save(file=buffer)
    score = import_midi_bytes(buffer.getvalue(), project_id="late")
    assert score.timeline.tempo_map() == [(0, Q120), (BAR, Q60)]


def test_scores_without_changes_keep_their_midi(svc: CompositionService) -> None:
    score = svc.get_project("t").score
    legacy = score.to_json_dict()
    legacy["schemaVersion"] = "1.5.0"
    del legacy["timeline"]["tempoChanges"]
    from midimcp.model.score import Score

    assert export_midi_bytes(Score.model_validate(legacy)) == export_midi_bytes(score)


def test_bar_edits_move_the_tempo_map(svc: CompositionService) -> None:
    svc.set_tempo_map(
        "t",
        expected_revision=3,
        points=[{"tick": BAR, "bpm": 90}, {"tick": 2 * BAR, "bpm": 60}],
    )
    svc.insert_bars("t", expected_revision=4, at_tick=BAR, length_ticks=BAR)
    t = svc.get_project("t").score.timeline
    assert [(c.tick, c.tempo_us_per_quarter) for c in t.tempo_changes] == [
        (2 * BAR, bpm_to_tempo_us(90)),
        (3 * BAR, Q60),
    ]
    # cut bars 1-3: the music that was at bar 4 (60 BPM) now opens the song
    svc.delete_bars("t", expected_revision=5, start_tick=0, end_tick=3 * BAR)
    t = svc.get_project("t").score.timeline
    assert (t.tempo_us_per_quarter, t.tempo_changes) == (Q60, [])
    # cut bar 1 only from a fresh map: the 90 BPM in force at the cut's end opens the song
    svc.set_tempo_map(
        "t", expected_revision=6, points=[{"tick": 0, "bpm": 120}, {"tick": 960, "bpm": 90}]
    )
    svc.delete_bars("t", expected_revision=7, start_tick=0, end_tick=BAR)
    t = svc.get_project("t").score.timeline
    assert (t.tempo_us_per_quarter, t.tempo_changes) == (bpm_to_tempo_us(90), [])


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_set_tempo_map(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    ctx.service.create_project(
        title="M", tempo_bpm=100, meter=(4, 4), tonic="C", bars=8, project_id="m"
    )

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            r = await _call(
                client,
                "set_tempo_map",
                project_id="m",
                expected_revision=1,
                points=[{"bar": 7, "bpm": 100, "rampToNext": True}, {"bar": 8, "bpm": 70}],
            )
            assert r["revision"] == 2

    asyncio.run(scenario())
    t = ctx.service.get_project("m").score.timeline
    assert t.tempo_changes[0].tick == 6 * BAR + 960
    assert t.tempo_changes[-1].tick == 7 * BAR
