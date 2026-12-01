from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.midi import export_midi_bytes, import_midi_bytes, score_to_midi
from midimcp.service import CompositionService
from midimcp.store import ProjectStore

BAR = 3840


def _build(s: CompositionService) -> CompositionService:
    s.create_project(title="Mix", tempo_bpm=120, meter=(4, 4), tonic="C", bars=4, project_id="m")
    rev = 1
    for i, track_id in enumerate(("lead", "pad", "bass")):
        rev = s.add_track(
            "m",
            expected_revision=rev,
            instrument_id="retro.wooden_flute",
            name=track_id,
            track_id=track_id,
        ).revision
        rev = s.replace_notes(
            "m",
            expected_revision=rev,
            track_id=track_id,
            start_tick=0,
            end_tick=BAR,
            notes=[{"pitch": 72 - 12 * i, "startTick": 0, "durationTicks": 960, "velocity": 80}],
        ).revision
    return s


@pytest.fixture
def svc(tmp_path: Path) -> CompositionService:
    return _build(CompositionService(ProjectStore(tmp_path)))


def _channels_with_notes(midi) -> int:
    return sum(any(m.type == "note_on" for m in track) for track in midi.tracks)


def test_solo_limits_playback_and_mute_still_wins(svc: CompositionService) -> None:
    svc.update_track("m", expected_revision=7, track_id="lead", changes={"solo": True})
    score = svc.get_project("m").score
    assert score.solo_active
    assert [t.id for t in score.tracks if score.audible(t)] == ["lead"]
    assert _channels_with_notes(score_to_midi(score)) == 1
    assert _channels_with_notes(score_to_midi(score, include_muted=True)) == 3  # full export
    svc.update_track("m", expected_revision=8, track_id="lead", changes={"mute": True})
    score = svc.get_project("m").score
    assert not any(score.audible(t) for t in score.tracks)


def test_volume_and_pan_lanes_export_and_import(svc: CompositionService) -> None:
    svc.update_track(
        "m", expected_revision=7, track_id="pad", changes={"gain_db": -6.0, "pan": -0.5}
    )
    svc.set_automation(
        "m",
        expected_revision=8,
        track_id="pad",
        lane="volume",
        start_tick=2 * BAR,
        end_tick=4 * BAR,
        points=[{"tick": 2 * BAR, "value": 90}, {"tick": 4 * BAR - 1, "value": 0}],
        interpolate_ramps=True,
        resolution_ticks=480,
    )
    svc.set_automation(
        "m",
        expected_revision=9,
        track_id="pad",
        lane="pan",
        start_tick=BAR,
        end_tick=2 * BAR,
        points=[{"tick": BAR, "value": 127}],
    )
    score = svc.get_project("m").score
    pad = score.track("pad")
    assert pad.automation.volume[0].value == 90 and pad.automation.volume[-1].value == 0
    midi = score_to_midi(score)
    tick, ccs = 0, []
    channel_track = next(
        t
        for t in midi.tracks
        if any(getattr(m, "control", None) == 10 for m in t)
        and any(m.type == "note_on" and m.note == 60 for m in t)
    )
    for message in channel_track:
        tick += message.time
        if message.type == "control_change" and message.control in (7, 10):
            ccs.append((tick, message.control, message.value))
    assert (BAR, 10, 127) in ccs and (2 * BAR, 7, 90) in ccs
    back = import_midi_bytes(export_midi_bytes(score), project_id="back")
    pad_back = next(t for t in back.tracks if any(n.pitch == 60 for n in t.notes))
    assert pad_back.gain_db == pytest.approx(-6.0, abs=0.5)
    assert pad_back.pan == pytest.approx(-0.5, abs=0.02)
    assert [p.value for p in pad_back.automation.pan] == [127]
    # the first point equals the track gain (CC7 90), so the import keeps only the changes
    assert pad_back.automation.volume[0].tick > 2 * BAR
    assert pad_back.automation.volume[-1].value == 0


def test_bar_edits_use_the_track_level_before_a_lane(svc: CompositionService) -> None:
    svc.update_track("m", expected_revision=7, track_id="pad", changes={"gain_db": -12.0})
    svc.set_automation(
        "m",
        expected_revision=8,
        track_id="pad",
        lane="volume",
        start_tick=2 * BAR,
        end_tick=3 * BAR,
        points=[{"tick": 2 * BAR, "value": 40}],
    )
    svc.duplicate_bars(
        "m", expected_revision=9, start_tick=0, end_tick=BAR, to_tick=3 * BAR, mode="overwrite"
    )
    from midimcp.midi import gain_db_to_cc7

    volume = svc.get_project("m").score.track("pad").automation.volume
    assert (3 * BAR, gain_db_to_cc7(-12.0)) in [(p.tick, p.value) for p in volume]


def test_get_mix_reports_the_mixer(svc: CompositionService) -> None:
    svc.update_track("m", expected_revision=7, track_id="bass", changes={"solo": True})
    mix = svc.get_mix("m")
    assert mix["soloActive"] is True
    rows = {t["trackId"]: t for t in mix["tracks"]}
    assert rows["bass"]["audible"] and not rows["lead"]["audible"]
    assert rows["lead"]["lowest"] == 72 and rows["lead"]["panCc"] == 64


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_mix_tools(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    _build(ctx.service)

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            r = await _call(
                client,
                "update_track",
                project_id="m",
                expected_revision=7,
                track_id="pad",
                solo=True,
            )
            r = await _call(
                client,
                "set_automation",
                project_id="m",
                expected_revision=r["revision"],
                track_id="pad",
                lane="volume",
                start_bar=3,
                end_bar=4,
                points=[{"tick": 2 * BAR, "value": 100}, {"tick": 4 * BAR - 1, "value": 0}],
                interpolate=True,
            )
            mix = await _call(client, "get_mix", project_id="m")
            assert mix["revision"] == r["revision"] == 9
            pad = next(t for t in mix["tracks"] if t["trackId"] == "pad")
            assert pad["solo"] and pad["automation"]["volume"]["min"] == 0

    asyncio.run(scenario())
