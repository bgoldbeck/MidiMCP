"""Sound effect patch document (schema sfx-1.0.0).

A patch is a short layered synth recipe, not a score: up to eight layers (an
oscillator, noise, or a two-operator FM pair, each with its own envelopes and
filter) mixed and then sent through one effect chain. Field names serialize as
camelCase like the score. Every random choice is driven by ``seed``, so the same
patch always renders the same samples.
"""

from __future__ import annotations

from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from midimcp.model.score import ID_PATTERN

SFX_SCHEMA_VERSION: Final = "sfx-1.1.0"  # 1.1 adds modes, droplets, impulses, crackle,
# formants and pitch jitter; 1.0 documents load unchanged
SAMPLE_RATE: Final = 48_000
MAX_LAYERS: Final = 8
MAX_DURATION_SECONDS: Final = 10.0
STYLES: Final = ("retro", "realistic")

Identifier = Annotated[str, Field(pattern=ID_PATTERN)]
Seconds = Annotated[float, Field(ge=0.0, le=MAX_DURATION_SECONDS)]
Hz = Annotated[float, Field(ge=1.0, le=22_000.0)]


class SfxModel(BaseModel):
    """camelCase JSON, unknown fields rejected; numbers coerce (agents send 1 for 1.0)."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        validate_assignment=True,
    )

    def to_json_dict(self) -> dict:
        return self.model_dump(mode="json", by_alias=True)


class PitchPoint(SfxModel):
    """Pitch offset in semitones from the layer's base frequency at a time in the layer."""

    time: Seconds
    semitones: Annotated[float, Field(ge=-96.0, le=96.0)]


class CutoffPoint(SfxModel):
    time: Seconds
    hz: Hz


class Envelope(SfxModel):
    """Amplitude envelope. The layer lasts attack + hold + decay + sustainTime + release."""

    attack: Annotated[float, Field(ge=0.0, le=5.0)] = 0.002
    hold: Annotated[float, Field(ge=0.0, le=5.0)] = 0.0
    decay: Annotated[float, Field(ge=0.0, le=10.0)] = 0.2
    sustain: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0
    sustain_time: Annotated[float, Field(ge=0.0, le=10.0)] = 0.0
    release: Annotated[float, Field(ge=0.0, le=10.0)] = 0.05
    curve: Annotated[
        float,
        Field(ge=0.25, le=8.0, description="1 = linear fades; above 1 = faster, natural decay"),
    ] = 2.0

    @property
    def length(self) -> float:
        return self.attack + self.hold + self.decay + self.sustain_time + self.release


class Filter(SfxModel):
    type: Literal["lowpass", "highpass", "bandpass"]
    cutoff: list[CutoffPoint] = Field(min_length=1, max_length=32)
    resonance: Annotated[float, Field(ge=0.5, le=20.0, description="Q; 0.707 = no peak")] = 0.707


class Fm(SfxModel):
    """Sine carrier phase-modulated by a sine at ``ratio`` x the carrier frequency."""

    ratio: Annotated[float, Field(gt=0.0, le=32.0)] = 1.0
    index: Annotated[float, Field(ge=0.0, le=50.0)] = 2.0
    index_decay: Annotated[
        float,
        Field(ge=0.0, le=10.0, description="Seconds for the index to fall to ~37%; 0 = fixed"),
    ] = 0.0


class Mode(SfxModel):
    """One resonant mode of a struck object: a sine at ratio x frequency, ringing out."""

    ratio: Annotated[float, Field(gt=0.0, le=64.0)]
    gain_db: Annotated[float, Field(ge=-60.0, le=12.0)] = 0.0
    decay: Annotated[float, Field(gt=0.0, le=10.0, description="Seconds to fall 60 dB")] = 0.5


class Formant(SfxModel):
    """A fixed body resonance (wood, a room, a hollow) added as a parallel band-pass."""

    hz: Hz
    q: Annotated[float, Field(ge=0.5, le=40.0)] = 4.0
    gain_db: Annotated[float, Field(ge=-60.0, le=24.0)] = 0.0


