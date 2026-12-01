from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from mcp import Client

from midimcp.loudness import measure, stereo_image, true_peak
from midimcp.mcp_server import build_mcp_server
from midimcp.views import export_project, rendered_snapshot
from tests.test_mix_snapshot import _ctx

RATE = 48_000
BAR = 3840
HAS_AUDIO = (
    shutil.which("fluidsynth") is not None
    and Path("/usr/share/sounds/sf2/FluidR3_GM.sf2").is_file()
)


def _tone(db: float, seconds: float = 10.0, hz: float = 997.0) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    mono = 10 ** (db / 20) * np.sin(2 * np.pi * hz * t)
    return np.stack([mono, mono], axis=1)


def test_bs1770_reference_levels() -> None:
    # EBU Tech 3341: a stereo 997 Hz sine at -23 dBFS measures -23.0 LUFS
    m = measure(_tone(-23.0), RATE)
    assert m["integratedLufs"] == pytest.approx(-23.0, abs=0.1)
    assert m["shortTermMaxLufs"] == pytest.approx(-23.0, abs=0.1)
    assert measure(_tone(-33.0), RATE)["integratedLufs"] == pytest.approx(-33.0, abs=0.1)
    # gating: silence after the tone does not pull the level down
    gapped = np.concatenate([_tone(-23.0), np.zeros((10 * RATE, 2))])
    assert measure(gapped, RATE)["integratedLufs"] == pytest.approx(-23.0, abs=0.1)
    assert measure(np.zeros((RATE, 2)), RATE)["integratedLufs"] == -120.0
    # true peak finds the crest between samples
    t = np.arange(RATE) / RATE
    between = np.sin(2 * np.pi * 12_000 * t + np.pi / 4) * 0.5
    assert 20 * np.log10(true_peak(np.stack([between, between], 1))) == pytest.approx(
        -6.02, abs=0.05
    )
    # the 1 kHz band holds the tone
    bands = measure(_tone(-20.0, 2.0, 1000.0), RATE)["bandsDb"]
    assert int(np.argmax(bands)) == 17  # BANDS_HZ[17] == 1000


def test_stereo_image() -> None:
    tone = _tone(-20.0, 1.0)
    assert stereo_image(tone) == (0.0, 0.0)
    left = tone * np.array([1.0, 0.0])
    pan, width = stereo_image(left)
    assert pan == -1.0 and width > 0.9


@pytest.mark.skipif(not HAS_AUDIO, reason="fluidsynth and FluidR3 required")
def test_rendered_snapshot(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    ctx.service.update_track("m", expected_revision=rev, track_id="pad", changes={"pan": -1.0})
    snap = rendered_snapshot(ctx, "m", start_tick=0, end_tick=2 * BAR)
    assert snap["mode"] == "rendered" and snap["range"]["endTick"] == 2 * BAR
    tracks = {t["trackId"]: t for t in snap["tracks"]}
    assert tracks["pad"]["pan"] < -0.5 and abs(tracks["lead"]["pan"]) < 0.3
    assert all(-60 < t["lufs"] < 0 for t in tracks.values())
    totals = snap["totals"]
    assert totals["integratedLufs"] > max(t["lufs"] for t in tracks.values())
    assert totals["truePeakDbtp"] >= totals["samplePeakDbfs"]
    bass = snap["pockets"]["bass"]
    assert max(bass) == max(bass[5:12])  # 63-250 Hz: C2 and its first harmonics
    assert max(snap["pockets"]["lead"][:10]) < max(bass) - 20


@pytest.mark.skipif(not HAS_AUDIO, reason="fluidsynth and FluidR3 required")
def test_export_to_a_loudness_target(tmp_path: Path) -> None:
    from midimcp.render import _read_float

    ctx, _ = _ctx(tmp_path)
    entry = export_project(ctx, "m", "wav", loudness_lufs=-16.0)
    assert entry["file"].endswith("-16lufs.wav")
    loud = entry["loudness"]
    measured = measure(_read_float(ctx.export_file("m", entry["file"])), RATE)
    assert measured["integratedLufs"] == loud["resultLufs"]
    assert measured["truePeakDbtp"] <= -0.9
    if not loud["peakLimited"]:
        assert loud["resultLufs"] == pytest.approx(-16.0, abs=0.2)
    hot = export_project(ctx, "m", "wav", loudness_lufs=-5.0)["loudness"]
    assert hot["peakLimited"] and hot["truePeakDbtp"] <= -0.9 and hot["resultLufs"] < -5.0
    mp3 = export_project(ctx, "m", "mp3", loudness_lufs=-18.0)
    assert mp3["file"].endswith("-18lufs-192k.mp3") and "loudness" in mp3
    assert not any(
        p.name.startswith(".") for p in ctx.export_file("m", mp3["file"]).parent.iterdir()
    )
    with pytest.raises(ValueError, match="wav and mp3"):
        export_project(ctx, "m", "midi", loudness_lufs=-14.0)
    with pytest.raises(ValueError, match="between"):
        export_project(ctx, "m", "wav", loudness_lufs=-2.0)


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


@pytest.mark.skipif(not HAS_AUDIO, reason="fluidsynth and FluidR3 required")
def test_mcp_rendered_mode(tmp_path: Path) -> None:
    ctx, _ = _ctx(tmp_path)

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            snap = await _call(
                client, "mix_snapshot", project_id="m", start_bar=1, end_bar=1, mode="rendered"
            )
            assert snap["mode"] == "rendered" and "integratedLufs" in snap["totals"]
            entry = await _call(
                client, "export_project", project_id="m", format="wav", loudness_lufs=-20
            )
            assert entry["loudness"]["targetLufs"] == -20

    asyncio.run(scenario())
