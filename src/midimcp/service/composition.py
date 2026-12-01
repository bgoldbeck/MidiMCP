"""Composition service: the single mutation authority for projects.

The web UI and MCP adapters call this service; nothing else writes projects.
Every mutation:

1. names ``expected_revision`` (stale ⇒ ``RevisionConflict``, nothing written),
2. resolves tracks / notes / ranges (missing ⇒ explicit error),
3. builds the complete new document,
4. rejects any change to locked material (checked on the result, so it holds
   for every operation),
5. validates the whole document (hard errors ⇒ ``ValidationFailed``),
6. commits atomically as a new immutable revision with a change summary.

Optional ``operation_id`` makes a mutation idempotent (safe agent retries).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from pydantic import ValidationError

from midimcp.model.brief import Brief, Lock
from midimcp.model.score import (
    AUTOMATION_LANES,
    LANE_FIELDS,
    MAX_BUSES,
    SCORE_SCHEMA_VERSION,
    SEND_FIELDS,
    AudioClip,
    Automation,
    Bus,
    ControlPoint,
    HarmonyEvent,
    LoopRegion,
    Marker,
    Metadata,
    Meter,
    Note,
    Pattern,
    PatternNote,
    SamplerBinding,
    Score,
    Section,
    SoundProfile,
    TempoChange,
    Timeline,
    Track,
    is_valid_identifier,
    make_tonality,
)
from midimcp.music import arrange, edits, generators, harmony
from midimcp.music import patterns as pattern_ops
from midimcp.music.expression import (
    ExpressionSettings,
    HumanizeSettings,
    expression_curves,
    humanize,
    interpolate,
)
from midimcp.music.theory import TheoryError, scale_pitch_classes
from midimcp.music.timing import DEFAULT_PPQ, bpm_to_tempo_us, ticks_per_bar
from midimcp.service.diff import ChangeSummary, check_locks, summarize_changes
from midimcp.service.errors import (
    InvalidOperation,
    InvalidRange,
    NoteNotFound,
    TrackNotFound,
)
from midimcp.store import CommitResult, ProjectSnapshot, ProjectStore
from midimcp.store.errors import RevisionConflict
from midimcp.templates import (
    CUSTOM_CATEGORY,
    TemplateLibrary,
    category_for_id,
    sort_categories,
)
from midimcp.validation import ValidationReport, validate_score

if TYPE_CHECKING:
    from midimcp.sampler import SamplerRegistry

Author = Literal["user", "agent", "system"]

DEFAULT_PROFILE_ID = "retro-gm-1997-v1"
DEFAULT_BANK_ID = "fluidr3-gm"

_GENERATED_NOTE_ID = re.compile(r"^n(\d+)$")
_TRACK_PROPERTIES = {
    "name",
    "instrument_id",
    "gain_db",
    "pan",
    "mute",
    "solo",
    "reverb_send",
    "chorus_send",
    "brightness",
    "is_percussion",
    "role",
    "sampler",
    "release_seconds",
}


NO_TEMPLATE_CATEGORY = "No template"


def song_category(library: TemplateLibrary, template, template_id: str | None) -> str:
    """A song's category is its template's; songs without one, or whose custom template was
    deleted, fall into No template / My templates."""
    if template is not None:
        return library.category_of(template)
    if not template_id:
        return NO_TEMPLATE_CATEGORY
    return category_for_id(template_id) if library.is_builtin(template_id) else CUSTOM_CATEGORY


@dataclass(frozen=True)
class OperationResult:
    project_id: str
    revision: int
    summary: ChangeSummary | None
    validation: ValidationReport
    replayed: bool = False
    created_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "ok": True,
            "projectId": self.project_id,
            "revision": self.revision,
            "replayed": self.replayed,
            "changes": self.summary.to_dict() if self.summary else None,
            "createdIds": list(self.created_ids),
            "warnings": [w.to_dict() for w in self.validation.warnings],
            "summary": self.validation.summary,
        }


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:56].strip("-")
    return slug or "song"


class CompositionService:
    def __init__(self, store: ProjectStore, *, samplers: SamplerRegistry | None = None) -> None:
        self.store = store
        self.samplers = samplers
        # The sound effect store (set by the app context) so placed clips can be checked
        # and pinned to an existing revision.
        self.sfx: Any = None

    # ------------------------------------------------------------------ reads

    def get_project(self, project_id: str) -> ProjectSnapshot:
        return self.store.load(project_id)

    def list_projects(self, search: str | None = None, category: str | None = None) -> list[dict]:
        """Songs, newest first, each with its ``category`` (from the template it was made from).
        ``search``: every word must match the title, id, usage, tags, template, mood, setting,
        key or category. ``category``: only that category (case-insensitive)."""
        library = TemplateLibrary(self.store.root)
        templates = library.all()
        wanted = category.strip().casefold() if category and category.strip() else None
        words = (search or "").casefold().split()
        found = []
        for listing in self.store.list_projects():
            song = listing.to_dict()
            template = templates.get(listing.template_id or "")
            song["category"] = song_category(library, template, listing.template_id)
            song["templateName"] = template.name if template else None
            if wanted is not None and song["category"].casefold() != wanted:
                continue
            if words:
                haystack = " ".join(
                    str(v)
                    for v in (
                        song["title"],
                        song["projectId"],
                        song["usage"],
                        " ".join(song["tags"]),
                        song["templateId"],
                        song["templateName"],
                        song["mood"],
                        song["setting"],
                        song["key"],
                        song["category"],
                    )
                    if v
                ).casefold()
                if not all(w in haystack for w in words):
                    continue
            found.append(song)
        return found

    def song_categories(self) -> list[dict]:
        """Every song category in use with its song count, ordered like template categories."""
        counts: dict[str, int] = {}
        for song in self.list_projects():
            counts[song["category"]] = counts.get(song["category"], 0) + 1
        return [{"name": name, "count": counts[name]} for name in sort_categories(counts)]

    def list_revisions(self, project_id: str) -> list[dict]:
        return [r.to_dict() for r in self.store.list_revisions(project_id)]

    def validate(self, project_id: str, *, strict: bool | None = None) -> ValidationReport:
        snapshot = self.store.load(project_id)
        return validate_score(snapshot.score, snapshot.brief, strict=strict)

    # --------------------------------------------------------------- creation

    def create_project(
        self,
        *,
        title: str,
        tempo_bpm: float,
        meter: tuple[int, int],
        tonic: str,
        mode: str = "ionian",
        bars: int,
        project_id: str | None = None,
        ppq: int = DEFAULT_PPQ,
        usage: str | None = None,
        tags: Sequence[str] = (),
        loop: bool = True,
        profile_id: str = DEFAULT_PROFILE_ID,
        bank_id: str = DEFAULT_BANK_ID,
        bank_sha256: str | None = None,
        brief: Brief | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
        tracks: Sequence[dict[str, Any]] = (),
        sections: Sequence[dict[str, Any]] = (),
        harmony: Sequence[dict[str, Any]] = (),
        summary: str | None = None,
    ) -> OperationResult:
        """Create a project from musical parameters (optionally with a track/form scaffold)."""
        if bars < 1:
            raise InvalidOperation("bars must be >= 1")
        numerator, denominator = meter
        try:
            total = bars * ticks_per_bar(ppq, numerator, denominator)
        except ValueError as exc:
            raise InvalidOperation(str(exc)) from exc
        if project_id is None:
            project_id, replay = self._free_project_id(slugify(title), operation_id)
            if replay is not None:
                return self._result(replay, None)
        elif operation_id is not None and self.store.exists(project_id):
            replay = self.store.find_operation(project_id, operation_id)
            if replay is not None:
                return self._result(replay, None)
        if not is_valid_identifier(project_id):
            raise InvalidOperation(f"invalid project id {project_id!r}")
        score = self._build(
            Score,
            project_id=project_id,
            metadata=Metadata(title=title, usage=usage, tags=list(tags)),
            timeline=Timeline(
                ppq=ppq,
                tempo_us_per_quarter=bpm_to_tempo_us(tempo_bpm),
                meter=Meter(numerator=numerator, denominator=denominator),  # type: ignore[arg-type]
                total_ticks=total,
                loop=LoopRegion(enabled=loop, start_tick=0, end_tick=total if loop else 0),
            ),
            tonality=make_tonality(tonic, mode),
            sound_profile=SoundProfile(
                profile_id=profile_id, bank_id=bank_id, bank_sha256=bank_sha256
            ),
            tracks=[self._build(Track, **t) for t in tracks],
            sections=[self._build(Section, **x) for x in sections],
            harmony=[self._build(HarmonyEvent, **h) for h in harmony],
        )
        for track in score.tracks:
            if track.sampler is not None:
                self._require_sampler(track.sampler)
        result = self.store.create_project(
            score,
            brief or Brief(),
            summary=summary or f"Created project {title!r}",
            author=author,
            operation_id=operation_id,
        )
        return self._result(result, None)

    def create_from_template(
        self,
        *,
        template_id: str,
        title: str,
        tonic: str | None = None,
        mode: str | None = None,
        tempo_bpm: float | None = None,
        meter: tuple[int, int] | None = None,
        bars: int | None = None,
        project_id: str | None = None,
        usage: str | None = None,
        tags: Sequence[str] = (),
        bank_id: str = DEFAULT_BANK_ID,
        bank_sha256: str | None = None,
        brief_overrides: dict[str, Any] | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Create a project scaffolded from a composition template (one revision):
        tracks with roles, part limits, sections and a bar-by-bar chord chart."""
        from midimcp.music.theory import parse_key
        from midimcp.templates import TemplateLibrary, build_scaffold, resolve_key

        template = TemplateLibrary(self.store.root).get(template_id)
        tonic_name, mode_name = resolve_key(template, tonic, mode)
        meter = meter or template.meter
        bars = bars or template.form_bars
        if bars < 1:
            raise InvalidOperation("bars must be >= 1")
        scaffold = build_scaffold(
            template,
            tonic_pc=parse_key(tonic_name, mode_name).tonic_pitch_class,
            mode=mode_name,
            meter=meter,
            bars=bars,
        )
        brief_data: dict[str, Any] = {
            "percussionAllowed": template.percussion_allowed,
            "partLimits": scaffold.part_limits,
            "mood": template.mood,
            "setting": template.setting,
            "templateId": template.id,
            "loopRequired": template.loop,
            "chordPlan": [h["romanNumeral"] for h in scaffold.harmony],
        }
        for key, value in (brief_overrides or {}).items():
            brief_data[_camel(key)] = value
        return self.create_project(
            title=title,
            tempo_bpm=tempo_bpm or template.default_tempo,
            meter=meter,
            tonic=tonic_name,
            mode=mode_name,
            bars=bars,
            project_id=project_id,
            usage=usage,
            tags=tags,
            loop=template.loop,
            bank_id=bank_id,
            bank_sha256=bank_sha256,
            brief=self._build(Brief, **brief_data),
            author=author,
            operation_id=operation_id,
            tracks=scaffold.tracks,
            sections=scaffold.sections,
            harmony=scaffold.harmony,
            summary=f"Created {title!r} from template {template.name!r}",
        )

    def _free_project_id(
        self, base: str, operation_id: str | None
    ) -> tuple[str, CommitResult | None]:
        candidate, n = base, 2
        while self.store.exists(candidate):
            if operation_id is not None:
                replay = self.store.find_operation(candidate, operation_id)
                if replay is not None:
                    return candidate, replay
            candidate = f"{base}-{n}"
            n += 1
        return candidate, None

    # ---------------------------------------------------------------- tracks

    def add_track(
        self,
        project_id: str,
        *,
        expected_revision: int,
        instrument_id: str,
        name: str,
        track_id: str | None = None,
        is_percussion: bool = False,
        gain_db: float = 0.0,
        pan: float = 0.0,
        role: str | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            new_id = track_id or self._free_track_id(score, slugify(name))
            if score.track(new_id) is not None:
                raise InvalidOperation(f"track {new_id!r} already exists")
            track = self._build(
                Track,
                id=new_id,
                name=name,
                instrument_id=instrument_id,
                is_percussion=is_percussion,
                gain_db=float(gain_db),
                pan=float(pan),
                role=role,
            )
            return _with(score, tracks=[*score.tracks, track]), brief, (new_id,)

        return self._mutate(
            project_id, expected_revision, change, author, operation_id, f"Added track {name!r}"
        )

    def update_track(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        changes: dict[str, Any],
        allow_instrument: bool = False,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Change track properties: name, instrument_id, gain_db, pan, mute, is_percussion.

        ``allow_instrument=True`` also adds a new ``instrument_id`` to the brief's
        allowed-instruments list (when the brief has one) in the same revision.
        """
        unknown = set(changes) - _TRACK_PROPERTIES
        if unknown:
            raise InvalidOperation(f"cannot update track fields: {', '.join(sorted(unknown))}")

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            values = {k: float(v) if k in {"gain_db", "pan"} else v for k, v in changes.items()}
            if "sampler" in values and values["sampler"] is None:
                values.setdefault("release_seconds", None)
            updated = self._build(Track, **{**track.model_dump(), **values})
            _refuse_sampler_sends(updated, {f for f in values if f in SEND_FIELDS.values()})
            new_instrument = values.get("instrument_id")
            allowed = brief.allowed_instrument_ids
            if (
                allow_instrument
                and new_instrument
                and allowed is not None
                and new_instrument not in allowed
            ):
                brief = _with(brief, allowed_instrument_ids=[*allowed, new_instrument])
            return _replace_track(score, updated), brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Updated track {track_id!r}",
        )

    RESETTABLE: ClassVar[dict[str, str]] = {  # API field -> track attribute
        "instrument": "instrument_id",
        "volume": "gain_db",
        "pan": "pan",
        "mute": "mute",
        "sampler": "sampler",
    }

    def track_defaults(self, project_id: str) -> dict[str, dict[str, Any]]:
        """Each current track's settings in the revision where it first appeared.

        For a template song that is the template's choice. Revisions are immutable,
        so the answer only grows as tracks are added.
        """
        wanted = {t.id for t in self.store.load(project_id).score.tracks}
        defaults: dict[str, dict[str, Any]] = {}
        for info in self.store.list_revisions(project_id):
            if not wanted - defaults.keys():
                break
            score = self.store.load_revision(project_id, info.revision).score
            for track in score.tracks:
                if track.id in wanted and track.id not in defaults:
                    defaults[track.id] = {
                        "revision": info.revision,
                        "instrumentId": track.instrument_id,
                        "isPercussion": track.is_percussion,
                        "gainDb": track.gain_db,
                        "pan": track.pan,
                        "mute": track.mute,
                        "sampler": track.sampler.to_json_dict() if track.sampler else None,
                    }
        return defaults

    def reset_track(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        fields: Sequence[str] = ("instrument", "volume", "pan", "mute"),
        author: Author = "user",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Put chosen track settings back to their defaults (see ``track_defaults``)."""
        unknown = set(fields) - self.RESETTABLE.keys()
        if unknown or not fields:
            raise InvalidOperation(
                f"fields must be some of {', '.join(self.RESETTABLE)}; got {sorted(fields)}"
            )
        default = self.track_defaults(project_id).get(track_id)
        if default is None:
            raise TrackNotFound(f"track {track_id!r} not found")
        source = {
            "instrument_id": default["instrumentId"],
            "gain_db": default["gainDb"],
            "pan": default["pan"],
            "mute": default["mute"],
            "sampler": default["sampler"],
        }
        changes = {self.RESETTABLE[f]: source[self.RESETTABLE[f]] for f in fields}
        if "instrument_id" in changes:
            changes["is_percussion"] = default["isPercussion"]
        return self.update_track(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            changes=changes,
            allow_instrument=True,
            author=author,
            operation_id=operation_id,
        )

    def remove_track(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            _require_track(score, track_id)
            users = [
                owner.id
                for owner in [*score.tracks, *score.buses]
                if any(getattr(fx, "sidechain", None) == track_id for fx in owner.effects)
            ]
            if users:
                raise InvalidOperation(
                    f"track {track_id!r} drives the sidechain of {', '.join(users)}; "
                    "change those compressors first"
                )
            tracks = [t for t in score.tracks if t.id != track_id]
            return _with(score, tracks=tracks), brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Removed track {track_id!r}",
        )

    # ----------------------------------------------------------------- notes

    def replace_notes(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        start_tick: int,
        end_tick: int,
        notes: Sequence[dict[str, Any]],
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Replace every note whose onset is in ``[start_tick, end_tick)``.

        Notes that start before the range keep their full sustain. Replacement
        notes must start inside the range; they may ring past ``end_tick``.
        Notes without an ``id`` get a generated one.
        """
        if start_tick < 0 or end_tick <= start_tick:
            raise InvalidRange("range must satisfy 0 <= startTick < endTick")

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            if end_tick > score.timeline.total_ticks:
                raise InvalidRange(f"endTick {end_tick} is past totalTicks")
            ids = _NoteIds(score)
            new_notes = []
            for raw in notes:
                note = self._note(raw, ids)
                if not start_tick <= note.start_tick < end_tick:
                    raise InvalidRange(
                        f"note {note.id!r} starts at {note.start_tick}, outside "
                        f"[{start_tick}, {end_tick})"
                    )
                new_notes.append(note)
            kept = [n for n in track.notes if not start_tick <= n.start_tick < end_tick]
            updated = _with(track, notes=_sorted(kept + new_notes))
            return _replace_track(score, updated), brief, tuple(ids.created)

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Replaced notes in {track_id!r} [{start_tick}, {end_tick})",
        )

    def edit_notes(
        self,
        project_id: str,
        *,
        expected_revision: int,
        operations: Sequence[dict[str, Any]],
        extend_to_tick: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Apply note patches atomically, optionally growing to a bar boundary.

        ``extend_to_tick`` never shrinks the timeline. A loop ending at the old
        song end follows growth; a custom loop retains its bounds.

        Each operation is one of::

            {"op": "add", "trackId": ..., "note": {pitch, startTick, durationTicks, velocity}}
            {"op": "update", "noteId": ..., "pitch"?, "startTick"?, "durationTicks"?, "velocity"?}
            {"op": "delete", "noteId": ...}
        """
        if extend_to_tick is not None and (
            isinstance(extend_to_tick, bool)
            or not isinstance(extend_to_tick, int)
            or not 0 <= extend_to_tick <= 1_000_000_000
        ):
            raise InvalidOperation("extendToTick must be an integer in 0..1000000000")
        if not operations:
            raise InvalidOperation("operations must not be empty")

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            timeline = score.timeline
            if extend_to_tick is not None and extend_to_tick > timeline.total_ticks:
                bar = ticks_per_bar(
                    timeline.ppq, timeline.meter.numerator, timeline.meter.denominator
                )
                total = ((extend_to_tick + bar - 1) // bar) * bar
                loop = timeline.loop
                if loop.end_tick == timeline.total_ticks:
                    loop = _with(loop, end_tick=total)
                score = _with(score, timeline=_with(timeline, total_ticks=total, loop=loop))
            # Keep the index synchronized after each operation so later patches
            # see earlier adds/deletes without scanning every note in the song.
            tracks = {t.id: {n.id: n for n in t.notes} for t in score.tracks}
            note_tracks = {n.id: t.id for t in score.tracks for n in t.notes}
            ids = _NoteIds(score)
            for index, op in enumerate(operations):
                kind = op.get("op")
                if kind == "add":
                    track_id = op.get("trackId")
                    if track_id not in tracks:
                        raise TrackNotFound(f"operation {index}: track {track_id!r} not found")
                    note = self._note(op.get("note") or {}, ids)
                    tracks[track_id][note.id] = note
                    note_tracks[note.id] = track_id
                elif kind in {"update", "delete"}:
                    note_id = op.get("noteId")
                    track_id = note_tracks.get(note_id) if isinstance(note_id, str) else None
                    if track_id is None:
                        raise NoteNotFound(f"operation {index}: note {note_id!r} not found")
                    if kind == "delete":
                        del tracks[track_id][note_id]
                        del note_tracks[note_id]
                        continue
                    allowed = {"pitch", "startTick", "durationTicks", "velocity"}
                    extra = set(op) - allowed - {"op", "noteId"}
                    if extra:
                        raise InvalidOperation(
                            f"operation {index}: unknown fields {', '.join(sorted(extra))}"
                        )
                    current = tracks[track_id][note_id].to_json_dict()
                    patch = {k: op[k] for k in allowed if k in op}
                    tracks[track_id][note_id] = self._build(Note, **{**current, **patch})
                else:
                    raise InvalidOperation(f"operation {index}: unknown op {kind!r}")
            new_tracks = [_with(t, notes=_sorted(tracks[t.id].values())) for t in score.tracks]
            return _with(score, tracks=new_tracks), brief, tuple(ids.created)

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Edited notes ({len(operations)} operations)",
        )

    # ------------------------------------------------------------- expression

    def _require_sampler(self, binding: SamplerBinding) -> None:
        if self.samplers is None:
            raise InvalidOperation(
                "sampled sources are unavailable: no sampler registry configured"
            )
        self.samplers.require(binding.patch_id, binding.patch_sha256)

    def apply_performance(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        start_tick: int = 0,
        end_tick: int | None = None,
        seed: int = 1,
        timing_ticks: int = 8,
        velocity_variation: int = 4,
        breath_ticks: int = 120,
        base: int = 96,
        peak: int = 112,
        swell: int = 8,
        vibrato_depth: int = 20,
        author: Author = "user",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Apply seeded note performance and expression in one undoable revision."""
        values = (
            seed,
            timing_ticks,
            velocity_variation,
            breath_ticks,
            base,
            peak,
            swell,
            vibrato_depth,
            start_tick,
        )
        if any(type(value) is not int for value in values) or (
            end_tick is not None and type(end_tick) is not int
        ):
            raise InvalidOperation("performance settings and range must be integers")
        human = HumanizeSettings(
            seed=seed,
            timing_ticks=timing_ticks,
            velocity_variation=velocity_variation,
            breath_ticks=breath_ticks,
        )
        expression = ExpressionSettings(
            base=base, peak=peak, swell=swell, vibrato_depth=vibrato_depth
        )
        _check_settings(human)
        _check_settings(expression)

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            lo, hi = _bounded_range(score, start_tick, end_tick)
            timeline = score.timeline
            notes = humanize(
                track.notes,
                ppq=timeline.ppq,
                bar_ticks=ticks_per_bar(
                    timeline.ppq, timeline.meter.numerator, timeline.meter.denominator
                ),
                beat_ticks=_beat_ticks(score),
                start=lo,
                end=hi,
                settings=human,
            )
            # Keep edited onsets inside the selected interval. Releases remain anchored.
            target_ids = {note.id for note in track.notes if lo <= note.start_tick < hi}
            notes = [
                _with(
                    note,
                    start_tick=max(lo, min(hi - 1, note.start_tick)),
                    duration_ticks=max(1, note.end_tick - max(lo, min(hi - 1, note.start_tick))),
                )
                if note.id in target_ids
                else note
                for note in notes
            ]
            curves = expression_curves(
                notes, ppq=timeline.ppq, start=lo, end=hi, settings=expression
            )
            if vibrato_depth == 0:
                curves["modulation"] = [(lo, 0)]
            automation = track.automation
            for lane, points in curves.items():
                automation = _replace_lane(automation, lane, lo, hi, points)
                # Restore the original held value on the final editable tick. This
                # preserves the following range without writing into an adjacent lock.
                original = track.automation.lanes()[lane]
                if hi < timeline.total_ticks and not any(p.tick == hi for p in original):
                    resting = AUTOMATION_LANES[lane][3]
                    held = next((p.value for p in reversed(original) if p.tick <= hi), resting)
                    automation = _replace_lane(automation, lane, hi - 1, hi, [(hi - 1, held)])
            updated = _with(track, notes=_sorted(notes), automation=automation)
            return _replace_track(score, updated), brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Applied performance to {track_id!r}",
        )

    def humanize_notes(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        start_tick: int = 0,
        end_tick: int | None = None,
        settings: HumanizeSettings | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Make notes starting in ``[start_tick, end_tick)`` sound performed, not typed.

        Seeded and deterministic (see :mod:`midimcp.music.expression`): small timing
        pushes, phrase-shaped velocities with metric accents, optional legato and
        breaths. Pitches never change.
        """
        settings = settings or HumanizeSettings()
        _check_settings(settings)

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            lo, hi = _bounded_range(score, start_tick, end_tick)
            t = score.timeline
            notes = humanize(
                track.notes,
                ppq=t.ppq,
                bar_ticks=ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator),
                beat_ticks=_beat_ticks(score),
                start=lo,
                end=hi,
                settings=settings,
            )
            return _replace_track(score, _with(track, notes=_sorted(notes))), brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Humanized {track_id!r}",
        )

    # ------------------------------------------------------ piano-roll edits

    def _edit_track(
        self,
        project_id: str,
        expected_revision: int,
        track_id: str,
        start_tick: int,
        end_tick: int | None,
        edit: Callable[[Score, list[Note], int, int], list[Note]],
        author: Author,
        operation_id: str | None,
        summary: str,
    ) -> OperationResult:
        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            lo, hi = _bounded_range(score, start_tick, end_tick)
            try:
                notes = edit(score, list(track.notes), lo, hi)
            except edits.EditError as exc:
                raise InvalidOperation(str(exc)) from exc
            return _replace_track(score, _with(track, notes=_sorted(notes))), brief, ()

        return self._mutate(project_id, expected_revision, change, author, operation_id, summary)

    def quantize_notes(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        grid_ticks: int,
        strength: float = 1.0,
        ends: bool = False,
        start_tick: int = 0,
        end_tick: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Snap note starts (and optionally ends) in the range toward a grid."""
        return self._edit_track(
            project_id,
            expected_revision,
            track_id,
            start_tick,
            end_tick,
            lambda score, notes, lo, hi: edits.quantize(
                notes,
                start=lo,
                end=hi,
                grid=grid_ticks,
                strength=strength,
                ends=ends,
                total_ticks=score.timeline.total_ticks,
            ),
            author,
            operation_id,
            f"Quantized {track_id!r} to {grid_ticks} ticks",
        )

    def apply_swing(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        grid_ticks: int,
        percent: float,
        start_tick: int = 0,
        end_tick: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Delay off-grid notes to give a straight line a shuffle."""
        return self._edit_track(
            project_id,
            expected_revision,
            track_id,
            start_tick,
            end_tick,
            lambda score, notes, lo, hi: edits.swing(
                notes, start=lo, end=hi, grid=grid_ticks, percent=percent
            ),
            author,
            operation_id,
            f"Swung {track_id!r} at {percent:g}%",
        )

    def transpose_notes(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        semitones: int = 0,
        scale_steps: int = 0,
        start_tick: int = 0,
        end_tick: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Shift pitches by semitones, or by steps of the song's scale (stays in key)."""
        if not semitones and not scale_steps:
            raise InvalidOperation("give semitones or scale_steps (not zero)")

        def edit(score: Score, notes: list[Note], lo: int, hi: int) -> list[Note]:
            tonality = score.tonality
            scale = scale_pitch_classes(tonality.tonic_pitch_class, tonality.mode)
            return edits.transpose(
                notes, start=lo, end=hi, semitones=semitones, scale_steps=scale_steps, scale=scale
            )

        amount = f"{semitones:+d} semitones" if semitones else f"{scale_steps:+d} scale steps"
        return self._edit_track(
            project_id,
            expected_revision,
            track_id,
            start_tick,
            end_tick,
            edit,
            author,
            operation_id,
            f"Transposed {track_id!r} {amount}",
        )

    def shape_velocity(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        shape: edits.VelocityShape,
        start_tick: int = 0,
        end_tick: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Velocity ramps (crescendo/decrescendo), scaling and metric accents."""

        def edit(score: Score, notes: list[Note], lo: int, hi: int) -> list[Note]:
            t = score.timeline
            return edits.shape_velocity(
                notes,
                start=lo,
                end=hi,
                shape=shape,
                bar_ticks=ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator),
                beat_ticks=_beat_ticks(score),
            )

        return self._edit_track(
            project_id,
            expected_revision,
            track_id,
            start_tick,
            end_tick,
            edit,
            author,
            operation_id,
            f"Shaped velocities of {track_id!r}",
        )

    def set_articulation(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        style: edits.Articulation,
        percent: float | None = None,
        max_legato_ticks: int | None = None,
        start_tick: int = 0,
        end_tick: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Set note lengths: legato, tenuto, portato, staccato, staccatissimo or percent."""
        return self._edit_track(
            project_id,
            expected_revision,
            track_id,
            start_tick,
            end_tick,
            lambda score, notes, lo, hi: edits.articulate(
                notes,
                start=lo,
                end=hi,
                style=style,
                percent=percent,
                max_legato_ticks=max_legato_ticks,
                total_ticks=score.timeline.total_ticks,
            ),
            author,
            operation_id,
            f"Set {style} articulation on {track_id!r}",
        )

    # ------------------------------------------------------------ generators

    def mix_snapshot(
        self,
        project_id: str,
        *,
        start_tick: int | None = None,
        end_tick: int | None = None,
        revision: int | None = None,
    ) -> dict:
        """Read-only mix estimate from the notes: placement, frequency pockets, overlaps."""
        from midimcp.mixmap import snapshot

        snap = (
            self.store.load_revision(project_id, revision)
            if revision is not None
            else self.store.load(project_id)
        )
        total = snap.score.timeline.total_ticks
        lo = 0 if start_tick is None else start_tick
        hi = total if end_tick is None else end_tick
        if not 0 <= lo < hi <= total:
            raise InvalidRange(f"range must satisfy 0 <= start < end <= {total}")
        return {"projectId": project_id, "revision": snap.revision, **snapshot(snap.score, lo, hi)}

    def get_mix(self, project_id: str, *, revision: int | None = None) -> dict:
        """Read-only mixer view: levels, pan, mute and solo, and automation ranges."""
        from midimcp.midi import gain_db_to_cc7, pan_to_cc10

        snap = (
            self.store.load_revision(project_id, revision)
            if revision is not None
            else self.store.load(project_id)
        )
        score = snap.score
        tracks = []
        for track in score.tracks:
            lanes = {}
            for lane, points in track.automation.lanes().items():
                if lane in ("volume", "pan", "expression", *SEND_FIELDS) and points:
                    values = [p.value for p in points]
                    lanes[lane] = {"points": len(points), "min": min(values), "max": max(values)}
            pitches = [n.pitch for n in track.notes]
            tracks.append(
                {
                    "trackId": track.id,
                    "name": track.name,
                    "role": track.role,
                    "instrumentId": track.instrument_id,
                    "gainDb": track.gain_db,
                    "volumeCc": gain_db_to_cc7(track.gain_db),
                    "pan": track.pan,
                    "panCc": pan_to_cc10(track.pan),
                    "mute": track.mute,
                    "solo": track.solo,
                    "reverbSend": track.reverb_send,
                    "chorusSend": track.chorus_send,
                    "brightness": track.brightness,
                    "effects": [fx.type for fx in track.effects],
                    "output": track.output,
                    "sends": [send.to_json_dict() for send in track.sends],
                    "audioClips": [clip.to_json_dict() for clip in track.audio_clips],
                    "audible": score.audible(track),
                    "notes": len(pitches),
                    "lowest": min(pitches, default=None),
                    "highest": max(pitches, default=None),
                    "automation": lanes,
                }
            )
        return {
            "projectId": project_id,
            "revision": snap.revision,
            "soloActive": score.solo_active,
            "tracks": tracks,
            "buses": [
                {
                    "busId": bus.id,
                    "name": bus.name,
                    "gainDb": bus.gain_db,
                    "mute": bus.mute,
                    "effects": [fx.type for fx in bus.effects],
                    "inputs": [t.id for t in score.tracks if t.output == bus.id],
                    "sends": [
                        {"trackId": t.id, "levelDb": s.level_db}
                        for t in score.tracks
                        for s in t.sends
                        if s.bus_id == bus.id
                    ],
                }
                for bus in score.buses
            ],
        }

    def suggest_progression(
        self,
        project_id: str,
        *,
        start_bar: int = 1,
        bars: int | None = None,
        mood: generators.Mood = "heroic",
        chords_per_bar: int = 1,
        ending: generators.Ending = "turnaround",
        seed: int = 0,
    ) -> dict:
        """Read-only: a chord chart in the song's key, plus the whole chart with it merged in."""
        snap = self.store.load(project_id)
        score = snap.score
        t = score.timeline
        bar_len = ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)
        song_bars = max(1, t.total_ticks // bar_len)
        if not 1 <= start_bar <= song_bars:
            raise InvalidRange(f"startBar must be 1-{song_bars}")
        count = bars if bars is not None else song_bars - start_bar + 1
        if start_bar + count - 1 > song_bars:
            raise InvalidRange(f"the song has {song_bars} bars; resize it with set_arrangement")
        try:
            chart = generators.suggest_progression(
                score,
                start_bar=start_bar,
                bars=count,
                mood=mood,
                chords_per_bar=chords_per_bar,
                ending=ending,
                seed=seed,
            )
        except (generators.GeneratorError, TheoryError) as exc:
            raise InvalidOperation(str(exc)) from exc
        lo, hi = (start_bar - 1) * bar_len, (start_bar - 1 + count) * bar_len
        kept = [
            h.to_json_dict()
            for h in score.harmony
            if h.start_tick + h.duration_ticks <= lo or h.start_tick >= hi
        ]
        merged = sorted(kept + chart, key=lambda h: h["startTick"])
        return {
            "projectId": project_id,
            "revision": snap.revision,
            "key": f"{score.tonality.display_spelling} {score.tonality.mode}",
            "chart": " | ".join(c["symbol"] for c in chart),
            "progression": chart,
            "mergedHarmony": merged,
        }

    def _generate(
        self,
        project_id: str,
        expected_revision: int,
        track_id: str,
        start_tick: int,
        end_tick: int | None,
        make: Callable[[Score, int, int], list[generators.Hit]],
        replace: bool,
        author: Author,
        operation_id: str | None,
        summary: str,
    ) -> OperationResult:
        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            if track.is_percussion:
                raise InvalidOperation(f"track {track_id!r} is percussion; pick a pitched track")
            lo, hi = _bounded_range(score, start_tick, end_tick)
            try:
                hits = make(score, lo, hi)
            except (generators.GeneratorError, TheoryError) as exc:
                raise InvalidOperation(str(exc)) from exc
            ids = _NoteIds(score)
            total = score.timeline.total_ticks
            new = [
                Note(
                    id=ids.next(),
                    pitch=h.pitch,
                    start_tick=h.start_tick,
                    duration_ticks=max(1, min(h.duration_ticks, total - h.start_tick)),
                    velocity=h.velocity,
                )
                for h in hits
            ]
            kept = [n for n in track.notes if not (replace and lo <= n.start_tick < hi)]
            updated = _with(track, notes=_sorted(kept + new))
            return _replace_track(score, updated), brief, tuple(ids.created)

        return self._mutate(project_id, expected_revision, change, author, operation_id, summary)

    def voice_chords(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        start_tick: int = 0,
        end_tick: int | None = None,
        replace: bool = True,
        author: Author = "agent",
        operation_id: str | None = None,
        **settings: Any,
    ) -> OperationResult:
        """Write voice-led chords from the chord chart into a track."""
        return self._generate(
            project_id,
            expected_revision,
            track_id,
            start_tick,
            end_tick,
            lambda score, lo, hi: generators.voice_chords(score, start=lo, end=hi, **settings),
            replace,
            author,
            operation_id,
            f"Voiced chords into {track_id!r}",
        )

    def arpeggiate(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        start_tick: int = 0,
        end_tick: int | None = None,
        replace: bool = True,
        author: Author = "agent",
        operation_id: str | None = None,
        **settings: Any,
    ) -> OperationResult:
        """Write an arpeggio of the chord chart into a track."""
        return self._generate(
            project_id,
            expected_revision,
            track_id,
            start_tick,
            end_tick,
            lambda score, lo, hi: generators.arpeggiate(score, start=lo, end=hi, **settings),
            replace,
            author,
            operation_id,
            f"Arpeggiated chords into {track_id!r}",
        )

    def generate_bassline(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        start_tick: int = 0,
        end_tick: int | None = None,
        replace: bool = True,
        author: Author = "agent",
        operation_id: str | None = None,
        **settings: Any,
    ) -> OperationResult:
        """Write a bassline that follows the chord chart into a track."""
        return self._generate(
            project_id,
            expected_revision,
            track_id,
            start_tick,
            end_tick,
            lambda score, lo, hi: generators.generate_bassline(score, start=lo, end=hi, **settings),
            replace,
            author,
            operation_id,
            f"Generated a {settings.get('style', 'root_fifth')} bassline in {track_id!r}",
        )

    def snap_to_scale(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        target: Literal["scale", "chord"] = "scale",
        min_duration_ticks: int = 0,
        prefer: Literal["down", "up"] = "down",
        start_tick: int = 0,
        end_tick: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> tuple[OperationResult, list[dict]]:
        """Move out-of-key (or non-chord) notes to the nearest allowed pitch."""
        moved: list[dict] = []

        def edit(score: Score, notes: list[Note], lo: int, hi: int) -> list[Note]:
            result, changes = harmony.snap_notes(
                score,
                notes,
                start=lo,
                end=hi,
                target=target,
                min_duration=min_duration_ticks,
                prefer=prefer,
            )
            moved.extend(changes)
            return result

        result = self._edit_track(
            project_id,
            expected_revision,
            track_id,
            start_tick,
            end_tick,
            edit,
            author,
            operation_id,
            f"Snapped {track_id!r} to the {target}",
        )
        return result, moved

    def check_against_chords(
        self,
        project_id: str,
        *,
        track_ids: Sequence[str] | None = None,
        start_tick: int = 0,
        end_tick: int | None = None,
        revision: int | None = None,
    ) -> dict:
        """Read-only: held non-chord tones and semitone clashes between parts."""
        snap = (
            self.store.load_revision(project_id, revision)
            if revision is not None
            else self.store.load(project_id)
        )
        lo, hi = _bounded_range(snap.score, start_tick, end_tick)
        try:
            report = harmony.check_against_chords(snap.score, track_ids=track_ids, start=lo, end=hi)
        except ValueError as exc:
            raise InvalidOperation(str(exc)) from exc
        return {"projectId": project_id, "revision": snap.revision, **report}

    def shape_expression(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        start_tick: int = 0,
        end_tick: int | None = None,
        settings: ExpressionSettings | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Write phrase swells (expression) and delayed vibrato on held notes (modulation).

        Replaces the track's expression points, and its modulation points unless
        ``vibrato_depth`` is 0, inside ``[start_tick, end_tick)``.
        """
        settings = settings or ExpressionSettings()
        _check_settings(settings)

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            lo, hi = _bounded_range(score, start_tick, end_tick)
            curves = expression_curves(
                track.notes, ppq=score.timeline.ppq, start=lo, end=hi, settings=settings
            )
            automation = track.automation
            for lane, points in curves.items():
                automation = _replace_lane(automation, lane, lo, hi, points)
            return _replace_track(score, _with(track, automation=automation)), brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Shaped expression of {track_id!r}",
        )

    def set_automation(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        lane: str,
        start_tick: int,
        end_tick: int,
        points: Sequence[dict[str, Any]],
        interpolate_ramps: bool = False,
        resolution_ticks: int = 60,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Replace one lane's points inside ``[start_tick, end_tick)``.

        ``points`` are ``{"tick", "value"}``; an empty list clears the range. With
        ``interpolate_ramps`` the points are joined by straight ramps.
        Sustain range edits restore the previous pedal setting at the end boundary.
        """
        if lane not in AUTOMATION_LANES:
            raise InvalidOperation(f"lane must be one of {', '.join(AUTOMATION_LANES)}")
        if start_tick < 0 or end_tick <= start_tick:
            raise InvalidRange("range must satisfy 0 <= startTick < endTick")
        pairs = []
        for index, raw in enumerate(points):
            tick, value = raw.get("tick"), raw.get("value")
            extra = set(raw) - {"tick", "value"}
            if type(tick) is not int or type(value) is not int or extra:
                raise InvalidOperation(f"point {index}: needs integer 'tick' and 'value' only")
            if not start_tick <= tick < end_tick:
                raise InvalidRange(
                    f"point {index}: tick {tick} is outside [{start_tick}, {end_tick})"
                )
            pairs.append((tick, value))
        if len({t for t, _ in pairs}) != len(pairs):
            raise InvalidOperation("two points share a tick")
        if interpolate_ramps:
            if not 10 <= resolution_ticks <= 480:
                raise InvalidOperation("resolutionTicks must be 10-480")
            pairs = interpolate(pairs, resolution_ticks)
        else:
            pairs = sorted(pairs)

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            if lane in SEND_FIELDS and track.sampler is not None and pairs:
                raise InvalidOperation(
                    f"sampled track {track_id!r} ignores the {lane} lane (GM tracks only)"
                )
            if end_tick > score.timeline.total_ticks:
                raise InvalidRange(f"endTick {end_tick} is past totalTicks")
            automation = _replace_lane(track.automation, lane, start_tick, end_tick, pairs)
            if lane == "sustain" and end_tick < score.timeline.total_ticks:
                # Range edits must not change the pedal setting in later bars.
                old_value = next(
                    (p.value for p in reversed(track.automation.sustain) if p.tick <= end_tick), 0
                )
                new_value = next(
                    (p.value for p in reversed(automation.sustain) if p.tick <= end_tick), 0
                )
                if old_value != new_value:
                    automation = _replace_lane(
                        automation, lane, end_tick, end_tick + 1, [(end_tick, old_value)]
                    )
            return _replace_track(score, _with(track, automation=automation)), brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Set {lane} of {track_id!r} [{start_tick}, {end_tick})",
        )

    # ------------------------------------------------------------- structure

    # ---------------------------------------------------------- bar editing

    def _arrange(
        self,
        project_id: str,
        expected_revision: int,
        edit: Callable[[Score, arrange.NewId], Score],
        author: Author,
        operation_id: str | None,
        summary: str,
    ) -> OperationResult:
        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            ids = _NoteIds(score)
            try:
                edited = edit(score, ids.next)
                edited = Score.model_validate(edited.to_json_dict())
            except (arrange.ArrangeError, pattern_ops.PatternError, ValidationError) as exc:
                raise InvalidOperation(str(exc)) from exc
            tracks = [_with(t, notes=_sorted(list(t.notes))) for t in edited.tracks]
            return _with(edited, tracks=tracks), brief, tuple(ids.created)

        return self._mutate(project_id, expected_revision, change, author, operation_id, summary)

    def insert_bars(
        self,
        project_id: str,
        *,
        expected_revision: int,
        at_tick: int,
        length_ticks: int,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Open empty time at ``at_tick``; later music, chords, sections and the loop move back."""
        return self._arrange(
            project_id,
            expected_revision,
            lambda score, _new: arrange.insert_space(score, at_tick, length_ticks),
            author,
            operation_id,
            f"Inserted {length_ticks} ticks at {at_tick}",
        )

    def delete_bars(
        self,
        project_id: str,
        *,
        expected_revision: int,
        start_tick: int,
        end_tick: int,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Cut ``[start_tick, end_tick)`` out of the song and close the gap."""
        return self._arrange(
            project_id,
            expected_revision,
            lambda score, _new: arrange.remove_span(score, start_tick, end_tick),
            author,
            operation_id,
            f"Deleted [{start_tick}, {end_tick})",
        )

    def duplicate_bars(
        self,
        project_id: str,
        *,
        expected_revision: int,
        start_tick: int,
        end_tick: int,
        to_tick: int,
        mode: arrange.Mode = "insert",
        copy_section: bool = True,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Copy a range to ``to_tick``, inserting it (later music moves back) or overwriting.

        With ``copy_section`` and insert mode, a range that is exactly one section gets
        a new section entry for the copy (same label, id with ``-2``, ``-3``...).
        """

        def edit(score: Score, new_id: arrange.NewId) -> Score:
            edited = arrange.duplicate(score, start_tick, end_tick, to_tick, mode, new_id)
            source = next(
                (
                    s
                    for s in score.sections
                    if s.start_tick == start_tick and s.end_tick == end_tick
                ),
                None,
            )
            if not (copy_section and mode == "insert" and source is not None):
                return edited
            taken = {s.id for s in edited.sections}
            n = 2
            while f"{source.id}-{n}" in taken:
                n += 1
            copy = Section(
                id=f"{source.id}-{n}",
                label=source.label,
                start_tick=to_tick,
                end_tick=to_tick + end_tick - start_tick,
            )
            if any(
                s.start_tick < copy.end_tick and s.end_tick > copy.start_tick
                for s in edited.sections
            ):
                return edited  # pasted inside another section: leave the form as it is
            sections = sorted([*edited.sections, copy], key=lambda s: s.start_tick)
            return _with(edited, sections=sections)

        return self._arrange(
            project_id,
            expected_revision,
            edit,
            author,
            operation_id,
            f"Duplicated [{start_tick}, {end_tick}) to {to_tick} ({mode})",
        )

    def move_bars(
        self,
        project_id: str,
        *,
        expected_revision: int,
        start_tick: int,
        end_tick: int,
        to_tick: int,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Move a range so it starts at ``to_tick`` (measured before the move)."""
        return self._arrange(
            project_id,
            expected_revision,
            lambda score, new_id: arrange.move(score, start_tick, end_tick, to_tick, new_id),
            author,
            operation_id,
            f"Moved [{start_tick}, {end_tick}) to {to_tick}",
        )

    # ------------------------------------------------------ patterns, markers

    def save_pattern(
        self,
        project_id: str,
        *,
        expected_revision: int,
        pattern_id: str,
        name: str | None = None,
        from_track_id: str | None = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        notes: Sequence[dict[str, Any]] | None = None,
        length_ticks: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Create or replace a pattern, from a track range or from given notes.

        Replacing a pattern rewrites the notes of every placement of it.
        """
        if (from_track_id is None) == (notes is None):
            raise InvalidOperation("give from_track_id with a range, or notes, not both")

        def edit(score: Score, new_id: arrange.NewId) -> Score:
            label = name or (
                existing.name if (existing := score.pattern(pattern_id)) else pattern_id
            )
            if from_track_id is not None:
                if start_tick is None or end_tick is None or end_tick <= start_tick:
                    raise InvalidRange("capturing a pattern needs a range")
                pattern = pattern_ops.capture(
                    score,
                    pattern_id=pattern_id,
                    name=label,
                    track_id=from_track_id,
                    start=start_tick,
                    end=end_tick,
                )
            else:
                raw = [self._build(PatternNote, **n) for n in notes or ()]
                length = length_ticks or max(
                    (n.start_tick + n.duration_ticks for n in raw), default=0
                )
                if length <= 0:
                    raise InvalidOperation("a pattern needs notes or length_ticks")
                pattern = self._build(
                    Pattern,
                    id=pattern_id,
                    name=label,
                    lengthTicks=length,
                    notes=[n.to_json_dict() for n in raw],
                )
            return pattern_ops.save(score, pattern, new_id)

        return self._arrange(
            project_id,
            expected_revision,
            edit,
            author,
            operation_id,
            f"Saved pattern {pattern_id!r}",
        )

    def place_pattern(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        pattern_id: str,
        start_tick: int,
        transpose: int = 0,
        repeat: int = 1,
        replace: bool = True,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> tuple[OperationResult, list[str]]:
        """Stamp a pattern onto a track (``repeat`` times back to back)."""
        created: list[str] = []

        def edit(score: Score, new_id: arrange.NewId) -> Score:
            placed, ids = pattern_ops.place(
                score,
                track_id=track_id,
                pattern_id=pattern_id,
                start=start_tick,
                transpose=transpose,
                repeat=repeat,
                replace=replace,
                new_id=new_id,
                new_placement_id=pattern_ops.placement_id_factory(score),
            )
            created.extend(ids)
            return placed

        result = self._arrange(
            project_id,
            expected_revision,
            edit,
            author,
            operation_id,
            f"Placed pattern {pattern_id!r} on {track_id!r}",
        )
        return result, created

    def remove_placements(
        self,
        project_id: str,
        *,
        expected_revision: int,
        placement_ids: Sequence[str],
        keep_notes: bool = True,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Unlink placements (keep_notes) or delete them with their notes."""
        return self._arrange(
            project_id,
            expected_revision,
            lambda score, _new: pattern_ops.remove_placements(
                score, placement_ids, keep_notes=keep_notes
            ),
            author,
            operation_id,
            f"Removed placements {', '.join(placement_ids)}",
        )

    def delete_pattern(
        self,
        project_id: str,
        *,
        expected_revision: int,
        pattern_id: str,
        keep_notes: bool = True,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Delete a pattern and its placements (their notes stay unless keep_notes is false)."""
        return self._arrange(
            project_id,
            expected_revision,
            lambda score, _new: pattern_ops.delete(score, pattern_id, keep_notes=keep_notes),
            author,
            operation_id,
            f"Deleted pattern {pattern_id!r}",
        )

    def set_markers(
        self,
        project_id: str,
        *,
        expected_revision: int,
        markers: Sequence[dict[str, Any]],
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Replace the song's point markers (cues such as "boss enters")."""

        def edit(score: Score, _new: arrange.NewId) -> Score:
            built = sorted(
                (self._build(Marker, **m) for m in markers), key=lambda m: (m.tick, m.id)
            )
            for marker in built:
                if marker.tick >= score.timeline.total_ticks:
                    raise InvalidRange(f"marker {marker.label!r} is past the song end")
            if len({m.id for m in built}) != len(built):
                raise InvalidOperation("marker ids must be unique")
            return _with(score, markers=built)

        return self._arrange(
            project_id, expected_revision, edit, author, operation_id, "Set markers"
        )

    def place_sfx(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        sfx_id: str,
        start_ticks: Sequence[int],
        sfx_revision: int | None = None,
        gain_db: float = 0.0,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> tuple[OperationResult, list[str]]:
        """Place a saved sound effect on a track as one-shot audio clips, one per start
        tick. The clips pin ``sfx_revision`` (default: the sound's latest revision)."""
        if self.sfx is None:
            raise InvalidOperation("sound effects are unavailable")
        if not start_ticks:
            raise InvalidOperation("give at least one start tick")
        try:
            snap = self.sfx.load(sfx_id, sfx_revision)
        except Exception as exc:
            raise InvalidOperation(f"{exc}; see list_sfx") from exc
        pinned = snap.revision
        created: list[str] = []

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            total = score.timeline.total_ticks
            bad = [t for t in start_ticks if not 0 <= t < total]
            if bad:
                raise InvalidRange(f"start ticks must be inside the song [0, {total}): {bad}")
            new_id = arrange.clip_id_factory(score)
            clips = [
                self._build(
                    AudioClip,
                    id=new_id(),
                    sfx_id=sfx_id,
                    sfx_revision=pinned,
                    start_tick=tick,
                    gain_db=gain_db,
                )
                for tick in sorted(start_ticks)
            ]
            created[:] = [c.id for c in clips]
            merged = sorted([*track.audio_clips, *clips], key=lambda c: (c.start_tick, c.id))
            data = {**track.to_json_dict(), "audioClips": [c.to_json_dict() for c in merged]}
            updated = self._build(Track, **data)
            return _replace_track(score, updated), brief, tuple(created)

        result = self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Placed sound effect {sfx_id!r} r{pinned} on {track_id!r} "
            f"({len(start_ticks)} clip(s))",
        )
        return result, created

    def remove_sfx_clips(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        clip_ids: Sequence[str] | None = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> tuple[OperationResult, list[str]]:
        """Remove audio clips by id, or every clip starting in ``[start_tick, end_tick)``."""
        if (clip_ids is None) == (start_tick is None and end_tick is None):
            raise InvalidOperation("give clip_ids or a tick range")
        removed: list[str] = []

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            if clip_ids is not None:
                unknown = sorted(set(clip_ids) - {c.id for c in track.audio_clips})
                if unknown:
                    raise InvalidOperation(f"track {track_id!r} has no clips {unknown}")
                gone = set(clip_ids)
            else:
                lo = start_tick or 0
                hi = score.timeline.total_ticks if end_tick is None else end_tick
                if not 0 <= lo < hi:
                    raise InvalidRange("range must satisfy 0 <= start < end")
                gone = {c.id for c in track.audio_clips if lo <= c.start_tick < hi}
            removed[:] = sorted(gone)
            kept = [c for c in track.audio_clips if c.id not in gone]
            return _replace_track(score, track.model_copy(update={"audio_clips": kept})), brief, ()

        result = self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Removed sound effect clips from {track_id!r}",
        )
        return result, removed

    def set_effects(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        effects: Sequence[dict[str, Any]] | None = None,
        preset: str | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Replace a track's audio effect chain: a named ``preset`` or an explicit list
        (``[]`` clears). Effects run in order on the track's stem in audio renders."""
        if (effects is None) == (preset is None):
            raise InvalidOperation("give either preset or effects")
        chain = _effect_chain(effects, preset)

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            data = track.to_json_dict()
            data["effectAutomation"] = _lanes_for(track, chain)
            updated = self._build(Track, **{**data, "effects": chain})
            return _replace_track(score, updated), brief, ()

        what = f"preset {preset!r}" if preset else f"{len(chain)} effect(s)"
        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Set {what} on track {track_id!r}",
        )

    def set_bus(
        self,
        project_id: str,
        *,
        expected_revision: int,
        bus_id: str,
        name: str | None = None,
        effects: Sequence[dict[str, Any]] | None = None,
        preset: str | None = None,
        gain_db: float | None = None,
        mute: bool | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Create or change a bus. Omitted settings keep their value (a new bus starts
        with no effects at 0 dB). ``preset`` or ``effects`` replaces its chain."""
        if effects is not None and preset is not None:
            raise InvalidOperation("give preset or effects, not both")
        chain = None if effects is None and preset is None else _effect_chain(effects, preset)

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            existing = score.bus(bus_id)
            data: dict[str, Any] = (
                existing.to_json_dict()
                if existing
                else {"id": bus_id, "name": bus_id.replace("-", " ").title()}
            )
            if existing is None and len(score.buses) >= MAX_BUSES:
                raise InvalidOperation(f"a song has at most {MAX_BUSES} buses")
            for key, value in (("name", name), ("gainDb", gain_db), ("mute", mute)):
                if value is not None:
                    data[key] = float(value) if key == "gainDb" else value
            if chain is not None:
                data["effects"] = chain
                if existing is not None:
                    data["effectAutomation"] = _lanes_for(existing, chain)
            bus = self._build(Bus, **data)
            buses = [bus if b.id == bus_id else b for b in score.buses]
            if existing is None:
                buses.append(bus)
            return _with(score, buses=[b.model_dump() for b in buses]), brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Set bus {bus_id!r}",
        )

    def remove_bus(
        self,
        project_id: str,
        *,
        expected_revision: int,
        bus_id: str,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Delete a bus; tracks that output to it go back to the master mix and their
        sends to it are removed."""

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            if score.bus(bus_id) is None:
                raise InvalidOperation(f"bus {bus_id!r} not found")
            tracks = [
                _with(
                    t,
                    output=None if t.output == bus_id else t.output,
                    sends=[s.model_dump() for s in t.sends if s.bus_id != bus_id],
                )
                for t in score.tracks
            ]
            buses = [b.model_dump() for b in score.buses if b.id != bus_id]
            return _with(score, tracks=[t.model_dump() for t in tracks], buses=buses), brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Removed bus {bus_id!r}",
        )

    def set_track_routing(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        output: str | None = None,
        set_output: bool = False,
        sends: Sequence[dict[str, Any]] | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Route a track to a bus (``set_output`` with ``output`` a bus id, or None for
        the master mix) and/or replace its sends (``[{busId, levelDb}]``; ``[]`` clears)."""
        if not set_output and sends is None:
            raise InvalidOperation("give output or sends")

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            track = _require_track(score, track_id)
            data = track.to_json_dict()
            if set_output:
                data["output"] = output
            if sends is not None:
                data["sends"] = [{_camel(k): v for k, v in raw.items()} for raw in sends]
            return _replace_track(score, self._build(Track, **data)), brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Routed track {track_id!r}",
        )

    def set_effect_automation(
        self,
        project_id: str,
        *,
        expected_revision: int,
        owner_id: str,
        effect: int,
        param: str,
        start_tick: int,
        end_tick: int,
        points: Sequence[dict[str, Any]],
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Replace one effect parameter's points inside ``[start_tick, end_tick)`` on a
        track or bus (values glide between points). An empty list clears the range; a
        lane left with no points is removed."""
        if start_tick < 0 or end_tick <= start_tick:
            raise InvalidRange("range must satisfy 0 <= startTick < endTick")
        pairs = []
        for index, raw in enumerate(points):
            tick, value = raw.get("tick"), raw.get("value")
            if (
                type(tick) is not int
                or not isinstance(value, int | float)
                or set(raw)
                - {
                    "tick",
                    "value",
                }
            ):
                raise InvalidOperation(f"point {index}: needs integer 'tick' and number 'value'")
            if not start_tick <= tick < end_tick:
                raise InvalidRange(
                    f"point {index}: tick {tick} is outside [{start_tick}, {end_tick})"
                )
            pairs.append((tick, float(value)))
        if len({t for t, _ in pairs}) != len(pairs):
            raise InvalidOperation("two points share a tick")

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            if end_tick > score.timeline.total_ticks:
                raise InvalidRange(f"endTick {end_tick} is past totalTicks")
            owner = _require_owner(score, owner_id)
            lanes = [lane.to_json_dict() for lane in owner.effect_automation]
            current = next(
                (lane for lane in lanes if (lane["effect"], lane["param"]) == (effect, param)),
                None,
            )
            kept = [
                p
                for p in (current or {}).get("points", [])
                if not start_tick <= p["tick"] < end_tick
            ]
            merged = sorted(
                kept + [{"tick": t, "value": v} for t, v in pairs], key=lambda p: p["tick"]
            )
            lanes = [lane for lane in lanes if lane is not current]
            if merged:
                lanes.append({"effect": effect, "param": param, "points": merged})
            lanes.sort(key=lambda lane: (lane["effect"], lane["param"]))
            return _replace_owner(score, owner, effectAutomation=lanes), brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Automated effect {effect} {param} on {owner_id!r}",
        )

    def automate_curve(
        self,
        project_id: str,
        *,
        expected_revision: int,
        owner_id: str,
        start_tick: int,
        end_tick: int,
        shape: str,
        from_value: float,
        to_value: float,
        lane: str | None = None,
        effect: int | None = None,
        param: str | None = None,
        cycles: float = 1.0,
        steps: int = 4,
        resolution_ticks: int = 120,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Draw a shaped curve (linear, exponential, sine, triangle, square, steps) over a
        range: on a MIDI lane of a track (``lane``) or on an effect parameter of a track
        or bus (``effect`` index and ``param``). Replaces the points in the range."""
        from midimcp.music.curves import curve_points

        if (lane is None) == (effect is None or param is None):
            raise InvalidOperation("give lane, or effect and param")
        if not 10 <= resolution_ticks <= 3840:
            raise InvalidOperation("resolutionTicks must be 10-3840")
        if not 0 < cycles <= 64 or not 2 <= steps <= 64:
            raise InvalidOperation("cycles must be 0-64 and steps 2-64")
        try:
            raw = curve_points(
                start_tick,
                end_tick,
                shape,
                from_value,
                to_value,
                cycles=cycles,
                steps=steps,
                resolution=resolution_ticks,
            )
        except ValueError as exc:
            raise InvalidOperation(str(exc)) from exc
        if lane is not None:
            if lane not in AUTOMATION_LANES:
                raise InvalidOperation(f"lane must be one of {', '.join(AUTOMATION_LANES)}")
            _, low, high, _ = AUTOMATION_LANES[lane]
            points, last = [], None
            for tick, value in raw:
                level = max(low, min(high, round(value)))
                if level != last:  # MIDI lanes are steps: repeats add nothing
                    points.append({"tick": tick, "value": level})
                    last = level
            return self.set_automation(
                project_id,
                expected_revision=expected_revision,
                track_id=owner_id,
                lane=lane,
                start_tick=start_tick,
                end_tick=end_tick,
                points=points,
                author=author,
                operation_id=operation_id,
            )
        return self.set_effect_automation(
            project_id,
            expected_revision=expected_revision,
            owner_id=owner_id,
            effect=effect,
            param=param,
            start_tick=start_tick,
            end_tick=end_tick,
            points=[{"tick": t, "value": round(v, 6)} for t, v in raw],
            author=author,
            operation_id=operation_id,
        )

    def set_tempo_map(
        self,
        project_id: str,
        *,
        expected_revision: int,
        points: Sequence[dict[str, Any]],
        resolution_ticks: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Replace the tempo map. Each point is ``{tick, bpm, rampToNext}``.

        A point at tick 0 sets the starting tempo (otherwise it is kept). With
        ``rampToNext`` the tempo glides in a straight line (in BPM) to the next
        point, stored as steps every ``resolution_ticks`` (default one beat).
        An empty list removes every tempo change.
        """

        def edit(score: Score, _new: arrange.NewId) -> Score:
            t = score.timeline
            step = resolution_ticks or t.ppq * 4 // t.meter.denominator
            if step < 1:
                raise InvalidOperation("resolution_ticks must be positive")
            parsed = []
            for raw in points:
                tick, bpm = raw.get("tick"), raw.get("bpm")
                if (
                    not isinstance(tick, int)
                    or isinstance(tick, bool)
                    or not 0 <= tick < t.total_ticks
                ):
                    raise InvalidRange(f"tempo point tick must be 0-{t.total_ticks - 1}")
                if not isinstance(bpm, int | float) or not 10 <= bpm <= 600:
                    raise InvalidOperation("bpm must be 10-600")
                parsed.append((tick, float(bpm), bool(raw.get("rampToNext", False))))
            parsed.sort(key=lambda p: p[0])
            if len({p[0] for p in parsed}) != len(parsed):
                raise InvalidOperation("two tempo points share a tick")
            if parsed and parsed[-1][2]:
                raise InvalidOperation("the last tempo point has no next point to ramp to")
            steps: dict[int, int] = {}
            for i, (tick, bpm, ramp) in enumerate(parsed):
                steps[tick] = bpm_to_tempo_us(bpm)
                if ramp:
                    end_tick, end_bpm, _ = parsed[i + 1]
                    for at in range(tick + step, end_tick, step):
                        share = (at - tick) / (end_tick - tick)
                        steps[at] = bpm_to_tempo_us(bpm + (end_bpm - bpm) * share)
            start = steps.pop(0, t.tempo_us_per_quarter)
            changes, current = [], start
            for tick in sorted(steps):
                if steps[tick] != current:
                    changes.append(TempoChange(tick=tick, tempo_us_per_quarter=steps[tick]))
                    current = steps[tick]
            timeline = _with(t, tempo_us_per_quarter=start, tempo_changes=changes)
            return _with(score, timeline=timeline)

        return self._arrange(
            project_id, expected_revision, edit, author, operation_id, "Set the tempo map"
        )

    def set_arrangement(
        self,
        project_id: str,
        *,
        expected_revision: int,
        sections: Sequence[dict[str, Any]] | None = None,
        harmony: Sequence[dict[str, Any]] | None = None,
        bars: int | None = None,
        loop: dict[str, Any] | None = None,
        loop_enabled: bool | None = None,
        loop_start_bar: int | None = None,
        loop_end_bar: int | None = None,
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Replace form, resize the song, or set the loop.

        Bar loop fields are one-based inclusive and converted after the revision
        guard using this score's meter. They cannot combine with ``loop``.
        """
        bar_loop = any(v is not None for v in (loop_enabled, loop_start_bar, loop_end_bar))
        if loop is not None and bar_loop:
            raise InvalidOperation("give loop or loop bar fields, not both")
        for name, value in (
            ("bars", bars),
            ("loopStartBar", loop_start_bar),
            ("loopEndBar", loop_end_bar),
        ):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100_000
            ):
                raise InvalidOperation(f"{name} must be an integer in 1..100000")
        if loop_enabled is not None and not isinstance(loop_enabled, bool):
            raise InvalidOperation("loopEnabled must be a boolean")
        if sections is None and harmony is None and bars is None and loop is None and not bar_loop:
            raise InvalidOperation("nothing to change")

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            updates: dict[str, Any] = {}
            if sections is not None:
                updates["sections"] = [self._build(Section, **s) for s in sections]
            if harmony is not None:
                updates["harmony"] = [self._build(HarmonyEvent, **h) for h in harmony]
            timeline = score.timeline
            if bars is not None:
                if bars < 1:
                    raise InvalidOperation("bars must be >= 1")
                t = score.timeline
                total = bars * ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)
                old_loop = timeline.loop
                if old_loop.end_tick == timeline.total_ticks:
                    old_loop = _with(old_loop, end_tick=total)
                timeline = _with(timeline, total_ticks=total, loop=old_loop)
            if loop is not None:
                timeline = _with(timeline, loop=self._build(LoopRegion, **loop))
            if bar_loop:
                bar = ticks_per_bar(
                    timeline.ppq, timeline.meter.numerator, timeline.meter.denominator
                )
                current_loop = timeline.loop
                start = (
                    (loop_start_bar - 1) * bar
                    if loop_start_bar is not None
                    else current_loop.start_tick
                )
                end = (
                    loop_end_bar * bar
                    if loop_end_bar is not None
                    else current_loop.end_tick or timeline.total_ticks
                )
                if not 0 <= start < end <= timeline.total_ticks:
                    raise InvalidRange("loop bars must define a nonempty range within the song")
                timeline = _with(
                    timeline,
                    loop=self._build(
                        LoopRegion,
                        enabled=(
                            loop_enabled if loop_enabled is not None else current_loop.enabled
                        ),
                        start_tick=start,
                        end_tick=end,
                    ),
                )
            updates["timeline"] = timeline
            return _with(score, **updates), brief, ()

        return self._mutate(
            project_id, expected_revision, change, author, operation_id, "Updated arrangement"
        )

    def update_brief(
        self,
        project_id: str,
        *,
        expected_revision: int,
        changes: dict[str, Any],
        author: Author = "agent",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Change brief fields (camelCase or snake_case). Locks change via lock/unlock."""

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            data = brief.to_json_dict()
            for key, value in changes.items():
                if key in {"locks", "schemaVersion", "schema_version"}:
                    raise InvalidOperation(f"{key} cannot be changed with update_brief")
                data[_camel(key)] = value
            return score, self._build(Brief, **data), ()

        return self._mutate(
            project_id, expected_revision, change, author, operation_id, "Updated brief"
        )

    # ----------------------------------------------------------------- locks

    def lock(
        self,
        project_id: str,
        *,
        expected_revision: int,
        track_id: str,
        start_tick: int | None = None,
        end_tick: int | None = None,
        reason: str | None = None,
        author: Author = "user",
        operation_id: str | None = None,
    ) -> OperationResult:
        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            _require_track(score, track_id)
            existing = {lock.id for lock in brief.locks}
            n = 1
            while f"lock-{n}" in existing:
                n += 1
            new_lock = self._build(
                Lock,
                id=f"lock-{n}",
                track_id=track_id,
                start_tick=start_tick,
                end_tick=end_tick,
                reason=reason,
            )
            return score, _with(brief, locks=[*brief.locks, new_lock]), (new_lock.id,)

        return self._mutate(
            project_id, expected_revision, change, author, operation_id, f"Locked {track_id!r}"
        )

    def unlock(
        self,
        project_id: str,
        *,
        expected_revision: int,
        lock_id: str,
        author: Author = "user",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Remove a lock. Only users may unlock; agents are refused."""
        if author != "user":
            raise InvalidOperation("only the user can remove locks")

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            if lock_id not in {lock.id for lock in brief.locks}:
                raise InvalidOperation(f"lock {lock_id!r} not found")
            locks = [lock for lock in brief.locks if lock.id != lock_id]
            return score, _with(brief, locks=locks), ()

        return self._mutate(
            project_id, expected_revision, change, author, operation_id, f"Unlocked {lock_id!r}"
        )

    # --------------------------------------------------------------- history

    def restore_revision(
        self,
        project_id: str,
        *,
        expected_revision: int,
        revision: int,
        author: Author = "user",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Make an old revision's score the new head. History is kept; locks still apply."""
        old = self.store.load_revision(project_id, revision)

        def change(score: Score, brief: Brief) -> tuple[Score, Brief, tuple[str, ...]]:
            return old.score, brief, ()

        return self._mutate(
            project_id,
            expected_revision,
            change,
            author,
            operation_id,
            f"Restored revision {revision}",
        )

    def undo(
        self,
        project_id: str,
        *,
        expected_revision: int,
        author: Author = "user",
        operation_id: str | None = None,
    ) -> OperationResult:
        """Restore the revision before the head (as a new head revision)."""
        if expected_revision <= 1:
            raise InvalidOperation("nothing to undo")
        return self.restore_revision(
            project_id,
            expected_revision=expected_revision,
            revision=expected_revision - 1,
            author=author,
            operation_id=operation_id,
        )

    # -------------------------------------------------------------- plumbing

    def _mutate(
        self,
        project_id: str,
        expected_revision: int,
        change: Callable[[Score, Brief], tuple[Score, Brief, tuple[str, ...]]],
        author: Author,
        operation_id: str | None,
        default_summary: str,
    ) -> OperationResult:
        if operation_id is not None:
            replay = self.store.find_operation(project_id, operation_id)
            if replay is not None:
                return self._result(replay, None)
        current = self.store.load(project_id)
        if expected_revision != current.revision:
            raise RevisionConflict(project_id, expected_revision, current.revision)
        try:
            score, brief, created = change(current.score, current.brief)
        except ValidationError as exc:
            raise InvalidOperation(_validation_message(exc)) from exc
        if score.schema_version != SCORE_SCHEMA_VERSION:
            score = _with(score, schema_version=SCORE_SCHEMA_VERSION)
        check_locks(current.score, score, current.brief)
        for track in score.tracks:
            previous = current.score.track(track.id)
            if track.sampler is not None and (
                previous is None or track.sampler != previous.sampler
            ):
                self._require_sampler(track.sampler)
        summary = summarize_changes(current.score, score)
        text = summary.text if summary.text != "No changes" else default_summary
        result = self.store.commit(
            project_id,
            expected_revision=expected_revision,
            score=score,
            brief=brief,
            summary=text,
            author=author,
            operation_id=operation_id,
        )
        return self._result(result, None if result.replayed else summary, created)

    @staticmethod
    def _result(
        result: CommitResult, summary: ChangeSummary | None, created: tuple[str, ...] = ()
    ) -> OperationResult:
        return OperationResult(
            project_id=result.snapshot.project_id,
            revision=result.revision,
            summary=summary,
            validation=result.validation,
            replayed=result.replayed,
            created_ids=created,
        )

    @staticmethod
    def _build(model: type, **values: Any) -> Any:
        try:
            return model.model_validate(values)
        except ValidationError as exc:
            raise InvalidOperation(_validation_message(exc)) from exc

    def _note(self, raw: dict[str, Any], ids: _NoteIds) -> Note:
        data = {_camel(k): v for k, v in raw.items()}
        if "id" not in data or data["id"] is None:
            data["id"] = ids.next()
        else:
            ids.claim(data["id"])
        return self._build(Note, **data)

    @staticmethod
    def _free_track_id(score: Score, base: str) -> str:
        base = base[:56] or "track"
        candidate, n = base, 2
        while score.track(candidate) is not None:
            candidate = f"{base}-{n}"
            n += 1
        return candidate


class _NoteIds:
    """Allocates project-wide note IDs ``n<k>`` that never collide."""

    def __init__(self, score: Score) -> None:
        self.used = {n.id for t in score.tracks for n in t.notes}
        numbers = [
            int(m.group(1)) for i in self.used if (m := _GENERATED_NOTE_ID.match(i)) is not None
        ]
        self.counter = max(numbers, default=0)
        self.created: list[str] = []

    def next(self) -> str:
        while True:
            self.counter += 1
            candidate = f"n{self.counter}"
            if candidate not in self.used:
                self.used.add(candidate)
                self.created.append(candidate)
                return candidate

    def claim(self, note_id: str) -> None:
        if note_id in self.used:
            raise InvalidOperation(f"note id {note_id!r} already exists")
        self.used.add(note_id)
        self.created.append(note_id)


def _lanes_for(owner: Any, chain: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The owner's effect lanes that still fit ``chain``: same effect type at the index."""
    return [
        lane.to_json_dict()
        for lane in owner.effect_automation
        if lane.effect < len(chain)
        and chain[lane.effect].get("type") == owner.effects[lane.effect].type
    ]


def _require_owner(score: Score, owner_id: str) -> Any:
    owner = score.track(owner_id) or score.bus(owner_id)
    if owner is None:
        raise TrackNotFound(f"no track or bus {owner_id!r}")
    return owner


def _replace_owner(score: Score, owner: Any, **changes: Any) -> Score:
    data = {**owner.to_json_dict(), **changes}
    if isinstance(owner, Track):
        return _replace_track(score, Track.model_validate(data))
    bus = Bus.model_validate(data)
    return _with(score, buses=[bus if b.id == bus.id else b for b in score.buses])


def _effect_chain(
    effects: Sequence[dict[str, Any]] | None, preset: str | None
) -> list[dict[str, Any]]:
    from midimcp.effects import PRESETS

    if preset is not None:
        if preset not in PRESETS:
            raise InvalidOperation(f"unknown preset {preset!r}; one of {', '.join(PRESETS)}")
        return [dict(fx) for fx in PRESETS[preset][1]]
    return [{_camel(k): v for k, v in raw.items()} for raw in effects or []]


def _camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(part.title() for part in rest)


def _with(model: Any, **updates: Any) -> Any:
    data = {**model.model_dump(), **updates}
    return type(model).model_validate(data)


def _sorted(notes: list[Note]) -> list[Note]:
    return sorted(notes, key=lambda n: (n.start_tick, n.pitch, n.id))


def _check_settings(settings: HumanizeSettings | ExpressionSettings) -> None:
    try:
        settings.check()
    except ValueError as exc:
        raise InvalidOperation(str(exc)) from exc


def _bounded_range(score: Score, start_tick: int, end_tick: int | None) -> tuple[int, int]:
    total = score.timeline.total_ticks
    end = total if end_tick is None else end_tick
    if start_tick < 0 or end <= start_tick or end > total:
        raise InvalidRange(f"range must satisfy 0 <= startTick < endTick <= {total}")
    return start_tick, end


def _beat_ticks(score: Score) -> int:
    """Felt beat: a quarter in 4/4, a dotted quarter in 6/8, 9/8 and 12/8."""
    t = score.timeline
    unit = t.ppq * 4 // t.meter.denominator
    if t.meter.denominator == 8 and t.meter.numerator % 3 == 0 and t.meter.numerator > 3:
        return unit * 3
    return unit


def _replace_lane(
    automation: Automation, lane: str, start: int, end: int, points: Sequence[tuple[int, int]]
) -> Automation:
    field = LANE_FIELDS[lane]
    kept = [p for p in getattr(automation, field) if not start <= p.tick < end]
    added = [ControlPoint(tick=t, value=v) for t, v in points]
    merged = sorted(kept + added, key=lambda p: p.tick)
    try:
        return Automation.model_validate(
            {**automation.model_dump(), field: [p.model_dump() for p in merged]}
        )
    except ValidationError as exc:
        raise InvalidOperation(_validation_message(exc)) from exc


def _require_track(score: Score, track_id: str) -> Track:
    track = score.track(track_id)
    if track is None:
        raise TrackNotFound(f"track {track_id!r} not found")
    return track


def _replace_track(score: Score, track: Track) -> Score:
    return _with(score, tracks=[track if t.id == track.id else t for t in score.tracks])


def _find_note(tracks: dict[str, list[Note]], note_id: Any, index: int) -> tuple[str, int]:
    for track_id, notes in tracks.items():
        for position, note in enumerate(notes):
            if note.id == note_id:
                return track_id, position
    raise NoteNotFound(f"operation {index}: note {note_id!r} not found")


def _validation_message(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors():
        location = ".".join(str(p) for p in error["loc"])
        parts.append(f"{location}: {error['msg']}" if location else error["msg"])
    return "; ".join(parts)


def _refuse_sampler_sends(track: Track, changed: set[str]) -> None:
    """sfizz ignores CC91/CC93/CC74, so a sampled track cannot take a send it would drop."""
    if track.sampler is None:
        return
    defaults = {"reverb_send": 0, "chorus_send": 0, "brightness": 64}
    bad = sorted(f for f in changed if getattr(track, f) != defaults[f])
    if bad:
        raise InvalidOperation(
            f"sampled track {track.id!r} ignores {', '.join(bad)} (GM tracks only)"
        )
