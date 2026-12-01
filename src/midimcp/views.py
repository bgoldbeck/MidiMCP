"""Shared read models and file operations for the MCP tools and the web API."""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from midimcp.encode import DEFAULT_MP3_BITRATE, MP3_BITRATES, encode_mp3
from midimcp.midi import export_midi_bytes
from midimcp.model.score import Score
from midimcp.music.timing import map_seconds, tempo_us_to_bpm, ticks_per_bar
from midimcp.sampler import SamplerError
from midimcp.soundbanks import sound_profile_issues
from midimcp.validation import Issue, Severity, validate_score

if TYPE_CHECKING:
    from midimcp.context import AppContext

EXPORT_FORMATS = ("midi", "wav", "mp3", "json", "stems")
_EXPORT_NAME = re.compile(r"[^a-z0-9-]+")
_MEDIA_TYPES = {
    ".mid": "audio/midi",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".json": "application/json",
    ".zip": "application/zip",
}


def timing(score: Score) -> dict[str, Any]:
    t = score.timeline
    per_bar = ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)
    return {
        "ppq": t.ppq,
        "ticksPerBar": per_bar,
        "bars": t.total_ticks / per_bar,
        "totalTicks": t.total_ticks,
        "tempoUsPerQuarter": t.tempo_us_per_quarter,
        "quarterNoteBpm": round(tempo_us_to_bpm(t.tempo_us_per_quarter), 3),
        "meter": f"{t.meter.numerator}/{t.meter.denominator}",
        "durationSeconds": round(map_seconds(t.total_ticks, t.ppq, t.tempo_map()), 3),
        "tempoMap": [
            {
                "tick": tick,
                "tempoUsPerQuarter": tempo,
                "quarterNoteBpm": round(tempo_us_to_bpm(tempo), 3),
            }
            for tick, tempo in t.tempo_map()
        ],
    }


def source_issues(ctx: AppContext, score: Score) -> list[Issue]:
    """Check assets needed by the audible notes, retaining GM only as MIDI fallback."""
    audible = [track for track in score.tracks if score.audible(track) and track.notes]
    gm = [track for track in audible if track.sampler is None]
    issues = (
        sound_profile_issues(score.model_copy(update={"tracks": gm}), ctx.registry) if gm else []
    )
    for track in audible:
        if track.sampler is None:
            continue
        try:
            ctx.samplers.require(track.sampler.patch_id, track.sampler.patch_sha256)
        except SamplerError as exc:
            issues.append(Issue(exc.code, Severity.ERROR, str(exc), track_id=track.id))
    return issues


def project_view(ctx: AppContext, project_id: str, revision: int | None = None) -> dict[str, Any]:
    """Everything the UI needs to show one project."""
    snap = (
        ctx.store.load_revision(project_id, revision)
        if revision is not None
        else ctx.store.load(project_id)
    )
    report = validate_score(snap.score, snap.brief)
    report.issues += source_issues(ctx, snap.score)
    return {
        "projectId": project_id,
        "revision": snap.revision,
        "timing": timing(snap.score),
        "score": snap.score.to_json_dict(),
        "brief": snap.brief.to_json_dict(),
        "validation": report.to_dict(),
        "lastChange": snap.info.to_dict(),
        "trackDefaults": ctx.service.track_defaults(project_id) if revision is None else {},
    }


