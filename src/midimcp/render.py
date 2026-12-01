"""Deterministic offline rendering: score -> MIDI -> FluidSynth -> WAV.

The render profile pins every setting that affects the audio. Under the same
FluidSynth binary, soundbank bytes and profile, rendering the same score content
twice yields byte-identical PCM. Results are cached under ``<data>/renders`` by a
key covering all of those inputs.

Playback speed is applied by scaling the tempo before rendering, so a 125%
render is 80% as long with unchanged pitch.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from dataclasses import replace as dataclass_replace
from fractions import Fraction
from pathlib import Path
from typing import Final

import numpy as np

from midimcp.effects import EFFECTS_VERSION, apply_chain, lane_curve
from midimcp.midi import export_midi_bytes
from midimcp.model.score import Score
from midimcp.music.fx_lanes import LOG_PARAMS
from midimcp.music.timing import map_microseconds
from midimcp.sampler import SamplerError, SamplerRegistry
from midimcp.soundbanks import SoundbankRegistry, sound_profile_issues
from midimcp.store.files import canonical_json_bytes
from midimcp.validation import Issue

MIN_SPEED: Final = 0.25
MAX_SPEED: Final = 4.0
RENDER_TIMEOUT_SECONDS: Final = 600


class RenderError(RuntimeError):
    code = "RENDER_FAILED"

    def __init__(self, message: str, issues: list[Issue] | None = None) -> None:
        super().__init__(message)
        self.issues = issues or []

    def to_dict(self) -> dict:
        data = {"code": self.code, "message": str(self)}
        if self.issues:
            data["issues"] = [i.to_dict() for i in self.issues]
        return data


class RenderUnavailable(RenderError):
    code = "RENDERER_UNAVAILABLE"


class RenderBlocked(RenderError):
    code = "RENDER_BLOCKED"


@dataclass(frozen=True)
class RenderProfile:
    """Every render-affecting synth setting. Changing any value is a new profile."""

    id: str = "retro-gm-1997-v1"
    sample_rate: int = 48_000
    gain: float = 0.5
    interpolation: int = 4  # FluidSynth 4th-order interpolation
    polyphony: int = 256
    reverb: bool = True
    reverb_room_size: float = 0.35
    reverb_damp: float = 0.4
    reverb_width: float = 0.6
    reverb_level: float = 0.35
    chorus: bool = True
    chorus_voices: int = 3
    chorus_level: float = 1.0
    chorus_speed: float = 0.3
    chorus_depth: float = 6.0
    tail_seconds: float = 2.0

    def fluidsynth_settings(self) -> list[str]:
        settings = {
            "synth.sample-rate": self.sample_rate,
            "synth.gain": self.gain,
            "synth.polyphony": self.polyphony,
            "synth.cpu-cores": 1,
            "synth.reverb.active": int(self.reverb),
            "synth.reverb.room-size": self.reverb_room_size,
            "synth.reverb.damp": self.reverb_damp,
            "synth.reverb.width": self.reverb_width,
            "synth.reverb.level": self.reverb_level,
            "synth.chorus.active": int(self.chorus),
            "synth.chorus.nr": self.chorus_voices,
            "synth.chorus.level": self.chorus_level,
            "synth.chorus.speed": self.chorus_speed,
            "synth.chorus.depth": self.chorus_depth,
            "audio.file.type": "wav",
            "audio.file.format": "s16",
            "player.reset-synth": 1,
        }
        args = []
        for key, value in settings.items():
            args += ["-o", f"{key}={value}"]
        return args


DEFAULT_RENDER_PROFILE: Final = RenderProfile()


@dataclass(frozen=True)
class RenderResult:
    path: Path
    cache_key: str
    pcm_sha256: str
    sample_rate: int
    channels: int
    frames: int
    speed: float
    start_tick: int
    end_tick: int
    cached: bool
    clipped_samples: int = 0

    @property
    def duration_seconds(self) -> float:
        return self.frames / self.sample_rate

    def to_dict(self) -> dict:
        return {
            "cacheKey": self.cache_key,
            "file": self.path.name,
            "pcmSha256": self.pcm_sha256,
            "sampleRate": self.sample_rate,
            "channels": self.channels,
            "frames": self.frames,
            "durationSeconds": round(self.duration_seconds, 3),
            "speed": self.speed,
            "startTick": self.start_tick,
            "endTick": self.end_tick,
            "cached": self.cached,
            "clippedSamples": self.clipped_samples,
        }


def pcm_sha256(path: Path) -> str:
    with wave.open(str(path), "rb") as reader:
        return hashlib.sha256(reader.readframes(reader.getnframes())).hexdigest()


def tick_to_frame(tick: int, score: Score, speed: float, sample_rate: int) -> int:
    """Exact sample frame for a tick at the scaled tempo (rounded to nearest)."""
    t = score.timeline
    seconds = map_microseconds(tick, t.ppq, t.tempo_map()) / 1_000_000 / Fraction(speed)
    return int(seconds * sample_rate + Fraction(1, 2))


def scale_tempo(score: Score, speed: float) -> Score:
    """The score with every tempo (start and changes) scaled for playback speed."""
    t = score.timeline

    def scaled(tempo_us: int) -> int:
        return max(1, round(tempo_us / speed))

    timeline = t.model_copy(
        update={
            "tempo_us_per_quarter": scaled(t.tempo_us_per_quarter),
            "tempo_changes": [
                c.model_copy(update={"tempo_us_per_quarter": scaled(c.tempo_us_per_quarter)})
                for c in t.tempo_changes
            ],
        }
    )
    return score.model_copy(update={"timeline": timeline})


def _needs_own_stem(track) -> bool:
    return bool(track.effects or track.output or track.sends or track.audio_clips)


def _sounds(track) -> bool:
    """The track has something to play: notes or placed sound effects."""
    return bool(track.notes or track.audio_clips)


def place_clips(signal: np.ndarray, clips, score: Score, speed: float, rate: int, track, audio):
    """Add each clip's audio (``audio[(sfxId, revision)]``, float frames) at its start,
    scaled by the track and clip gain and the track pan (balance). Grows the signal
    when a clip rings past its end."""
    for clip in clips:
        sound = audio[(clip.sfx_id, clip.sfx_revision)]
        at = tick_to_frame(clip.start_tick, score, speed, rate)
        end = at + len(sound)
        if end > len(signal):
            signal = np.concatenate([signal, np.zeros((end - len(signal), 2))])
        gain = 10 ** ((track.gain_db + clip.gain_db) / 20)
        balance = np.array([min(1.0, 1.0 - track.pan), min(1.0, 1.0 + track.pan)])
        signal[at:end] += sound * gain * balance
    return signal


def _read_float(path: Path) -> np.ndarray:
    """A 16-bit stereo WAV as float frames (full scale 1.0)."""
    with wave.open(str(path), "rb") as reader:
        pcm = np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2")
    return pcm.reshape(-1, 2).astype(np.float64) / 32768.0


def _write_float(path: Path, signal: np.ndarray, rate: int) -> int:
    """Write float frames as 16-bit stereo; return how many samples clipped."""
    scaled = np.round(signal * 32768.0)
    clipped = int(np.count_nonzero((scaled < -32768) | (scaled > 32767)))
    with wave.open(str(path), "wb") as writer:
        writer.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        writer.writeframes(np.clip(scaled, -32768, 32767).astype("<i2").tobytes())
    return clipped


def _tail_ticks(seconds: float, scaled: Score) -> int:
    """Ticks that last ``seconds`` at the tempo in force at the song end."""
    t = scaled.timeline
    return round(seconds * 1_000_000 * t.ppq / t.tempo_map()[-1][1])


class Renderer:
    def __init__(
        self,
        registry: SoundbankRegistry,
        cache_dir: Path | str,
        *,
        profile: RenderProfile = DEFAULT_RENDER_PROFILE,
        fluidsynth: str | None = None,
        samplers: SamplerRegistry | None = None,
        sfizz: str | None = None,
    ) -> None:
        self.registry = registry
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.profile = profile
        self.fluidsynth = fluidsynth or os.environ.get("MIDIMCP_FLUIDSYNTH", "fluidsynth")
        self.samplers = samplers
        self.sfizz = sfizz or os.environ.get("MIDIMCP_SFIZZ", "sfizz_render")
        self._version: str | None = None
        self._lock = threading.Lock()
        # Sound effect provider for audio clips (``clip_audio(sfx_id, revision)``), set by
        # the app context; None means songs with clips cannot render.
        self.sfx = None

    # ----------------------------------------------------------------- info

    def engine_version(self) -> str:
        if self._version is None:
            binary = shutil.which(self.fluidsynth)
            if binary is None:
                raise RenderUnavailable(f"FluidSynth executable {self.fluidsynth!r} not found")
            output = subprocess.run(
                [binary, "--version"], capture_output=True, text=True, timeout=30, check=False
            ).stdout
            self._version = output.splitlines()[0].strip() if output else "unknown"
        return self._version

    def status(self) -> dict:
        data = {"available": False, "profile": asdict(self.profile)}
        try:
            data.update(available=True, engine=self.engine_version())
        except RenderError as exc:
            data.update(engine=None, error=str(exc))
        try:
            data.update(samplerAvailable=True, samplerEngine=self.sampler_engine_identity())
            data["available"] = True
        except RenderError as exc:
            data.update(samplerAvailable=False, samplerError=str(exc))
        return data

    # --------------------------------------------------------------- render

    def render(
        self,
        score: Score,
        *,
        speed: float = 1.0,
        start_tick: int | None = None,
        end_tick: int | None = None,
        include_muted: bool = False,
        tail: bool | None = None,
    ) -> RenderResult:
        """Render ``[start_tick, end_tick)``. ``tail`` adds the reverb/decay tail after the
        end; by default only when rendering to the end of the song. Loop renders pass
        ``tail=False`` so the file repeats seamlessly."""
        if not MIN_SPEED <= speed <= MAX_SPEED:
            raise RenderError(f"speed must be between {MIN_SPEED} and {MAX_SPEED}")
        total = score.timeline.total_ticks
        start = 0 if start_tick is None else start_tick
        end = total if end_tick is None else end_tick
        if not 0 <= start < end <= total:
            raise RenderError(f"render range must satisfy 0 <= start < end <= {total}")
        if score.routed or any(
            getattr(t, "sampler", None) or t.effects or t.audio_clips for t in score.tracks
        ):
            return self._render_sampled(score, speed, start, end, include_muted, tail)
        issues = sound_profile_issues(score, self.registry)
        if issues:
            raise RenderBlocked("soundbank problems prevent rendering", issues)
        if not any(t.notes for t in score.tracks if include_muted or score.audible(t)):
            raise RenderBlocked("nothing to render: no audible notes")

        with_tail = (end == total) if tail is None else tail
        bank = self.registry.require(score.sound_profile.bank_id, score.sound_profile.bank_sha256)
        key = self._cache_key(score, bank.sha256 or "", speed, start, end, include_muted, with_tail)
        target = self.cache_dir / f"{key}.wav"
        with self._lock:
            if target.is_file():
                return self._result(target, key, score, speed, start, end, cached=True)
            self._render_to(
                target, score, Path(bank.path), speed, start, end, include_muted, with_tail
            )
            return self._result(target, key, score, speed, start, end, cached=False)

    def sampler_engine_identity(self) -> str:
        """sfizz_render has no version flag: pin release + actual executable bytes."""
        binary = shutil.which(self.sfizz)
        if binary is None:
            raise RenderUnavailable(f"sfizz executable {self.sfizz!r} not found")
        with Path(binary).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return f"sfizz-1.2.3:{digest}:block256:quality8:poly256:decay-tail"

    def _clip_audio(self, tracks) -> tuple[dict, dict]:
        """Pinned sound effect audio for the clips on ``tracks``: (render keys, frames)."""
        wanted = sorted({(c.sfx_id, c.sfx_revision) for t in tracks for c in t.audio_clips})
        if not wanted:
            return {}, {}
        if self.sfx is None:
            raise RenderUnavailable("sound effects are unavailable to the song renderer")
        keys, audio = {}, {}
        for sfx_id, revision in wanted:
            try:
                key, path = self.sfx.clip_audio(sfx_id, revision)
            except Exception as exc:
                raise RenderBlocked(
                    f"sound effect {sfx_id!r} revision {revision} cannot be loaded: {exc}"
                ) from exc
            keys[f"{sfx_id}@{revision}"] = key
            audio[(sfx_id, revision)] = _read_float(path)
        return keys, audio

    def _sampled_cache_key(
        self, score, sources, bank_sha, speed, start, end, muted, tail, clips=None
    ):
        content = score.to_json_dict()
        content.pop("revision", None)
        content.pop("metadata", None)
        payload = {
            "score": content,
            "sources": sources,
            "bankSha256": bank_sha,
            "profile": asdict(self.profile),
            "samplerEngine": self.sampler_engine_identity() if sources else None,
            "gmEngine": self.engine_version() if bank_sha else None,
            "speed": repr(float(speed)),
            "range": [start, end],
            "includeMuted": muted,
            "tail": tail,
            "mixer": "aligned-s16-wide-saturate-v1",
            "effects": EFFECTS_VERSION,
            "routing": "buses-sends-sidechain-1",
        }
        if clips:
            payload["audioClips"] = clips
        return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()[:40]

    def _render_sampled(self, score, speed, start, end, include_muted, tail):
        audible = [t for t in score.tracks if _sounds(t) and (include_muted or score.audible(t))]
        if not audible:
            raise RenderBlocked("nothing to render: no audible notes")
        # Only tracks with notes need a synth; clip-only tracks start from silence.
        gm_tracks = [t for t in audible if t.notes and not getattr(t, "sampler", None)]
        sampled = [t for t in audible if t.notes and getattr(t, "sampler", None)]
        # GM tracks without effects or routing share one synth pass; every other track
        # gets its own stem so its chain, bus and sends hear only that track.
        dry_gm = [t for t in gm_tracks if not _needs_own_stem(t)]
        own = [t for t in audible if t not in dry_gm]
        # Sidechain keys: the dry sound of the named track, heard or not.
        key_ids = sorted(
            {
                fx.sidechain
                for chain in [t.effects for t in audible] + [b.effects for b in score.buses]
                for fx in chain
                if getattr(fx, "sidechain", None)
            }
        )
        key_tracks = [t for t in score.tracks if t.id in key_ids and _sounds(t)]
        sampled = [
            t for t in {t.id: t for t in sampled + key_tracks}.values() if t.sampler and t.notes
        ]
        gm_tracks = gm_tracks + [
            t for t in key_tracks if t.notes and not t.sampler and t not in gm_tracks
        ]
        clip_keys, clip_audio = self._clip_audio(audible + key_tracks)
        patches = {}
        if sampled and self.samplers is None:
            raise RenderUnavailable("sampler registry is unavailable")
        try:
            for track in sampled:
                patches[track.id] = self.samplers.require(
                    track.sampler.patch_id, track.sampler.patch_sha256
                )
        except SamplerError as exc:
            raise RenderBlocked(str(exc)) from exc
        bank = None
        if gm_tracks:
            gm_score = score.model_copy(update={"tracks": gm_tracks})
            issues = sound_profile_issues(gm_score, self.registry)
            if issues:
                raise RenderBlocked("soundbank problems prevent rendering", issues)
            bank = self.registry.require(
                score.sound_profile.bank_id, score.sound_profile.bank_sha256
            )
        with_tail = (end == score.timeline.total_ticks) if tail is None else tail
        key = self._sampled_cache_key(
            score,
            {k: p.sha256 for k, p in patches.items()},
            bank.sha256 if bank else None,
            speed,
            start,
            end,
            include_muted,
            with_tail,
            clip_keys,
        )
        target = self.cache_dir / f"{key}.wav"
        clipping_path = target.with_suffix(".clipping.json")
        with self._lock:
            cached = target.is_file()
            if not cached:
                with tempfile.TemporaryDirectory(dir=self.cache_dir, prefix=".stems-") as work:
                    work_dir = Path(work)
                    total_ticks = score.timeline.total_ticks
                    rate = self.profile.sample_rate
                    clip_clipped = [0]

                    def raw_stem(track) -> Path:
                        path = work_dir / f"raw-{track.id}.wav"
                        if not path.exists():
                            part = score.model_copy(update={"tracks": [track]})
                            if not track.notes:
                                frames = tick_to_frame(total_ticks, score, speed, rate)
                                frames += round(self.profile.tail_seconds * rate)
                                _write_float(path, np.zeros((frames, 2)), rate)
                            elif track.sampler:
                                self._render_sample(path, part, patches[track.id], speed)
                            else:
                                self._render_to(
                                    path, part, Path(bank.path), speed, 0, total_ticks, True, True
                                )
                            if track.audio_clips:
                                mixed = place_clips(
                                    _read_float(path),
                                    track.audio_clips,
                                    score,
                                    speed,
                                    rate,
                                    track,
                                    clip_audio,
                                )
                                clip_clipped[0] += _write_float(path, mixed, rate)
                        return path

                    stems: list[Path] = []
                    fx_clipped = 0
                    if dry_gm:
                        path = work_dir / "gm-dry.wav"
                        part = score.model_copy(update={"tracks": dry_gm})
                        self._render_to(
                            path, part, Path(bank.path), speed, 0, total_ticks, True, True
                        )
                        stems.append(path)
                    keys = {track.id: raw_stem(track) for track in key_tracks}
                    bus_inputs: dict[str, list[tuple[Path, float]]] = {
                        b.id: [] for b in score.buses
                    }
                    for track in own:
                        path = raw_stem(track)
                        if track.effects:
                            processed = work_dir / f"fx-{track.id}.wav"
                            shutil.copyfile(path, processed)
                            fx_clipped += self._apply_effects(processed, track, score, speed, keys)
                            path = processed
                        if track.output is None:
                            stems.append(path)
                        else:
                            bus_inputs[track.output].append((path, 0.0))
                        for send in track.sends:
                            bus_inputs[send.bus_id].append((path, send.level_db))
                    for bus in score.buses:
                        if bus.mute or not bus_inputs[bus.id]:
                            continue
                        path = work_dir / f"bus-{bus.id}.wav"
                        fx_clipped += self._mix_bus(
                            path, bus, bus_inputs[bus.id], score, speed, keys
                        )
                        stems.append(path)
                    if not stems:
                        raise RenderBlocked(
                            "nothing to render: every audible track is on a muted bus"
                        )
                    first = tick_to_frame(start, score, speed, self.profile.sample_rate)
                    last = tick_to_frame(end, score, speed, self.profile.sample_rate)
                    if with_tail:
                        last += round(self.profile.tail_seconds * self.profile.sample_rate)
                    output = Path(work) / "mix.wav"
                    clipped = self._mix_stems(stems, output, first=first, frames=last - first)
                    clipped += fx_clipped + clip_clipped[0]
                    clipping_path.write_text(json.dumps({"clippedSamples": clipped}))
                    os.replace(output, target)
            result = self._result(target, key, score, speed, start, end, cached=cached)
            clipped = (
                json.loads(clipping_path.read_text())["clippedSamples"]
                if clipping_path.exists()
                else 0
            )
            return dataclass_replace(result, clipped_samples=clipped)

    def _render_sample(self, target, score, patch, speed):
        binary = shutil.which(self.sfizz)
        if binary is None:
            raise RenderUnavailable(f"sfizz executable {self.sfizz!r} not found")
        scaled = scale_tempo(score, speed)
        tail_ticks = _tail_ticks(self.profile.tail_seconds, scaled)
        midi_path = target.with_suffix(".mid")
        midi_path.write_bytes(export_midi_bytes(scaled, include_muted=True, tail_ticks=tail_ticks))
        sfz_path = patch.path.resolve()
        release = score.tracks[0].release_seconds
        if release is not None:
            # Keep the registered patch and its checksum intact. The score pins the
            # override, so it already participates in the sampled render cache key.
            definition = sfz_path.read_text(encoding="utf-8")
            definition, paths = re.subn(
                r"(?m)^default_path=([^\r\n]+)$",
                lambda match: f"default_path={(sfz_path.parent / match[1]).as_posix()}/",
                definition,
            )
            definition, envelopes = re.subn(
                r"(?m)^ampeg_release=[0-9.]+$", f"ampeg_release={release}", definition
            )
            if paths != 1 or envelopes != 1:
                raise RenderError(f"Sampled patch {patch.id!r} does not support release overrides")
            sfz_path = target.with_suffix(".sfz").resolve()
            sfz_path.write_text(definition, encoding="utf-8")
        command = [
            binary,
            "--sfz",
            str(sfz_path),
            "--midi",
            str(midi_path.resolve()),
            "--wav",
            str(target.resolve()),
            "--samplerate",
            str(self.profile.sample_rate),
            "--blocksize",
            "256",
            "--quality",
            "8",
            "--polyphony",
            "256",
        ]
        # Let sfizz render the release after its last MIDI event. The mixer
        # already pads or trims the result to the requested frame count.
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=RENDER_TIMEOUT_SECONDS, check=False
        )
        if completed.returncode or not target.is_file():
            detail = (completed.stderr or completed.stdout).strip()[-500:]
            raise RenderError(f"sfizz failed (exit {completed.returncode}): {detail}")

    def _run_chain(self, signal, owner, score: Score, speed: float, keys):
        """Run ``owner``'s (a track's or bus's) chain, with its sidechain keys and its
        effect automation turned into per-frame curves."""
        chain = owner.effects
        tempo = scale_tempo(score, speed).timeline.tempo_us_per_quarter
        detectors = {
            index: _read_float(keys[fx.sidechain])
            for index, fx in enumerate(chain)
            if getattr(fx, "sidechain", None) and fx.sidechain in keys
        }
        rate = self.profile.sample_rate
        curves = {
            (lane.effect, lane.param): lane_curve(
                [(tick_to_frame(p.tick, score, speed, rate), p.value) for p in lane.points],
                len(signal),
                log=lane.param in LOG_PARAMS,
            )
            for lane in owner.effect_automation
        }
        return apply_chain(
            signal,
            chain,
            rate=rate,
            tempo_us=tempo,
            track_id=owner.id,
            keys=detectors,
            curves=curves,
        )

    def _apply_effects(self, path: Path, owner, score: Score, speed, keys) -> int:
        """Run ``owner``'s chain over the stem at ``path`` in place; return the number of
        samples that clipped when written back to 16-bit."""
        out = self._run_chain(_read_float(path), owner, score, speed, keys)
        return _write_float(path, out, self.profile.sample_rate)

    def _mix_bus(self, path: Path, bus, inputs, score: Score, speed: float, keys) -> int:
        """Sum a bus's inputs (each at its send level), run its chain, apply its gain."""
        total = np.zeros((0, 2))
        for source, level_db in inputs:
            signal = _read_float(source) * 10 ** (level_db / 20)
            if len(signal) > len(total):
                total, signal = signal, total
            total[: len(signal)] += signal
        if bus.effects:
            total = self._run_chain(total, bus, score, speed, keys)
        return _write_float(path, total * 10 ** (bus.gain_db / 20), self.profile.sample_rate)

    def _mix_stems(self, stems, dest, *, first, frames):
        """Bounded-memory wide integer sum, one final saturation; short stems pad with zero.

        Synths apply MIDI gain/pan/CC once; the mixer applies neither again.
        """
        readers = []
        clipped = 0
        with ExitStack() as stack:
            for path in stems:
                reader = stack.enter_context(wave.open(str(path), "rb"))
                readers.append(reader)
                if (reader.getframerate(), reader.getnchannels(), reader.getsampwidth()) != (
                    self.profile.sample_rate,
                    2,
                    2,
                ):
                    raise RenderError(
                        "stem must be stereo signed 16-bit PCM at profile sample rate"
                    )
                reader.setpos(min(first, reader.getnframes()))
            with wave.open(str(dest), "wb") as writer:
                writer.setparams((2, 2, self.profile.sample_rate, 0, "NONE", "not compressed"))
                remaining = frames
                while remaining:
                    count = min(remaining, 8192)
                    mixed = np.zeros(count * 2, dtype=np.int32)
                    for reader in readers:
                        samples = np.frombuffer(reader.readframes(count), dtype="<i2")
                        mixed[: len(samples)] += samples
                    clipped += int(np.count_nonzero((mixed < -32768) | (mixed > 32767)))
                    writer.writeframes(np.clip(mixed, -32768, 32767).astype("<i2").tobytes())
                    remaining -= count
        return clipped

    def _cache_key(
        self,
        score: Score,
        bank_sha: str,
        speed: float,
        start: int,
        end: int,
        muted: bool,
        tail: bool,
    ) -> str:
        content = score.to_json_dict()
        content.pop("revision", None)
        content.pop("metadata", None)  # title/tags do not change the audio
        payload = {
            "score": content,
            "bankSha256": bank_sha,
            "profile": asdict(self.profile),
            "engine": self.engine_version(),
            "speed": repr(float(speed)),
            "range": [start, end],
            "includeMuted": muted,
            "tail": tail,
            "format": "wav-s16",
        }
        return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()[:40]

    def _render_to(
        self,
        target: Path,
        score: Score,
        bank_path: Path,
        speed: float,
        start: int,
        end: int,
        include_muted: bool,
        tail: bool,
    ) -> None:
        scaled = scale_tempo(score, speed)
        tail_ticks = _tail_ticks(self.profile.tail_seconds, scaled)
        midi_bytes = export_midi_bytes(scaled, include_muted=include_muted, tail_ticks=tail_ticks)
        binary = shutil.which(self.fluidsynth)
        if binary is None:
            raise RenderUnavailable(f"FluidSynth executable {self.fluidsynth!r} not found")
        with tempfile.TemporaryDirectory(dir=self.cache_dir, prefix=".render-") as work:
            work_dir = Path(work)
            midi_path = work_dir / "song.mid"
            raw_path = work_dir / "full.wav"
            midi_path.write_bytes(midi_bytes)
            command = [
                binary,
                "-ni",
                "-q",
                "-F",
                str(raw_path),
                "-r",
                str(self.profile.sample_rate),
                *self.profile.fluidsynth_settings(),
                str(bank_path),
                str(midi_path),
            ]
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=RENDER_TIMEOUT_SECONDS,
                check=False,
                cwd=work_dir,
            )
            if completed.returncode != 0 or not raw_path.is_file():
                detail = (completed.stderr or completed.stdout).strip()[-500:]
                raise RenderError(f"FluidSynth failed (exit {completed.returncode}): {detail}")
            sliced = work_dir / "out.wav"
            self._slice(raw_path, sliced, score, speed, start, end, tail=tail)
            os.replace(sliced, target)

    def _slice(
        self,
        source: Path,
        dest: Path,
        score: Score,
        speed: float,
        start: int,
        end: int,
        *,
        tail: bool,
    ) -> None:
        with wave.open(str(source), "rb") as reader:
            params = reader.getparams()
            rate = reader.getframerate()
            total_frames = reader.getnframes()
            first = min(tick_to_frame(start, score, speed, rate), total_frames)
            last = tick_to_frame(end, score, speed, rate)
            if tail:
                last += round(self.profile.tail_seconds * rate)
            last = min(max(last, first), total_frames)
            reader.setpos(first)
            frames = reader.readframes(last - first)
        with wave.open(str(dest), "wb") as writer:
            writer.setparams(params)
            writer.writeframes(frames)

    def _result(
        self,
        path: Path,
        key: str,
        score: Score,
        speed: float,
        start: int,
        end: int,
        *,
        cached: bool,
    ) -> RenderResult:
        with wave.open(str(path), "rb") as reader:
            rate, channels, frames = (
                reader.getframerate(),
                reader.getnchannels(),
                reader.getnframes(),
            )
        return RenderResult(
            path=path,
            cache_key=key,
            pcm_sha256=pcm_sha256(path),
            sample_rate=rate,
            channels=channels,
            frames=frames,
            speed=speed,
            start_tick=start,
            end_tick=end,
            cached=cached,
        )

    def write_metadata(self, result: RenderResult) -> Path:
        meta = result.path.with_suffix(".json")
        meta.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
        return meta
