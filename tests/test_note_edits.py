from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.model.score import Note
from midimcp.music import edits
from midimcp.music.theory import scale_pitch_classes
from midimcp.service import CompositionService
from midimcp.service.errors import InvalidOperation
from midimcp.store import ProjectStore
from midimcp.store.errors import StoreError


def n(i: int, start: int, dur: int = 400, pitch: int = 60, vel: int = 80) -> Note:
    return Note(id=f"n{i}", pitch=pitch, start_tick=start, duration_ticks=dur, velocity=vel)


C_MAJOR = scale_pitch_classes(0, "ionian")


# ------------------------------------------------------------------ quantize


def test_quantize_snaps_and_partial_strength_keeps_feel() -> None:
    notes = [n(1, 250), n(2, 470), n(3, 5000)]
    full = edits.quantize(notes, start=0, end=1000, grid=240)
    assert [x.start_tick for x in full] == [240, 480, 5000]  # n3 outside range untouched
    half = edits.quantize(notes, start=0, end=1000, grid=240, strength=0.5)
    assert [x.start_tick for x in half][:2] == [245, 475]
    assert all(x.duration_ticks == 400 for x in full)


def test_quantize_ends_never_collapse_a_note() -> None:
    out = edits.quantize([n(1, 10, dur=30)], start=0, end=1000, grid=240, ends=True)
    assert (out[0].start_tick, out[0].duration_ticks) == (0, 240)


# --------------------------------------------------------------------- swing


def test_swing_moves_only_off_eighths() -> None:
    eighths = [n(i, i * 480, dur=480) for i in range(4)]
    out = edits.swing(eighths, start=0, end=1920, grid=480, percent=66.7)
    assert [x.start_tick for x in out] == [0, 640, 960, 1600]
    assert out[1].start_tick + out[1].duration_ticks == 960  # still ends on the beat
    straight = edits.swing(eighths, start=0, end=1920, grid=480, percent=50)
    assert [x.start_tick for x in straight] == [0, 480, 960, 1440]
    with pytest.raises(edits.EditError):
        edits.swing(eighths, start=0, end=1920, grid=480, percent=90)


# ----------------------------------------------------------------- transpose


def test_diatonic_transpose_stays_in_key() -> None:
    line = [n(i, i * 480, pitch=p) for i, p in enumerate([60, 62, 64, 65, 71])]
    up_third = edits.transpose(line, start=0, end=10_000, scale_steps=2, scale=C_MAJOR)
    assert [x.pitch for x in up_third] == [64, 65, 67, 69, 74]
    down = edits.transpose(line, start=0, end=10_000, scale_steps=-7, scale=C_MAJOR)
    assert [x.pitch for x in down] == [48, 50, 52, 53, 59]
    chromatic = edits.transpose([n(1, 0, pitch=61)], start=0, end=10, scale_steps=1, scale=C_MAJOR)
    assert chromatic[0].pitch == 63  # C# keeps its sharp: D# above it


def test_chromatic_transpose_refuses_out_of_range() -> None:
    assert edits.transpose([n(1, 0)], start=0, end=10, semitones=12)[0].pitch == 72
    with pytest.raises(edits.EditError, match="outside 0-127"):
        edits.transpose([n(1, 0, pitch=120)], start=0, end=10, semitones=12)


# ------------------------------------------------------------------ velocity


def test_velocity_ramp_scale_and_accents() -> None:
    notes = [n(i, i * 960, vel=80) for i in range(5)]
    ramp = edits.shape_velocity(
        notes,
        start=0,
        end=10_000,
        shape=edits.VelocityShape(ramp_from=40, ramp_to=100),
        bar_ticks=3840,
        beat_ticks=960,
    )
    assert [x.velocity for x in ramp] == [40, 55, 70, 85, 100]
    accented = edits.shape_velocity(
        notes,
        start=0,
        end=10_000,
        shape=edits.VelocityShape(accent="downbeats", accent_amount=20, ceiling=95),
        bar_ticks=3840,
        beat_ticks=960,
    )
    assert [x.velocity for x in accented] == [95, 80, 80, 80, 95]
    with pytest.raises(edits.EditError, match="both"):
        edits.VelocityShape(ramp_from=40).check()


# -------------------------------------------------------------- articulation


