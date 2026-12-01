from __future__ import annotations

import io
import shutil
import wave
import zipfile
from pathlib import Path

import numpy as np
import pytest

from midimcp.context import AppContext
from midimcp.views import export_project

HAS_AUDIO = (
    shutil.which("fluidsynth") is not None
    and Path("/usr/share/sounds/sf2/FluidR3_GM.sf2").is_file()
)
BAR = 3840


def _ctx(tmp_path: Path) -> AppContext:
    ctx = AppContext(tmp_path / "data")
    s = ctx.service
    s.create_project(
        title="Stem Song", tempo_bpm=120, meter=(4, 4), tonic="C", bars=2, project_id="s"
    )
    rev = 1
    for track_id, instrument, pitch in (
        ("flute", "retro.wooden_flute", 72),
        ("bass", "retro.wooden_flute", 48),
        ("muted", "retro.wooden_flute", 60),
    ):
        rev = s.add_track(
            "s",
            expected_revision=rev,
            instrument_id=instrument,
            name=track_id.title(),
            track_id=track_id,
        ).revision
        rev = s.replace_notes(
            "s",
            expected_revision=rev,
            track_id=track_id,
            start_tick=0,
            end_tick=2 * BAR,
            notes=[{"pitch": pitch, "startTick": 0, "durationTicks": BAR, "velocity": 90}],
        ).revision
    s.update_track("s", expected_revision=rev, track_id="muted", changes={"mute": True})
    return ctx


def _pcm(data: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(data)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.int64)


@pytest.mark.skipif(not HAS_AUDIO, reason="fluidsynth and FluidR3 required")
def test_stems_zip_has_one_wav_per_unmuted_track_that_adds_up_to_the_mix(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    entry = export_project(ctx, "s", "stems")
    assert entry["file"].endswith("-stems.zip") and entry["mediaType"] == "application/zip"
    assert [s["trackId"] for s in entry["stems"]] == ["flute", "bass"]
    path = ctx.export_file("s", entry["file"])
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert names == ["01-flute.wav", "02-bass.wav"]
        flute, bass = (_pcm(archive.read(n)) for n in names)
    mix_entry = export_project(ctx, "s", "wav")
    mix = _pcm(ctx.export_file("s", mix_entry["file"]).read_bytes())
    assert len(flute) == len(bass) == len(mix)
    assert np.abs(flute).max() > 1000 and np.abs(bass).max() > 1000
    # the synth is linear: the stems sum to the mix within rounding
    assert np.abs(flute + bass - mix).max() <= 4
    again = export_project(ctx, "s", "stems")
    assert ctx.export_file("s", again["file"]).read_bytes() == path.read_bytes()


def test_stems_refuse_a_song_with_nothing_to_play(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    ctx.service.create_project(
        title="Empty", tempo_bpm=120, meter=(4, 4), tonic="C", bars=1, project_id="e"
    )
    with pytest.raises(ValueError, match="nothing to export"):
        export_project(ctx, "e", "stems")