class Layer(SfxModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1, max_length=60)] = "layer"
    source: Literal[
        "sine", "square", "triangle", "saw", "pulse", "noise", "fm", "modes", "droplets", "impulses"
    ] = Field(
        description="modes = struck metal/glass/wood partials; droplets = random rising sine "
        "blips (water, bubbles); impulses = a click train at frequency (creaks, rattles)"
    )
    frequency: Hz = 440.0
    noise_color: Literal["white", "pink", "brown", "chip", "crackle"] = Field(
        default="white",
        description="noise only; chip = 8-bit sample-and-hold noise clocked at frequency; "
        "crackle = sparse random clicks at density per second (fire, gravel, grass)",
    )
    density: Annotated[
        float, Field(ge=1.0, le=5_000.0, description="Events per second (crackle, droplets)")
    ] = 200.0
    modes: list[Mode] = Field(default_factory=list, max_length=24)
    detune: Annotated[
        float, Field(ge=0.0, le=20.0, description="modes: Hz split into beating pairs")
    ] = 0.0
    formants: list[Formant] = Field(default_factory=list, max_length=8)
    pulse_width: Annotated[float, Field(ge=0.05, le=0.95)] = 0.25
    fm: Fm | None = None
    pitch: list[PitchPoint] = Field(default_factory=list, max_length=64)
    pitch_mode: Literal["glide", "step"] = Field(
        default="glide", description="step = jump between points (arpeggios, chip effects)"
    )
    vibrato_rate: Annotated[float, Field(ge=0.0, le=60.0)] = 0.0
    vibrato_depth: Annotated[float, Field(ge=0.0, le=12.0, description="semitones")] = 0.0
    jitter: Annotated[
        float, Field(ge=0.0, le=24.0, description="Random pitch wander, semitones")
    ] = 0.0
    jitter_rate: Annotated[float, Field(ge=0.5, le=200.0, description="Wander speed, Hz")] = 8.0
    envelope: Envelope = Field(default_factory=Envelope)
    filter: Filter | None = None
    start: Seconds = 0.0
    gain_db: Annotated[float, Field(ge=-60.0, le=12.0)] = 0.0
    pan: Annotated[float, Field(ge=-1.0, le=1.0)] = 0.0

    @model_validator(mode="after")
    def _fm_needs_settings(self) -> Layer:
        if self.source == "fm" and self.fm is None:
            self.fm = Fm()
        if self.source == "modes" and not self.modes:
            raise ValueError(f"layer {self.id!r}: source modes needs at least one mode")
        return self


class Bitcrush(SfxModel):
    bits: Annotated[int, Field(ge=2, le=16)] = 8
    sample_rate: Annotated[float, Field(ge=1_000.0, le=48_000.0)] = 11_025.0


class Delay(SfxModel):
    time: Annotated[float, Field(ge=0.01, le=2.0)] = 0.18
    feedback: Annotated[float, Field(ge=0.0, le=0.9)] = 0.35
    mix: Annotated[float, Field(ge=0.0, le=1.0)] = 0.25


class Reverb(SfxModel):
    decay: Annotated[float, Field(ge=0.1, le=8.0, description="seconds to fall 60 dB")] = 1.2
    damping: Annotated[float, Field(ge=0.0, le=1.0, description="1 = dark tail")] = 0.5
    predelay: Annotated[float, Field(ge=0.0, le=0.2)] = 0.01
    mix: Annotated[float, Field(ge=0.0, le=1.0)] = 0.25


class Effects(SfxModel):
    """Applied to the mixed layers in this order: drive, bitcrush, EQ, delay, reverb."""

    drive: Annotated[float, Field(ge=0.0, le=1.0, description="tanh saturation")] = 0.0
    bitcrush: Bitcrush | None = None
    low_cut: Annotated[float, Field(ge=0.0, le=2_000.0, description="Hz; 0 = off")] = 0.0
    high_cut: Annotated[float, Field(ge=0.0, le=22_000.0, description="Hz; 0 = off")] = 0.0
    delay: Delay | None = None
    reverb: Reverb | None = None
    normalize_db: Annotated[
        float | None,
        Field(ge=-24.0, le=0.0, description="Scale the result so its peak sits here; null = off"),
    ] = -1.0


class SfxPatch(SfxModel):
    schema_version: Literal["sfx-1.0.0", "sfx-1.1.0"] = SFX_SCHEMA_VERSION
    sfx_id: Identifier
    revision: Annotated[int, Field(ge=0)] = 0
    title: Annotated[str, Field(min_length=1, max_length=200)]
    style: Literal["retro", "realistic"]
    category: Annotated[str, Field(max_length=40)] = ""
    template_id: str | None = None
    controls: dict[str, float] = Field(default_factory=dict)
    seed: Annotated[int, Field(ge=0, le=2**31 - 1)] = 1
    gain_db: Annotated[float, Field(ge=-60.0, le=12.0)] = 0.0
    tail: Annotated[
        float, Field(ge=0.0, le=4.0, description="Extra seconds kept for delay/reverb tails")
    ] = 0.0
    layers: list[Layer] = Field(min_length=1, max_length=MAX_LAYERS)
    effects: Effects = Field(default_factory=Effects)
    tags: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _check(self) -> SfxPatch:
        ids = [layer.id for layer in self.layers]
        if len(ids) != len(set(ids)):
            raise ValueError("layer ids must be unique")
        if self.duration > MAX_DURATION_SECONDS:
            raise ValueError(
                f"sound lasts {self.duration:.2f}s; the limit is {MAX_DURATION_SECONDS:.0f}s"
            )
        return self

    @property
    def duration(self) -> float:
        body = max(layer.start + layer.envelope.length for layer in self.layers)
        return body + self.tail

    def layer(self, layer_id: str) -> Layer | None:
        return next((layer for layer in self.layers if layer.id == layer_id), None)
