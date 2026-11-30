from __future__ import annotations

import asyncio
import io
import json
import shutil
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from mcp import Client
from pydantic import ValidationError
from starlette.testclient import TestClient

from midimcp.config import Settings
from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.server import build_app
from midimcp.sfx.engine import SAMPLE_RATE, analyse, render_patch, spectral_filter
from midimcp.sfx.model import CutoffPoint, Filter, SfxPatch
from midimcp.sfx.service import SfxService
from midimcp.sfx.store import SfxStore
from midimcp.sfx.templates import TEMPLATES, get_sfx_template
from midimcp.store.errors import RevisionConflict

TOKEN = "sfx-test-token-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def patch_from(template_id: str, controls: dict | None = None, seed: int = 1) -> SfxPatch:
    template = get_sfx_template(template_id)
    recipe = template.build(template.resolve_controls(controls))
    return SfxPatch(
        sfx_id="t",
        title=template.name,
        style=template.style,
        layers=recipe.layers,
        effects=recipe.effects,
        tail=recipe.tail,
        seed=seed,
    )


@pytest.fixture
def service(tmp_path: Path) -> SfxService:
    return SfxService(SfxStore(tmp_path))


# --------------------------------------------------------------------- engine


def test_render_is_deterministic_and_seeded() -> None:
    a = render_patch(patch_from("realistic-fireball"))
    b = render_patch(patch_from("realistic-fireball"))
    c = render_patch(patch_from("realistic-fireball", seed=2))
    assert a.pcm_sha256() == b.pcm_sha256()
    assert a.pcm_sha256() != c.pcm_sha256()


def test_wav_is_48k_stereo_16_bit() -> None:
    data = render_patch(patch_from("retro-coin")).wav_bytes()
    with wave.open(io.BytesIO(data)) as reader:
        assert (reader.getframerate(), reader.getnchannels(), reader.getsampwidth()) == (
            48_000,
            2,
            2,
        )
        assert reader.getnframes() > 0


def _band_db(signal: np.ndarray, lo: float, hi: float) -> float:
    spec = np.abs(np.fft.rfft(signal)) ** 2
    f = np.fft.rfftfreq(len(signal), 1 / SAMPLE_RATE)
    return float(10 * np.log10(spec[(f >= lo) & (f < hi)].mean()))


