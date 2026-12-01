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
    loudness_lufs: float | None = None,
) -> dict[str, Any]:
    """Write an export into the project's exports folder and describe it.
    ``loudness_lufs`` (WAV and MP3) normalises the mix to that integrated loudness."""
    if fmt not in EXPORT_FORMATS:
        raise ValueError(f"format must be one of {', '.join(EXPORT_FORMATS)}")
    if loudness_lufs is not None:
        if fmt not in {"wav", "mp3"}:
            raise ValueError("a loudness target applies to wav and mp3 exports")
        if not -30.0 <= loudness_lufs <= -5.0:
            raise ValueError("loudness target must be between -30 and -5 LUFS")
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
        loudness = None
        source = result.path
        if loudness_lufs is not None:
            suffix += f"{loudness_lufs:g}lufs"
            source = exports / f".{stem}{suffix}.loud.wav"
            loudness = _to_loudness(
                result.path, loudness_lufs, source, ctx.renderer.profile.sample_rate
            )
        if fmt == "wav":
            path = exports / f"{stem}{suffix}.wav"
            path.write_bytes(source.read_bytes())
        else:
            path = encode_mp3(
                source,
                exports / f"{stem}{suffix}-{bitrate}k.mp3",
                bitrate=bitrate,
                title=snap.score.metadata.title,
                comment=f"revision {snap.revision}",
            )
        if source != result.path:
            source.unlink()
    entry = export_entry(project_id, path, revision=snap.revision, fmt=fmt)
    if fmt in {"wav", "mp3"}:
        entry["clippedSamples"] = result.clipped_samples
        if loudness is not None:
            entry["loudness"] = loudness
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
        if any(track.audio_clips for track in snap.score.tracks):
            warnings.append(
                {
                    "code": "AUDIO_CLIPS_AUDIO_ONLY",
                    "message": "Placed sound effects are audio only; MIDI export leaves them out.",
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


def rendered_snapshot(
    ctx: AppContext,
    project_id: str,
    *,
    start_tick: int | None = None,
    end_tick: int | None = None,
    revision: int | None = None,
) -> dict[str, Any]:
    """``mix_snapshot`` measured from real renders: each audible track alone (soloed, so
    buses and effects apply) and the full mix, over the range without a decay tail."""
    import numpy as np

    from midimcp.loudness import measure, slice_band_energy, stereo_image
    from midimcp.mixmap import BANDS_HZ, find_overlaps
    from midimcp.render import _read_float, tick_to_frame

    snap = (
        ctx.store.load_revision(project_id, revision)
        if revision is not None
        else ctx.store.load(project_id)
    )
    score = snap.score
    t = score.timeline
    lo = 0 if start_tick is None else start_tick
    hi = t.total_ticks if end_tick is None else end_tick
    if not 0 <= lo < hi <= t.total_ticks:
        raise ValueError(f"range must satisfy 0 <= start < end <= {t.total_ticks}")
    rate = ctx.renderer.profile.sample_rate
    bar = ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)
    first = tick_to_frame(lo, score, 1.0, rate)
    bounds = [tick_to_frame(tick, score, 1.0, rate) - first for tick in [*range(lo, hi, t.ppq), hi]]
    mix = ctx.renderer.render(score, start_tick=lo, end_tick=hi, tail=False)
    tracks = [tr for tr in score.tracks if score.audible(tr) and (tr.notes or tr.audio_clips)]
    placement, pockets, energies, pans = [], {}, {}, {}
    for track in tracks:
        alone = score.model_copy(
            update={
                "tracks": [x.model_copy(update={"solo": x.id == track.id}) for x in score.tracks]
            }
        )
        signal = _read_float(
            ctx.renderer.render(alone, start_tick=lo, end_tick=hi, tail=False).path
        )
        measured = measure(signal, rate)
        pan, width = stereo_image(signal)
        pans[track.id] = pan
        energies[track.id] = slice_band_energy(signal, bounds, rate)
        heard = [n.pitch for n in track.notes if n.start_tick < hi and n.end_tick > lo]
        active = np.count_nonzero(energies[track.id].sum(axis=1) > 1e-9)
        placement.append(
            {
                "trackId": track.id,
                "name": track.name,
                "role": track.role,
                "pan": pan,
                "lufs": measured["integratedLufs"],
                "truePeakDbtp": measured["truePeakDbtp"],
                "height": None
                if track.is_percussion or not heard
                else round(sum(heard) / len(heard), 1),
                "width": width,
                "activity": round(float(active) / max(1, len(bounds) - 1), 2),
            }
        )
        pockets[track.id] = measured["bandsDb"]
    overlaps = find_overlaps(tracks, energies, lo, t.ppq, bar, pans=pans)
    master = measure(_read_float(mix.path), rate)
    return {
        "projectId": project_id,
        "revision": snap.revision,
        "mode": "rendered",
        "range": {"startTick": lo, "endTick": hi},
        "bandsHz": list(BANDS_HZ),
        "tracks": placement,
        "pockets": pockets,
        "overlaps": overlaps,
        "totals": {
            **{k: v for k, v in master.items() if k != "bandsDb"},
            "bands": master["bandsDb"],
            "clippedSamples": mix.clipped_samples,
        },
    }


def _to_loudness(source: Path, target_lufs: float, dest: Path, rate: int) -> dict[str, Any]:
    """Write ``source`` scaled to ``target_lufs`` (capped so true peak stays at or under
    -1 dBTP) to ``dest`` and describe what was done."""
    from midimcp.loudness import measure
    from midimcp.render import _read_float, _write_float

    signal = _read_float(source)
    before = measure(signal, rate)
    if before["integratedLufs"] <= -100:
        raise ValueError("the render is silent; nothing to normalise")
    gain = target_lufs - before["integratedLufs"]
    ceiling = -1.0 - (before["truePeakDbtp"] + gain)
    capped = ceiling < 0
    if capped:
        gain += ceiling
    _write_float(dest, signal * 10 ** (gain / 20), rate)
    after = measure(_read_float(dest), rate)
    return {
        "targetLufs": target_lufs,
        "measuredLufs": before["integratedLufs"],
        "gainDb": round(gain, 2),
        "resultLufs": after["integratedLufs"],
        "truePeakDbtp": after["truePeakDbtp"],
        "peakLimited": capped,
    }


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
