"""Canonical score document (schema 1.6.0; earlier 1.x documents load unchanged).

The score is the project's source of truth. Field names serialize as camelCase
to match ``docs/reference/03-score-format.md``. Models enforce per-field
structure; cross-field rules (unique IDs, notes inside the timeline, brief
constraints) live in :mod:`midimcp.validation`.
"""

from __future__ import annotations

import itertools
import re
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from midimcp.music.theory import MODES, normalize_mode, parse_note_name

# 1.3.0 adds sustain automation and a sampled-track release override.
# 1.4.0 adds reusable note patterns, their placements on tracks, and point markers.
# 1.5.0 adds track solo and volume (CC7) and pan (CC10) automation lanes.
# 1.6.0 adds a tempo map: tempo changes after the starting tempo.
# 1.7.0 adds track reverb and chorus sends and brightness, each with a lane.
# 1.8.0 adds a per-track audio effect chain (``effects``), applied to the track's stem.
# 1.9.0 adds buses (effect returns and groups), track sends and output routing, and a
# compressor sidechain source.
# 1.10.0 adds effect automation lanes on tracks and buses.
# 1.11.0 adds audio clips: rendered sound effects placed on a track as one-shots.
SCORE_SCHEMA_VERSION: Final = "1.11.0"
SUPPORTED_SCORE_SCHEMA_VERSIONS: Final = frozenset(
    {
        "1.0.0",
        "1.1.0",
        "1.2.0",
        "1.3.0",
        "1.4.0",
        "1.5.0",
        "1.6.0",
        "1.7.0",
        "1.8.0",
        "1.9.0",
        "1.10.0",
        SCORE_SCHEMA_VERSION,
    }
)

ID_PATTERN: Final = r"^[a-z0-9][a-z0-9_-]{0,63}$"
TRACK_ROLES: Final = (
    "melody",
    "countermelody",
    "accompaniment",
    "bass",
    "pad",
    "percussion",
)
INSTRUMENT_ID_PATTERN: Final = r"^[a-z0-9][a-z0-9_.-]{0,127}$"
_ID_RE: Final = re.compile(ID_PATTERN)

Identifier = Annotated[str, Field(pattern=ID_PATTERN)]
NonNegativeTick = Annotated[int, Field(ge=0)]
PositiveTick = Annotated[int, Field(ge=1)]


def is_valid_identifier(value: str) -> bool:
    return bool(_ID_RE.match(value))


