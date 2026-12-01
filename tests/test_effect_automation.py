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

from midimcp import effects as fx
from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.model.score import EffectLane, FilterEffect, Track
from midimcp.music import fx_lanes
from midimcp.music.curves import curve_points
from midimcp.service import InvalidOperation

BAR = 3840
RATE = 48_000
HAS_AUDIO = (
    shutil.which("fluidsynth") is not None
    and Path("/usr/share/sounds/sf2/FluidR3_GM.sf2").is_file()
)


def _lane(points, param="mix") -> EffectLane:
    return EffectLane.model_validate(
        {"effect": 0, "param": param, "points": [{"tick": t, "value": v} for t, v in points]}
    )


def test_curve_shapes() -> None:
    line = curve_points(0, 1001, "linear", 0, 100, resolution=250)
    assert line == [(0, 0), (250, 25), (500, 50), (750, 75), (1000, 100)]
    expo = dict(curve_points(0, 1001, "exponential", 100, 10_000, resolution=500))
    assert expo[500] == pytest.approx(1000)
    sine = dict(curve_points(0, 1001, "sine", 0, 1, cycles=2, resolution=250))
    assert sine[0] == pytest.approx(0) and sine[250] == pytest.approx(1)
    assert sine[500] == pytest.approx(0)
    square = dict(curve_points(0, 1001, "square", 0, 1, cycles=1, resolution=250))
    assert (square[250], square[750]) == (0, 1)
    steps = [v for _, v in curve_points(0, 1001, "steps", 0, 3, steps=4, resolution=250)]
    assert steps == [0, 1, 2, 3, 3]
    with pytest.raises(ValueError, match="shape"):
        curve_points(0, 100, "zigzag", 0, 1)


def test_lane_values_and_bar_edits() -> None:
    lane = _lane([(0, 0.0), (1000, 1.0)])
    assert fx_lanes.value_at(lane, 250) == pytest.approx(0.25)
    assert fx_lanes.value_at(lane, 5000) == 1.0
    cutoff = _lane([(0, 100.0), (1000, 10_000.0)], param="cutoffHz")
    assert fx_lanes.value_at(cutoff, 500) == pytest.approx(1000)  # even in pitch
    # insert: the gap holds the value at the insert point; the rest moves later
    opened = fx_lanes.insert(lane, 500, 200)
    assert fx_lanes.value_at(opened, 600) == pytest.approx(0.5)
    assert fx_lanes.value_at(opened, 950) == pytest.approx(0.75)
    # remove: before the cut and after it sound the same
    cut = fx_lanes.remove(lane, 200, 600)
    assert fx_lanes.value_at(cut, 100) == pytest.approx(0.1)
    assert fx_lanes.value_at(cut, 300) == pytest.approx(0.7)
    # paste: the copied curve lands, both sides keep theirs
    clip = fx_lanes.extract(lane, 0, 200)
    pasted = fx_lanes.paste(lane, clip, 600, 200, total=1500)
    assert fx_lanes.value_at(pasted, 650) == pytest.approx(0.05, abs=1e-3)
    assert fx_lanes.value_at(pasted, 500) == pytest.approx(0.5)
    assert fx_lanes.value_at(pasted, 900) == pytest.approx(0.9)


def test_lanes_must_fit_the_chain() -> None:
    base = {"id": "a", "name": "A", "instrumentId": "gm.001"}
    chain = [{"type": "reverb"}, {"type": "eq"}]
    ok = [{"effect": 0, "param": "mix", "points": [{"tick": 0, "value": 0.5}]}]
    Track.model_validate({**base, "effects": chain, "effectAutomation": ok})
    for lanes, match in (
        ([{"effect": 2, "param": "mix", "points": [{"tick": 0, "value": 0.5}]}], "past"),
        ([{"effect": 1, "param": "lowGainDb", "points": [{"tick": 0, "value": 1}]}], "eq"),
        ([{"effect": 0, "param": "decay", "points": [{"tick": 0, "value": 1}]}], "mix"),
        ([{"effect": 0, "param": "mix", "points": [{"tick": 0, "value": 2}]}], "0.0..1.0"),
        (ok + ok, "two lanes"),
    ):
        with pytest.raises(ValueError, match=match):
            Track.model_validate({**base, "effects": chain, "effectAutomation": lanes})


