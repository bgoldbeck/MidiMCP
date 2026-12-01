from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.mixmap import BANDS_HZ
from midimcp.service import InvalidRange

BAR = 3840


def _ctx(tmp_path: Path) -> tuple[AppContext, int]:
    ctx = AppContext(tmp_path / "data")
    s = ctx.service
    s.create_project(title="Mix", tempo_bpm=100, meter=(4, 4), tonic="C", bars=4, project_id="m")
    rev = 1
    parts = {
        "lead": (
            "retro.wooden_flute",
            "melody",
            [(72 + (i % 4) * 2, i * 960, 900) for i in range(16)],
        ),
        "pad": ("gm.048", "pad", [(p, b * BAR, BAR) for b in range(4) for p in (60, 64, 67)]),
        "keys": (
            "gm.000",
            "accompaniment",
            [(p, b * BAR + k * 960, 900) for b in range(4) for k in range(4) for p in (60, 64, 67)],
        ),
        "bass": ("gm.033", "bass", [(36, i * 1920, 1800) for i in range(8)]),
    }
    for track_id, (instrument, role, notes) in parts.items():
        rev = s.add_track(
            "m",
            expected_revision=rev,
            instrument_id=instrument,
            name=track_id.title(),
            track_id=track_id,
            role=role,
        ).revision
        rev = s.replace_notes(
            "m",
            expected_revision=rev,
            track_id=track_id,
            start_tick=0,
            end_tick=4 * BAR,
            notes=[
                {"pitch": p, "startTick": t, "durationTicks": d, "velocity": 90}
                for p, t, d in notes
            ],
        ).revision
    return ctx, rev


def test_placement_pockets_and_the_clash(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    snap = s.mix_snapshot("m")
    assert snap["mode"] == "estimate" and len(snap["bandsHz"]) == len(BANDS_HZ) == 31
    tracks = {t["trackId"]: t for t in snap["tracks"]}
    assert tracks["lead"]["height"] > tracks["pad"]["height"] > tracks["bass"]["height"]
    assert tracks["bass"]["lowest"] == 36 and tracks["lead"]["activity"] == 1.0
    # the bass's loudest band is its fundamental (C2 = 65 Hz)
    bass = snap["pockets"]["bass"]
    assert max(bass) == bass[BANDS_HZ.index(63)]
    assert snap["pockets"]["lead"][BANDS_HZ.index(63)] == -90.0
    # pad and keys play the same chord in the same register: flagged, the pad is changed
    (clash,) = snap["overlaps"]
    assert clash["tracks"] == ["pad", "keys"] and clash["severity"] == "high"
    actions = {x["action"]: x for x in clash["suggestions"]}
    assert actions["octave"]["trackId"] == "pad" and actions["octave"]["semitones"] == -12
    assert actions["pan"]["trackId"] == "pad"
    # panning them apart eases it
    rev = s.update_track("m", expected_revision=rev, track_id="pad", changes={"pan": 0.6}).revision
    s.update_track("m", expected_revision=rev, track_id="keys", changes={"pan": -0.6})
    (eased,) = s.mix_snapshot("m")["overlaps"]
    assert eased["score"] < clash["score"] and eased["severity"] != "high"


def test_effects_brightness_and_range_shape_the_estimate(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    before = s.mix_snapshot("m")["pockets"]["bass"]
    rev = s.set_effects(
        "m", expected_revision=rev, track_id="bass", effects=[{"type": "eq", "low_cut_hz": 200.0}]
    ).revision
    after = s.mix_snapshot("m")["pockets"]["bass"]
    assert after[BANDS_HZ.index(63)] < before[BANDS_HZ.index(63)] - 10
    lead = s.mix_snapshot("m")["pockets"]["lead"]
    s.update_track("m", expected_revision=rev, track_id="lead", changes={"brightness": 0})
    dark = s.mix_snapshot("m")["pockets"]["lead"]
    assert dark[BANDS_HZ.index(4000)] < lead[BANDS_HZ.index(4000)] - 3
    one_bar = s.mix_snapshot("m", start_tick=0, end_tick=BAR)
    assert {t["trackId"]: t["notes"] for t in one_bar["tracks"]}["keys"] == 12
    with pytest.raises(InvalidRange):
        s.mix_snapshot("m", start_tick=BAR, end_tick=BAR)


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_mix_snapshot(tmp_path: Path) -> None:
    ctx, _ = _ctx(tmp_path)

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            whole = await _call(client, "mix_snapshot", project_id="m")
            assert whole["range"] == {"startTick": 0, "endTick": 4 * BAR}
            last = await _call(client, "mix_snapshot", project_id="m", start_bar=4, end_bar=4)
            assert last["range"] == {"startTick": 3 * BAR, "endTick": 4 * BAR}
            assert last["overlaps"][0]["bars"] == [4, 4]

    asyncio.run(scenario())