class ScoreModel(BaseModel):
    """Base: camelCase JSON, strict types, unknown fields rejected."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        strict=True,
        extra="forbid",
        validate_assignment=True,
    )

    def to_json_dict(self) -> dict:
        return self.model_dump(mode="json", by_alias=True)


class Note(ScoreModel):
    id: Identifier
    pitch: Annotated[int, Field(ge=0, le=127)]
    start_tick: NonNegativeTick
    duration_ticks: PositiveTick
    velocity: Annotated[int, Field(ge=1, le=127)]

    @property
    def end_tick(self) -> int:
        return self.start_tick + self.duration_ticks


# Automation lanes: JSON name -> (MIDI meaning, lowest value, highest value, resting value).
AUTOMATION_LANES: Final[dict[str, tuple[str, int, int, int]]] = {
    "expression": ("CC11 expression (127 = full volume)", 0, 127, 127),
    "modulation": ("CC1 modulation (vibrato depth, 0 = none)", 0, 127, 0),
    "sustain": ("CC64 sustain pedal (0-63 up, 64-127 down)", 0, 127, 0),
    "pitchBend": ("pitch bend (8191 = +2 semitones, -8192 = -2)", -8192, 8191, 0),
    # Volume and pan rest at the track's own gainDb and pan (see resting_value).
    "volume": ("CC7 channel volume (fades; 100 = about -4 dB)", 0, 127, 100),
    "pan": ("CC10 pan (0 = left, 64 = centre, 127 = right)", 0, 127, 64),
    # Sends and brightness rest at the track's reverbSend, chorusSend and brightness.
    "reverb": ("CC91 reverb send (0 = dry)", 0, 127, 0),
    "chorus": ("CC93 chorus send (0 = dry)", 0, 127, 0),
    "brightness": ("CC74 brightness / filter cutoff (64 = as sampled)", 0, 127, 64),
}


class ControlPoint(ScoreModel):
    """A controller value that holds from ``tick`` until the next point of its lane."""

    tick: NonNegativeTick
    value: Annotated[int, Field(ge=-8192, le=8191)]


class Automation(ScoreModel):
    """Per-track controller curves (step points; tools add ramps as dense points)."""

    expression: list[ControlPoint] = Field(default_factory=list)
    modulation: list[ControlPoint] = Field(default_factory=list)
    pitch_bend: list[ControlPoint] = Field(default_factory=list)
    sustain: list[ControlPoint] = Field(default_factory=list)
    volume: list[ControlPoint] = Field(default_factory=list)
    pan: list[ControlPoint] = Field(default_factory=list)
    reverb: list[ControlPoint] = Field(default_factory=list)
    chorus: list[ControlPoint] = Field(default_factory=list)
    brightness: list[ControlPoint] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ordered_and_in_range(self) -> Automation:
        for lane, points in self.lanes().items():
            _, low, high, _ = AUTOMATION_LANES[lane]
            for point in points:
                if not low <= point.value <= high:
                    raise ValueError(f"{lane} value {point.value} must be {low}..{high}")
            for a, b in itertools.pairwise(points):
                if b.tick <= a.tick:
                    raise ValueError(f"{lane} points must have strictly increasing ticks")
        return self

    def lanes(self) -> dict[str, list[ControlPoint]]:
        return {
            "expression": self.expression,
            "modulation": self.modulation,
            "pitchBend": self.pitch_bend,
            "sustain": self.sustain,
            "volume": self.volume,
            "pan": self.pan,
            "reverb": self.reverb,
            "chorus": self.chorus,
            "brightness": self.brightness,
        }

    @property
    def is_empty(self) -> bool:
        return not any(self.lanes().values())


LANE_FIELDS: Final = {
    "expression": "expression",
    "modulation": "modulation",
    "pitchBend": "pitch_bend",
    "sustain": "sustain",
    "volume": "volume",
    "pan": "pan",
    "reverb": "reverb",
    "chorus": "chorus",
    "brightness": "brightness",
}


class SamplerBinding(ScoreModel):
    """Allowlisted sampled source pinned to the complete patch content."""

    patch_id: Identifier
    patch_sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


# --------------------------------------------------------------- audio effects
# Applied in chain order to the track's own rendered stem before the mix (audio
# renders only; MIDI export keeps the dry GM track). See ``midimcp.effects``.

Db = Annotated[float, Field(ge=-24.0, le=24.0)]
Mix = Annotated[float, Field(ge=0.0, le=1.0, description="0 = dry, 1 = all effect")]


class EqEffect(ScoreModel):
    type: Literal["eq"] = "eq"
    low_cut_hz: Annotated[float, Field(ge=0.0, le=2_000.0, description="0 = off")] = 0.0
    high_cut_hz: Annotated[float, Field(ge=0.0, le=22_000.0, description="0 = off")] = 0.0
    low_gain_db: Db = 0.0  # shelf below lowHz
    low_hz: Annotated[float, Field(ge=40.0, le=1_000.0)] = 200.0
    mid_gain_db: Db = 0.0  # bell at midHz
    mid_hz: Annotated[float, Field(ge=100.0, le=10_000.0)] = 1_000.0
    mid_q: Annotated[float, Field(ge=0.3, le=10.0)] = 1.0
    high_gain_db: Db = 0.0  # shelf above highHz
    high_hz: Annotated[float, Field(ge=1_000.0, le=16_000.0)] = 5_000.0


class CompressorEffect(ScoreModel):
    type: Literal["compressor"] = "compressor"
    threshold_db: Annotated[float, Field(ge=-60.0, le=0.0)] = -18.0
    ratio: Annotated[float, Field(ge=1.0, le=20.0)] = 3.0
    knee_db: Annotated[float, Field(ge=0.0, le=24.0)] = 6.0
    attack_ms: Annotated[float, Field(ge=0.1, le=200.0)] = 10.0
    release_ms: Annotated[float, Field(ge=5.0, le=2_000.0)] = 150.0
    makeup_db: Annotated[float, Field(ge=0.0, le=24.0)] = 0.0
    sidechain: Annotated[
        str | None,
        Field(
            pattern=ID_PATTERN,
            description="A track id whose dry sound drives the compressor (ducking)",
        ),
    ] = None


class DelayEffect(ScoreModel):
    type: Literal["delay"] = "delay"
    time_ms: Annotated[float, Field(ge=10.0, le=2_000.0)] = 250.0
    beats: Annotated[
        float | None,
        Field(gt=0.0, le=4.0, description="Echo every N quarter notes (overrides timeMs)"),
    ] = None
    feedback: Annotated[float, Field(ge=0.0, le=0.9)] = 0.35
    mix: Mix = 0.25
    ping_pong: bool = False


class ReverbEffect(ScoreModel):
    type: Literal["reverb"] = "reverb"
    decay: Annotated[float, Field(ge=0.1, le=8.0, description="seconds to fall 60 dB")] = 1.8
    damping: Annotated[float, Field(ge=0.0, le=1.0, description="1 = dark tail")] = 0.5
    predelay_ms: Annotated[float, Field(ge=0.0, le=200.0)] = 15.0
    mix: Mix = 0.25


class DistortionEffect(ScoreModel):
    type: Literal["distortion"] = "distortion"
    drive: Annotated[float, Field(ge=0.0, le=1.0, description="tanh saturation")] = 0.4
    mix: Mix = 1.0


class BitcrushEffect(ScoreModel):
    type: Literal["bitcrush"] = "bitcrush"
    bits: Annotated[int, Field(ge=2, le=16)] = 8
    sample_rate: Annotated[float, Field(ge=1_000.0, le=48_000.0)] = 11_025.0
    mix: Mix = 1.0


class FilterEffect(ScoreModel):
    type: Literal["filter"] = "filter"
    mode: Literal["lowpass", "highpass", "bandpass"] = "lowpass"
    cutoff_hz: Annotated[float, Field(ge=20.0, le=20_000.0)] = 2_000.0
    resonance: Annotated[float, Field(ge=0.5, le=10.0, description="Q; 0.707 = flat")] = 0.707


class WidthEffect(ScoreModel):
    type: Literal["width"] = "width"
    amount: Annotated[
        float,
        Field(ge=0.0, le=2.0, description="0 = mono, 1 = unchanged, 2 = extra wide"),
    ] = 1.4


Effect = Annotated[
    EqEffect
    | CompressorEffect
    | DelayEffect
    | ReverbEffect
    | DistortionEffect
    | BitcrushEffect
    | FilterEffect
    | WidthEffect,
    Field(discriminator="type"),
]
MAX_EFFECTS_PER_TRACK: Final = 8


# Effect parameters that can change over time: type -> param (JSON name) -> (low, high).
AUTOMATABLE_EFFECT_PARAMS: Final[dict[str, dict[str, tuple[float, float]]]] = {
    "filter": {"cutoffHz": (20.0, 20_000.0)},
    "reverb": {"mix": (0.0, 1.0)},
    "delay": {"mix": (0.0, 1.0)},
    "distortion": {"drive": (0.0, 1.0), "mix": (0.0, 1.0)},
    "bitcrush": {"mix": (0.0, 1.0)},
    "width": {"amount": (0.0, 2.0)},
}


class EffectPoint(ScoreModel):
    tick: NonNegativeTick
    value: float


class EffectLane(ScoreModel):
    """One effect parameter over time. Values glide in a straight line between points
    (cutoff glides evenly in pitch) and hold before the first and after the last."""

    effect: Annotated[int, Field(ge=0, lt=8, description="Index in the effect chain")]
    param: str
    points: list[EffectPoint] = Field(min_length=1, max_length=4096)

    @model_validator(mode="after")
    def _increasing(self) -> EffectLane:
        for a, b in itertools.pairwise(self.points):
            if b.tick <= a.tick:
                raise ValueError("effect lane points must have strictly increasing ticks")
        return self


def _check_effect_lanes(owner: str, effects: list, lanes: list[EffectLane]) -> None:
    seen = set()
    for lane in lanes:
        if lane.effect >= len(effects):
            raise ValueError(f"{owner!r} effect lane names effect {lane.effect}, past the chain")
        kind = effects[lane.effect].type
        params = AUTOMATABLE_EFFECT_PARAMS.get(kind, {})
        if lane.param not in params:
            choices = ", ".join(params) or "nothing"
            raise ValueError(f"{owner!r} {kind} can automate {choices}, not {lane.param!r}")
        low, high = params[lane.param]
        for point in lane.points:
            if not low <= point.value <= high:
                raise ValueError(f"{kind} {lane.param} value {point.value} must be {low}..{high}")
        if (lane.effect, lane.param) in seen:
            raise ValueError(f"{owner!r} has two lanes for effect {lane.effect} {lane.param}")
        seen.add((lane.effect, lane.param))


class Send(ScoreModel):
    """A copy of the track's processed sound fed to a bus (after its effects, gain, pan)."""

    bus_id: Identifier
    level_db: Annotated[float, Field(ge=-60.0, le=6.0)] = -6.0


