from __future__ import annotations

import asyncio
import io
import shutil
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.model.score import Score
from midimcp.service import InvalidOperation

BAR = 3840
HAS_AUDIO = (
    shutil.which("fluidsynth") is not None
    and Path("/usr/share/sounds/sf2/FluidR3_GM.sf2").is_file()
)


def _ctx(tmp_path: Path) -> tuple[AppContext, int]:
    """pad: one long note per bar; kick: short notes on every beat (muted later)."""
    ctx = AppContext(tmp_path / "data")
    s = ctx.service
    s.create_project(title="Bus", tempo_bpm=120, meter=(4, 4), tonic="C", bars=2, project_id="b")
    rev = 1
    parts = {
        "pad": ("gm.089", [(60, i * BAR, BAR) for i in range(2)]),
        "kick": ("gm.drums", [(36, i * 960, 120) for i in range(8)]),
    }
    for track_id, (instrument, notes) in parts.items():
        rev = s.add_track(
            "b",
            expected_revision=rev,
            instrument_id=instrument,
            name=track_id,
            track_id=track_id,
            is_percussion=instrument == "gm.drums",
        ).revision
        rev = s.replace_notes(
            "b",
            expected_revision=rev,
            track_id=track_id,
            start_tick=0,
            end_tick=2 * BAR,
            notes=[
                {"pitch": p, "startTick": t, "durationTicks": d, "velocity": 100}
                for p, t, d in notes
            ],
        ).revision
    return ctx, rev


def test_routing_must_name_buses_and_tracks(tmp_path: Path) -> None:
    ctx, _ = _ctx(tmp_path)
    raw = ctx.service.get_project("b").score.to_json_dict()
    raw["buses"] = [{"id": "hall", "name": "Hall"}]
    Score.model_validate(raw)
    for change, match in (
        (lambda r: r["tracks"][0].update(output="nope"), "unknown bus"),
        (lambda r: r["tracks"][0].update(sends=[{"busId": "hall"}, {"busId": "hall"}]), "twice"),
        (lambda r: r["buses"].append({"id": "pad", "name": "P"}), "differ"),
        (
            lambda r: r["tracks"][0].update(effects=[{"type": "compressor", "sidechain": "pad"}]),
            "sidechain",
        ),
        (
            lambda r: r["buses"][0].update(effects=[{"type": "compressor", "sidechain": "x"}]),
            "sidechain",
        ),
    ):
        broken = Score.model_validate(raw).to_json_dict()
        change(broken)
        with pytest.raises(ValueError, match=match):
            Score.model_validate(broken)


def test_bus_service(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    rev = s.set_bus("b", expected_revision=rev, bus_id="hall", preset="cathedral").revision
    rev = s.set_bus("b", expected_revision=rev, bus_id="hall", gain_db=-3).revision
    bus = s.get_project("b").score.bus("hall")
    assert (bus.name, bus.gain_db, [e.type for e in bus.effects]) == ("Hall", -3.0, ["reverb"])
    rev = s.set_track_routing(
        "b", expected_revision=rev, track_id="pad", sends=[{"bus_id": "hall", "level_db": -4}]
    ).revision
    rev = s.set_bus("b", expected_revision=rev, bus_id="keys").revision
    rev = s.set_track_routing(
        "b", expected_revision=rev, track_id="kick", output="keys", set_output=True
    ).revision
    mix = s.get_mix("b")
    assert mix["tracks"][0]["sends"] == [{"busId": "hall", "levelDb": -4.0}]
    assert {b["busId"]: b["inputs"] for b in mix["buses"]} == {"hall": [], "keys": ["kick"]}
    with pytest.raises(InvalidOperation, match="unknown bus"):
        s.set_track_routing(
            "b", expected_revision=rev, track_id="pad", output="nope", set_output=True
        )
    with pytest.raises(InvalidOperation, match="differ"):
        s.set_bus("b", expected_revision=rev, bus_id="pad")
    rev = s.set_effects(
        "b",
        expected_revision=rev,
        track_id="pad",
        effects=[{"type": "compressor", "sidechain": "kick"}],
    ).revision
    with pytest.raises(InvalidOperation, match="sidechain"):
        s.remove_track("b", expected_revision=rev, track_id="kick")
    rev = s.remove_bus("b", expected_revision=rev, bus_id="hall").revision
    rev = s.remove_bus("b", expected_revision=rev, bus_id="keys").revision
    score = s.get_project("b").score
    assert score.buses == [] and score.track("pad").sends == []
    assert score.track("kick").output is None


def _render(ctx: AppContext) -> np.ndarray:
    data = ctx.renderer.render(ctx.service.get_project("b").score).path.read_bytes()
    with wave.open(io.BytesIO(data)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(-1, 2)


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x.astype(float) ** 2)))