def export_project(
    ctx: AppContext,
    project_id: str,
    fmt: str,
    *,
    revision: int | None = None,
    speed: float = 1.0,
    bitrate: int = DEFAULT_MP3_BITRATE,
) -> dict[str, Any]:
    """Write an export into the project's exports folder and describe it."""
    if fmt not in EXPORT_FORMATS:
        raise ValueError(f"format must be one of {', '.join(EXPORT_FORMATS)}")
    snap = (
        ctx.store.load_revision(project_id, revision)
        if revision is not None
        else ctx.store.load(project_id)
    )
    base = _EXPORT_NAME.sub("-", snap.score.metadata.title.lower()).strip("-") or "song"
    stem = f"{base[:60]}-r{snap.revision}"
    exports = ctx.store.project_dir(project_id) / "exports"
    exports.mkdir(exist_ok=True)
    if fmt == "midi":
        path = exports / f"{stem}.mid"
        path.write_bytes(export_midi_bytes(snap.score))
    elif fmt == "stems":
        path, stems = _export_stems(ctx, snap.score, exports / f"{stem}-stems.zip", speed=speed)
        entry = export_entry(project_id, path, revision=snap.revision, fmt=fmt)
        entry["stems"] = stems
        clipped = sum(s["clippedSamples"] for s in stems)
        entry["clippedSamples"] = clipped
        if clipped:
            entry["warnings"] = [
                {
                    "code": "AUDIO_CLIPPING",
                    "message": f"{clipped} PCM samples clipped across the stems. Lower track "
                    "gains and export again.",
                }
            ]
        return entry
    elif fmt == "json":
        path = exports / f"{stem}.json"
        payload = {"score": snap.score.to_json_dict(), "brief": snap.brief.to_json_dict()}
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    else:
        if fmt == "mp3" and bitrate not in MP3_BITRATES:
            raise ValueError(f"bitrate must be one of {', '.join(map(str, MP3_BITRATES))}")
        result = ctx.renderer.render(snap.score, speed=speed)
        suffix = "" if speed == 1.0 else f"-x{speed:g}"
        if fmt == "wav":
            path = exports / f"{stem}{suffix}.wav"
            path.write_bytes(result.path.read_bytes())
        else:
            path = encode_mp3(
                result.path,
                exports / f"{stem}{suffix}-{bitrate}k.mp3",
                bitrate=bitrate,
                title=snap.score.metadata.title,
                comment=f"revision {snap.revision}",
            )
    entry = export_entry(project_id, path, revision=snap.revision, fmt=fmt)
    if fmt in {"wav", "mp3"}:
        entry["clippedSamples"] = result.clipped_samples
        if result.clipped_samples > 0:
            entry["warnings"] = [
                {
                    "code": "AUDIO_CLIPPING",
                    "message": (
                        f"{result.clipped_samples} PCM samples clipped during audio rendering. "
                        "Lower track gains and export again."
                    ),
                }
            ]
    if fmt == "midi":
        warnings = []
        if any(track.sampler for track in snap.score.tracks):
            warnings.append(
                {
                    "code": "SAMPLER_GM_FALLBACK",
                    "message": (
                        "MIDI uses each track's General MIDI instrument fallback; "
                        "sampled sound is retained in WAV/MP3 exports."
                    ),
                }
            )
        if snap.score.buses or any(track.effects for track in snap.score.tracks):
            warnings.append(
                {
                    "code": "EFFECTS_AUDIO_ONLY",
                    "message": "Effect chains and buses are audio only; MIDI export stays dry.",
                }
            )
        if warnings:
            entry["warnings"] = warnings
    return entry


def _export_stems(
    ctx: AppContext, score: Score, path: Path, *, speed: float = 1.0
) -> tuple[Path, list[dict[str, Any]]]:
    """One WAV per unmuted track with notes, zipped. Each stem is the full song length
    with the track alone (same render settings, so the stems add up to the mix)."""
    tracks = [t for t in score.tracks if t.notes and not t.mute]
    if not tracks:
        raise ValueError("nothing to export: no unmuted track has notes")
    stems = []
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for index, track in enumerate(tracks, start=1):
            alone = score.model_copy(
                update={
                    "tracks": [
                        t.model_copy(update={"solo": t.id == track.id}) for t in score.tracks
                    ]
                }
            )
            result = ctx.renderer.render(alone, speed=speed)
            slug = _EXPORT_NAME.sub("-", track.name.lower()).strip("-") or track.id
            name = f"{index:02d}-{slug[:40]}.wav"
            info = zipfile.ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))  # reproducible zip
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, result.path.read_bytes())
            stems.append(
                {
                    "file": name,
                    "trackId": track.id,
                    "trackName": track.name,
                    "clippedSamples": result.clipped_samples,
                }
            )
    return path, stems


def export_entry(
    project_id: str, path, *, revision: int | None = None, fmt: str | None = None
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "projectId": project_id,
        "file": path.name,
        "sizeBytes": path.stat().st_size,
        "downloadPath": f"/api/projects/{project_id}/exports/{path.name}",
        "mediaType": media_type(path.name),
    }
    if revision is not None:
        data["revision"] = revision
    if fmt is not None:
        data["format"] = fmt
    return data


def list_exports(ctx: AppContext, project_id: str) -> list[dict[str, Any]]:
    directory = ctx.store.project_dir(project_id) / "exports"
    if not directory.is_dir():
        return []
    files = sorted(
        (p for p in directory.iterdir() if p.is_file() and p.suffix in _MEDIA_TYPES),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return [export_entry(project_id, p) for p in files]


def media_type(name: str) -> str:
    for suffix, media in _MEDIA_TYPES.items():
        if name.endswith(suffix):
            return media
    return "application/octet-stream"
