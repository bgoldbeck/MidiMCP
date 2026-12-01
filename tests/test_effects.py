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
from midimcp.model.score import (
    BitcrushEffect,
    CompressorEffect,
    DelayEffect,
    DistortionEffect,
    EqEffect,
    FilterEffect,
    ReverbEffect,
    Track,
    WidthEffect,
)
from midimcp.service import InvalidOperation
from midimcp.views import export_project

RATE = 48_000
BAR = 3840
HAS_AUDIO = (
    shutil.which("fluidsynth") is not None
    and Path("/usr/share/sounds/sf2/FluidR3_GM.sf2").is_file()
)


def _sine(hz: float, seconds: float = 1.0, level: float = 0.5) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    mono = level * np.sin(2 * np.pi * hz * t)
    return np.stack([mono, mono], axis=1)


def _db(signal: np.ndarray) -> float:
    middle = signal[RATE // 4 : -RATE // 4]  # skip the filter edges
    return 20 * np.log10(np.sqrt(np.mean(middle**2)) + 1e-12)


# ----------------------------------------------------------------- DSP


def test_eq_cuts_and_shelves() -> None:
    low, mid, high = _sine(50), _sine(1000), _sine(8000)
    cut = EqEffect(low_cut_hz=200.0)
    assert _db(fx.eq(low, cut, RATE)) < _db(low) - 20
    assert abs(_db(fx.eq(mid, cut, RATE)) - _db(mid)) < 0.5
    shelf = EqEffect(high_gain_db=6.0, high_hz=4000.0)
    assert 4.5 < _db(fx.eq(high, shelf, RATE)) - _db(high) < 6.5
    bell = EqEffect(mid_gain_db=-9.0, mid_hz=1000.0)
    assert -9.5 < _db(fx.eq(mid, bell, RATE)) - _db(mid) < -8.0
    # a flat EQ is transparent and keeps timing (the FIR delay is removed)
    flat = fx.eq(mid, EqEffect(), RATE)
    assert np.abs(flat - mid)[1000:-1000].max() < 1e-3


def test_filter_modes() -> None:
    low, high = _sine(200), _sine(4000)
    lowpass = FilterEffect(mode="lowpass", cutoff_hz=800.0)
    assert _db(fx.filter_(high, lowpass, RATE)) < _db(high) - 20
    assert abs(_db(fx.filter_(low, lowpass, RATE)) - _db(low)) < 1
    highpass = FilterEffect(mode="highpass", cutoff_hz=1500.0)
    assert _db(fx.filter_(low, highpass, RATE)) < _db(low) - 20


def test_compressor_turns_loud_parts_down() -> None:
    comp = CompressorEffect(threshold_db=-20.0, ratio=4.0, knee_db=0.0, attack_ms=1.0)
    loud = _sine(440, level=0.5)  # peak -6 dB, 14 dB over: about 10.5 dB of reduction
    assert -11.5 < _db(fx.compressor(loud, comp, RATE)) - _db(loud) < -9.5
    quiet = _sine(440, level=0.05)  # peak -26 dB, under the threshold
    assert abs(_db(fx.compressor(quiet, comp, RATE)) - _db(quiet)) < 0.1
    made_up = comp.model_copy(update={"makeup_db": 6.0})
    assert 5.9 < _db(fx.compressor(quiet, made_up, RATE)) - _db(quiet) < 6.1
    # a sidechain key ducks the signal even though the signal itself is quiet
    ducked = fx.compressor(quiet, comp, RATE, key=loud)
    assert _db(ducked) < _db(quiet) - 9


def test_delay_echoes_and_ping_pong() -> None:
    click = np.zeros((RATE, 2))
    click[0, 0] = 1.0
    echo = fx.delay(click, DelayEffect(time_ms=100.0, feedback=0.5, mix=1.0), RATE, 500_000)
    assert echo[4800, 0] == pytest.approx(1.0) and echo[9600, 0] == pytest.approx(0.5)
    pong = fx.delay(
        click, DelayEffect(time_ms=100.0, feedback=0.5, mix=1.0, ping_pong=True), RATE, 500_000
    )
    assert pong[4800, 1] == pytest.approx(1.0) and pong[4800, 0] == 0
    assert pong[9600, 0] == pytest.approx(0.5)
    synced = fx.delay(click, DelayEffect(beats=0.5, feedback=0.0, mix=1.0), RATE, 500_000)
    assert synced[12_000, 0] == pytest.approx(1.0)  # an eighth at 120 BPM = 250 ms


def test_reverb_is_seeded_and_adds_a_tail() -> None:
    burst = np.zeros((2 * RATE, 2))
    burst[:2400] = _sine(440, 0.05)
    room = ReverbEffect(decay=1.0, mix=0.5)
    a, b = fx.reverb(burst, room, RATE, 7), fx.reverb(burst, room, RATE, 7)
    assert np.array_equal(a, b)
    tail = slice(int(0.3 * RATE), int(0.6 * RATE))
    assert np.abs(burst[tail]).max() == 0 and np.sqrt(np.mean(a[tail] ** 2)) > 1e-3


def test_width_distortion_bitcrush() -> None:
    mono = _sine(440)
    wide = fx.width(mono, WidthEffect(amount=1.6), RATE)
    assert np.abs(wide[:, 0] - wide[:, 1]).max() > 0.05
    stereo = mono * np.array([1.0, 0.2])
    collapsed = fx.width(stereo, WidthEffect(amount=0.0), RATE)
    assert np.array_equal(collapsed[:, 0], collapsed[:, 1])
    assert np.array_equal(fx.distortion(mono, DistortionEffect(drive=0.8, mix=0.0)), mono)
    driven = fx.distortion(mono, DistortionEffect(drive=0.8))
    assert np.abs(driven).max() <= 1.0 and not np.allclose(driven, mono)
    crushed = fx.bitcrush(mono, BitcrushEffect(bits=4), RATE)
    assert len(np.unique(crushed[:, 0])) <= 16


def test_presets_are_valid_chains() -> None:
    for name, (description, chain) in fx.PRESETS.items():
        track = Track.model_validate(
            {"id": "a", "name": "A", "instrumentId": "gm.001", "effects": chain}
        )
        assert description and track.effects, name


# ------------------------------------------------------------- service


def _ctx(tmp_path: Path) -> tuple[AppContext, int]:
    ctx = AppContext(tmp_path / "data")
    s = ctx.service
    s.create_project(title="Fx", tempo_bpm=120, meter=(4, 4), tonic="C", bars=2, project_id="f")
    rev = 1
    for track_id, pitch in (("lead", 72), ("bass", 48)):
        rev = s.add_track(
            "f",
            expected_revision=rev,
            instrument_id="retro.wooden_flute",
            name=track_id.title(),
            track_id=track_id,
        ).revision
        rev = s.replace_notes(
            "f",
            expected_revision=rev,
            track_id=track_id,
            start_tick=0,
            end_tick=2 * BAR,
            notes=[
                {"pitch": pitch, "startTick": i * 960, "durationTicks": 480, "velocity": 100}
                for i in range(4)
            ],
        ).revision
    return ctx, rev


def test_set_effects_preset_list_and_clear(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    rev = s.set_effects("f", expected_revision=rev, track_id="lead", preset="retro-hall").revision
    assert [e.type for e in s.get_project("f").score.track("lead").effects] == ["reverb"]
    rev = s.set_effects(
        "f",
        expected_revision=rev,
        track_id="lead",
        effects=[{"type": "eq", "low_cut_hz": 150.0}, {"type": "width", "amount": 1.5}],
    ).revision
    track = s.get_project("f").score.track("lead")
    assert track.effects[0].low_cut_hz == 150.0 and track.effects[1].amount == 1.5
    assert s.get_mix("f")["tracks"][0]["effects"] == ["eq", "width"]
    for kwargs, match in (
        ({"preset": "nope"}, "unknown preset"),
        ({}, "either"),
        ({"preset": "warm", "effects": []}, "either"),
        ({"effects": [{"type": "eq", "ratio": 2.0}]}, "ratio"),
        ({"effects": [{"type": "reverb", "mix": 3.0}]}, "mix"),
    ):
        with pytest.raises(InvalidOperation, match=match):
            s.set_effects("f", expected_revision=rev, track_id="lead", **kwargs)
    s.set_effects("f", expected_revision=rev, track_id="lead", effects=[])
    assert s.get_project("f").score.track("lead").effects == []


def _pcm(data: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(data)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(-1, 2)


@pytest.mark.skipif(not HAS_AUDIO, reason="fluidsynth and FluidR3 required")
def test_renders_apply_the_chain_reproducibly(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    dry = _pcm(ctx.renderer.render(s.get_project("f").score).path.read_bytes())
    s.set_effects(
        "f",
        expected_revision=rev,
        track_id="lead",
        effects=[{"type": "width", "amount": 2.0}, {"type": "delay", "beats": 0.5}],
    )
    score = s.get_project("f").score
    first = ctx.renderer.render(score)
    wet = _pcm(first.path.read_bytes())
    assert len(wet) == len(dry)
    side = lambda x: np.abs(x[:, 0].astype(int) - x[:, 1]).mean()  # noqa: E731
    assert side(wet) > 2 * side(dry)
    first.path.unlink()  # force a fresh render: the bytes must repeat
    assert ctx.renderer.render(score).pcm_sha256 == first.pcm_sha256
    # stems carry the chain too, and still add up to the mix
    entry = export_project(ctx, "f", "stems")
    mix = _pcm(ctx.export_file("f", export_project(ctx, "f", "wav")["file"]).read_bytes())
    import zipfile

    with zipfile.ZipFile(ctx.export_file("f", entry["file"])) as archive:
        lead, bass = (_pcm(archive.read(n)).astype(int) for n in archive.namelist())
    assert np.abs(lead + bass - mix).max() <= 4
    midi = export_project(ctx, "f", "midi")
    assert [w["code"] for w in midi["warnings"]] == ["EFFECTS_AUDIO_ONLY"]


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_effect_tools(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            presets = await _call(client, "list_effect_presets")
            names = [p["name"] for p in presets["presets"]]
            assert "retro-hall" in names and "vocal-gentle" in names
            r = await _call(
                client,
                "set_effects",
                project_id="f",
                expected_revision=rev,
                track_id="bass",
                effects=[
                    {"type": "compressor", "thresholdDb": -24, "ratio": 4},
                    {"type": "eq", "lowCutHz": 40},
                ],
            )
            await _call(
                client,
                "set_effects",
                project_id="f",
                expected_revision=r["revision"],
                track_id="lead",
                preset="dotted-echo",
            )

    asyncio.run(scenario())
    score = ctx.service.get_project("f").score
    assert score.track("bass").effects[0].threshold_db == -24
    assert score.track("lead").effects[0].ping_pong is True
