from __future__ import annotations

import asyncio
import io
import shutil
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.midi import (
    brightness_nrpn_value,
    export_midi_bytes,
    import_midi_bytes,
    score_to_midi,
)
from midimcp.service import CompositionService, InvalidOperation
from midimcp.store import ProjectStore
from midimcp.validation import validate_score

BAR = 3840
HAS_AUDIO = (
    shutil.which("fluidsynth") is not None
    and Path("/usr/share/sounds/sf2/FluidR3_GM.sf2").is_file()
)
BINDING = {"patchId": "vsco-flute-controlled", "patchSha256": "a" * 64}


class Registry:
    def require(self, patch_id, sha256=None):
        return SimpleNamespace(id=patch_id, sha256=sha256)


def _song(service: CompositionService) -> int:
    service.create_project(
        title="Sends", tempo_bpm=120, meter=(4, 4), tonic="C", bars=2, project_id="s"
    )
    rev = service.add_track(
        "s", expected_revision=1, instrument_id="retro.wooden_flute", name="Lead", track_id="lead"
    ).revision
    return service.replace_notes(
        "s",
        expected_revision=rev,
        track_id="lead",
        start_tick=0,
        end_tick=2 * BAR,
        notes=[{"pitch": 72, "startTick": 0, "durationTicks": BAR, "velocity": 100}],
    ).revision


@pytest.fixture
def svc(tmp_path: Path) -> CompositionService:
    return CompositionService(ProjectStore(tmp_path))


def _controls(score) -> list[tuple[int, int, int]]:
    """(absolute tick, controller, value) on the first instrument track."""
    tick, out = 0, []
    for message in score_to_midi(score).tracks[1]:
        tick += message.time
        if message.type == "control_change":
            out.append((tick, message.control, message.value))
    return out


def test_sends_reach_midi_and_come_back(svc: CompositionService) -> None:
    rev = _song(svc)
    plain = export_midi_bytes(svc.get_project("s").score)
    assert not {c for _, c, _ in _controls(svc.get_project("s").score)} & {91, 93, 74, 99}
    rev = svc.update_track(
        "s",
        expected_revision=rev,
        track_id="lead",
        changes={"reverb_send": 50, "chorus_send": 20, "brightness": 30},
    ).revision
    svc.set_automation(
        "s",
        expected_revision=rev,
        track_id="lead",
        lane="brightness",
        start_tick=0,
        end_tick=2 * BAR,
        points=[{"tick": BAR, "value": 100}],
    )
    score = svc.get_project("s").score
    controls = _controls(score)
    assert (0, 91, 50) in controls and (0, 93, 20) in controls and (0, 74, 30) in controls
    data = brightness_nrpn_value(30)
    assert data < 8192 < brightness_nrpn_value(100)
    nrpn = [(c, v) for t, c, v in controls if t == 0 and c in (99, 98, 6, 38)]
    assert nrpn == [(99, 120), (98, 8), (6, data >> 7), (38, data & 0x7F), (99, 127), (98, 127)]
    assert (BAR, 74, 100) in controls
    assert export_midi_bytes(score) != plain

    back = import_midi_bytes(export_midi_bytes(score), project_id="back").tracks[0]
    assert (back.reverb_send, back.chorus_send, back.brightness) == (50, 20, 30)
    assert [(p.tick, p.value) for p in back.automation.brightness] == [(BAR, 100)]
    assert back.automation.reverb == [] and back.automation.chorus == []

    mix = svc.get_mix("s")["tracks"][0]
    assert (mix["reverbSend"], mix["chorusSend"], mix["brightness"]) == (50, 20, 30)
    assert mix["automation"]["brightness"] == {"points": 1, "min": 100, "max": 100}