def test_articulation_styles() -> None:
    notes = [n(1, 0, dur=100), n(2, 960, dur=100), n(3, 1920, dur=400)]
    legato = edits.articulate(notes, start=0, end=5000, style="legato")
    assert [x.duration_ticks for x in legato] == [960, 960, 400]
    staccato = edits.articulate(notes, start=0, end=5000, style="staccato")
    assert [x.duration_ticks for x in staccato] == [480, 480, 200]
    capped = edits.articulate(
        [n(1, 0, dur=100), n(2, 7680)], start=0, end=9000, style="legato", max_legato_ticks=960
    )
    assert capped[0].duration_ticks == 960  # a long rest stays a rest
    pct = edits.articulate(notes, start=0, end=5000, style="percent", percent=50)
    assert [x.duration_ticks for x in pct] == [60, 60, 200]  # never below 60 ticks


# ------------------------------------------------------------------- service


@pytest.fixture
def service(tmp_path: Path) -> CompositionService:
    svc = CompositionService(ProjectStore(tmp_path))
    svc.create_project(
        title="Edits", tempo_bpm=120, meter=(4, 4), tonic="D", mode="dorian", bars=4, project_id="e"
    )
    svc.add_track(
        "e", expected_revision=1, instrument_id="retro.wooden_flute", name="Flute", track_id="fl"
    )
    notes = [
        {"pitch": 62 + (i % 4), "startTick": i * 480 + (13 if i % 2 else -7 if i else 0),
         "durationTicks": 400, "velocity": 80}
        for i in range(8)
    ]  # fmt: skip
    svc.replace_notes(
        "e", expected_revision=2, track_id="fl", start_tick=0, end_tick=4 * 3840, notes=notes
    )
    return svc


def test_service_edits_make_revisions_and_respect_locks(service: CompositionService) -> None:
    result = service.quantize_notes("e", expected_revision=3, track_id="fl", grid_ticks=480)
    assert result.revision == 4
    starts = [x.start_tick for x in service.get_project("e").score.track("fl").notes]
    assert starts == [i * 480 for i in range(8)]
    up = service.transpose_notes("e", expected_revision=4, track_id="fl", scale_steps=1)
    pitches = [x.pitch for x in service.get_project("e").score.track("fl").notes]
    dorian = set(scale_pitch_classes(2, "dorian"))
    assert up.revision == 5 and all(p % 12 in dorian for p in pitches)
    service.lock("e", expected_revision=5, track_id="fl", start_tick=0, end_tick=1920)
    with pytest.raises(StoreError):
        service.set_articulation("e", expected_revision=6, track_id="fl", style="staccato")
    with pytest.raises(InvalidOperation):
        service.transpose_notes("e", expected_revision=6, track_id="fl")


# ----------------------------------------------------------------------- MCP


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_edit_tools(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    svc = ctx.service
    svc.create_project(
        title="Groove", tempo_bpm=100, meter=(4, 4), tonic="C", bars=2, project_id="g"
    )
    svc.add_track(
        "g", expected_revision=1, instrument_id="retro.wooden_flute", name="Lead", track_id="lead"
    )
    svc.replace_notes(
        "g",
        expected_revision=2,
        track_id="lead",
        start_tick=0,
        end_tick=7680,
        notes=[{"pitch": 64, "startTick": i * 480, "durationTicks": 480, "velocity": 70}
               for i in range(16)],
    )  # fmt: skip

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            r = await _call(
                client, "apply_swing", project_id="g", expected_revision=3, track_id="lead"
            )
            r = await _call(
                client,
                "shape_velocity",
                project_id="g",
                expected_revision=r["revision"],
                track_id="lead",
                start_bar=1,
                end_bar=1,
                ramp_from=50,
                ramp_to=100,
            )
            r = await _call(
                client,
                "set_articulation",
                project_id="g",
                expected_revision=r["revision"],
                track_id="lead",
                style="portato",
            )
            r = await _call(
                client,
                "quantize_notes",
                project_id="g",
                expected_revision=r["revision"],
                track_id="lead",
                grid="1/8",
                strength=0.5,
            )
            r = await _call(
                client,
                "transpose_notes",
                project_id="g",
                expected_revision=r["revision"],
                track_id="lead",
                semitones=-12,
            )
            assert r["revision"] == 8

    asyncio.run(scenario())
    lead = ctx.service.get_project("g").score.track("lead").notes
    assert lead[1].start_tick == 538  # swung to 595 at 62%, then pulled halfway back to 480
    assert lead[0].velocity == 50 and lead[7].velocity == 100 and lead[8].velocity == 70
    assert all(x.pitch == 52 for x in lead)