class Bus(ScoreModel):
    """A mix channel with no notes: tracks route (``output``) or send to it, its effect
    chain runs on the sum, and the result goes to the master mix."""

    id: Identifier
    name: Annotated[str, Field(min_length=1, max_length=100)]
    effects: list[Effect] = Field(default_factory=list, max_length=MAX_EFFECTS_PER_TRACK)
    effect_automation: list[EffectLane] = Field(default_factory=list)
    gain_db: Annotated[float, Field(ge=-60.0, le=12.0)] = 0.0
    mute: bool = False

    @model_validator(mode="after")
    def _lanes_fit_chain(self) -> Bus:
        _check_effect_lanes(self.id, self.effects, self.effect_automation)
        return self


MAX_BUSES: Final = 8


class Placement(ScoreModel):
    """A pattern stamped onto a track. ``note_ids`` are the notes it wrote, so a
    pattern edit can rewrite them; hand edits to those notes are replaced then."""

    id: Identifier
    pattern_id: Identifier
    start_tick: NonNegativeTick
    transpose: Annotated[int, Field(ge=-48, le=48)] = 0
    note_ids: list[Identifier] = Field(default_factory=list)


MAX_AUDIO_CLIPS_PER_TRACK: Final = 256


class AudioClip(ScoreModel):
    """A sound effect placed as a one-shot: it plays from ``start_tick`` to its own end
    at its own pitch and length (tempo and preview speed move it, never stretch it).
    ``sfx_revision`` pins the exact sound, so the song renders the same later."""

    id: Identifier
    sfx_id: Identifier
    sfx_revision: Annotated[int, Field(ge=1)]
    start_tick: NonNegativeTick
    gain_db: Annotated[float, Field(ge=-60.0, le=12.0)] = 0.0


