"""Roadmap 56: sound effects placed in songs as one-shot audio clips."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.model.score import Score
from midimcp.render import _read_float, tick_to_frame
from midimcp.service import InvalidOperation
from midimcp.service.errors import InvalidRange, LockViolation
from midimcp.views import export_project

BAR = 3840
RATE = 48_000
HAS_AUDIO = (
    shutil.which("fluidsynth") is not None
    and Path("/usr/share/sounds/sf2/FluidR3_GM.sf2").is_file()
)
needs_audio = pytest.mark.skipif(not HAS_AUDIO, reason="needs fluidsynth + FluidR3_GM")


def _ctx(tmp_path: Path) -> tuple[AppContext, int]:
    """A 4-bar song: a quiet pad on every bar, plus an empty ``fx`` track; one saved coin."""
    ctx = AppContext(tmp_path / "data")
    s = ctx.service
    s.create_project(title="Clips", tempo_bpm=120, meter=(4, 4), tonic="C", bars=4, project_id="c")
    rev = s.add_track(
        "c", expected_revision=1, instrument_id="gm.089", name="Pad", track_id="pad"
    ).revision
    rev = s.replace_notes(
        "c",
        expected_revision=rev,
        track_id="pad",
        start_tick=0,
        end_tick=4 * BAR,
        notes=[
            {"pitch": 60, "startTick": i * BAR, "durationTicks": BAR, "velocity": 50}
            for i in range(4)
        ],
    ).revision
    rev = s.add_track(
        "c", expected_revision=rev, instrument_id="gm.001", name="FX", track_id="fx"
    ).revision
    ctx.sfx.create("Coin", template_id="retro-coin")
    return ctx, rev


def _place(ctx: AppContext, rev: int, ticks: list[int], **kwargs: Any) -> tuple[int, list[str]]:
    result, ids = ctx.service.place_sfx(
        "c", expected_revision=rev, track_id="fx", sfx_id="coin", start_ticks=ticks, **kwargs
    )
    return result.revision, ids


def test_place_pins_the_latest_revision_and_checks_inputs(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    ctx.sfx.update("coin", 1, controls={"pitch": 5})
    rev, ids = _place(ctx, rev, [2 * BAR, BAR], gain_db=-6)
    assert ids == ["clip-1", "clip-2"]
    clips = ctx.service.get_project("c").score.track("fx").audio_clips
    assert [(c.id, c.start_tick, c.sfx_revision, c.gain_db) for c in clips] == [
        ("clip-1", BAR, 2, -6.0),
        ("clip-2", 2 * BAR, 2, -6.0),
    ]
    rev, more = _place(ctx, rev, [0], sfx_revision=1)
    assert more == ["clip-3"]
    assert ctx.service.get_project("c").score.track("fx").audio_clips[0].sfx_revision == 1
    with pytest.raises(InvalidRange):
        _place(ctx, rev, [4 * BAR])
    with pytest.raises(InvalidOperation, match="has no revision 9"):
        _place(ctx, rev, [0], sfx_revision=9)
    with pytest.raises(InvalidOperation):
        ctx.service.place_sfx(
            "c", expected_revision=rev, track_id="fx", sfx_id="nope", start_ticks=[0]
        )
    mix = ctx.service.get_mix("c")
    fx = next(t for t in mix["tracks"] if t["trackId"] == "fx")
    assert [c["id"] for c in fx["audioClips"]] == ["clip-3", "clip-1", "clip-2"]

    _, removed = ctx.service.remove_sfx_clips(
        "c", expected_revision=rev, track_id="fx", start_tick=BAR, end_tick=2 * BAR
    )
    assert removed == ["clip-1"]
    with pytest.raises(InvalidOperation, match="no clips"):
        ctx.service.remove_sfx_clips("c", expected_revision=rev + 1, track_id="fx", clip_ids=["x"])


def test_schema_rejects_duplicate_clip_ids(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    _place(ctx, rev, [0])
    raw = ctx.service.get_project("c").score.to_json_dict()
    raw["tracks"][0]["audioClips"] = raw["tracks"][1]["audioClips"]
    with pytest.raises(ValueError, match="unique"):
        Score.model_validate(raw)


def test_bar_edits_move_remove_and_copy_clips(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    rev, _ = _place(ctx, rev, [BAR + 480, 3 * BAR])
    rev = s.insert_bars("c", expected_revision=rev, at_tick=BAR, length_ticks=BAR).revision
    starts = [c.start_tick for c in s.get_project("c").score.track("fx").audio_clips]
    assert starts == [2 * BAR + 480, 4 * BAR]
    rev = s.delete_bars("c", expected_revision=rev, start_tick=4 * BAR, end_tick=5 * BAR).revision
    clips = s.get_project("c").score.track("fx").audio_clips
    assert [(c.id, c.start_tick) for c in clips] == [("clip-1", 2 * BAR + 480)]
    rev = s.duplicate_bars(
        "c", expected_revision=rev, start_tick=2 * BAR, end_tick=3 * BAR, to_tick=3 * BAR
    ).revision
    clips = s.get_project("c").score.track("fx").audio_clips
    assert [(c.id, c.start_tick) for c in clips] == [
        ("clip-1", 2 * BAR + 480),
        ("clip-2", 3 * BAR + 480),
    ]


def test_locked_range_protects_clips(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    rev = ctx.service.lock(
        "c", expected_revision=rev, track_id="fx", start_tick=0, end_tick=BAR, author="user"
    ).revision
    with pytest.raises(LockViolation):
        _place(ctx, rev, [480])
    rev, _ = _place(ctx, rev, [BAR])  # outside the lock


def test_estimate_says_clips_need_a_render(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    _place(ctx, rev, [BAR])
    snap = ctx.service.mix_snapshot("c")
    assert snap["audioClipsNotEstimated"] == ["fx"]
    assert "audioClipsNotEstimated" not in ctx.service.mix_snapshot("c", end_tick=BAR)


@needs_audio
def test_render_adds_the_sound_at_its_start_and_stays_pinned(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    rev, _ = _place(ctx, rev, [2 * BAR])
    s = ctx.service
    score = s.get_project("c").score
    with_clip = _read_float(ctx.renderer.render(score).path)
    muted = score.model_copy(
        update={"tracks": [t.model_copy(update={"mute": t.id == "fx"}) for t in score.tracks]}
    )
    dry = _read_float(ctx.renderer.render(muted).path)
    n = min(len(with_clip), len(dry))
    diff = with_clip[:n] - dry[:n]
    at = tick_to_frame(2 * BAR, score, 1.0, RATE)
    assert np.abs(diff[:at]).max() < 1e-3, "nothing before the clip starts"
    coin = _read_float(ctx.sfx.clip_audio("coin", 1)[1])
    window = diff[at : at + len(coin)]
    assert np.sqrt(np.mean(window**2)) > 0.5 * np.sqrt(np.mean(coin**2))
    assert np.corrcoef(window[:, 0], coin[: len(window), 0])[0, 1] > 0.95

    # Editing the sound later does not change the song: the clip pins revision 1.
    first = ctx.renderer.render(score)
    ctx.sfx.update("coin", 1, controls={"pitch": 7})
    assert ctx.renderer.render(s.get_project("c").score).path == first.path
    rev, _ = _place(ctx, rev, [3 * BAR])  # latest revision: a new sound, a new render
    assert ctx.renderer.render(s.get_project("c").score).path != first.path


@needs_audio
def test_track_pan_and_clip_only_songs(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    s = ctx.service
    rev = s.update_track("c", expected_revision=rev, track_id="fx", changes={"pan": 1.0}).revision
    rev = s.update_track(
        "c", expected_revision=rev, track_id="pad", changes={"mute": True}
    ).revision
    rev, _ = _place(ctx, rev, [0])
    audio = _read_float(ctx.renderer.render(s.get_project("c").score).path)
    left, right = np.abs(audio[:, 0]).max(), np.abs(audio[:, 1]).max()
    assert right > 0.1 and left < 0.01 * right, "panned hard right, and the pad is muted"


@needs_audio
def test_midi_export_warns_and_wav_includes_clips(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)
    _place(ctx, rev, [BAR])
    midi = export_project(ctx, "c", "midi")
    assert "AUDIO_CLIPS_AUDIO_ONLY" in {w["code"] for w in midi["warnings"]}
    wav = export_project(ctx, "c", "wav")
    assert "AUDIO_CLIPS_AUDIO_ONLY" not in {w["code"] for w in wav.get("warnings", [])}


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_place_and_remove(tmp_path: Path) -> None:
    ctx, rev = _ctx(tmp_path)

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            r = await _call(
                client,
                "place_sfx",
                project_id="c",
                expected_revision=rev,
                track_id="fx",
                sfx_id="coin",
                at_bars=[2, 4],
            )
            assert r["clipIds"] == ["clip-1", "clip-2"]
            score = ctx.service.get_project("c").score
            assert [c.start_tick for c in score.track("fx").audio_clips] == [BAR, 3 * BAR]
            r = await _call(
                client,
                "remove_sfx_clips",
                project_id="c",
                expected_revision=r["revision"],
                track_id="fx",
                start_bar=4,
                end_bar=4,
            )
            assert r["removedClipIds"] == ["clip-2"]
            bad = await client.call_tool(
                "place_sfx",
                {
                    "project_id": "c",
                    "expected_revision": r["revision"],
                    "track_id": "fx",
                    "sfx_id": "coin",
                },
            )
            assert bad.is_error and "at_bars or at_ticks" in bad.content[0].text

    asyncio.run(scenario())