def test_spectral_filter_cuts_and_sweeps() -> None:
    noise = np.random.default_rng(3).standard_normal(SAMPLE_RATE)
    low = spectral_filter(noise, Filter(type="lowpass", cutoff=[CutoffPoint(time=0, hz=1000)]))
    assert _band_db(low, 4000, 8000) < _band_db(low, 100, 500) - 20
    high = spectral_filter(noise, Filter(type="highpass", cutoff=[CutoffPoint(time=0, hz=1000)]))
    assert _band_db(high, 100, 500) < _band_db(high, 4000, 8000) - 10
    sweep = spectral_filter(
        noise,
        Filter(type="lowpass", cutoff=[CutoffPoint(time=0, hz=300), CutoffPoint(time=1, hz=8000)]),
    )
    first, last = sweep[: SAMPLE_RATE // 4], sweep[-SAMPLE_RATE // 4 :]
    assert _band_db(last, 3000, 6000) > _band_db(first, 3000, 6000) + 20


def test_patch_rejects_duplicate_layers_and_overlong_sounds() -> None:
    layer = {"id": "a", "source": "sine"}
    with pytest.raises(ValidationError, match="unique"):
        SfxPatch.model_validate(
            {"sfxId": "x", "title": "x", "style": "retro", "layers": [layer, layer]}
        )
    with pytest.raises(ValidationError, match="limit"):
        SfxPatch.model_validate(
            {
                "sfxId": "x",
                "title": "x",
                "style": "retro",
                "layers": [{**layer, "start": 8, "envelope": {"decay": 5}}],
            }
        )


# ------------------------------------------------------------------ templates


def test_both_styles_have_a_full_set_of_templates() -> None:
    retro = [t for t in TEMPLATES.values() if t.style == "retro"]
    real = [t for t in TEMPLATES.values() if t.style == "realistic"]
    assert len(retro) >= 8 and len(real) >= 8
    for name in ("fireball", "sword-clank", "explosion"):
        assert f"retro-{name}" in TEMPLATES and f"realistic-{name}" in TEMPLATES


@pytest.mark.parametrize("template_id", sorted(TEMPLATES))
@pytest.mark.parametrize("corner", ["min", "default", "max"])
def test_every_template_renders_cleanly_across_its_controls(template_id: str, corner: str) -> None:
    template = TEMPLATES[template_id]
    controls = {
        c.name: {"min": c.minimum, "default": c.default, "max": c.maximum}[corner]
        for c in template.controls
    }
    rendered = render_patch(patch_from(template_id, controls))
    report = analyse(rendered)
    assert report["clippedSamples"] == 0
    assert -1.5 < report["peakDbfs"] <= -0.9  # normalised to -1 dBFS
    assert report["rmsDbfs"] > -40
    assert 0.03 < report["durationSeconds"] < 6


def test_retro_templates_sound_like_chips() -> None:
    for template in TEMPLATES.values():
        if template.style != "retro":
            continue
        recipe = template.build(template.resolve_controls({}))
        chip = {"square", "pulse", "triangle", "saw"}
        assert all(
            layer.source in chip or (layer.source == "noise" and layer.noise_color == "chip")
            for layer in recipe.layers
        ), template.id
        assert recipe.effects.reverb is None, template.id


def test_controls_are_clamped_and_unknown_ones_refused() -> None:
    template = get_sfx_template("realistic-fireball")
    assert template.resolve_controls({"size": 5})["size"] == 1.0
    with pytest.raises(ValueError, match="no control"):
        template.resolve_controls({"volume": 1})


def test_bigger_controls_change_the_sound_the_right_way() -> None:
    small = analyse(render_patch(patch_from("realistic-explosion", {"size": 0})))
    big = analyse(render_patch(patch_from("realistic-explosion", {"size": 1})))
    assert big["durationSeconds"] > small["durationSeconds"]
    dark = analyse(render_patch(patch_from("realistic-sword-clank", {"material": 0})))
    bright = analyse(render_patch(patch_from("realistic-sword-clank", {"material": 1})))
    assert bright["spectralCentroidHz"] > dark["spectralCentroidHz"]


# -------------------------------------------------------------------- service


def test_service_revisions_and_conflicts(service: SfxService) -> None:
    snap = service.create("Big Fireball", template_id="realistic-fireball", controls={"size": 0.8})
    assert (snap.patch.sfx_id, snap.revision, snap.patch.style) == ("big-fireball", 1, "realistic")
    second = service.update("big-fireball", 1, controls={"heat": 0.9})
    assert second.revision == 2
    assert second.patch.controls == {"size": 0.8, "heat": 0.9}
    with pytest.raises(RevisionConflict):
        service.update("big-fireball", 1, gain_db=-3)
    assert service.get("big-fireball", 1).patch.controls["heat"] == 0.5
    assert [r["revision"] for r in service.store.list_revisions("big-fireball")] == [2, 1]
    again = service.create("Big Fireball", template_id="retro-fireball")
    assert again.patch.sfx_id == "big-fireball-2"


def test_layer_edits_add_change_and_remove(service: SfxService) -> None:
    service.create("Clank", template_id="realistic-sword-clank")
    snap = service.update_layer("clank", 1, "partial-1", changes={"envelope": {"decay": 0.9}})
    assert snap.patch.layer("partial-1").envelope.decay == 0.9
    assert snap.patch.layer("partial-1").envelope.attack == pytest.approx(0.0008)
    snap = service.update_layer(
        "clank", 2, "sparkle", changes={"source": "sine", "frequency": 5000}
    )
    assert snap.patch.layer("sparkle") is not None
    snap = service.update_layer("clank", 3, "sparkle", remove=True)
    assert snap.patch.layer("sparkle") is None
    with pytest.raises(ValueError, match="no layer"):
        service.update_layer("clank", 4, "ghost", changes={"frequency": 3})


def test_custom_sound_needs_style(service: SfxService) -> None:
    with pytest.raises(ValueError, match="style"):
        service.create("Beep", layers=[{"id": "a", "source": "sine"}])
    snap = service.create("Beep", style="retro", layers=[{"id": "a", "source": "square"}])
    assert snap.patch.template_id is None


def test_render_cache_and_variations(service: SfxService) -> None:
    service.create("Clank", template_id="retro-sword-clank")
    first = service.render("clank")
    assert first == service.render("clank")
    assert first["analysis"]["pcmSha256"]
    pack = service.variations("clank", 4, amount=0.6, seed=7)
    hashes = {v["analysis"]["pcmSha256"] for v in pack["variations"]}
    assert len(hashes) == 4
    assert pack == service.variations("clank", 4, amount=0.6, seed=7)
    assert service.get("clank").revision == 1  # variations never change the saved sound
    assert service.export_file("clank", pack["variations"][0]["file"]) is not None
    assert service.export_file("clank", "../escape.wav") is None


# ------------------------------------------------------------------------ MCP


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_sound_effect_workflow(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            listed = await _call(client, "list_sfx_templates", style="retro")
            assert listed["templates"] and all(t["style"] == "retro" for t in listed["templates"])
            made = await _call(
                client,
                "create_sfx",
                title="Hero Sword Clank",
                template_id="realistic-sword-clank",
                controls={"material": 1.0},
            )
            sid = made["sfxId"]
            rendered = await _call(client, "render_sfx", sfx_id=sid)
            assert rendered["analysis"]["peakDbfs"] <= -0.9
            assert rendered["downloadPath"].startswith("/api/sfx-renders/")
            changed = await _call(
                client, "update_sfx", sfx_id=sid, expected_revision=1, controls={"ring": 1}
            )
            assert changed["revision"] == 2
            stale = await client.call_tool(
                "update_sfx", {"sfx_id": sid, "expected_revision": 1, "gain_db": -2}
            )
            assert stale.is_error
            text = stale.content[0].text
            assert json.loads(text[text.index("{") :])["code"] == "REVISION_CONFLICT"
            pack = await _call(client, "make_sfx_variations", sfx_id=sid, count=3)
            assert len(pack["variations"]) == 3
            exported = await _call(client, "export_sfx", sfx_id=sid)
            assert exported["file"] == f"{sid}-r2.wav"

    asyncio.run(scenario())


# ------------------------------------------------------------------------ web


def test_web_api_sound_effects(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    settings = Settings(data_dir=tmp_path / "data", token=TOKEN, host="127.0.0.1")
    with TestClient(build_app(settings, ctx), base_url="http://nas.local:8765") as client:
        templates = client.get("/api/sfx-templates?style=realistic", headers=AUTH).json()
        assert {t["style"] for t in templates["templates"]} == {"realistic"}
        made = client.post(
            "/api/sfx", headers=AUTH, json={"title": "Coin", "templateId": "retro-coin"}
        ).json()
        assert made["sfxId"] == "coin"
        assert client.get("/api/sfx", headers=AUTH).json()["sfx"][0]["sfxId"] == "coin"
        render = client.post("/api/sfx/coin/render", headers=AUTH, json={}).json()
        audio = client.get(render["downloadPath"], headers=AUTH)
        assert audio.status_code == 200 and audio.content[:4] == b"RIFF"
        patched = client.patch(
            "/api/sfx/coin", headers=AUTH, json={"expectedRevision": 1, "controls": {"pitch": 5}}
        )
        assert patched.json()["revision"] == 2
        conflict = client.patch(
            "/api/sfx/coin", headers=AUTH, json={"expectedRevision": 1, "gainDb": -3}
        )
        assert conflict.status_code == 409
        exported = client.post("/api/sfx/coin/exports", headers=AUTH, json={"format": "wav"})
        download = client.get(exported.json()["downloadPath"], headers=AUTH)
        assert download.status_code == 200
        assert client.get("/api/sfx/missing", headers=AUTH).status_code == 404
        assert client.get("/api/sfx", headers={}).status_code == 401


@pytest.mark.skipif(shutil.which("lame") is None, reason="LAME not installed")
def test_mp3_export(service: SfxService) -> None:
    service.create("Zap", template_id="retro-laser")
    assert service.export("zap", "mp3")["file"] == "zap-r1.mp3"