@pytest.mark.skipif(not HAS_AUDIO, reason="fluidsynth and FluidR3 required")
def test_group_bus_and_effect_send_render(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    dry = _render(ctx)
    rev = s.set_bus("b", expected_revision=rev, bus_id="grp", gain_db=-60).revision
    rev = s.set_track_routing(
        "b", expected_revision=rev, track_id="kick", output="grp", set_output=True
    ).revision
    grouped = _render(ctx)
    rev = s.update_track("b", expected_revision=rev, track_id="kick", changes={"mute": True})
    rev = rev.revision
    pad_only = _render(ctx)
    assert np.abs(grouped.astype(int) - pad_only).max() < 40  # the -60 dB bus is near silent
    rev = s.update_track(
        "b", expected_revision=rev, track_id="kick", changes={"mute": False}
    ).revision
    rev = s.set_bus("b", expected_revision=rev, bus_id="grp", gain_db=0).revision
    regrouped = _render(ctx)
    # a plain bus changes nothing beyond the rounding of separate synth passes
    assert np.abs(regrouped.astype(int) - dry).max() <= 64
    # an effect send: a wet hall bus that the kick feeds
    rev = s.set_bus(
        "b",
        expected_revision=rev,
        bus_id="hall",
        effects=[{"type": "reverb", "decay": 2.0, "mix": 1.0}],
    ).revision
    rev = s.set_track_routing(
        "b", expected_revision=rev, track_id="kick", sends=[{"bus_id": "hall", "level_db": 0}]
    ).revision
    wet = _render(ctx)
    tail = slice(int(4.05 * 48_000), int(4.8 * 48_000))  # after the last kick
    assert _rms(wet[tail].astype(int) - dry[tail]) > 100
    s.set_bus("b", expected_revision=rev, bus_id="hall", mute=True)
    assert np.abs(_render(ctx).astype(int) - dry).max() <= 64


@pytest.mark.skipif(not HAS_AUDIO, reason="fluidsynth and FluidR3 required")
def test_sidechain_ducks_the_pad_on_each_kick(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    # a ghost kick: muted, but it still drives the pad's compressor
    rev = s.update_track(
        "b", expected_revision=rev, track_id="kick", changes={"mute": True}
    ).revision
    plain = _render(ctx)
    s.set_effects(
        "b",
        expected_revision=rev,
        track_id="pad",
        effects=[
            {
                "type": "compressor",
                "sidechain": "kick",
                "thresholdDb": -40,
                "ratio": 10,
                "attackMs": 1,
                "releaseMs": 80,
            }
        ],
    )
    ducked = _render(ctx)
    on_beat = np.concatenate([ducked[b * 24_000 + 2400 : b * 24_000 + 4800] for b in range(1, 8)])
    off_beat = np.concatenate(
        [ducked[b * 24_000 + 16_000 : b * 24_000 + 20_000] for b in range(1, 8)]
    )
    plain_on = np.concatenate([plain[b * 24_000 + 2400 : b * 24_000 + 4800] for b in range(1, 8)])
    assert _rms(on_beat) < 0.5 * _rms(plain_on)
    assert _rms(off_beat) > 2 * _rms(on_beat)


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_bus_tools(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            r = await _call(
                client,
                "set_bus",
                project_id="b",
                expected_revision=rev,
                bus_id="hall",
                name="Hall",
                preset="retro-hall",
            )
            r = await _call(
                client,
                "set_track_routing",
                project_id="b",
                expected_revision=r["revision"],
                track_id="pad",
                sends=[{"busId": "hall", "levelDb": -3}],
                output="hall",
            )
            r = await _call(
                client,
                "set_track_routing",
                project_id="b",
                expected_revision=r["revision"],
                track_id="pad",
                output="master",
            )
            mix = await _call(client, "get_mix", project_id="b")
            assert mix["buses"][0]["sends"] == [{"trackId": "pad", "levelDb": -3.0}]
            await _call(
                client, "remove_bus", project_id="b", expected_revision=r["revision"], bus_id="hall"
            )

    asyncio.run(scenario())
    score = ctx.service.get_project("b").score
    assert score.buses == [] and score.track("pad").output is None