def test_bar_edits_keep_the_send_in_force(svc: CompositionService) -> None:
    rev = _song(svc)
    rev = svc.update_track(
        "s", expected_revision=rev, track_id="lead", changes={"reverb_send": 40}
    ).revision
    rev = svc.set_automation(
        "s",
        expected_revision=rev,
        track_id="lead",
        lane="reverb",
        start_tick=0,
        end_tick=2 * BAR,
        points=[{"tick": BAR, "value": 90}],
    ).revision
    # duplicating bar 2 over bar 1 pastes the 90 send; the end of the paste returns to it
    svc.duplicate_bars("s", expected_revision=rev, start_tick=BAR, end_tick=2 * BAR, to_tick=0)
    lane = svc.get_project("s").score.track("lead").automation.reverb
    assert lane[0].tick == 0 and lane[0].value == 90


def test_sampled_tracks_refuse_sends(svc: CompositionService) -> None:
    svc.samplers = Registry()
    rev = _song(svc)
    rev = svc.update_track(
        "s", expected_revision=rev, track_id="lead", changes={"sampler": BINDING}
    ).revision
    with pytest.raises(InvalidOperation, match="reverb_send"):
        svc.update_track("s", expected_revision=rev, track_id="lead", changes={"reverb_send": 30})
    with pytest.raises(InvalidOperation, match="brightness"):
        svc.set_automation(
            "s",
            expected_revision=rev,
            track_id="lead",
            lane="brightness",
            start_tick=0,
            end_tick=BAR,
            points=[{"tick": 0, "value": 10}],
        )
    # a GM track with a send that then switches to the sampler gets a warning
    rev = svc.update_track(
        "s", expected_revision=rev, track_id="lead", changes={"sampler": None}
    ).revision
    rev = svc.update_track(
        "s", expected_revision=rev, track_id="lead", changes={"chorus_send": 30}
    ).revision
    svc.update_track("s", expected_revision=rev, track_id="lead", changes={"sampler": BINDING})
    codes = {i.code for i in validate_score(svc.get_project("s").score).issues}
    assert "SENDS_IGNORED_BY_SAMPLER" in codes


def _render(ctx: AppContext) -> np.ndarray:
    result = ctx.renderer.render(ctx.service.get_project("s").score)
    with wave.open(io.BytesIO(result.path.read_bytes())) as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(float)
    return pcm[::2]


def _treble(pcm: np.ndarray) -> float:
    """Share of the note's energy above 2 kHz."""
    power = np.abs(np.fft.rfft(pcm[: 48_000 * 2])) ** 2
    freqs = np.fft.rfftfreq(48_000 * 2, 1 / 48_000)
    return float(power[freqs > 2000].sum() / power.sum())


@pytest.mark.skipif(not HAS_AUDIO, reason="fluidsynth and FluidR3 required")
def test_the_synth_obeys_brightness_and_reverb(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    rev = _song(ctx.service)
    dry = _render(ctx)
    rev = ctx.service.update_track(
        "s", expected_revision=rev, track_id="lead", changes={"brightness": 10}
    ).revision
    dark = _render(ctx)
    assert _treble(dark) < 0.5 * _treble(dry)
    rev = ctx.service.update_track(
        "s", expected_revision=rev, track_id="lead", changes={"brightness": 64, "reverb_send": 127}
    ).revision
    wet = _render(ctx)
    # after the note ends (bar 2, 2 s in) the reverb tail is louder
    after = slice(int(2.1 * 48_000), int(2.6 * 48_000))
    assert np.sqrt((wet[after] ** 2).mean()) > 1.5 * np.sqrt((dry[after] ** 2).mean())


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_update_track_and_lane(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    rev = _song(ctx.service)

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            r = await _call(
                client,
                "update_track",
                project_id="s",
                expected_revision=rev,
                track_id="lead",
                reverb_send=45,
                brightness=80,
            )
            await _call(
                client,
                "set_automation",
                project_id="s",
                expected_revision=r["revision"],
                track_id="lead",
                lane="chorus",
                start_bar=1,
                end_bar=2,
                points=[{"tick": 0, "value": 0}, {"tick": 2 * BAR - 1, "value": 100}],
                interpolate=True,
            )

    asyncio.run(scenario())
    track = ctx.service.get_project("s").score.track("lead")
    assert (track.reverb_send, track.brightness) == (45, 80)
    assert track.automation.chorus[-1].value == 100 and len(track.automation.chorus) > 10
