"""MCP adapter: typed tools over the composition service, renderer and registry.

The adapter owns no data. Every mutation goes through ``CompositionService``
with ``author="agent"``. Agents cannot install soundbanks, unlock material, read
arbitrary files, or run commands.
"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Callable
from importlib import resources
from typing import Annotated, Any, Literal, TypeVar

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from midimcp import __version__
from midimcp.context import AppContext
from midimcp.encode import EncodeError
from midimcp.instruments import UnknownInstrument
from midimcp.mcp_schema import make_tools_portable, portable_schema
from midimcp.midi import MidiExportError
from midimcp.model.brief import Brief
from midimcp.model.schema import brief_json_schema, score_json_schema
from midimcp.model.score import SamplerBinding, Score
from midimcp.music import edits
from midimcp.music.expression import ExpressionSettings, HumanizeSettings
from midimcp.music.theory import TheoryError
from midimcp.music.timing import bar_range, ticks_per_bar
from midimcp.render import RenderError
from midimcp.sfx.mcp_tools import SFX_INSTRUCTIONS, register_sfx_tools, sfx_schema_hints
from midimcp.soundbanks import DEFAULT_BANK_ID, SoundbankError
from midimcp.store.errors import StoreError
from midimcp.templates import section_plans
from midimcp.validation import MAX_DURATION_SECONDS, MAX_NOTES, MAX_TRACKS, validate_score
from midimcp.views import export_project as export_project_files
from midimcp.views import source_issues, timing

INSTRUCTIONS = """\
MidiMCP composes original fantasy/RPG music using General MIDI or sampled flute. Read the
resource midimcp://guide first. Workflow: list_templates -> create_project with
template_id (gives tracks, sections, a chord chart and sectionPlans) -> replace_notes
(by bar range, following the chords; in each section only the parts its layers
say play, entering and exiting at the given bars) -> humanize_notes + shape_expression on the melody
(so it sounds played, not typed) -> if get_template has "mix" notes, a production pass that
follows them -> validate_project -> render_preview. Every
mutation needs expected_revision (the latest revision you received). Locked
material is protected: never try to bypass LOCKED errors.
For natural flute, optionally list_sampler_patches -> update_track with a sampler
binding (patchId + patchSha256) -> apply_performance -> validate_project -> render_preview.
The GM instrument remains the portable MIDI fallback. Omit sampler to preserve it;
explicit null returns the sound source to the project GM bank.
"""

F = TypeVar("F", bound=Callable[..., Any])
_UNSET = object()
_OMITTED_SAMPLER = Field(default_factory=lambda: _UNSET)
_OMITTED_RELEASE = Field(default_factory=lambda: _UNSET)


class NoteIn(BaseModel):
    """A note to write. Ticks are absolute positions in the song."""

    pitch: Annotated[int, Field(ge=0, le=127, description="MIDI pitch, 60 = middle C")]
    startTick: Annotated[int, Field(ge=0)]
    durationTicks: Annotated[int, Field(ge=1)]
    velocity: Annotated[int, Field(ge=1, le=127)] = 80
    id: str | None = Field(default=None, description="Optional; generated when omitted")


class NoteEdit(BaseModel):
    op: Literal["add", "update", "delete"]
    noteId: str | None = Field(default=None, description="Required for update/delete")
    trackId: str | None = Field(default=None, description="Required for add")
    note: NoteIn | None = Field(default=None, description="Required for add")
    pitch: int | None = None
    startTick: int | None = None
    durationTicks: int | None = None
    velocity: int | None = None


class PointIn(BaseModel):
    tick: Annotated[
        int, Field(ge=0, description="Absolute tick; the value holds until the next point")
    ]
    value: Annotated[
        int,
        Field(
            ge=-8192,
            le=8191,
            description="expression/modulation 0-127; pitchBend -8192..8191 (+-2 semitones)",
        ),
    ]


class SectionIn(BaseModel):
    id: str
    label: str
    startTick: int
    endTick: int


class PatternNoteIn(BaseModel):
    pitch: int = Field(ge=0, le=127)
    startTick: int = Field(ge=0, description="From the pattern start")
    durationTicks: int = Field(ge=1)
    velocity: int = Field(ge=1, le=127)


class MarkerIn(BaseModel):
    id: str = Field(description="Lowercase id, e.g. boss-enters")
    tick: int = Field(ge=0)
    label: str = Field(description="Shown in the editor and written as a MIDI cue point")


class TempoPointIn(BaseModel):
    bar: int | None = Field(default=None, ge=1, description="1-based bar (or give tick)")
    tick: int | None = Field(default=None, ge=0)
    bpm: float = Field(ge=10, le=600, description="Quarter-note beats per minute")
    rampToNext: bool = Field(
        default=False, description="Glide to the next point's tempo (ritardando/accelerando)"
    )


class EffectIn(BaseModel):
    """One effect in a track's chain. Fields that do not belong to the type are refused;
    omitted fields take the effect's default."""

    type: Literal[
        "eq", "compressor", "delay", "reverb", "distortion", "bitcrush", "filter", "width"
    ]
    # eq
    lowCutHz: float | None = Field(default=None, description="eq: 0-2000 Hz, 0 = off")
    highCutHz: float | None = Field(default=None, description="eq: 0-22000 Hz, 0 = off")
    lowGainDb: float | None = Field(default=None, description="eq: low shelf, -24..24 dB")
    lowHz: float | None = Field(default=None, description="eq: low shelf corner (200)")
    midGainDb: float | None = Field(default=None, description="eq: bell, -24..24 dB")
    midHz: float | None = Field(default=None, description="eq: bell centre (1000)")
    midQ: float | None = Field(default=None, description="eq: bell Q 0.3-10 (1)")
    highGainDb: float | None = Field(default=None, description="eq: high shelf, -24..24 dB")
    highHz: float | None = Field(default=None, description="eq: high shelf corner (5000)")
    # compressor
    thresholdDb: float | None = Field(default=None, description="compressor: -60..0 (-18)")
    ratio: float | None = Field(default=None, description="compressor: 1-20 (3)")
    kneeDb: float | None = Field(default=None, description="compressor: 0-24 (6)")
    attackMs: float | None = Field(default=None, description="compressor: 0.1-200 (10)")
    releaseMs: float | None = Field(default=None, description="compressor: 5-2000 (150)")
    makeupDb: float | None = Field(default=None, description="compressor: 0-24 (0)")
    sidechain: str | None = Field(
        default=None,
        description="compressor: a track id whose dry sound drives it (e.g. kick ducks pad)",
    )
    # delay
    timeMs: float | None = Field(default=None, description="delay: 10-2000 ms (250)")
    beats: float | None = Field(default=None, description="delay: quarter notes, overrides ms")
    feedback: float | None = Field(default=None, description="delay: 0-0.9 (0.35)")
    pingPong: bool | None = Field(default=None, description="delay: alternate left/right")
    # reverb
    decay: float | None = Field(default=None, description="reverb: 0.1-8 s (1.8)")
    damping: float | None = Field(default=None, description="reverb: 0-1, 1 = dark (0.5)")
    predelayMs: float | None = Field(default=None, description="reverb: 0-200 ms (15)")
    # distortion / bitcrush
    drive: float | None = Field(default=None, description="distortion: 0-1 (0.4)")
    bits: int | None = Field(default=None, description="bitcrush: 2-16 (8)")
    sampleRate: float | None = Field(default=None, description="bitcrush: 1000-48000 Hz")
    # filter
    mode: Literal["lowpass", "highpass", "bandpass"] | None = None
    cutoffHz: float | None = Field(default=None, description="filter: 20-20000 Hz (2000)")
    resonance: float | None = Field(default=None, description="filter: Q 0.5-10 (0.707)")
    # width
    amount: float | None = Field(
        default=None, description="width: 0 mono, 1 unchanged, 2 extra wide (1.4)"
    )
    # shared
    mix: float | None = Field(
        default=None, description="delay/reverb/distortion/bitcrush: 0 dry .. 1 wet"
    )


class SendIn(BaseModel):
    busId: str
    levelDb: float = Field(default=-6.0, ge=-60, le=6, description="Send level in dB")


class EffectPointIn(BaseModel):
    tick: int = Field(ge=0, description="Absolute tick; values glide to the next point")
    value: float


class HarmonyIn(BaseModel):
    startTick: int
    durationTicks: int
    symbol: str = Field(description="Chord symbol, e.g. Ab, Fm, Db, Eb7")
    romanNumeral: str | None = Field(default=None, description="e.g. I, vi, IV, V")


