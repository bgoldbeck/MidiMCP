"""Built-in sound effect templates.

Each template is a recipe with a few plain-language controls (size, heat,
material...). ``build`` turns control values into layers and effects, so an
agent can say ``size=0.8`` instead of editing filter points. The template's
``style`` decides the family:

- ``retro``: chip sources (square, pulse, triangle, clocked noise), stepped
  pitch, bitcrush, little or no reverb; fits the 8-bit and 16-bit songs.
- ``realistic``: dense noise and FM layers, smooth sweeps, room reverb.

Templates describe sound-design recipes only; nothing is sampled from a game.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from midimcp.sfx.model import (
    Bitcrush,
    CutoffPoint,
    Delay,
    Effects,
    Envelope,
    Filter,
    Formant,
    Layer,
    Mode,
    PitchPoint,
    Reverb,
)

CATEGORIES = ("combat", "magic", "movement", "ui", "environment")


class SfxTemplateError(ValueError):
    code = "UNKNOWN_SFX_TEMPLATE"


@dataclass(frozen=True)
class Control:
    name: str
    minimum: float
    maximum: float
    default: float
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "min": self.minimum,
            "max": self.maximum,
            "default": self.default,
            "description": self.description,
        }


@dataclass(frozen=True)
class Recipe:
    layers: list[Layer]
    effects: Effects = field(default_factory=Effects)
    tail: float = 0.0


@dataclass(frozen=True)
class SfxTemplate:
    id: str
    name: str
    style: str
    category: str
    summary: str
    controls: tuple[Control, ...]
    build: Callable[[dict[str, float]], Recipe] = field(repr=False)
    tags: tuple[str, ...] = ()

    def resolve_controls(self, given: dict[str, float] | None) -> dict[str, float]:
        """Defaults filled in, unknown names refused, values clamped to each range."""
        given = dict(given or {})
        known = {c.name: c for c in self.controls}
        unknown = sorted(set(given) - set(known))
        if unknown:
            raise ValueError(
                f"template {self.id!r} has no control(s) {', '.join(unknown)}; "
                f"known: {', '.join(known)}"
            )
        values = {}
        for name, control in known.items():
            value = float(given.get(name, control.default))
            values[name] = min(control.maximum, max(control.minimum, value))
        return values

    def summary_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "style": self.style,
            "category": self.category,
            "summary": self.summary,
            "controls": [c.to_dict() for c in self.controls],
            "tags": list(self.tags),
        }


def _env(attack=0.002, hold=0.0, decay=0.2, sustain=0.0, sustain_time=0.0, release=0.02, curve=2.0):
    return Envelope(
        attack=attack,
        hold=hold,
        decay=decay,
        sustain=sustain,
        sustain_time=sustain_time,
        release=release,
        curve=curve,
    )


def _pitch(*points: tuple[float, float]) -> list[PitchPoint]:
    return [PitchPoint(time=t, semitones=s) for t, s in points]


def _filter(kind: str, *points: tuple[float, float], q: float = 0.707) -> Filter:
    return Filter(type=kind, cutoff=[CutoffPoint(time=t, hz=hz) for t, hz in points], resonance=q)


def _lerp(a: float, b: float, x: float) -> float:
    return a + (b - a) * x


PITCH = Control("pitch", -12, 12, 0, "Semitones up or down")
LENGTH = Control("length", 0.5, 2.0, 1.0, "Length multiplier")


# ======================================================================= retro


def _retro_coin(c: dict[str, float]) -> Recipe:
    step = 0.07 * c["length"]
    return Recipe(
        layers=[
            Layer(
                id="blip",
                name="Two-note blip",
                source="square",
                frequency=987.77 * 2 ** (c["pitch"] / 12),
                pitch=_pitch((0, 0), (step, 5)),
                pitch_mode="step",
                envelope=_env(
                    attack=0.001, hold=step + 0.04 * c["length"], decay=0.25 * c["length"]
                ),
            )
        ]
    )


def _retro_jump(c: dict[str, float]) -> Recipe:
    rise = _lerp(5, 19, c["height"])
    length = 0.22 * c["length"]
    return Recipe(
        layers=[
            Layer(
                id="sweep",
                name="Rising pulse",
                source="pulse",
                pulse_width=0.25,
                frequency=293.66 * 2 ** (c["pitch"] / 12),
                pitch=_pitch((0, 0), (length * 0.8, rise)),
                envelope=_env(hold=length * 0.5, decay=length * 0.5, release=0.01),
            )
        ]
    )


def _retro_laser(c: dict[str, float]) -> Recipe:
    length = 0.3 * c["length"]
    return Recipe(
        layers=[
            Layer(
                id="zap",
                name="Falling saw",
                source="saw",
                frequency=1760 * 2 ** (c["pitch"] / 12),
                pitch=_pitch((0, 0), (length, -36)),
                envelope=_env(hold=length * 0.3, decay=length * 0.7, curve=1.5),
            ),
            Layer(
                id="buzz",
                name="Square an octave down",
                source="square",
                frequency=880 * 2 ** (c["pitch"] / 12),
                pitch=_pitch((0, 0), (length, -36)),
                envelope=_env(decay=length * 0.6),
                gain_db=-8,
            ),
        ],
        effects=Effects(bitcrush=Bitcrush(bits=6, sample_rate=16_000)),
    )


def _retro_explosion(c: dict[str, float]) -> Recipe:
    size = c["size"]
    length = _lerp(0.5, 1.6, size)
    return Recipe(
        layers=[
            Layer(
                id="crunch",
                name="Clocked noise",
                source="noise",
                noise_color="chip",
                frequency=_lerp(4000, 2500, size),
                pitch=_pitch((0, 0), (length, -40)),
                envelope=_env(attack=0.001, decay=length, curve=2.5),
            ),
            Layer(
                id="boom",
                name="Low square drop",
                source="square",
                frequency=_lerp(110, 70, size),
                pitch=_pitch((0, 0), (length * 0.5, -12)),
                envelope=_env(decay=length * 0.5),
                gain_db=-6,
            ),
        ],
        effects=Effects(bitcrush=Bitcrush(bits=5, sample_rate=11_025)),
    )


def _retro_sword_clank(c: dict[str, float]) -> Recipe:
    ring = _lerp(0.12, 0.5, c["ring"])
    base = 1318.5 * 2 ** (c["pitch"] / 12)
    return Recipe(
        layers=[
            Layer(
                id="hit",
                name="Noise click",
                source="noise",
                noise_color="chip",
                frequency=12_000,
                envelope=_env(attack=0.0005, decay=0.03),
            ),
            Layer(
                id="ring-a",
                name="High square",
                source="square",
                frequency=base,
                pitch=_pitch((0, 0), (ring, -1)),
                envelope=_env(attack=0.001, decay=ring, curve=3),
                gain_db=-4,
            ),
            Layer(
                id="ring-b",
                name="Off-ratio pulse",
                source="pulse",
                pulse_width=0.125,
                frequency=base * 1.47,
                envelope=_env(attack=0.001, decay=ring * 0.7, curve=3),
                gain_db=-8,
                pan=0.2,
            ),
        ],
        effects=Effects(bitcrush=Bitcrush(bits=7, sample_rate=22_050)),
    )


def _retro_fireball(c: dict[str, float]) -> Recipe:
    length = _lerp(0.35, 0.9, c["size"])
    heat = c["heat"]
    return Recipe(
        layers=[
            Layer(
                id="whoosh",
                name="Rising clocked noise",
                source="noise",
                noise_color="chip",
                frequency=_lerp(1500, 4000, heat),
                pitch=_pitch((0, -12), (length * 0.4, 6), (length, -18)),
                envelope=_env(attack=length * 0.25, decay=length * 0.75, curve=1.5),
            ),
            Layer(
                id="thump",
                name="Launch thump",
                source="triangle",
                frequency=150,
                pitch=_pitch((0, 0), (0.12, -12)),
                envelope=_env(decay=0.14),
                gain_db=-3,
            ),
        ],
        effects=Effects(bitcrush=Bitcrush(bits=6, sample_rate=16_000)),
    )


def _retro_level_up(c: dict[str, float]) -> Recipe:
    step = 0.065 * c["length"]
    notes = [0, 4, 7, 12, 16, 19, 24]
    points = [(i * step, n) for i, n in enumerate(notes)]
    length = step * len(notes)
    root = 523.25 * 2 ** (c["pitch"] / 12)
    return Recipe(
        layers=[
            Layer(
                id="arp",
                name="Square arpeggio",
                source="square",
                frequency=root,
                pitch=_pitch(*points),
                pitch_mode="step",
                envelope=_env(hold=length, decay=0.35, curve=2),
            ),
            Layer(
                id="echo",
                name="Pulse a step behind",
                source="pulse",
                pulse_width=0.125,
                frequency=root,
                pitch=_pitch(*points),
                pitch_mode="step",
                start=step / 2,
                envelope=_env(hold=length, decay=0.3),
                gain_db=-9,
                pan=0.3,
            ),
            Layer(
                id="bass",
                name="Triangle root",
                source="triangle",
                frequency=root / 4,
                envelope=_env(hold=length, decay=0.3),
                gain_db=-4,
            ),
        ]
    )


def _retro_hurt(c: dict[str, float]) -> Recipe:
    length = 0.28 * c["length"]
    return Recipe(
        layers=[
            Layer(
                id="ouch",
                name="Wobbling square drop",
                source="square",
                frequency=587.33 * 2 ** (c["pitch"] / 12),
                pitch=_pitch((0, 0), (length, -10)),
                vibrato_rate=28,
                vibrato_depth=1.5,
                envelope=_env(hold=length * 0.4, decay=length * 0.6),
            ),
            Layer(
                id="grit",
                name="Noise burst",
                source="noise",
                noise_color="chip",
                frequency=3000,
                envelope=_env(decay=0.06),
                gain_db=-8,
            ),
        ]
    )


def _retro_select(c: dict[str, float]) -> Recipe:
    return Recipe(
        layers=[
            Layer(
                id="tick",
                name="Pulse tick",
                source="pulse",
                pulse_width=0.5,
                frequency=1567.98 * 2 ** (c["pitch"] / 12),
                pitch=_pitch((0, 0), (0.03, 12)),
                pitch_mode="step",
                envelope=_env(attack=0.001, hold=0.03, decay=0.05 * c["length"]),
            )
        ]
    )


def _retro_heal(c: dict[str, float]) -> Recipe:
    step = 0.09 * c["length"]
    notes = [0, 7, 12, 16, 19, 24]
    length = step * len(notes)
    return Recipe(
        layers=[
            Layer(
                id="sparkle",
                name="Triangle arpeggio",
                source="triangle",
                frequency=659.25 * 2 ** (c["pitch"] / 12),
                pitch=_pitch(*[(i * step, n) for i, n in enumerate(notes)]),
                pitch_mode="step",
                vibrato_rate=7,
                vibrato_depth=0.15,
                envelope=_env(attack=0.01, hold=length, decay=0.4),
            )
        ],
        effects=Effects(delay=Delay(time=step * 1.5, feedback=0.4, mix=0.35)),
        tail=0.4,
    )


# =================================================================== realistic


def _real_fireball(c: dict[str, float]) -> Recipe:
    size, heat = c["size"], c["heat"]
    length = _lerp(0.7, 2.6, size)
    bright = _lerp(2500, 9000, heat)
    return Recipe(
        layers=[
            Layer(
                id="whoosh",
                name="Flame whoosh",
                source="noise",
                noise_color="pink",
                envelope=_env(attack=length * 0.3, decay=length * 0.7, curve=1.6),
                filter=_filter(
                    "lowpass",
                    (0, 250),
                    (length * 0.35, bright),
                    (length, 600),
                    q=1.4,
                ),
            ),
            Layer(
                id="roar",
                name="Low rumble",
                source="noise",
                noise_color="brown",
                envelope=_env(attack=length * 0.2, decay=length * 0.8),
                filter=_filter("lowpass", (0, 220)),
                gain_db=-2,
            ),
            Layer(
                id="thump",
                name="Ignition thump",
                source="sine",
                frequency=_lerp(90, 55, size),
                pitch=_pitch((0, 7), (0.18, -5)),
                envelope=_env(attack=0.004, decay=0.25),
                gain_db=-4,
            ),
            Layer(
                id="crackle",
                name="Crackle",
                source="noise",
                noise_color="white",
                start=length * 0.2,
                envelope=_env(attack=0.05, decay=length * 0.6, curve=3),
                filter=_filter("highpass", (0, 3500)),
                gain_db=_lerp(-30, -14, heat),
            ),
        ],
        effects=Effects(drive=0.3, reverb=Reverb(decay=1.4, damping=0.6, mix=0.22)),
        tail=0.8,
    )


def _real_swing(c: dict[str, float]) -> Recipe:
    length = _lerp(0.55, 0.25, c["speed"])
    centre = _lerp(700, 1600, c["speed"]) * _lerp(1.3, 0.6, c["weight"])
    return Recipe(
        layers=[
            Layer(
                id="air",
                name="Air whoosh",
                source="noise",
                noise_color="pink",
                envelope=_env(attack=length * 0.55, decay=length * 0.45, curve=1.4),
                filter=_filter(
                    "bandpass",
                    (0, centre * 0.4),
                    (length * 0.55, centre),
                    (length, centre * 0.5),
                    q=2.2,
                ),
            )
        ],
        effects=Effects(reverb=Reverb(decay=0.5, damping=0.5, mix=0.1)),
        tail=0.2,
    )


def _real_explosion(c: dict[str, float]) -> Recipe:
    size, distance = c["size"], c["distance"]
    length = _lerp(1.2, 3.5, size)
    top = _lerp(6000, 1200, distance)
    return Recipe(
        layers=[
            Layer(
                id="blast",
                name="Blast noise",
                source="noise",
                noise_color="pink",
                envelope=_env(attack=0.003, decay=length, curve=3),
                filter=_filter("lowpass", (0, top), (length * 0.5, 400), (length, 150)),
            ),
            Layer(
                id="rumble",
                name="Rumble",
                source="noise",
                noise_color="brown",
                envelope=_env(attack=0.02, decay=length, curve=1.8),
                filter=_filter("lowpass", (0, 180)),
                gain_db=1,
            ),
            Layer(
                id="sub",
                name="Sub drop",
                source="sine",
                frequency=_lerp(70, 45, size),
                pitch=_pitch((0, 5), (0.4, -7)),
                envelope=_env(attack=0.003, decay=0.6 + 0.4 * size),
                gain_db=-2,
            ),
            Layer(
                id="debris",
                name="Debris",
                source="noise",
                noise_color="white",
                start=0.15,
                envelope=_env(attack=0.1, decay=length * 0.7, curve=3),
                filter=_filter("bandpass", (0, 2500), q=0.8),
                gain_db=-16 - 10 * distance,
            ),
        ],
        effects=Effects(
            drive=0.35,
            reverb=Reverb(
                decay=_lerp(1.5, 3.5, distance), damping=0.7, mix=_lerp(0.2, 0.5, distance)
            ),
        ),
        tail=1.2,
    )


def _db(gain: float) -> float:
    """Linear 0-1 weight to dB, with silence floored at -60."""
    return max(-60.0, 20 * math.log10(max(gain, 1e-3)))


# A blade rings like a thin plate: many close, inharmonic modes, strongest in the
# upper midrange, not a few loud low partials (that reads as a cowbell). Ratios are
# a fixed, irregular spread from a measured-plate-like series, relative to ~2 kHz.
_BLADE_MODES: tuple[tuple[float, float], ...] = (
    (0.47, -16), (0.71, -12), (1.0, -6), (1.23, -4), (1.38, -3), (1.62, -2),
    (1.81, 0), (2.07, -1), (2.34, -2), (2.58, -1), (2.91, -3), (3.27, -2),
    (3.55, -4), (3.96, -5), (4.38, -6), (4.83, -7), (5.31, -9), (5.87, -10),
)  # fmt: skip


def _blade(
    layer_id: str,
    name: str,
    base: float,
    ring: float,
    bright: float,
    pan: float,
    start: float,
    gain: float,
) -> Layer:
    modes = []
    for ratio, level in _BLADE_MODES:
        # higher modes die faster; brightness lifts the top
        decay = ring * (1.15 / (0.6 + 0.4 * ratio))
        modes.append(
            Mode(ratio=ratio, gain_db=level + bright * min(ratio, 4) * 1.5, decay=max(0.02, decay))
        )
    return Layer(
        id=layer_id, name=name, source="modes", frequency=base, modes=modes, detune=2.5,
        envelope=_env(attack=0.0004, hold=ring * 1.6, decay=0.05, release=0.0),
        start=start, gain_db=gain, pan=pan,
    )  # fmt: skip


def _real_sword_clank(c: dict[str, float]) -> Recipe:
    material, strength = c["material"], c["strength"]
    ring = _lerp(0.35, 1.4, c["ring"]) * _lerp(0.75, 1.15, material)
    base = _lerp(1500, 2400, material)
    return Recipe(
        layers=[
            _blade("blade-a", "Blade A ring", base, ring, material, -0.3, 0.0, 0.0),
            _blade("blade-b", "Blade B ring", base * 1.137, ring * 0.85, material, 0.3,
                   0.0015, -3.0),
            Layer(
                id="impact", name="Impact crack", source="noise", noise_color="white",
                envelope=_env(attack=0.0002, decay=0.006 + 0.01 * strength, curve=3),
                filter=_filter("highpass", (0, 1500)), gain_db=_lerp(-6, 3, strength),
            ),
            Layer(
                id="grit", name="Edge grit", source="noise", noise_color="crackle",
                density=_lerp(800, 3000, strength),
                envelope=_env(attack=0.0005, decay=0.05, curve=3),
                filter=_filter("highpass", (0, 3000)), gain_db=-8,
            ),
            Layer(
                id="shing", name="Sliding shing", source="noise", noise_color="white",
                start=0.004,
                envelope=_env(attack=0.003, decay=_lerp(0.15, 0.4, c["ring"]), curve=2.5),
                filter=_filter("bandpass", (0, 9000), (0.3, 5500), q=1.6),
                gain_db=_lerp(-20, -10, strength),
            ),
        ],
        effects=Effects(low_cut=450, reverb=Reverb(decay=0.8, damping=0.4, predelay=0.006,
                                                   mix=0.16)),
        tail=0.4,
    )  # fmt: skip


# Glass-like chime: a strong fundamental and a few soft, quickly fading upper modes.
_CHIME_MODES = ((1.0, 0, 1.0), (2.32, -14, 0.45), (4.25, -20, 0.25), (6.63, -27, 0.15))


def _real_heal(c: dict[str, float]) -> Recipe:
    step = 0.13 * c["length"]
    notes = [0, 4, 7, 11, 14]  # major ninth arpeggio, gentle and open
    root = 659.25 * 2 ** (c["pitch"] / 12)
    bright = c["brightness"]
    ring = 1.4 * c["length"]
    layers = [
        Layer(
            id=f"chime-{i + 1}",
            name=f"Chime {i + 1}",
            source="modes",
            frequency=root * 2 ** (n / 12),
            modes=[
                Mode(ratio=r, gain_db=g + bright * 8 * (r > 1), decay=ring * d)
                for r, g, d in _CHIME_MODES
            ],
            detune=0.8,
            start=i * step,
            envelope=_env(attack=0.004, hold=ring, decay=0.1, release=0.0),
            gain_db=-2 - i * 0.8,
            pan=-0.5 + i * 0.25,
        )
        for i, n in enumerate(notes)
    ]
    total = step * len(notes) + ring
    layers += [
        Layer(
            id="air",
            name="Rising air",
            source="noise",
            noise_color="pink",
            envelope=_env(attack=total * 0.4, decay=total * 0.6, curve=1.5),
            filter=_filter("bandpass", (0, 900), (total * 0.5, 4500), (total, 7000), q=1.2),
            gain_db=-16,
        ),
        Layer(
            id="sparkle",
            name="Sparkle",
            source="noise",
            noise_color="crackle",
            density=90,
            start=step,
            envelope=_env(attack=0.2, decay=total * 0.7, curve=1.5),
            filter=_filter("highpass", (0, 6000)),
            gain_db=_lerp(-30, -14, bright),
        ),
        Layer(
            id="warmth",
            name="Warm swell",
            source="sine",
            frequency=root / 2,
            vibrato_rate=4.5,
            vibrato_depth=0.06,
            jitter=0.05,
            envelope=_env(attack=0.35, decay=total * 0.6, curve=1.5),
            gain_db=-15,
        ),
    ]
    return Recipe(
        layers=layers,
        effects=Effects(
            low_cut=120,
            delay=Delay(time=0.19, feedback=0.3, mix=0.15),
            reverb=Reverb(decay=2.6, damping=0.35, predelay=0.02, mix=0.38),
        ),
        tail=1.2,
    )  # fmt: skip


def _step_layers(
    prefix: str, start: float, level: float, surface: float, weight: float
) -> list[Layer]:
    soft = max(0.0, 1 - 2 * surface)  # grass, dirt
    wood = max(0.0, 1 - abs(2 * surface - 1))
    hard = max(0.0, 2 * surface - 1)  # stone
    return [
        Layer(
            id=f"{prefix}-crunch", name=f"{prefix.title()} crunch", source="noise",
            noise_color="crackle", density=_lerp(900, 2600, soft), start=start,
            envelope=_env(attack=0.004, decay=0.09 + 0.05 * soft, curve=2.5),
            filter=_filter("bandpass", (0, 2600), q=0.7),
            gain_db=level + _db(0.25 + 0.75 * soft),
        ),
        Layer(
            id=f"{prefix}-knock", name=f"{prefix.title()} wood knock", source="modes",
            frequency=_lerp(150, 110, weight), start=start,
            modes=[Mode(ratio=1, decay=0.09), Mode(ratio=2.31, gain_db=-4, decay=0.06),
                   Mode(ratio=3.87, gain_db=-8, decay=0.04), Mode(ratio=5.6, gain_db=-12,
                                                                  decay=0.03)],
            envelope=_env(attack=0.0008, hold=0.12, decay=0.02, release=0.0),
            gain_db=max(-60.0, level + _db(wood) - 2),
        ),
        Layer(
            id=f"{prefix}-click", name=f"{prefix.title()} hard click", source="noise",
            noise_color="white", start=start,
            envelope=_env(attack=0.0003, decay=0.012, curve=3),
            filter=_filter("bandpass", (0, 3200), q=0.8),
            gain_db=max(-60.0, level + _db(0.1 + 0.9 * hard) + 4),
        ),
    ]  # fmt: skip


def _real_footstep(c: dict[str, float]) -> Recipe:
    surface, weight = c["surface"], c["weight"]
    toe = _lerp(0.05, 0.08, weight)
    layers = _step_layers("heel", 0.0, 0.0, surface, weight)
    layers += _step_layers("toe", toe, -6.0, surface, weight)[:3]
    layers.append(
        Layer(
            id="thud",
            name="Body weight",
            source="sine",
            frequency=_lerp(110, 65, weight),
            pitch=_pitch((0, 2), (0.06, -2)),
            envelope=_env(attack=0.002, decay=0.06 + 0.06 * weight),
            gain_db=_lerp(-24, -12, weight),
        )
    )
    # 7 layers: heel crunch/knock/click, toe crunch/knock/click, thud
    return Recipe(
        layers=layers[:7],
        effects=Effects(low_cut=70, reverb=Reverb(decay=0.35, damping=0.6, mix=0.07)),
        tail=0.1,
    )


def _real_ui_click(c: dict[str, float]) -> Recipe:
    base = 1900 * 2 ** (c["pitch"] / 12)
    length = c["length"]
    return Recipe(
        layers=[
            Layer(
                id="tick", name="Contact tick", source="noise", noise_color="white",
                envelope=_env(attack=0.0002, decay=0.0025 * length, curve=2),
                filter=_filter("bandpass", (0, 4500), q=0.9),
            ),
            Layer(
                id="body", name="Plastic body", source="modes", frequency=base,
                modes=[Mode(ratio=1, decay=0.035 * length),
                       Mode(ratio=1.59, gain_db=-5, decay=0.025 * length),
                       Mode(ratio=2.43, gain_db=-10, decay=0.015 * length)],
                envelope=_env(attack=0.0005, hold=0.05 * length, decay=0.01, release=0.0),
                gain_db=-9,
            ),
            Layer(
                id="thump", name="Soft thump", source="sine", frequency=220,
                envelope=_env(attack=0.0008, decay=0.012), gain_db=-16,
            ),
        ],
        effects=Effects(low_cut=150),
    )  # fmt: skip


def _real_door_creak(c: dict[str, float]) -> Recipe:
    length = _lerp(0.9, 2.6, c["length"])
    creak = c["creakiness"]
    body = [Formant(hz=330, q=_lerp(4, 9, creak), gain_db=0),
            Formant(hz=760, q=_lerp(5, 11, creak), gain_db=-2),
            Formant(hz=1480, q=_lerp(5, 10, creak), gain_db=-5),
            Formant(hz=2700, q=4, gain_db=-10)]  # fmt: skip
    return Recipe(
        layers=[
            Layer(
                id="creak", name="Stick-slip creak", source="impulses",
                frequency=_lerp(55, 38, creak),
                pitch=_pitch((0, -4), (length * 0.35, 3), (length * 0.7, -1), (length, 5)),
                jitter=_lerp(2, 6, creak), jitter_rate=_lerp(4, 9, creak),
                envelope=_env(attack=0.12, sustain=0.85, sustain_time=max(0.1, length - 0.45),
                              decay=0.05, release=0.25),
                formants=body,
            ),
            Layer(
                id="squeal", name="Hinge squeal", source="impulses",
                frequency=_lerp(140, 190, creak), start=length * 0.25,
                pitch=_pitch((0, 0), (length * 0.4, 4)),
                jitter=_lerp(1, 3, creak), jitter_rate=11,
                envelope=_env(attack=0.08, decay=length * 0.45, curve=1.5),
                formants=[Formant(hz=1150, q=12), Formant(hz=2300, q=10, gain_db=-4)],
                gain_db=_lerp(-24, -9, creak),
            ),
            Layer(
                id="grain", name="Wood grain", source="noise", noise_color="crackle",
                density=300,
                envelope=_env(attack=0.1, sustain=0.6, sustain_time=max(0.1, length - 0.4),
                              decay=0.05, release=0.2),
                filter=_filter("bandpass", (0, 1800), q=1.0), gain_db=-24,
            ),
        ],
        effects=Effects(low_cut=80, reverb=Reverb(decay=0.9, damping=0.6, mix=0.16)),
        tail=0.4,
    )  # fmt: skip


def _real_splash(c: dict[str, float]) -> Recipe:
    size = c["size"]
    length = _lerp(0.6, 1.4, size)
    return Recipe(
        layers=[
            Layer(
                id="plunge", name="Plunge thud", source="noise", noise_color="brown",
                envelope=_env(attack=0.003, decay=_lerp(0.12, 0.3, size)),
                filter=_filter("lowpass", (0, 400)), gain_db=_lerp(-8, 0, size),
            ),
            Layer(
                id="sheet", name="Water sheet", source="noise", noise_color="white",
                envelope=_env(attack=0.006, decay=_lerp(0.25, 0.6, size), curve=2.5),
                filter=_filter("bandpass", (0, 1500), (0.25, 3200), q=0.8), gain_db=-4,
            ),
            Layer(
                id="drops", name="Droplets", source="droplets", frequency=1300,
                density=_lerp(120, 380, size), start=0.02,
                envelope=_env(attack=0.01, decay=length, curve=2.2), gain_db=-3,
            ),
            Layer(
                id="bubbles", name="Bubbles", source="droplets", frequency=550,
                density=_lerp(40, 120, size), start=0.05,
                envelope=_env(attack=0.03, decay=length * 0.8, curve=2), gain_db=-7,
            ),
            Layer(
                id="drips", name="Late drips", source="droplets", frequency=2000, density=18,
                start=length * 0.4,
                envelope=_env(attack=0.05, decay=length * 0.7, curve=1.5), gain_db=-10,
            ),
        ],
        effects=Effects(low_cut=60, reverb=Reverb(decay=0.7, damping=0.5, mix=0.14)),
        tail=0.3,
    )  # fmt: skip


# ==================================================================== registry

SIZE = Control("size", 0, 1, 0.5, "0 = small, 1 = huge")

TEMPLATES: dict[str, SfxTemplate] = {
    t.id: t
    for t in (
        SfxTemplate("retro-coin", "Coin pickup", "retro", "ui",
                    "Two-note square blip a fourth apart.", (PITCH, LENGTH), _retro_coin,
                    ("pickup", "8-bit")),
        SfxTemplate("retro-jump", "Jump", "retro", "movement",
                    "Rising pulse-wave sweep.",
                    (Control("height", 0, 1, 0.5, "How far the pitch rises"), PITCH, LENGTH),
                    _retro_jump, ("8-bit",)),
        SfxTemplate("retro-laser", "Laser zap", "retro", "combat",
                    "Saw and square falling three octaves, bitcrushed.", (PITCH, LENGTH),
                    _retro_laser, ("shoot", "8-bit")),
        SfxTemplate("retro-explosion", "Explosion", "retro", "combat",
                    "Clocked chip noise sliding down with a square boom.", (SIZE,),
                    _retro_explosion, ("8-bit",)),
        SfxTemplate("retro-sword-clank", "Sword clank", "retro", "combat",
                    "Noise click plus two off-ratio square rings.",
                    (Control("ring", 0, 1, 0.4, "How long the metal rings"), PITCH),
                    _retro_sword_clank, ("metal", "hit", "16-bit")),
        SfxTemplate("retro-fireball", "Fireball", "retro", "magic",
                    "Clocked noise that rises then falls, with a launch thump.",
                    (SIZE, Control("heat", 0, 1, 0.5, "Brightness of the flame")),
                    _retro_fireball, ("fire", "spell", "8-bit")),
        SfxTemplate("retro-level-up", "Level up", "retro", "ui",
                    "Major arpeggio climbing two octaves over a triangle root.", (PITCH, LENGTH),
                    _retro_level_up, ("fanfare", "8-bit")),
        SfxTemplate("retro-hurt", "Player hurt", "retro", "combat",
                    "Wobbling square drop with a noise burst.", (PITCH, LENGTH), _retro_hurt,
                    ("damage", "8-bit")),
        SfxTemplate("retro-menu-select", "Menu select", "retro", "ui",
                    "Short pulse tick jumping an octave.", (PITCH, LENGTH), _retro_select,
                    ("menu", "8-bit")),
        SfxTemplate("retro-heal", "Heal", "retro", "magic",
                    "Triangle arpeggio with an echo.", (PITCH, LENGTH), _retro_heal,
                    ("spell", "8-bit")),
        SfxTemplate("realistic-fireball", "Fireball", "realistic", "magic",
                    "Pink-noise whoosh through a sweeping low-pass, low rumble, ignition thump, "
                    "crackle, saturation and a reverb tail.",
                    (SIZE, Control("heat", 0, 1, 0.5, "Brightness and crackle of the flame")),
                    _real_fireball, ("fire", "spell", "whoosh")),
        SfxTemplate("realistic-sword-clank", "Sword clank", "realistic", "combat",
                    "Two blades rung by modal synthesis (18 close inharmonic modes each, beating, "
                    "highs dying first), an impact crack, edge grit and a sliding shing.",
                    (Control("material", 0, 1, 0.6, "0 = bronze, 0.5 = iron, 1 = bright steel"),
                     Control("strength", 0, 1, 0.7, "How hard the blades meet"),
                     Control("ring", 0, 1, 0.5, "How long the metal rings")),
                    _real_sword_clank, ("metal", "hit", "blade")),
        SfxTemplate("realistic-sword-swing", "Sword swing", "realistic", "combat",
                    "Band-passed air whoosh that peaks mid-swing.",
                    (Control("speed", 0, 1, 0.5, "Faster = shorter and higher"),
                     Control("weight", 0, 1, 0.5, "Heavier = lower")),
                    _real_swing, ("whoosh", "blade")),
        SfxTemplate("realistic-explosion", "Explosion", "realistic", "combat",
                    "Pink-noise blast closing down, brown-noise rumble, sub drop, debris, drive "
                    "and a large reverb.",
                    (SIZE, Control("distance", 0, 1, 0.2, "Farther = darker and more reverb")),
                    _real_explosion, ("boom",)),
        SfxTemplate("realistic-magic-heal", "Magic heal", "realistic", "magic",
                    "Glass chimes climbing a major ninth arpeggio, rising air, sparkle and a warm "
                    "swell in a long reverb.",
                    (Control("brightness", 0, 1, 0.5, "Bell shimmer"), PITCH, LENGTH),
                    _real_heal, ("spell", "bell", "chime")),
        SfxTemplate("realistic-footstep", "Footstep", "realistic", "movement",
                    "Heel then toe: gravel crunch, wood knock or stone click by surface, "
                    "plus body weight.",
                    (Control("surface", 0, 1, 0.5, "0 = grass or dirt, 0.5 = wood, 1 = stone"),
                     Control("weight", 0, 1, 0.5, "Heavier = deeper thud")),
                    _real_footstep, ("step",)),
        SfxTemplate("realistic-ui-click", "UI click", "realistic", "ui",
                    "Tiny contact tick with a short plastic body and a soft thump.",
                    (PITCH, LENGTH), _real_ui_click,
                    ("menu", "button")),
        SfxTemplate("realistic-door-creak", "Door creak", "realistic", "environment",
                    "Stick-slip click train with wandering speed through wooden body resonances, "
                    "plus a hinge squeal.",
                    (Control("length", 0, 1, 0.5, "0 = quick, 1 = long and slow"),
                     Control("creakiness", 0, 1, 0.5, "More wobble and resonance")),
                    _real_door_creak, ("door", "wood")),
        SfxTemplate("realistic-water-splash", "Water splash", "realistic", "environment",
                    "Plunge thud, water sheet, rising droplets, bubbles and late drips.", (SIZE,),
                    _real_splash, ("water",)),
    )
}  # fmt: skip


def list_sfx_templates(style: str | None = None, category: str | None = None) -> list[dict]:
    return [
        t.summary_dict()
        for t in TEMPLATES.values()
        if (style is None or t.style == style) and (category is None or t.category == category)
    ]


def get_sfx_template(template_id: str) -> SfxTemplate:
    try:
        return TEMPLATES[template_id]
    except KeyError:
        raise SfxTemplateError(
            f"unknown sound effect template {template_id!r}; see list_sfx_templates"
        ) from None