class Track(ScoreModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1, max_length=100)]
    instrument_id: Annotated[str, Field(pattern=INSTRUMENT_ID_PATTERN)]
    is_percussion: bool = False
    gain_db: Annotated[float, Field(ge=-60.0, le=12.0)] = 0.0
    pan: Annotated[float, Field(ge=-1.0, le=1.0)] = 0.0
    mute: bool = False
    solo: bool = False
    # MIDI sends: CC91 reverb and CC93 chorus (0 = dry) and CC74 brightness (64 = as
    # sampled). The synth applies them; sampled (sfizz) tracks ignore them.
    reverb_send: Annotated[int, Field(ge=0, le=127)] = 0
    chorus_send: Annotated[int, Field(ge=0, le=127)] = 0
    brightness: Annotated[int, Field(ge=0, le=127)] = 64
    role: Literal[TRACK_ROLES] | None = None  # type: ignore[valid-type]
    notes: list[Note] = Field(default_factory=list)
    automation: Automation = Field(default_factory=Automation)
    sampler: SamplerBinding | None = None
    release_seconds: Annotated[float, Field(ge=0.0, le=2.0)] | None = None
    placements: list[Placement] = Field(default_factory=list)
    effects: list[Effect] = Field(default_factory=list, max_length=MAX_EFFECTS_PER_TRACK)
    effect_automation: list[EffectLane] = Field(default_factory=list)
    output: Annotated[
        str | None, Field(pattern=ID_PATTERN, description="A bus id; null = the master mix")
    ] = None
    sends: list[Send] = Field(default_factory=list, max_length=MAX_BUSES)
    audio_clips: list[AudioClip] = Field(default_factory=list, max_length=MAX_AUDIO_CLIPS_PER_TRACK)

    @model_validator(mode="after")
    def _lanes_fit_chain(self) -> Track:
        _check_effect_lanes(self.id, self.effects, self.effect_automation)
        return self

    @model_validator(mode="after")
    def _release_requires_sampler(self) -> Track:
        if self.release_seconds is not None and self.sampler is None:
            raise ValueError("releaseSeconds requires a sampled flute source")
        return self