def test_filter_sweep_dsp() -> None:
    noise = np.random.default_rng(3).standard_normal((RATE, 2)) * 0.1
    sweep = fx.lane_curve([(0, 200.0), (RATE - 1, 8000.0)], RATE, log=True)
    out = fx.filter_(noise, FilterEffect(mode="lowpass", cutoff_hz=1000.0), RATE, sweep)

    def treble(x: np.ndarray) -> float:
        power = np.abs(np.fft.rfft(x[:, 0])) ** 2
        freqs = np.fft.rfftfreq(len(x), 1 / RATE)
        return float(power[freqs > 2000].sum() / power.sum())

    assert treble(out[: RATE // 4]) < 0.2 * treble(out[-RATE // 4 :])
    # a constant curve matches the static filter's level
    flat = fx.filter_(noise, FilterEffect(cutoff_hz=1000.0), RATE, np.full(RATE, 1000.0))
    static = fx.filter_(noise, FilterEffect(cutoff_hz=1000.0), RATE)
    assert abs(np.std(flat) / np.std(static) - 1) < 0.05


def _ctx(tmp_path: Path) -> tuple[AppContext, int]:
    ctx = AppContext(tmp_path / "data")
    s = ctx.service
    s.create_project(title="Sweep", tempo_bpm=120, meter=(4, 4), tonic="C", bars=4, project_id="w")
    rev = s.add_track(
        "w", expected_revision=1, instrument_id="gm.081", name="Saw", track_id="saw"
    ).revision
    rev = s.replace_notes(
        "w",
        expected_revision=rev,
        track_id="saw",
        start_tick=0,
        end_tick=4 * BAR,
        notes=[
            {
                "pitch": 48 + 12 * (i % 2),
                "startTick": i * 960,
                "durationTicks": 900,
                "velocity": 100,
            }
            for i in range(16)
        ],
    ).revision
    return ctx, rev


def test_service_lanes_survive_matching_chains_and_bar_edits(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    rev = s.set_effects(
        "w",
        expected_revision=rev,
        track_id="saw",
        effects=[{"type": "filter", "cutoff_hz": 1000.0}, {"type": "reverb"}],
    ).revision
    rev = s.automate_curve(
        "w",
        expected_revision=rev,
        owner_id="saw",
        effect=0,
        param="cutoffHz",
        shape="exponential",
        from_value=200,
        to_value=8000,
        start_tick=0,
        end_tick=2 * BAR,
        resolution_ticks=960,
    ).revision
    lane = s.get_project("w").score.track("saw").effect_automation[0]
    assert [p.tick for p in lane.points] == [0, 960, 1920, 2880, 3840, 4800, 5760, 6720, 7679]
    assert lane.points[0].value == 200 and lane.points[-1].value == 8000
    # bar 1 inserted: the sweep moves later and the new bar holds its start value
    rev = s.insert_bars("w", expected_revision=rev, at_tick=0, length_ticks=BAR).revision
    lane = s.get_project("w").score.track("saw").effect_automation[0]
    assert lane.points[0].tick == BAR and fx_lanes.value_at(lane, 100) == 200
    # same type at index 0 keeps the lane; a different type drops it
    rev = s.set_effects(
        "w",
        expected_revision=rev,
        track_id="saw",
        effects=[{"type": "filter", "cutoff_hz": 500.0}],
    ).revision
    assert len(s.get_project("w").score.track("saw").effect_automation) == 1
    rev = s.set_effects(
        "w", expected_revision=rev, track_id="saw", effects=[{"type": "reverb"}]
    ).revision
    assert s.get_project("w").score.track("saw").effect_automation == []
    # a MIDI lane LFO: whole numbers, repeats dropped
    rev = s.automate_curve(
        "w",
        expected_revision=rev,
        owner_id="saw",
        lane="pan",
        shape="square",
        from_value=20,
        to_value=108,
        cycles=4,
        start_tick=0,
        end_tick=BAR,
        resolution_ticks=120,
    ).revision
    pan = s.get_project("w").score.track("saw").automation.pan
    assert [(p.tick, p.value) for p in pan][:3] == [(0, 20), (480, 108), (960, 20)]
    with pytest.raises(InvalidOperation, match="lane, or effect"):
        s.automate_curve(
            "w",
            expected_revision=rev,
            owner_id="saw",
            shape="linear",
            from_value=0,
            to_value=1,
            start_tick=0,
            end_tick=BAR,
        )
    with pytest.raises(InvalidOperation, match="reverb can automate mix"):
        s.set_effect_automation(
            "w",
            expected_revision=rev,
            owner_id="saw",
            effect=0,
            param="decay",
            start_tick=0,
            end_tick=BAR,
            points=[{"tick": 0, "value": 1.0}],
        )
    # bus lanes too
    rev = s.set_bus("w", expected_revision=rev, bus_id="fx", effects=[{"type": "width"}]).revision
    s.set_effect_automation(
        "w",
        expected_revision=rev,
        owner_id="fx",
        effect=0,
        param="amount",
        start_tick=0,
        end_tick=BAR,
        points=[{"tick": 0, "value": 0.5}, {"tick": 1920, "value": 2}],
    )
    assert s.get_project("w").score.bus("fx").effect_automation[0].points[1].value == 2


@pytest.mark.skipif(not HAS_AUDIO, reason="fluidsynth and FluidR3 required")
def test_render_follows_the_sweep(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    rev = s.set_effects(
        "w",
        expected_revision=rev,
        track_id="saw",
        effects=[{"type": "filter", "cutoff_hz": 1000.0, "resonance": 2.0}],
    ).revision
    s.automate_curve(
        "w",
        expected_revision=rev,
        owner_id="saw",
        effect=0,
        param="cutoffHz",
        shape="exponential",
        from_value=150,
        to_value=10_000,
        start_tick=0,
        end_tick=4 * BAR,
    )
    data = ctx.renderer.render(s.get_project("w").score).path.read_bytes()
    with wave.open(io.BytesIO(data)) as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(float)
    left = pcm[::2]

    def treble(x: np.ndarray) -> float:
        power = np.abs(np.fft.rfft(x)) ** 2
        freqs = np.fft.rfftfreq(len(x), 1 / RATE)
        return float(power[freqs > 2000].sum() / max(power.sum(), 1e-9))

    bar = 2 * RATE  # 2 s per bar at 120 BPM
    assert treble(left[:bar]) < 0.1 * treble(left[3 * bar : 4 * bar])


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_tools(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            r = await _call(
                client,
                "set_effects",
                project_id="w",
                expected_revision=rev,
                track_id="saw",
                effects=[{"type": "delay", "beats": 0.5}],
            )
            r = await _call(
                client,
                "set_effect_automation",
                project_id="w",
                expected_revision=r["revision"],
                owner_id="saw",
                effect=0,
                param="mix",
                start_bar=4,
                end_bar=4,
                points=[{"tick": 3 * BAR, "value": 0.0}, {"tick": 3 * BAR + 960, "value": 0.8}],
            )
            await _call(
                client,
                "automate_curve",
                project_id="w",
                expected_revision=r["revision"],
                owner_id="saw",
                lane="expression",
                shape="sine",
                from_value=60,
                to_value=127,
                cycles=2,
                start_bar=1,
                end_bar=2,
            )

    asyncio.run(scenario())
    track = ctx.service.get_project("w").score.track("saw")
    assert track.effect_automation[0].points[-1].value == 0.8
    assert len(track.automation.expression) > 10