def _tool_errors(func: F) -> F:
    """Turn domain errors into MCP tool errors carrying a JSON {code, message, ...} body."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except (StoreError, SoundbankError, RenderError, MidiExportError, EncodeError) as exc:
            raise ToolError(json.dumps(exc.to_dict())) from exc
        except (UnknownInstrument, TheoryError, ValueError) as exc:
            code = getattr(exc, "code", "INVALID_ARGUMENT")
            raise ToolError(json.dumps({"code": code, "message": str(exc)})) from exc

    return wrapper  # type: ignore[return-value]


_timing = timing


def _range(score: Score, start_bar, end_bar, start_tick, end_tick) -> tuple[int, int]:
    if start_bar is not None or end_bar is not None:
        if start_bar is None or end_bar is None:
            raise ToolError(
                json.dumps({"code": "INVALID_RANGE", "message": "give both start_bar and end_bar"})
            )
        t = score.timeline
        return bar_range(start_bar, end_bar, t.ppq, t.meter.numerator, t.meter.denominator)
    if start_tick is None or end_tick is None:
        raise ToolError(
            json.dumps(
                {
                    "code": "INVALID_RANGE",
                    "message": "give start_bar/end_bar or start_tick/end_tick",
                }
            )
        )
    return start_tick, end_tick


Grid = Literal["1/4", "1/8", "1/16", "1/32", "1/8t", "1/16t"]
_GRID_SHARE = {"1/4": 1, "1/8": 2, "1/16": 4, "1/32": 8, "1/8t": 3, "1/16t": 6}
RangeStartBar = Annotated[int | None, Field(description="1-based, inclusive; omit = whole song")]
RangeEndBar = Annotated[int | None, Field(description="1-based, inclusive")]


_EXPORT_NAME = re.compile(r"[^a-z0-9-]+")


def build_mcp_server(ctx: AppContext) -> MCPServer:
    server = MCPServer(
        name="midimcp",
        title="MidiMCP Retro Composer",
        version=__version__,
        instructions=INSTRUCTIONS + "\n" + SFX_INSTRUCTIONS,
    )
    service = ctx.service

    # ------------------------------------------------------------ resources

    @server.resource("midimcp://guide", name="Composer guide", mime_type="text/markdown")
    def guide() -> str:
        return resources.files("midimcp.resources").joinpath("agent_guide.md").read_text("utf-8")

    @server.resource(
        "midimcp://templates", name="Composition templates", mime_type="application/json"
    )
    def templates_resource() -> str:
        return json.dumps({"templates": ctx.templates.summaries()})

    @server.resource(
        "midimcp://schema/score", name="Score JSON Schema", mime_type="application/json"
    )
    def score_schema() -> str:
        return json.dumps(score_json_schema())

    @server.resource(
        "midimcp://schema/brief", name="Brief JSON Schema", mime_type="application/json"
    )
    def brief_schema() -> str:
        return json.dumps(brief_json_schema())

    # ------------------------------------------------------------ discovery

    @server.tool()
    @_tool_errors
    def list_capabilities() -> dict[str, Any]:
        """Versions, limits, supported modes/meters, and audio engine status."""
        from midimcp.model.score import SCORE_SCHEMA_VERSION
        from midimcp.music.theory import MODES

        return {
            "serverVersion": __version__,
            "scoreSchemaVersion": SCORE_SCHEMA_VERSION,
            "limits": {
                "maxTracks": MAX_TRACKS,
                "maxNotes": MAX_NOTES,
                "maxDurationSeconds": MAX_DURATION_SECONDS,
            },
            "modes": list(MODES),
            "meterDenominators": [1, 2, 4, 8, 16, 32],
            "defaultBankId": DEFAULT_BANK_ID,
            "audio": ctx.renderer.status(),
            "exportFormats": ["midi", "wav", "mp3", "json"],
        }

    @server.tool()
    @_tool_errors
    def list_soundbanks() -> dict[str, Any]:
        """Installed soundbanks with license and availability. Agents cannot install banks."""
        return {"banks": [b.to_dict() for b in ctx.registry.list_banks()]}

    @server.tool()
    @_tool_errors
    def list_instruments(
        bank_id: str = DEFAULT_BANK_ID, search: str | None = None
    ) -> dict[str, Any]:
        """Exact instrument IDs usable in tracks, with GM program and availability in the bank."""
        return {"bankId": bank_id, "instruments": ctx.registry.instruments(bank_id, search)}

    @server.tool()
    @_tool_errors
    def list_projects(search: str | None = None, category: str | None = None) -> dict[str, Any]:
        """Projects (songs) with title, usage, tags, head revision, template, mood, key and
        category (the category of the template the song was made from, e.g. Old Realm or the
        user's own such as Monster Plop), plus the user's organization: favorite (starred) and
        the ids of collections holding the song. search: every word must match one of those
        fields. category: only songs in that category. Also returns all categories with counts."""
        return {
            "categories": service.song_categories(),
            "projects": ctx.organizer.annotate(service.list_projects(search, category)),
        }

    @server.tool()
    @_tool_errors
    def list_collections() -> dict[str, Any]:
        """The user's song collections (their own categories, e.g. "Town themes") with
        the songs in each, plus their favorites. Read-only except add_to_collection."""
        return ctx.organizer.snapshot()

    @server.tool()
    @_tool_errors
    def add_to_collection(project_id: str, collection: str) -> dict[str, Any]:
        """Put a song into one of the user's EXISTING collections (by name or id), e.g. when
        asked "add it to my Town themes". Does not create collections or change the song
        itself; only the user creates, renames or deletes collections and stars songs."""
        target = ctx.organizer.find(collection)
        ctx.organizer.add_to_collection(project_id, target["id"])
        return {
            "ok": True,
            "projectId": project_id,
            "collection": target["name"],
            **ctx.organizer.for_project(project_id),
        }

    @server.tool()
    @_tool_errors
    def get_project(
        project_id: str,
        track_ids: list[str] | None = None,
        start_bar: int | None = None,
        end_bar: int | None = None,
        revision: int | None = None,
    ) -> dict[str, Any]:
        """Score, brief (incl. locks) and timing. Optionally filter tracks and a bar range
        (notes whose start is inside the bars)."""
        snap = (
            ctx.store.load_revision(project_id, revision)
            if revision is not None
            else service.get_project(project_id)
        )
        score = snap.score.to_json_dict()
        if track_ids is not None:
            score["tracks"] = [t for t in score["tracks"] if t["id"] in track_ids]
        if start_bar is not None or end_bar is not None:
            lo, hi = _range(snap.score, start_bar or 1, end_bar or start_bar or 1, None, None)
            for track in score["tracks"]:
                track["notes"] = [n for n in track["notes"] if lo <= n["startTick"] < hi]
        return {
            "projectId": project_id,
            "revision": snap.revision,
            "timing": _timing(snap.score),
            "score": score,
            "brief": snap.brief.to_json_dict(),
        }

    @server.tool()
    @_tool_errors
    def list_revisions(project_id: str) -> dict[str, Any]:
        """Revision history with authors and change summaries."""
        return {"projectId": project_id, "revisions": service.list_revisions(project_id)}

    # ------------------------------------------------------------- mutation

    @server.tool()
    @_tool_errors
    def list_templates(category: str | None = None) -> dict[str, Any]:
        """Composition templates with tempo, meter, mode, ensemble, form and category (e.g.
        Classic RPG, Old Realm, Wayfarer, 8-bit, 16-bit, Retro, or the user's own groups).
        Pass category to list one group only. Pass template_id to create_project. A custom
        template's group is its "category" field (empty = My templates)."""
        return {
            "categories": ctx.templates.categories(),
            "templates": ctx.templates.summaries(category),
        }

    @server.tool()
    @_tool_errors
    def get_template(template_id: str) -> dict[str, Any]:
        """Full template guidance: parts (role, instrument, register, what to play), form with
        chord progressions per section (chord_bars = bars each chord lasts) and layers (which
        parts play, rest, enter or exit in each section; unlisted parts play), accompaniment
        patterns, dos and don'ts."""
        return ctx.templates.detail(template_id)

    @server.tool()
    @_tool_errors
    def create_project(
        title: str,
        template_id: Annotated[
            str | None,
            Field(
                description="Recommended. Scaffolds tracks (with roles and pitch ranges), "
                "sections and a bar-by-bar chord chart; other musical fields become optional "
                "overrides. See list_templates."
            ),
        ] = None,
        tempo_bpm: Annotated[float | None, Field(description="Quarter-note BPM")] = None,
        meter_numerator: int | None = None,
        meter_denominator: int | None = None,
        tonic: Annotated[str | None, Field(description="Key tonic, e.g. G#, Ab, D, Bb")] = None,
        mode: Annotated[
            str | None,
            Field(
                description="ionian/major, dorian, phrygian, lydian, "
                "mixolydian, aeolian/minor, locrian"
            ),
        ] = None,
        bars: Annotated[int | None, Field(ge=1, description="Song length in bars")] = None,
        loop: bool | None = None,
        usage: str | None = None,
        tags: list[str] | None = None,
        bank_id: str = DEFAULT_BANK_ID,
        percussion_allowed: bool | None = None,
        allowed_instrument_ids: list[str] | None = None,
        max_tracks: int | None = None,
        harmonic_strictness: Literal["strict", "advisory"] | None = None,
        chord_plan: list[str] | None = None,
        mood: str | None = None,
        setting: str | None = None,
        references: list[str] | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a song. With template_id you get a ready scaffold (fill it with replace_notes);
        without it, give tempo_bpm, meter and tonic and add tracks yourself.
        Returns projectId, revision, timing (ticksPerBar...) and the key."""
        bank = ctx.registry.require(bank_id)
        brief_fields = {
            "percussionAllowed": percussion_allowed,
            "allowedInstrumentIds": allowed_instrument_ids,
            "maxTracks": max_tracks,
            "harmonicStrictness": harmonic_strictness,
            "chordPlan": chord_plan,
            "mood": mood,
            "setting": setting,
            "references": references,
            "loopRequired": loop,
        }
        given = {k: v for k, v in brief_fields.items() if v is not None}
        meter = (
            (meter_numerator, meter_denominator) if meter_numerator and meter_denominator else None
        )
        if template_id is not None:
            result = service.create_from_template(
                template_id=template_id,
                title=title,
                tonic=tonic,
                mode=mode,
                tempo_bpm=tempo_bpm,
                meter=meter,
                bars=bars,
                usage=usage,
                tags=tags or [],
                bank_id=bank.id,
                bank_sha256=bank.sha256,
                brief_overrides=given,
                author="agent",
                operation_id=operation_id,
            )
        else:
            missing = [
                name
                for name, value in (("tempo_bpm", tempo_bpm), ("meter", meter), ("tonic", tonic))
                if value is None
            ]
            if missing:
                raise ToolError(
                    json.dumps(
                        {
                            "code": "MISSING_ARGUMENT",
                            "message": f"without template_id, give {', '.join(missing)} "
                            "(meter = meter_numerator + meter_denominator)",
                        }
                    )
                )
            loop_value = True if loop is None else loop
            brief = Brief.model_validate(
                {"percussionAllowed": True, "loopRequired": loop_value, **given}
            )
            result = service.create_project(
                title=title,
                tempo_bpm=tempo_bpm,
                meter=meter,
                tonic=tonic,
                mode=mode or "ionian",
                bars=bars or 32,
                usage=usage,
                tags=tags or [],
                loop=loop_value,
                bank_id=bank.id,
                bank_sha256=bank.sha256,
                brief=brief,
                author="agent",
                operation_id=operation_id,
            )
        snap = service.get_project(result.project_id)
        response = {
            **result.to_dict(),
            "timing": _timing(snap.score),
            "key": snap.score.tonality.to_json_dict(),
            "tracks": [
                {"id": t.id, "name": t.name, "role": t.role, "instrumentId": t.instrument_id}
                for t in snap.score.tracks
            ],
            "sections": [s.to_json_dict() for s in snap.score.sections],
            "harmony": [h.to_json_dict() for h in snap.score.harmony],
            "partLimits": [p.to_json_dict() for p in snap.brief.part_limits],
        }
        if template_id is not None:
            # who plays where: follow these so parts enter and leave instead of all
            # playing every bar (the scaffold has exactly one harmony entry per bar)
            response["sectionPlans"] = section_plans(
                ctx.templates.get(template_id), len(snap.score.harmony)
            )
        return response

    @server.tool()
    @_tool_errors
    def set_arrangement(
        project_id: str,
        expected_revision: int,
        sections: list[SectionIn] | None = None,
        harmony: list[HarmonyIn] | None = None,
        bars: int | None = None,
        loop_start_bar: int | None = None,
        loop_end_bar: int | None = None,
        loop_enabled: bool | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Replace sections and/or harmony, change length in bars, or set the loop (bars,
        1-based inclusive)."""
        snap = service.get_project(project_id)
        loop = None
        if loop_enabled is not None or loop_start_bar is not None or loop_end_bar is not None:
            current = snap.score.timeline.loop
            start, end = current.start_tick, current.end_tick
            if loop_start_bar is not None or loop_end_bar is not None:
                start, end = _range(snap.score, loop_start_bar, loop_end_bar, None, None)
            loop = {
                "enabled": current.enabled if loop_enabled is None else loop_enabled,
                "startTick": start,
                "endTick": end,
            }
        return service.set_arrangement(
            project_id,
            expected_revision=expected_revision,
            sections=[s.model_dump() for s in sections] if sections is not None else None,
            harmony=[h.model_dump(exclude_none=True) for h in harmony]
            if harmony is not None
            else None,
            bars=bars,
            loop=loop,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def update_brief(
        project_id: str,
        expected_revision: int,
        changes: Annotated[
            dict[str, Any],
            Field(
                description='Brief fields to change, e.g. {"mood": "melancholy"}; locks excluded'
            ),
        ],
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Change composition-brief fields (mood, chordPlan, partLimits, ...)."""
        return service.update_brief(
            project_id,
            expected_revision=expected_revision,
            changes=changes,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def add_track(
        project_id: str,
        expected_revision: int,
        instrument_id: str,
        name: str,
        track_id: str | None = None,
        gain_db: float = 0.0,
        pan: Annotated[float, Field(ge=-1, le=1)] = 0.0,
        role: Literal["melody", "countermelody", "accompaniment", "bass", "pad", "percussion"]
        | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Add an empty instrument track. Percussion is detected from the instrument ID.
        Give a role so the music checks know which part is the melody."""
        from midimcp.instruments import resolve_instrument

        instrument = resolve_instrument(instrument_id)
        return service.add_track(
            project_id,
            expected_revision=expected_revision,
            instrument_id=instrument.id,
            name=name,
            track_id=track_id,
            is_percussion=instrument.is_percussion,
            gain_db=gain_db,
            pan=pan,
            role=role,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def update_track(
        project_id: str,
        expected_revision: int,
        track_id: str,
        name: str | None = None,
        instrument_id: str | None = None,
        gain_db: float | None = None,
        pan: float | None = None,
        mute: bool | None = None,
        solo: Annotated[
            bool | None,
            Field(description="While any track is soloed, only soloed tracks play and render"),
        ] = None,
        reverb_send: Annotated[
            int | None,
            Field(ge=0, le=127, description="CC91 reverb send, 0 = dry (default), 40 = roomy"),
        ] = None,
        chorus_send: Annotated[
            int | None,
            Field(ge=0, le=127, description="CC93 chorus send, 0 = dry (default)"),
        ] = None,
        brightness: Annotated[
            int | None,
            Field(
                ge=0,
                le=127,
                description="CC74 brightness: 64 = as sampled (default), lower = darker/muffled, "
                "higher = brighter",
            ),
        ] = None,
        operation_id: str | None = None,
        sampler: SamplerBinding | None = _OMITTED_SAMPLER,
        release_seconds: Annotated[float, Field(ge=0, le=2)] | None = _OMITTED_RELEASE,
    ) -> dict[str, Any]:
        """Change track properties. Null sampler selects GM. Null release_seconds uses the
        sampled flute's default release. Omitted fields keep their current settings.
        reverb_send, chorus_send and brightness are MIDI sends the GM synth applies (and
        MIDI export keeps); sampled tracks refuse them.
        """
        changes: dict[str, Any] = {
            k: v
            for k, v in {
                "name": name,
                "gain_db": gain_db,
                "pan": pan,
                "mute": mute,
                "solo": solo,
                "reverb_send": reverb_send,
                "chorus_send": chorus_send,
                "brightness": brightness,
            }.items()
            if v is not None
        }
        if sampler is not _UNSET:
            changes["sampler"] = sampler.model_dump() if sampler is not None else None
        if release_seconds is not _UNSET:
            changes["release_seconds"] = release_seconds
        if instrument_id is not None:
            from midimcp.instruments import resolve_instrument

            instrument = resolve_instrument(instrument_id)
            changes["instrument_id"] = instrument.id
            changes["is_percussion"] = instrument.is_percussion
        return service.update_track(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            changes=changes,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def list_sampler_patches() -> dict[str, Any]:
        """List allowlisted sampled sources, checksums, availability and controller support."""
        return {"patches": ctx.samplers.list_patches()}

    @server.tool()
    @_tool_errors
    def apply_performance(
        project_id: str,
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
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Apply seeded humanization and expression atomically; default is the full track."""
        return service.apply_performance(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            start_tick=start_tick,
            end_tick=end_tick,
            seed=seed,
            timing_ticks=timing_ticks,
            velocity_variation=velocity_variation,
            breath_ticks=breath_ticks,
            base=base,
            peak=peak,
            swell=swell,
            vibrato_depth=vibrato_depth,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def remove_track(
        project_id: str, expected_revision: int, track_id: str, operation_id: str | None = None
    ) -> dict[str, Any]:
        """Delete a track and its notes."""
        return service.remove_track(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def replace_notes(
        project_id: str,
        expected_revision: int,
        track_id: str,
        notes: list[NoteIn],
        start_bar: Annotated[int | None, Field(description="1-based, inclusive")] = None,
        end_bar: Annotated[int | None, Field(description="1-based, inclusive")] = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Replace all notes of one track whose start falls in the bar (or tick) range with
        `notes`. Use an empty list to clear. Notes outside the range are untouched."""
        snap = service.get_project(project_id)
        lo, hi = _range(snap.score, start_bar, end_bar, start_tick, end_tick)
        return service.replace_notes(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            start_tick=lo,
            end_tick=hi,
            notes=[n.model_dump(exclude_none=True) for n in notes],
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def edit_notes(
        project_id: str,
        expected_revision: int,
        operations: list[NoteEdit],
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Atomically add/update/delete individual notes by noteId."""
        ops = []
        for op in operations:
            data = op.model_dump(exclude_none=True)
            if "note" in data:
                data["note"] = {k: v for k, v in data["note"].items() if v is not None}
            ops.append(data)
        return service.edit_notes(
            project_id,
            expected_revision=expected_revision,
            operations=ops,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    def _optional_range(project_id, start_bar, end_bar, start_tick, end_tick):
        if start_bar is None and end_bar is None and start_tick is None and end_tick is None:
            return 0, None
        return _range(
            service.get_project(project_id).score, start_bar, end_bar, start_tick, end_tick
        )

    @server.tool()
    @_tool_errors
    def humanize_notes(
        project_id: str,
        expected_revision: int,
        track_id: str,
        start_bar: Annotated[
            int | None, Field(description="1-based, inclusive; omit = whole song")
        ] = None,
        end_bar: Annotated[int | None, Field(description="1-based, inclusive")] = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        seed: Annotated[
            int, Field(description="Same seed = same result; change it for a different take")
        ] = 1,
        timing_ticks: Annotated[
            int, Field(ge=0, le=240, description="Max late push (960 = quarter); 8-20 is subtle")
        ] = 12,
        velocity_variation: Annotated[int, Field(ge=0, le=30, description="+- per note")] = 5,
        phrase_dynamics: Annotated[
            int, Field(ge=0, le=40, description="Velocity rise toward each phrase's high note")
        ] = 10,
        accent_downbeats: bool = True,
        keep_downbeats: Annotated[
            bool, Field(description="Notes on a bar line stay exactly on it")
        ] = True,
        legato: Annotated[
            float | None,
            Field(
                ge=0.3,
                le=1.0,
                description="Inner notes last this share of the gap to the next note "
                "(0.95 smooth, 0.6 detached); omit = keep lengths",
            ),
        ] = None,
        breath_ticks: Annotated[
            int, Field(ge=0, le=1920, description="Silence before each new phrase (winds: 120-240)")
        ] = 0,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Make a track sound performed instead of typed in: tiny timing pushes, phrase-shaped
        velocities with downbeat accents, optional legato/detached articulation and breaths.
        Pitches never change. Deterministic: the same arguments always give the same result.
        Run it once after the notes are final (running it again adds more variation)."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.humanize_notes(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            start_tick=lo,
            end_tick=hi,
            settings=HumanizeSettings(
                seed=seed,
                timing_ticks=timing_ticks,
                velocity_variation=velocity_variation,
                phrase_dynamics=phrase_dynamics,
                accent_downbeats=accent_downbeats,
                keep_downbeats=keep_downbeats,
                legato=legato,
                breath_ticks=breath_ticks,
            ),
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    def _grid(project_id: str, grid: str, grid_ticks: int | None) -> int:
        if grid_ticks is not None:
            return grid_ticks
        ppq = service.get_project(project_id).score.timeline.ppq
        return ppq // _GRID_SHARE[grid]

    @server.tool()
    @_tool_errors
    def quantize_notes(
        project_id: str,
        expected_revision: int,
        track_id: str,
        grid: Annotated[Grid, Field(description="Note value; t = triplet")] = "1/16",
        strength: Annotated[
            float, Field(ge=0, le=1, description="1 = snap exactly; 0.5 = halfway, keeps feel")
        ] = 1.0,
        ends: Annotated[bool, Field(description="Also snap note ends")] = False,
        grid_ticks: Annotated[
            int | None, Field(ge=1, description="Exact grid in ticks; overrides grid")
        ] = None,
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Pull note starts toward a grid (tighten sloppy timing). Use before humanize_notes,
        never after it, or the human feel is removed."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.quantize_notes(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            grid_ticks=_grid(project_id, grid, grid_ticks),
            strength=strength,
            ends=ends,
            start_tick=lo,
            end_tick=hi,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def apply_swing(
        project_id: str,
        expected_revision: int,
        track_id: str,
        percent: Annotated[
            float,
            Field(
                ge=50, le=80, description="50 straight, 58 light shuffle, 66.7 triplet, 75 dotted"
            ),
        ] = 62.0,
        grid: Annotated[
            Literal["1/8", "1/16"], Field(description="Which notes swing: eighths or sixteenths")
        ] = "1/8",
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Swing the off-beat eighths (or sixteenths): each one moves later inside its pair.
        Apply the same percent to every part that should groove together."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.apply_swing(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            grid_ticks=_grid(project_id, grid, None),
            percent=percent,
            start_tick=lo,
            end_tick=hi,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def transpose_notes(
        project_id: str,
        expected_revision: int,
        track_id: str,
        semitones: Annotated[
            int, Field(ge=-48, le=48, description="Chromatic shift (12 = octave)")
        ] = 0,
        scale_steps: Annotated[
            int,
            Field(
                ge=-28,
                le=28,
                description="Shift by steps of the song's key and mode, staying in key "
                "(2 = up a third); use instead of semitones",
            ),
        ] = 0,
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Move a passage up or down. scale_steps makes diatonic copies (a third or sixth
        above for a harmony line after duplicating notes). Keep pitched parts at or below
        C6 (MIDI 84)."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.transpose_notes(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            semitones=semitones,
            scale_steps=scale_steps,
            start_tick=lo,
            end_tick=hi,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def shape_velocity(
        project_id: str,
        expected_revision: int,
        track_id: str,
        ramp_from: Annotated[
            int | None, Field(ge=1, le=127, description="Velocity at the first note")
        ] = None,
        ramp_to: Annotated[
            int | None,
            Field(ge=1, le=127, description="Velocity at the last note (higher = crescendo)"),
        ] = None,
        scale_percent: Annotated[
            float, Field(ge=10, le=300, description="Scale every velocity (80 = softer)")
        ] = 100.0,
        accent: Annotated[
            Literal["none", "downbeats", "beats", "offbeats"],
            Field(description="Which notes get accent_amount added"),
        ] = "none",
        accent_amount: Annotated[int, Field(ge=-60, le=60)] = 12,
        floor: Annotated[int, Field(ge=1, le=127)] = 1,
        ceiling: Annotated[int, Field(ge=1, le=127)] = 127,
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Dynamics for a passage: a crescendo or decrescendo ramp, overall scaling, and
        accents on a pulse. For example a 4-bar swell into the B section: ramp_from 60,
        ramp_to 100."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.shape_velocity(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            shape=edits.VelocityShape(
                ramp_from=ramp_from,
                ramp_to=ramp_to,
                scale_percent=scale_percent,
                accent=accent,
                accent_amount=accent_amount,
                floor=floor,
                ceiling=ceiling,
            ),
            start_tick=lo,
            end_tick=hi,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def set_articulation(
        project_id: str,
        expected_revision: int,
        track_id: str,
        style: Annotated[
            Literal["legato", "tenuto", "portato", "staccato", "staccatissimo", "percent"],
            Field(
                description="legato = until the next note; tenuto/portato/staccato/"
                "staccatissimo = 95/75/50/25% of the gap; percent = share of current length"
            ),
        ],
        percent: Annotated[
            float | None, Field(ge=5, le=400, description="Only for style percent")
        ] = None,
        max_legato_ticks: Annotated[
            int | None,
            Field(ge=1, description="legato only: longest a note may grow (keeps real rests)"),
        ] = None,
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Set note lengths by articulation. Plucked parts (harp, lute, guitar) usually want
        legato so notes ring; pizzicato and dance tunes want staccato or portato."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.set_articulation(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            style=style,
            percent=percent,
            max_legato_ticks=max_legato_ticks,
            start_tick=lo,
            end_tick=hi,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def snap_to_scale(
        project_id: str,
        expected_revision: int,
        track_id: str,
        target: Annotated[
            Literal["scale", "chord"],
            Field(description="scale = the song's key and mode; chord = the chord sounding"),
        ] = "scale",
        min_duration_ticks: Annotated[
            int,
            Field(ge=0, description="Leave shorter notes alone (240 keeps quick passing tones)"),
        ] = 0,
        prefer: Annotated[
            Literal["down", "up"], Field(description="Direction when two pitches are equally near")
        ] = "down",
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Move wrong notes to the nearest pitch in the key, or in the chord that is sounding,
        and list each move. Run check_against_chords first to see what is wrong; snap only
        what should change (for example target chord with min_duration_ticks 480 for held
        notes)."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        result, moved = service.snap_to_scale(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            target=target,
            min_duration_ticks=min_duration_ticks,
            prefer=prefer,
            start_tick=lo,
            end_tick=hi,
            author="agent",
            operation_id=operation_id,
        )
        return {**result.to_dict(), "moved": moved[:200], "movedCount": len(moved)}

    @server.tool()
    @_tool_errors
    def check_against_chords(
        project_id: str,
        track_ids: Annotated[
            list[str] | None, Field(description="Tracks to check; omit = every pitched track")
        ] = None,
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        revision: int | None = None,
    ) -> dict[str, Any]:
        """In key is not enough: list notes held on a beat outside the chord (NON_CHORD_TONE)
        and parts grinding a semitone against each other (VOICE_CLASH), with bar, beat and
        severity, plus each track's share of chord tones. Read-only."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.check_against_chords(
            project_id, track_ids=track_ids, start_tick=lo, end_tick=hi, revision=revision
        )

    def _span(project_id: str, section_id, start_bar, end_bar) -> tuple[Score, int, int]:
        score = service.get_project(project_id).score
        if section_id is not None:
            if start_bar is not None or end_bar is not None:
                raise ToolError(
                    json.dumps(
                        {
                            "code": "INVALID_RANGE",
                            "message": "give section_id or start_bar/end_bar, not both",
                        }
                    )
                )
            section = next((s for s in score.sections if s.id == section_id), None)
            if section is None:
                known = ", ".join(s.id for s in score.sections) or "none"
                raise ToolError(
                    json.dumps(
                        {
                            "code": "SECTION_NOT_FOUND",
                            "message": f"no section {section_id!r} (sections: {known})",
                        }
                    )
                )
            return score, section.start_tick, section.end_tick
        lo, hi = _range(score, start_bar, end_bar, None, None)
        return score, lo, hi

    def _bar_tick(score: Score, bar: int) -> int:
        t = score.timeline
        return (bar - 1) * ticks_per_bar(t.ppq, t.meter.numerator, t.meter.denominator)

    @server.tool()
    @_tool_errors
    def insert_bars(
        project_id: str,
        expected_revision: int,
        at_bar: Annotated[
            int, Field(ge=1, description="New bars start here; song bars + 1 adds at the end")
        ],
        bars: Annotated[int, Field(ge=1, le=256)] = 1,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Insert empty bars. Everything from at_bar on (notes, automation, chords,
        sections, loop) moves later; a chord or section that spans the point stretches."""
        score = service.get_project(project_id).score
        at = _bar_tick(score, at_bar)
        return service.insert_bars(
            project_id,
            expected_revision=expected_revision,
            at_tick=at,
            length_ticks=_bar_tick(score, bars + 1),
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def delete_bars(
        project_id: str,
        expected_revision: int,
        section_id: Annotated[str | None, Field(description="Delete this section")] = None,
        start_bar: Annotated[int | None, Field(ge=1, description="1-based, inclusive")] = None,
        end_bar: Annotated[int | None, Field(ge=1, description="1-based, inclusive")] = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Cut bars (or a section) out of the song and close the gap. Notes ringing into
        the cut are shortened; automation after the cut keeps its value."""
        _, lo, hi = _span(project_id, section_id, start_bar, end_bar)
        return service.delete_bars(
            project_id,
            expected_revision=expected_revision,
            start_tick=lo,
            end_tick=hi,
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def duplicate_bars(
        project_id: str,
        expected_revision: int,
        section_id: Annotated[str | None, Field(description="Copy this section")] = None,
        start_bar: Annotated[int | None, Field(ge=1, description="1-based, inclusive")] = None,
        end_bar: Annotated[int | None, Field(ge=1, description="1-based, inclusive")] = None,
        to_bar: Annotated[
            int | None,
            Field(ge=1, description="Where the copy starts; omit = right after the original"),
        ] = None,
        mode: Annotated[
            Literal["insert", "overwrite"],
            Field(
                description="insert pushes later music back; overwrite replaces what is there "
                "(and grows the song if needed)"
            ),
        ] = "insert",
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Copy bars or a section, with every track's notes and automation and the chords.
        Duplicating a whole section in insert mode adds a section entry for the copy."""
        score, lo, hi = _span(project_id, section_id, start_bar, end_bar)
        to = hi if to_bar is None else _bar_tick(score, to_bar)
        return service.duplicate_bars(
            project_id,
            expected_revision=expected_revision,
            start_tick=lo,
            end_tick=hi,
            to_tick=to,
            mode=mode,
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def move_bars(
        project_id: str,
        expected_revision: int,
        to_bar: Annotated[
            int,
            Field(ge=1, description="Bar the material should start at, counted before the move"),
        ],
        section_id: Annotated[str | None, Field(description="Move this section")] = None,
        start_bar: Annotated[int | None, Field(ge=1, description="1-based, inclusive")] = None,
        end_bar: Annotated[int | None, Field(ge=1, description="1-based, inclusive")] = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Move bars or a section elsewhere in the song (the song length stays the same).
        Example: a 4-bar intro at bars 1-4 moved to_bar 9 ends up at bars 5-8."""
        score, lo, hi = _span(project_id, section_id, start_bar, end_bar)
        return service.move_bars(
            project_id,
            expected_revision=expected_revision,
            start_tick=lo,
            end_tick=hi,
            to_tick=_bar_tick(score, to_bar),
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def save_pattern(
        project_id: str,
        expected_revision: int,
        pattern_id: Annotated[str, Field(description="Lowercase id, e.g. town-groove")],
        name: str | None = None,
        from_track_id: Annotated[
            str | None, Field(description="Capture this track's notes in the bar range")
        ] = None,
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        notes: Annotated[
            list[PatternNoteIn] | None, Field(description="Or give the notes directly")
        ] = None,
        length_ticks: Annotated[
            int | None, Field(ge=1, description="Pattern length; default = to the last note end")
        ] = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Create or replace a reusable pattern (a clip): a riff, groove, fill or ostinato.
        Replacing a pattern rewrites every placement of it, so one edit updates each repeat."""
        lo = hi = None
        if from_track_id is not None:
            lo, hi = _range(service.get_project(project_id).score, start_bar, end_bar, None, None)
        return service.save_pattern(
            project_id,
            expected_revision=expected_revision,
            pattern_id=pattern_id,
            name=name,
            from_track_id=from_track_id,
            start_tick=lo,
            end_tick=hi,
            notes=[n.model_dump() for n in notes] if notes is not None else None,
            length_ticks=length_ticks,
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def place_pattern(
        project_id: str,
        expected_revision: int,
        track_id: str,
        pattern_id: str,
        at_bar: Annotated[int | None, Field(ge=1, description="Bar to start at")] = None,
        at_tick: Annotated[int | None, Field(ge=0, description="Or an exact tick")] = None,
        repeat: Annotated[int, Field(ge=1, le=256, description="Copies back to back")] = 1,
        transpose: Annotated[int, Field(ge=-48, le=48, description="Semitones")] = 0,
        replace: Annotated[
            bool, Field(description="Clear the track's notes under the placement first")
        ] = True,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Place a pattern on a track. The notes are written into the track and stay linked:
        save_pattern later rewrites them. Hand edits to placed notes are replaced then; use
        remove_placements with keep_notes to unlink first."""
        score = service.get_project(project_id).score
        if (at_bar is None) == (at_tick is None):
            raise ToolError(
                json.dumps({"code": "INVALID_RANGE", "message": "give at_bar or at_tick"})
            )
        start = at_tick if at_tick is not None else _bar_tick(score, at_bar)
        result, placements = service.place_pattern(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            pattern_id=pattern_id,
            start_tick=start,
            transpose=transpose,
            repeat=repeat,
            replace=replace,
            operation_id=operation_id,
        )
        return {**result.to_dict(), "placementIds": placements}

    @server.tool()
    @_tool_errors
    def remove_placements(
        project_id: str,
        expected_revision: int,
        placement_ids: list[str],
        keep_notes: Annotated[
            bool, Field(description="true = unlink (notes stay); false = delete the notes too")
        ] = True,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Unlink placed patterns from their pattern, or remove them with their notes."""
        return service.remove_placements(
            project_id,
            expected_revision=expected_revision,
            placement_ids=placement_ids,
            keep_notes=keep_notes,
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def delete_pattern(
        project_id: str,
        expected_revision: int,
        pattern_id: str,
        keep_notes: Annotated[
            bool, Field(description="true = placed notes stay as plain notes")
        ] = True,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Delete a pattern and all its placements."""
        return service.delete_pattern(
            project_id,
            expected_revision=expected_revision,
            pattern_id=pattern_id,
            keep_notes=keep_notes,
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def set_markers(
        project_id: str,
        expected_revision: int,
        markers: Annotated[
            list[MarkerIn], Field(description="The full list; an empty list clears them")
        ],
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Replace the song's point markers: named cues for the game or the composer
        ("boss enters", "door opens", "climax"). Exported to MIDI as cue points and moved
        by the bar editing tools."""
        return service.set_markers(
            project_id,
            expected_revision=expected_revision,
            markers=[m.model_dump() for m in markers],
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def set_tempo_map(
        project_id: str,
        expected_revision: int,
        points: Annotated[
            list[TempoPointIn],
            Field(description="The whole map; a point at bar 1 sets the starting tempo"),
        ],
        resolution_ticks: Annotated[
            int | None, Field(ge=10, description="Ramp step; default one beat")
        ] = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Set tempo changes: a slower bridge, a faster battle phase, a ritardando into the
        last bar (a point with rampToNext, then the target tempo). Renders, playback,
        durations and MIDI export follow the map; bar editing moves it with the music.
        An empty list keeps the starting tempo and removes the changes."""
        score = service.get_project(project_id).score
        converted = []
        for point in points:
            if (point.bar is None) == (point.tick is None):
                raise ToolError(
                    json.dumps(
                        {"code": "INVALID_RANGE", "message": "give bar or tick for each point"}
                    )
                )
            tick = point.tick if point.tick is not None else _bar_tick(score, point.bar)
            converted.append({"tick": tick, "bpm": point.bpm, "rampToNext": point.rampToNext})
        return service.set_tempo_map(
            project_id,
            expected_revision=expected_revision,
            points=converted,
            resolution_ticks=resolution_ticks,
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def list_effect_presets() -> dict[str, Any]:
        """Named track effect chains for set_effects, with what each is for and its full
        settings (copy one into set_effects' effects list to adjust a parameter)."""
        from midimcp.effects import PRESETS

        return {
            "presets": [
                {"name": name, "description": text, "effects": chain}
                for name, (text, chain) in PRESETS.items()
            ]
        }

    @server.tool()
    @_tool_errors
    def place_sfx(
        project_id: str,
        expected_revision: int,
        track_id: str,
        sfx_id: Annotated[str, Field(description="A saved sound effect (list_sfx)")],
        at_bars: Annotated[
            list[int] | None, Field(description="Bars (1-based) whose downbeat starts a clip")
        ] = None,
        at_ticks: Annotated[list[int] | None, Field(description="Or exact start ticks")] = None,
        sfx_revision: Annotated[
            int | None, Field(ge=1, description="Pin this revision; default the latest")
        ] = None,
        gain_db: Annotated[float, Field(ge=-60, le=12, description="Clip level")] = 0.0,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Place a sound effect in a song as one-shot audio clips (a riser into the chorus,
        a crash on bar 17, thunder under the storm theme). Each clip plays the whole
        sound from its start at its own pitch and length; the clips pin the sound's
        revision, so later edits to the sound do not change the song until placed again.
        Use a track for effects (any instrument; notes optional): its gain, pan, effect
        chain, buses and sends apply to the clips too. Clips are audio only (WAV/MP3,
        stems, playback); MIDI export leaves them out. Bar edits move them with the music.
        Check balance with mix_snapshot mode rendered."""
        score = service.get_project(project_id).score
        if (at_bars is None) == (at_ticks is None):
            raise ToolError(
                json.dumps({"code": "INVALID_RANGE", "message": "give at_bars or at_ticks"})
            )
        starts = at_ticks if at_ticks is not None else [_bar_tick(score, b) for b in at_bars]
        result, clips = service.place_sfx(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            sfx_id=sfx_id,
            start_ticks=starts,
            sfx_revision=sfx_revision,
            gain_db=gain_db,
            operation_id=operation_id,
        )
        return {**result.to_dict(), "clipIds": clips}

    @server.tool()
    @_tool_errors
    def remove_sfx_clips(
        project_id: str,
        expected_revision: int,
        track_id: str,
        clip_ids: Annotated[list[str] | None, Field(description="Clips to remove")] = None,
        start_bar: Annotated[int | None, Field(ge=1, description="Or a bar range")] = None,
        end_bar: Annotated[int | None, Field(ge=1, description="1-based, inclusive")] = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Remove placed sound effect clips from a track: by id (get_mix lists them) or
        every clip that starts in a bar range."""
        lo = hi = None
        if start_bar is not None or end_bar is not None:
            score = service.get_project(project_id).score
            lo, hi = _range(score, start_bar, end_bar, None, None)
        result, removed = service.remove_sfx_clips(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            clip_ids=clip_ids,
            start_tick=lo,
            end_tick=hi,
            operation_id=operation_id,
        )
        return {**result.to_dict(), "removedClipIds": removed}

    @server.tool()
    @_tool_errors
    def set_effects(
        project_id: str,
        expected_revision: int,
        track_id: str,
        preset: Annotated[
            str | None, Field(description="A name from list_effect_presets, e.g. retro-hall")
        ] = None,
        effects: Annotated[
            list[EffectIn] | None,
            Field(description="The whole chain in order (max 8); [] removes every effect"),
        ] = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Set a track's audio effect chain (give preset or effects). Effects process the
        track's own audio before the mix, in order: eq (cuts, shelves, a bell), compressor,
        delay (ms or beats), reverb, distortion, bitcrush, filter, width (stereo spread;
        above 1 widens even a mono part). They apply to WAV/MP3/stems renders and browser
        playback; MIDI export stays dry. Each effected track renders separately, so
        renders take longer."""
        chain = None if effects is None else [fx.model_dump(exclude_none=True) for fx in effects]
        return service.set_effects(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            effects=chain,
            preset=preset,
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def set_bus(
        project_id: str,
        expected_revision: int,
        bus_id: str,
        name: str | None = None,
        preset: Annotated[str | None, Field(description="Effect preset for the bus")] = None,
        effects: Annotated[
            list[EffectIn] | None, Field(description="The bus effect chain in order")
        ] = None,
        gain_db: Annotated[float | None, Field(ge=-60, le=12)] = None,
        mute: bool | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Create or change a bus (max 8): a mix channel with no notes. Use one as a shared
        effect return (e.g. a "hall" bus with retro-hall at mix 1.0 that several tracks
        send to) or as a group ("drums", "strings") that tracks route their output to so
        one chain and one fader treat them together. Omitted settings keep their value.
        Audio renders only; MIDI export ignores buses."""
        chain = None if effects is None else [fx.model_dump(exclude_none=True) for fx in effects]
        return service.set_bus(
            project_id,
            expected_revision=expected_revision,
            bus_id=bus_id,
            name=name,
            effects=chain,
            preset=preset,
            gain_db=gain_db,
            mute=mute,
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def remove_bus(
        project_id: str, expected_revision: int, bus_id: str, operation_id: str | None = None
    ) -> dict[str, Any]:
        """Delete a bus. Tracks routed to it go back to the master mix; sends to it go."""
        return service.remove_bus(
            project_id,
            expected_revision=expected_revision,
            bus_id=bus_id,
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def set_track_routing(
        project_id: str,
        expected_revision: int,
        track_id: str,
        output: Annotated[
            str | None,
            Field(description='A bus id to route the track into, or "master"; omit to keep'),
        ] = None,
        sends: Annotated[
            list[SendIn] | None,
            Field(description="Replaces the track's sends (after its effects); [] clears"),
        ] = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Route a track: its output (a group bus or the master mix) and its sends to
        effect buses. A routed track no longer reaches the master directly."""
        return service.set_track_routing(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            output=None if output in (None, "master") else output,
            set_output=output is not None,
            sends=None if sends is None else [s.model_dump() for s in sends],
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def mix_snapshot(
        project_id: str,
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        revision: int | None = None,
        mode: Annotated[
            Literal["estimate", "rendered"],
            Field(
                description="estimate: instant, from the notes; rendered: renders each "
                "track and measures LUFS, true peak, real bands and stereo image (slower)"
            ),
        ] = "estimate",
    ) -> dict[str, Any]:
        """Where each part sits in the mix, estimated from the notes (no render, instant):
        per track pan, levelDb (relative), height (mean pitch), width, activity; its
        frequency pockets (dB per third-octave band on the levelDb scale, -90 = nothing,
        in bandsHz order); overlaps: pairs of parts crowding the same band at the same time, with
        severity, the worst bars and suggested fixes (tool and arguments); totals with
        empty bands. Run it on the last few bars after a change, or on the whole song
        before finishing. Read-only."""
        score = service.get_project(project_id).score
        lo, hi = (
            (None, None)
            if start_bar is None and end_bar is None
            else _range(score, start_bar, end_bar or start_bar, None, None)
        )
        if mode == "rendered":
            from midimcp.views import rendered_snapshot

            return rendered_snapshot(ctx, project_id, start_tick=lo, end_tick=hi, revision=revision)
        return service.mix_snapshot(project_id, start_tick=lo, end_tick=hi, revision=revision)

    @server.tool()
    @_tool_errors
    def get_mix(project_id: str, revision: int | None = None) -> dict[str, Any]:
        """The mixer in one call: each track's gain, pan, mute, solo, whether it is heard,
        its note range, sends, effects, output bus and automation ranges, plus the buses
        with their inputs. Read-only."""
        return service.get_mix(project_id, revision=revision)

    @server.tool()
    @_tool_errors
    def suggest_progression(
        project_id: str,
        mood: Annotated[
            Literal["heroic", "calm", "sad", "mysterious", "tense", "town"],
            Field(description="Picks the phrase pool"),
        ] = "heroic",
        start_bar: Annotated[int, Field(ge=1, description="1-based first bar")] = 1,
        bars: Annotated[
            int | None, Field(ge=1, le=512, description="How many bars; omit = to the song end")
        ] = None,
        chords_per_bar: Annotated[int, Field(ge=1, le=2)] = 1,
        ending: Annotated[
            Literal["turnaround", "tonic", "free"],
            Field(
                description="turnaround = last chord leads back to bar 1 (for loops); "
                "tonic = end at home; free = leave the phrase as picked"
            ),
        ] = "turnaround",
        seed: Annotated[int, Field(description="Change it for a different chart")] = 0,
    ) -> dict[str, Any]:
        """Suggest a chord chart in the song's key and mode (dorian, mixolydian, lydian and
        phrygian get a colour phrase). Read-only: pass mergedHarmony to set_arrangement's
        harmony to use it; it keeps the chords outside these bars."""
        return service.suggest_progression(
            project_id,
            start_bar=start_bar,
            bars=bars,
            mood=mood,
            chords_per_bar=chords_per_bar,
            ending=ending,
            seed=seed,
        )

    @server.tool()
    @_tool_errors
    def voice_chords(
        project_id: str,
        expected_revision: int,
        track_id: str,
        low: Annotated[int, Field(ge=0, le=83, description="Lowest pitch (52 = E3)")] = 52,
        high: Annotated[int, Field(ge=1, le=84, description="Highest pitch, at most C6 (84)")] = 76,
        voices: Annotated[int, Field(ge=2, le=5)] = 3,
        rhythm: Annotated[
            Literal["sustain", "half", "beats", "offbeats", "eighths"],
            Field(description="sustain holds each chord; the others restrike it"),
        ] = "sustain",
        velocity: Annotated[int, Field(ge=1, le=127)] = 72,
        humanize: Annotated[int, Field(ge=0, le=20, description="Seeded velocity spread")] = 0,
        seed: int = 0,
        replace: Annotated[
            bool, Field(description="true = clear the track's notes in the range first")
        ] = True,
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Write the chord chart into a track as voice-led chords: each chord takes the
        voicing nearest the last one, so the inner voices move by step. Needs a chord
        chart (set_arrangement harmony, or suggest_progression)."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.voice_chords(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            start_tick=lo,
            end_tick=hi,
            replace=replace,
            operation_id=operation_id,
            low=low,
            high=high,
            voices=voices,
            rhythm=rhythm,
            velocity=velocity,
            humanize=humanize,
            seed=seed,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def arpeggiate(
        project_id: str,
        expected_revision: int,
        track_id: str,
        pattern: Annotated[
            Literal["up", "down", "updown", "downup", "random", "broken"],
            Field(description="broken = 1-3-2-4; random is seeded and never repeats a note"),
        ] = "up",
        grid: Grid = "1/16",
        grid_ticks: Annotated[int | None, Field(ge=30, description="Overrides grid")] = None,
        octaves: Annotated[int, Field(ge=1, le=3)] = 1,
        low: Annotated[int, Field(ge=0, le=83, description="Lowest pitch (55 = G3)")] = 55,
        high: Annotated[int, Field(ge=1, le=84, description="Highest pitch, at most C6 (84)")] = 79,
        gate: Annotated[float, Field(ge=0.1, le=1.0, description="Share of each step")] = 0.85,
        velocity: Annotated[int, Field(ge=1, le=127)] = 70,
        humanize: Annotated[int, Field(ge=0, le=20)] = 0,
        seed: int = 0,
        replace: bool = True,
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Write an arpeggio of each chord in the chart into a track, one chord tone per
        grid step, restarting the pattern on each chord."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.arpeggiate(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            start_tick=lo,
            end_tick=hi,
            replace=replace,
            operation_id=operation_id,
            low=low,
            high=high,
            pattern=pattern,
            rate_ticks=_grid(project_id, grid, grid_ticks),
            octaves=octaves,
            gate=gate,
            velocity=velocity,
            humanize=humanize,
            seed=seed,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def generate_bassline(
        project_id: str,
        expected_revision: int,
        track_id: str,
        style: Annotated[
            Literal["roots", "pulse", "root_fifth", "octaves", "walking"],
            Field(
                description="roots = held; pulse = eighths; root_fifth = root then fifth each "
                "half bar; octaves = eighths jumping an octave; walking = quarter notes that "
                "step into the next chord"
            ),
        ] = "root_fifth",
        low: Annotated[int, Field(ge=0, le=72, description="Lowest pitch (33 = A1)")] = 33,
        high: Annotated[int, Field(ge=12, le=84, description="Highest pitch (55 = G3)")] = 55,
        velocity: Annotated[int, Field(ge=1, le=127)] = 84,
        humanize: Annotated[int, Field(ge=0, le=20)] = 0,
        seed: int = 0,
        replace: bool = True,
        start_bar: RangeStartBar = None,
        end_bar: RangeEndBar = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Write a bassline that follows the chord chart (slash chords give the bass note).
        Each chord's root is placed near the last bass note so the line does not jump."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.generate_bassline(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            start_tick=lo,
            end_tick=hi,
            replace=replace,
            operation_id=operation_id,
            style=style,
            low=low,
            high=high,
            velocity=velocity,
            humanize=humanize,
            seed=seed,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def shape_expression(
        project_id: str,
        expected_revision: int,
        track_id: str,
        start_bar: Annotated[
            int | None, Field(description="1-based, inclusive; omit = whole song")
        ] = None,
        end_bar: Annotated[int | None, Field(description="1-based, inclusive")] = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        base: Annotated[int, Field(ge=0, le=127, description="Expression at phrase starts")] = 96,
        peak: Annotated[
            int, Field(ge=0, le=127, description="Expression at each phrase's high point")
        ] = 120,
        swell: Annotated[
            int, Field(ge=0, le=40, description="Extra rise/fall inside held notes")
        ] = 10,
        long_note_ticks: Annotated[
            int,
            Field(
                ge=1, description="Notes this long swell and get vibrato (1440 = dotted quarter)"
            ),
        ] = 1440,
        vibrato_depth: Annotated[
            int,
            Field(
                ge=0,
                le=127,
                description="Vibrato (CC1) on held notes; 0 = leave vibrato alone. 25-50 natural",
            ),
        ] = 40,
        vibrato_delay_ticks: Annotated[
            int, Field(ge=0, description="Straight tone before vibrato starts")
        ] = 240,
        resolution_ticks: Annotated[int, Field(ge=10, le=480)] = 60,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Give a melody life inside its notes: volume swells across each phrase and within held
        notes (CC11 expression) and a delayed vibrato that fades in on held notes (CC1). Replaces
        the track's expression (and vibrato) curves in the range. Best for flutes, strings,
        brass, voices; skip plucked or struck instruments (lute, harp, piano)."""
        lo, hi = _optional_range(project_id, start_bar, end_bar, start_tick, end_tick)
        return service.shape_expression(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            start_tick=lo,
            end_tick=hi,
            settings=ExpressionSettings(
                base=base,
                peak=peak,
                swell=swell,
                long_note_ticks=long_note_ticks,
                vibrato_depth=vibrato_depth,
                vibrato_delay_ticks=vibrato_delay_ticks,
                resolution_ticks=resolution_ticks,
            ),
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def set_effect_automation(
        project_id: str,
        expected_revision: int,
        owner_id: Annotated[str, Field(description="A track id or a bus id")],
        effect: Annotated[int, Field(ge=0, le=7, description="Index in its effect chain")],
        param: Annotated[
            str,
            Field(
                description="filter: cutoffHz; reverb/delay/bitcrush: mix; distortion: drive "
                "or mix; width: amount"
            ),
        ],
        points: list[EffectPointIn],
        start_bar: Annotated[int | None, Field(description="1-based, inclusive")] = None,
        end_bar: Annotated[int | None, Field(description="1-based, inclusive")] = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Draw an effect parameter over time on a track or bus (replaces the points in
        the range; empty list clears). Values glide in a straight line between points
        (cutoff glides evenly in pitch) and hold outside them. Use for filter sweeps,
        a reverb or delay throw on one phrase, or a part widening into the chorus.
        Changing the effect at that index in the chain removes its lanes."""
        snap = service.get_project(project_id)
        lo, hi = _range(snap.score, start_bar, end_bar, start_tick, end_tick)
        return service.set_effect_automation(
            project_id,
            expected_revision=expected_revision,
            owner_id=owner_id,
            effect=effect,
            param=param,
            start_tick=lo,
            end_tick=hi,
            points=[p.model_dump() for p in points],
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def automate_curve(
        project_id: str,
        expected_revision: int,
        owner_id: Annotated[str, Field(description="A track id (or a bus id for effects)")],
        shape: Literal["linear", "exponential", "sine", "triangle", "square", "steps"],
        from_value: float,
        to_value: float,
        lane: Annotated[
            Literal[
                "expression",
                "modulation",
                "pitchBend",
                "sustain",
                "volume",
                "pan",
                "reverb",
                "chorus",
                "brightness",
            ]
            | None,
            Field(description="A MIDI lane of a track; or give effect and param"),
        ] = None,
        effect: Annotated[int | None, Field(ge=0, le=7)] = None,
        param: str | None = None,
        start_bar: Annotated[int | None, Field(description="1-based, inclusive")] = None,
        end_bar: Annotated[int | None, Field(description="1-based, inclusive")] = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        cycles: Annotated[
            float, Field(gt=0, le=64, description="sine/triangle/square: cycles in the range")
        ] = 1.0,
        steps: Annotated[int, Field(ge=2, le=64, description="steps: number of levels")] = 4,
        resolution_ticks: Annotated[
            int, Field(ge=10, le=3840, description="One point every N ticks (120 = 1/32)")
        ] = 120,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """One call for a shaped curve over a bar range, replacing that range's points:
        linear (fades, sweeps), exponential (even in ratio; best for cutoff Hz), sine,
        triangle and square (LFOs: tremolo with expression, auto-pan with pan, a wobble
        with filter cutoffHz; `cycles` across the range), steps (`steps` levels).
        from_value is the start (and the low point of an LFO), to_value the end (and its
        peak). MIDI lanes take whole numbers in their range; effect params their range."""
        snap = service.get_project(project_id)
        lo, hi = _range(snap.score, start_bar, end_bar, start_tick, end_tick)
        return service.automate_curve(
            project_id,
            expected_revision=expected_revision,
            owner_id=owner_id,
            start_tick=lo,
            end_tick=hi,
            shape=shape,
            from_value=from_value,
            to_value=to_value,
            lane=lane,
            effect=effect,
            param=param,
            cycles=cycles,
            steps=steps,
            resolution_ticks=resolution_ticks,
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def set_automation(
        project_id: str,
        expected_revision: int,
        track_id: str,
        lane: Literal[
            "expression",
            "modulation",
            "pitchBend",
            "sustain",
            "volume",
            "pan",
            "reverb",
            "chorus",
            "brightness",
        ],
        points: list[PointIn],
        start_bar: Annotated[int | None, Field(description="1-based, inclusive")] = None,
        end_bar: Annotated[int | None, Field(description="1-based, inclusive")] = None,
        start_tick: int | None = None,
        end_tick: int | None = None,
        interpolate: Annotated[
            bool, Field(description="Join the points with straight ramps")
        ] = False,
        resolution_ticks: Annotated[int, Field(ge=10, le=480)] = 60,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Hand-draw one controller curve of a track in a bar/tick range (replaces the points
        there; empty list clears). expression = CC11 volume inside the track (fade in/out,
        swells); modulation = CC1 vibrato depth; pitchBend = slides (+-8191 = +-2 semitones;
        return to 0 before the next note). Sustain = CC64 pedal: use 127 down, 0 up,
        with explicit release points around chord changes. The original pedal
        setting resumes at the end of the edited range. volume = CC7 track fader for fades
        over a section (0-127; the track's gainDb sets where it starts); pan = CC10 pan
        movement (0 left, 64 centre, 127 right; the track's pan sets where it starts).
        reverb / chorus = CC91 / CC93 send over time (0 dry; starts at the track's send);
        brightness = CC74 filter sweep (64 as sampled, 0 muffled, 127 bright; starts at
        the track's brightness). GM tracks only: sampled tracks refuse these three.
        """
        snap = service.get_project(project_id)
        lo, hi = _range(snap.score, start_bar, end_bar, start_tick, end_tick)
        return service.set_automation(
            project_id,
            expected_revision=expected_revision,
            track_id=track_id,
            lane=lane,
            start_tick=lo,
            end_tick=hi,
            points=[p.model_dump() for p in points],
            interpolate_ramps=interpolate,
            resolution_ticks=resolution_ticks,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    @server.tool()
    @_tool_errors
    def restore_revision(
        project_id: str, expected_revision: int, revision: int, operation_id: str | None = None
    ) -> dict[str, Any]:
        """Make an earlier revision's music the new head (history is kept; locks apply)."""
        return service.restore_revision(
            project_id,
            expected_revision=expected_revision,
            revision=revision,
            author="agent",
            operation_id=operation_id,
        ).to_dict()

    # ------------------------------------------------- validation and audio

    @server.tool()
    @_tool_errors
    def validate_project(project_id: str, strict: bool | None = None) -> dict[str, Any]:
        """Errors (must fix), warnings (musical advice), summary, and soundbank checks."""
        snap = service.get_project(project_id)
        report = validate_score(snap.score, snap.brief, strict=strict)
        report.issues += source_issues(ctx, snap.score)
        return {"projectId": project_id, "revision": snap.revision, **report.to_dict()}

    @server.tool()
    @_tool_errors
    def render_preview(
        project_id: str,
        revision: int | None = None,
        start_bar: int | None = None,
        end_bar: int | None = None,
        speed: Annotated[float, Field(ge=0.25, le=4.0, description="1.25 = 125% speed")] = 1.0,
        wait_seconds: Annotated[float, Field(ge=0, le=120)] = 60,
    ) -> dict[str, Any]:
        """Render a WAV preview with the project's soundbank. Waits up to wait_seconds;
        otherwise poll get_render_status with the jobId."""
        snap = (
            ctx.store.load_revision(project_id, revision)
            if revision is not None
            else service.get_project(project_id)
        )
        kwargs: dict[str, Any] = {"speed": speed}
        if start_bar is not None or end_bar is not None:
            kwargs["start_tick"], kwargs["end_tick"] = _range(
                snap.score, start_bar, end_bar, None, None
            )
        job = ctx.jobs.submit(snap.score, **kwargs)
        ctx.jobs.wait(job, wait_seconds)
        return job.to_dict()

    @server.tool()
    @_tool_errors
    def get_render_status(job_id: str) -> dict[str, Any]:
        """Status of a render job: queued, running, completed (with downloadPath) or failed."""
        job = ctx.jobs.get(job_id)
        if job is None:
            raise ToolError(json.dumps({"code": "JOB_NOT_FOUND", "message": job_id}))
        return job.to_dict()

    @server.tool()
    @_tool_errors
    def export_project(
        project_id: str,
        format: Literal["midi", "wav", "mp3", "json", "stems"],
        revision: int | None = None,
        speed: Annotated[float, Field(ge=0.25, le=4.0)] = 1.0,
        bitrate: Annotated[
            Literal[128, 192, 256, 320], Field(description="MP3 kbps (mp3 only)")
        ] = 192,
        loudness_lufs: Annotated[
            float | None,
            Field(
                ge=-30,
                le=-5,
                description="wav/mp3: normalise to this integrated loudness (-14 streaming, "
                "-16 to -18 game music); true peak is held at or under -1 dBTP",
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Write an export into the project's exports folder; the user downloads it from the
        web UI (downloadPath). json = score + brief; mp3 = rendered audio encoded with LAME;
        stems = a zip with one full-length WAV per unmuted track (for mixing in a DAW or
        adaptive music in a game engine). With loudness_lufs the result reports measured
        and result LUFS, the gain and whether the peak ceiling limited it."""
        return export_project_files(
            ctx,
            project_id,
            format,
            revision=revision,
            speed=speed,
            bitrate=bitrate,
            loudness_lufs=loudness_lufs,
        )

    register_sfx_tools(server, ctx, _tool_errors)

    # Advertise portable schemas so Gemini-based clients (Antigravity) accept every tool.
    brief = portable_schema(Brief.model_json_schema(by_alias=True))["properties"]
    editable = {k: v for k, v in brief.items() if k not in {"locks", "schemaVersion"}}
    make_tools_portable(server, {"update_brief": {"changes": editable}, **sfx_schema_hints()})
    return server