SEND_FIELDS: Final = {"reverb": "reverb_send", "chorus": "chorus_send", "brightness": "brightness"}


class Meter(ScoreModel):
    numerator: Annotated[int, Field(ge=1, le=32)]
    denominator: Literal[1, 2, 4, 8, 16, 32]


class LoopRegion(ScoreModel):
    enabled: bool = False
    start_tick: NonNegativeTick = 0
    end_tick: NonNegativeTick = 0


TempoUs = Annotated[int, Field(ge=100_000, le=6_000_000)]


class TempoChange(ScoreModel):
    """A new tempo from ``tick`` on (a step; ramps are stored as dense steps)."""

    tick: PositiveTick
    tempo_us_per_quarter: TempoUs


class Timeline(ScoreModel):
    ppq: Annotated[int, Field(ge=24, le=15360)] = 960
    tempo_us_per_quarter: TempoUs  # the starting tempo
    meter: Meter
    total_ticks: PositiveTick
    loop: LoopRegion = Field(default_factory=LoopRegion)
    tempo_changes: Annotated[list[TempoChange], Field(max_length=4000)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def _tempo_changes_ordered(self) -> Timeline:
        for a, b in itertools.pairwise(self.tempo_changes):
            if b.tick <= a.tick:
                raise ValueError("tempo changes must have strictly increasing ticks")
        return self

    def tempo_map(self) -> list[tuple[int, int]]:
        """(tick, tempo_us) steps from tick 0, for :mod:`midimcp.music.timing`."""
        return [(0, self.tempo_us_per_quarter)] + [
            (c.tick, c.tempo_us_per_quarter) for c in self.tempo_changes
        ]


class Tonality(ScoreModel):
    tonic_pitch_class: Annotated[int, Field(ge=0, le=11)]
    mode: Annotated[str, Field(json_schema_extra={"enum": list(MODES)})]
    requested_spelling: str | None = None
    display_spelling: str

    @field_validator("mode")
    @classmethod
    def _known_mode(cls, value: str) -> str:
        if value not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        return value

    @model_validator(mode="after")
    def _spellings_match_tonic(self) -> Tonality:
        for label, spelling in (
            ("displaySpelling", self.display_spelling),
            ("requestedSpelling", self.requested_spelling),
        ):
            if spelling is not None and parse_note_name(spelling) != self.tonic_pitch_class:
                raise ValueError(f"{label} {spelling!r} does not match tonicPitchClass")
        return self


class SoundProfile(ScoreModel):
    profile_id: Annotated[str, Field(min_length=1, max_length=128)]
    bank_id: Annotated[str, Field(min_length=1, max_length=128)]
    bank_sha256: str | None = None


class Metadata(ScoreModel):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    usage: str | None = None
    originality: Literal["original"] = "original"
    tags: list[str] = Field(default_factory=list)


class Section(ScoreModel):
    id: Identifier
    label: Annotated[str, Field(min_length=1, max_length=50)]
    start_tick: NonNegativeTick
    end_tick: PositiveTick


class HarmonyEvent(ScoreModel):
    start_tick: NonNegativeTick
    duration_ticks: PositiveTick
    symbol: Annotated[str, Field(min_length=1, max_length=20)]
    roman_numeral: str | None = None


class PatternNote(ScoreModel):
    """A note inside a pattern; ``start_tick`` counts from the pattern start."""

    pitch: Annotated[int, Field(ge=0, le=127)]
    start_tick: NonNegativeTick
    duration_ticks: PositiveTick
    velocity: Annotated[int, Field(ge=1, le=127)]


class Pattern(ScoreModel):
    """A reusable phrase or groove (a clip) that can be placed on any track."""

    id: Identifier
    name: Annotated[str, Field(min_length=1, max_length=100)]
    length_ticks: PositiveTick
    notes: Annotated[list[PatternNote], Field(max_length=4000)] = Field(default_factory=list)

    @model_validator(mode="after")
    def _notes_inside(self) -> Pattern:
        for note in self.notes:
            if note.start_tick >= self.length_ticks:
                raise ValueError(
                    f"pattern {self.id!r} note at {note.start_tick} starts past its length"
                )
        return self


class Marker(ScoreModel):
    """A named point in the song (a cue such as "boss enters" or "door opens")."""

    id: Identifier
    tick: NonNegativeTick
    label: Annotated[str, Field(min_length=1, max_length=80)]


class Score(ScoreModel):
    schema_version: str = SCORE_SCHEMA_VERSION
    project_id: Identifier
    revision: Annotated[int, Field(ge=0)] = 0
    metadata: Metadata
    timeline: Timeline
    tonality: Tonality
    sound_profile: SoundProfile
    tracks: list[Track] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    harmony: list[HarmonyEvent] = Field(default_factory=list)
    patterns: list[Pattern] = Field(default_factory=list)
    markers: list[Marker] = Field(default_factory=list)
    buses: list[Bus] = Field(default_factory=list, max_length=MAX_BUSES)

    @field_validator("schema_version")
    @classmethod
    def _supported_version(cls, value: str) -> str:
        if value not in SUPPORTED_SCORE_SCHEMA_VERSIONS:
            raise ValueError(f"unsupported score schemaVersion {value!r}")
        return value

    @model_validator(mode="after")
    def _placements_name_patterns(self) -> Score:
        known = {p.id for p in self.patterns}
        if len(known) != len(self.patterns):
            raise ValueError("pattern ids must be unique")
        for track in self.tracks:
            for placement in track.placements:
                if placement.pattern_id not in known:
                    raise ValueError(
                        f"placement {placement.id!r} uses unknown pattern {placement.pattern_id!r}"
                    )
        return self

    @model_validator(mode="after")
    def _routing_names_buses_and_tracks(self) -> Score:
        buses = {b.id for b in self.buses}
        if len(buses) != len(self.buses):
            raise ValueError("bus ids must be unique")
        tracks = {t.id for t in self.tracks}
        if buses & tracks:
            raise ValueError(f"bus ids must differ from track ids: {sorted(buses & tracks)}")
        for track in self.tracks:
            if track.output is not None and track.output not in buses:
                raise ValueError(f"track {track.id!r} outputs to unknown bus {track.output!r}")
            sent = [s.bus_id for s in track.sends]
            if len(sent) != len(set(sent)):
                raise ValueError(f"track {track.id!r} sends to the same bus twice")
            for bus_id in sent:
                if bus_id not in buses:
                    raise ValueError(f"track {track.id!r} sends to unknown bus {bus_id!r}")
        clip_ids = [c.id for t in self.tracks for c in t.audio_clips]
        if len(clip_ids) != len(set(clip_ids)):
            raise ValueError("audio clip ids must be unique in the song")
        owners = [(t.id, t.effects) for t in self.tracks] + [(b.id, b.effects) for b in self.buses]
        for owner, chain in owners:
            for fx in chain:
                key = getattr(fx, "sidechain", None)
                if key is not None and (key not in tracks or key == owner):
                    raise ValueError(
                        f"{owner!r} compressor sidechain must name another track, not {key!r}"
                    )
        return self

    def bus(self, bus_id: str) -> Bus | None:
        return next((b for b in self.buses if b.id == bus_id), None)

    @property
    def routed(self) -> bool:
        """True when any bus, send, routing or sidechain needs separate stems."""
        return bool(self.buses) or any(
            getattr(fx, "sidechain", None) for t in self.tracks for fx in t.effects
        )

    def track(self, track_id: str) -> Track | None:
        return next((t for t in self.tracks if t.id == track_id), None)

    @property
    def solo_active(self) -> bool:
        return any(t.solo for t in self.tracks)

    def audible(self, track: Track) -> bool:
        """Mute always silences; while any track is soloed only soloed tracks play."""
        return not track.mute and (track.solo or not self.solo_active)

    def pattern(self, pattern_id: str) -> Pattern | None:
        return next((p for p in self.patterns if p.id == pattern_id), None)


def make_tonality(tonic: str, mode: str) -> Tonality:
    """Build a Tonality from user text such as ``("G#", "ionian")``."""
    from midimcp.music.theory import parse_key

    key = parse_key(tonic, normalize_mode(mode))
    return Tonality(
        tonic_pitch_class=key.tonic_pitch_class,
        mode=key.mode,
        requested_spelling=key.requested_spelling,
        display_spelling=key.display_spelling,
    )
