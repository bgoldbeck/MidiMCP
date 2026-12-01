"""Sound effect service: the only code that creates or changes sound effects.

MCP and the web API are adapters over this class, as with songs. Every change
takes ``expectedRevision`` and writes a new immutable revision.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from midimcp.encode import DEFAULT_MP3_BITRATE, encode_mp3
from midimcp.service.composition import slugify
from midimcp.sfx.engine import ENGINE_VERSION, analyse, render_patch
from midimcp.sfx.model import STYLES, Effects, Layer, SfxPatch
from midimcp.sfx.store import SfxSnapshot, SfxStore
from midimcp.sfx.templates import get_sfx_template
from midimcp.store.files import atomic_write, canonical_json_bytes

MAX_VARIATIONS = 12
_SAFE_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")


def _deep_merge(base: dict, changes: dict) -> dict:
    out = dict(base)
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


class SfxService:
    def __init__(
        self,
        store: SfxStore,
        *,
        on_change: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.store = store
        self._on_change = on_change

    # ------------------------------------------------------------ helpers

    def _publish(self, snap: SfxSnapshot) -> None:
        if self._on_change is not None:
            self._on_change(
                {
                    "type": "sfx.updated",
                    "sfxId": snap.patch.sfx_id,
                    "revision": snap.revision,
                    "title": snap.patch.title,
                    "author": snap.info.author,
                    "summary": snap.info.summary,
                }
            )

    def _free_id(self, base: str) -> str:
        candidate, n = base, 2
        while self.store.exists(candidate):
            suffix = f"-{n}"
            candidate = base[: 64 - len(suffix)] + suffix
            n += 1
        return candidate

    @staticmethod
    def view(snap: SfxSnapshot) -> dict[str, Any]:
        patch = snap.patch
        return {
            "sfxId": patch.sfx_id,
            "revision": snap.revision,
            "title": patch.title,
            "style": patch.style,
            "category": patch.category,
            "templateId": patch.template_id,
            "durationSeconds": round(patch.duration, 4),
            "lastChange": snap.info.to_dict(),
            "patch": patch.to_json_dict(),
        }

    # ------------------------------------------------------------ reads

    def get(self, sfx_id: str, revision: int | None = None) -> SfxSnapshot:
        return self.store.load(sfx_id, revision)

    def list(self, style: str | None = None, search: str | None = None) -> list[dict[str, Any]]:
        words = [w for w in (search or "").lower().split() if w]
        found = []
        for snap in self.store.list():
            p = snap.patch
            if style and p.style != style:
                continue
            text = " ".join([p.title, p.sfx_id, p.category, p.template_id or "", *p.tags]).lower()
            if any(w not in text for w in words):
                continue
            found.append(
                {
                    "sfxId": p.sfx_id,
                    "title": p.title,
                    "style": p.style,
                    "category": p.category,
                    "templateId": p.template_id,
                    "revision": snap.revision,
                    "durationSeconds": round(p.duration, 4),
                    "updatedAt": snap.info.created_at,
                }
            )
        return found

    # ------------------------------------------------------------ writes

    def create(
        self,
        title: str,
        *,
        template_id: str | None = None,
        controls: dict[str, float] | None = None,
        style: str | None = None,
        category: str | None = None,
        layers: list[dict] | None = None,
        effects: dict | None = None,
        seed: int = 1,
        gain_db: float = 0.0,
        tail: float | None = None,
        tags: list[str] | None = None,
        author: str = "agent",
    ) -> SfxSnapshot:
        sfx_id = self._free_id(slugify(title) if slugify(title) != "song" else "sfx")
        if template_id is not None:
            if layers is not None or effects is not None:
                raise ValueError(
                    "give template_id (with controls) or layers/effects, not both; "
                    "create from the template, then change layers with update_sfx_layer"
                )
            template = get_sfx_template(template_id)
            values = template.resolve_controls(controls)
            recipe = template.build(values)
            patch = SfxPatch(
                sfx_id=sfx_id,
                title=title,
                style=template.style,
                category=category or template.category,
                template_id=template.id,
                controls=values,
                seed=seed,
                gain_db=gain_db,
                tail=recipe.tail if tail is None else tail,
                layers=recipe.layers,
                effects=recipe.effects,
                tags=list(tags or template.tags),
            )
            summary = f"Created from template {template.id}"
        else:
            if not layers:
                raise ValueError("give template_id, or layers (and style) for a custom sound")
            if style not in STYLES:
                raise ValueError("a custom sound needs style 'retro' or 'realistic'")
            if controls:
                raise ValueError("controls belong to templates; a custom sound has none")
            patch = SfxPatch.model_validate(
                {
                    "sfxId": sfx_id,
                    "title": title,
                    "style": style,
                    "category": category or "",
                    "seed": seed,
                    "gainDb": gain_db,
                    "tail": tail or 0.0,
                    "layers": layers,
                    "effects": effects or {},
                    "tags": tags or [],
                }
            )
            summary = f"Created custom sound with {len(patch.layers)} layer(s)"
        snap = self.store.create(patch, author=author, summary=summary)
        self._publish(snap)
        return snap

    def _commit(self, patch: SfxPatch, expected: int, author: str, summary: str) -> SfxSnapshot:
        snap = self.store.commit(patch, expected_revision=expected, author=author, summary=summary)
        self._publish(snap)
        return snap

    def update(
        self,
        sfx_id: str,
        expected_revision: int,
        *,
        title: str | None = None,
        controls: dict[str, float] | None = None,
        seed: int | None = None,
        gain_db: float | None = None,
        tail: float | None = None,
        layers: list[dict] | None = None,
        effects: dict | None = None,
        tags: list[str] | None = None,
        author: str = "agent",
    ) -> SfxSnapshot:
        head = self.store.load(sfx_id)
        data = head.patch.to_json_dict()
        changed: list[str] = []
        if controls is not None:
            if layers is not None or effects is not None:
                raise ValueError("change controls or layers/effects in one call, not both")
            if head.patch.template_id is None:
                raise ValueError("this sound has no template, so it has no controls")
            template = get_sfx_template(head.patch.template_id)
            values = template.resolve_controls({**head.patch.controls, **controls})
            recipe = template.build(values)
            data["controls"] = values
            data["layers"] = [layer.to_json_dict() for layer in recipe.layers]
            data["effects"] = recipe.effects.to_json_dict()
            if tail is None:
                data["tail"] = recipe.tail
            changed.append("controls " + ", ".join(f"{k}={v:g}" for k, v in controls.items()))
        if layers is not None:
            data["layers"] = layers
            changed.append(f"layers ({len(layers)})")
        if effects is not None:
            data["effects"] = _deep_merge(data["effects"], effects)
            changed.append("effects")
        for key, value, label in (
            ("title", title, "title"),
            ("seed", seed, "seed"),
            ("gainDb", gain_db, "gain"),
            ("tail", tail, "tail"),
            ("tags", tags, "tags"),
        ):
            if value is not None:
                data[key] = value
                changed.append(label)
        if not changed:
            raise ValueError("nothing to change")
        patch = SfxPatch.model_validate(data)
        return self._commit(patch, expected_revision, author, "Changed " + "; ".join(changed))

    def update_layer(
        self,
        sfx_id: str,
        expected_revision: int,
        layer_id: str,
        *,
        changes: dict | None = None,
        remove: bool = False,
        author: str = "agent",
    ) -> SfxSnapshot:
        head = self.store.load(sfx_id)
        data = head.patch.to_json_dict()
        layers = data["layers"]
        index = next((i for i, layer in enumerate(layers) if layer["id"] == layer_id), None)
        if remove:
            if index is None:
                raise ValueError(f"no layer {layer_id!r}")
            if len(layers) == 1:
                raise ValueError("a sound needs at least one layer")
            del layers[index]
            summary = f"Removed layer {layer_id}"
        elif index is None:
            if not changes or "source" not in changes:
                raise ValueError(f"no layer {layer_id!r}; to add one, give changes with a source")
            layers.append({**changes, "id": layer_id})
            summary = f"Added layer {layer_id}"
        else:
            if not changes:
                raise ValueError("give changes or remove=true")
            layers[index] = _deep_merge(layers[index], {**changes, "id": layer_id})
            summary = f"Changed layer {layer_id}: " + ", ".join(sorted(changes))
        patch = SfxPatch.model_validate(data)
        return self._commit(patch, expected_revision, author, summary)

    # ------------------------------------------------------------ audio

    @staticmethod
    def render_key(patch: SfxPatch) -> str:
        content = patch.to_json_dict()
        for key in ("revision", "title", "tags", "sfxId"):
            content.pop(key, None)
        digest = hashlib.sha256(canonical_json_bytes({"engine": ENGINE_VERSION, "patch": content}))
        return digest.hexdigest()[:32]

    def render(self, sfx_id: str, revision: int | None = None) -> dict[str, Any]:
        snap = self.store.load(sfx_id, revision)
        return self._render_patch(snap.patch) | {"sfxId": sfx_id, "revision": snap.revision}

    def _render_patch(self, patch: SfxPatch) -> dict[str, Any]:
        key = self.render_key(patch)
        wav = self.store.render_dir / f"{key}.wav"
        meta = self.store.render_dir / f"{key}.json"
        if wav.is_file() and meta.is_file():
            analysis = json.loads(meta.read_text())
        else:
            rendered = render_patch(patch)
            analysis = analyse(rendered) | {"pcmSha256": rendered.pcm_sha256()}
            atomic_write(wav, rendered.wav_bytes())
            atomic_write(meta, json.dumps(analysis).encode())
        return {
            "file": wav.name,
            "downloadPath": f"/api/sfx-renders/{wav.name}",
            "analysis": analysis,
        }

    def clip_audio(self, sfx_id: str, revision: int) -> tuple[str, Path]:
        """(render key, cached 48 kHz WAV) of one pinned revision, for songs that place it."""
        snap = self.store.load(sfx_id, revision)
        rendered = self._render_patch(snap.patch)
        return self.render_key(snap.patch), self.store.render_dir / rendered["file"]

    def render_file(self, name: str) -> Path | None:
        if not _SAFE_FILE.match(name) or not name.endswith(".wav"):
            return None
        path = self.store.render_dir / name
        return path if path.is_file() else None

    def export_file(self, sfx_id: str, name: str) -> Path | None:
        if not _SAFE_FILE.match(name) or not self.store.exists(sfx_id):
            return None
        path = self.store.exports_dir(sfx_id) / name
        return path if path.is_file() else None

    def _export_one(
        self, patch: SfxPatch, name: str, fmt: str, bitrate: int, title: str
    ) -> dict[str, Any]:
        rendered = self._render_patch(patch)
        source = self.store.render_dir / rendered["file"]
        directory = self.store.exports_dir(patch.sfx_id)
        if fmt == "wav":
            target = directory / f"{name}.wav"
            atomic_write(target, source.read_bytes())
        elif fmt == "mp3":
            target = encode_mp3(source, directory / f"{name}.mp3", bitrate=bitrate, title=title)
        else:
            raise ValueError("format must be wav or mp3")
        return {
            "file": target.name,
            "bytes": target.stat().st_size,
            "downloadPath": f"/api/sfx/{patch.sfx_id}/exports/{target.name}",
            "analysis": rendered["analysis"],
        }

    def export(
        self,
        sfx_id: str,
        fmt: str,
        *,
        revision: int | None = None,
        bitrate: int = DEFAULT_MP3_BITRATE,
    ) -> dict[str, Any]:
        snap = self.store.load(sfx_id, revision)
        name = f"{sfx_id}-r{snap.revision}"
        return {
            "sfxId": sfx_id,
            "revision": snap.revision,
            **self._export_one(snap.patch, name, fmt, bitrate, snap.patch.title),
        }

    @staticmethod
    def variation_patch(patch: SfxPatch, index: int, amount: float, seed: int) -> SfxPatch:
        """A seeded near-copy: new noise, small pitch, level, timing and tone differences."""
        rng = np.random.default_rng([seed, index])
        data = patch.to_json_dict()
        data["seed"] = int(rng.integers(0, 2**31 - 1))
        for layer in data["layers"]:
            shift = float(rng.uniform(-1, 1)) * amount * 1.2  # semitones
            layer["frequency"] = float(np.clip(layer["frequency"] * 2 ** (shift / 12), 1, 22_000))
            layer["gainDb"] = float(
                np.clip(layer["gainDb"] + rng.uniform(-1, 1) * amount * 2.0, -60, 12)
            )
            if layer["start"] > 0:
                layer["start"] = max(0.0, layer["start"] + rng.uniform(-1, 1) * amount * 0.01)
            stretch = 1 + rng.uniform(-1, 1) * amount * 0.15
            layer["envelope"]["decay"] = float(min(10.0, layer["envelope"]["decay"] * stretch))
            if layer.get("filter"):
                tone = 2 ** (rng.uniform(-1, 1) * amount * 0.4)
                for point in layer["filter"]["cutoff"]:
                    point["hz"] = float(np.clip(point["hz"] * tone, 1, 22_000))
        return SfxPatch.model_validate(data)

    def variations(
        self,
        sfx_id: str,
        count: int,
        *,
        amount: float = 0.5,
        seed: int = 1,
        revision: int | None = None,
        fmt: str = "wav",
        bitrate: int = DEFAULT_MP3_BITRATE,
    ) -> dict[str, Any]:
        if not 1 <= count <= MAX_VARIATIONS:
            raise ValueError(f"count must be 1-{MAX_VARIATIONS}")
        if not 0.0 <= amount <= 1.0:
            raise ValueError("amount must be 0-1")
        snap = self.store.load(sfx_id, revision)
        files = []
        for i in range(1, count + 1):
            variant = self.variation_patch(snap.patch, i, amount, seed)
            name = f"{sfx_id}-r{snap.revision}-var{i:02d}"
            entry = self._export_one(variant, name, fmt, bitrate, f"{snap.patch.title} {i}")
            files.append({"index": i, "variantSeed": variant.seed, **entry})
        return {
            "sfxId": sfx_id,
            "revision": snap.revision,
            "amount": amount,
            "seed": seed,
            "variations": files,
        }


def effects_schema() -> dict:
    return Effects.model_json_schema(by_alias=True)


def layer_schema() -> dict:
    return Layer.model_json_schema(by_alias=True)
