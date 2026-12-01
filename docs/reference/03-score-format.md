# 03 — Score Format and Music Model

## Canonical units

- Positions and durations: **integer ticks**. Default PPQ = 960.
- Tempo: integer **microseconds per quarter note**. BPM is always quarter-note BPM (say so in UI, especially for 6/8).
- Meter: numerator + denominator.
- Ranges: inclusive start, exclusive end (half-open).
- Notes: MIDI pitch 0–127, velocity 1–127, duration > 0 ticks.
- Overlaps allowed (polyphony).
- Event ordering is deterministic: note-off before note-on at same tick/pitch; stable tiebreak by note ID.
- Track ID immutable; display name mutable.

### Worked example: 6/8 at 84 quarter-BPM

- Bar = 3 quarters = 2,880 ticks.
- 32 bars = 92,160 ticks ≈ 68.57 s.
- Tempo multiplier 1.25 ⇒ 80% duration, same pitches.
- 84 BPM ⇒ `tempoUsPerQuarter = 714286`.

## Key and mode

Store: tonic pitch class (0–11), mode ID, requested spelling, practical display spelling.

- "G# Ionian" ⇒ pitch class 8, mode `ionian`, display **A♭ major**.
- Scale pitch classes: 8, 10, 0, 1, 3, 5, 7.
- Mode ≠ progression. Progressions stored separately, e.g. I–vi–IV–V = A♭ / Fm / D♭ / E♭.
- Out-of-key notes are not structural errors; reported as advisory or strict-mode errors per brief.

## Document shape (schema 1.1.0)

The current schema is **1.11.0** and loads scores from 1.0 onward. Schema 1.2 adds optional per-track `sampler` bindings with `patchId` and `patchSha256`. Null uses the project GM bank. A binding pins the patch and samples, and `instrumentId` remains the MIDI fallback. Schema 1.3 adds the sustain lane and optional `releaseSeconds` on sampled tracks. The release override is 0–2 seconds, with null selecting the patch default. Schema 1.4 adds `patterns` (reusable clips: `id`, `name`, `lengthTicks`, `notes` with ticks relative to the pattern start), per-track `placements` (`id`, `patternId`, `startTick`, `transpose`, and the `noteIds` the placement wrote, so editing the pattern rewrites them), and point `markers` (`id`, `tick`, `label`), exported to MIDI as cue markers. Schema 1.5 adds per-track `solo` (while any track is soloed only soloed, unmuted tracks play and render; full MIDI export still includes every track) and two automation lanes, `volume` (CC7) and `pan` (CC10); before their first point they rest at the track's `gainDb` and `pan`. Schema 1.6 adds `timeline.tempoChanges` (`tick` > 0, `tempoUsPerQuarter`, strictly increasing): steps after the starting `tempoUsPerQuarter`, with ramps stored as dense steps. Seconds, render frames, playback and MIDI `set_tempo` events follow the map; the meter stays single. Schema 1.7 adds per-track MIDI sends: `reverbSend` (CC91) and `chorusSend` (CC93), 0–127 with 0 dry, and `brightness` (CC74, 0–127, 64 = as sampled), plus lanes `reverb`, `chorus` and `brightness` that rest at those values. Brightness also writes the SoundFont 2.01 NRPN for the filter cutoff (MSB 120, LSB 8; 50 cents per step from 64), because FluidSynth has no default CC74 modulator. Non-default values only are written, so older songs export the same MIDI. Sampled (sfizz) tracks ignore them. Schema 1.8 adds a per-track `effects` chain (up to 8, applied in order to the track's own rendered audio before the mix; MIDI export stays dry). Each entry has a `type`: `eq` (`lowCutHz`, `highCutHz`, `lowGainDb`/`lowHz` shelf, `midGainDb`/`midHz`/`midQ` bell, `highGainDb`/`highHz` shelf), `compressor` (`thresholdDb`, `ratio`, `kneeDb`, `attackMs`, `releaseMs`, `makeupDb`), `delay` (`timeMs` or `beats`, `feedback`, `mix`, `pingPong`), `reverb` (`decay`, `damping`, `predelayMs`, `mix`), `distortion` (`drive`, `mix`), `bitcrush` (`bits`, `sampleRate`, `mix`), `filter` (`mode`, `cutoffHz`, `resonance`) or `width` (`amount`: 0 mono, 1 unchanged, 2 extra wide). Omitted fields take their defaults. Schema 1.9 adds `buses` (up to 8: `id`, `name`, `effects`, `gainDb`, `mute`; ids differ from track ids), per-track `output` (a bus id, null = master) and `sends` (`busId`, `levelDb` -60..6, taken after the track's effects), and a compressor `sidechain` naming another track whose dry sound drives it (a muted track still can). Schema 1.10 adds `effectAutomation` on tracks and buses: lanes of `effect` (chain index), `param` and `points` (`tick`, `value`; strictly increasing). Values glide in a straight line between points (`cutoffHz` evenly in pitch) and hold outside them. Automatable: filter `cutoffHz`, reverb/delay/bitcrush `mix`, distortion `drive` and `mix`, width `amount`, each within that parameter's range. Bar edits move the lanes with the music. Schema 1.11 adds per-track `audioClips` (up to 256): `id` (unique in the song), `sfxId` and `sfxRevision` (a saved sound effect revision, pinned), `startTick` and `gainDb` (-60..12). Each clip plays its rendered sound once from `startTick`, through the track's gain, pan, effects and routing; MIDI export leaves clips out. Placed notes are ordinary notes in `notes`, so every reader that ignores patterns still plays the song correctly. The example below remains a valid legacy 1.1 document.

```json
{
  "schemaVersion": "1.1.0",
  "projectId": "example-project",
  "revision": 4,
  "metadata": { "title": "Lanterns of the Vale", "usage": "sparkfall.town.day", "originality": "original" },
  "timeline": {
    "ppq": 960,
    "tempoUsPerQuarter": 714286,
    "meter": { "numerator": 6, "denominator": 8 },
    "totalTicks": 92160,
    "loop": { "enabled": true, "startTick": 0, "endTick": 92160 }
  },
  "tonality": { "tonicPitchClass": 8, "mode": "ionian", "requestedSpelling": "G#", "displaySpelling": "Ab" },
  "soundProfile": { "profileId": "retro-gm-1997-v1", "bankId": "retro-gm-default", "bankSha256": "<resolved at install>" },
  "tracks": [
    {
      "id": "flute-1", "name": "Wooden Flute", "instrumentId": "retro.wooden_flute",
      "gainDb": -3.0, "pan": 0.0, "mute": false,
      "notes": [
        { "id": "n1", "pitch": 68, "startTick": 0, "durationTicks": 720, "velocity": 80 }
      ],
      "automation": {
        "expression": [ { "tick": 0, "value": 96 }, { "tick": 360, "value": 112 } ],
        "modulation": [ { "tick": 0, "value": 0 }, { "tick": 480, "value": 30 } ],
        "pitchBend": []
      }
    }
  ],
  "sections": [ { "id": "section-a", "label": "A", "startTick": 0, "endTick": 23040 } ],
  "harmony": [ { "startTick": 0, "durationTicks": 2880, "symbol": "Ab", "romanNumeral": "I" } ]
}
```

### Automation (schema 1.1.0)

Each track has three controller lanes. A point's value holds until the lane's next point; ticks strictly increase; points must lie inside the timeline.

| Lane | MIDI | Values | Resting value |
|---|---|---|---|
| `expression` | CC11 | 0–127 (127 = full) | 127 |
| `sustain` | CC64 | 0–63 up, 64–127 down | 0 |
| `modulation` | CC1 (vibrato depth) | 0–127 | 0 |
| `pitchBend` | pitch wheel | −8192…8191 (±2 semitones) | 0 |

Ramps are stored as dense points. In MIDI, sustain changes precede note-offs at the same tick. Other controller changes follow note-offs and precede note-ons. A track with no automation exports exactly the same bytes as under schema 1.0.0. A saved edit upgrades a legacy score to the current schema. Whole-track locks freeze all lanes. Range locks protect the points within the range and the effective sustain value at its start.

Humanizing (`humanize_notes`) changes notes, not a stored setting: its "randomness" is derived from SHA-256 of (seed, note, purpose), so the same call always gives the same notes.

Future fields (reserve, don't build yet): program changes, tempo map, regeneration metadata, adaptive stems.

## Brief (`brief.json`) — intent, constraints, locks

- Allowed instrument IDs, max tracks.
- Percussion allowed / forbidden.
- Key/mode, chord plan, tempo/meter, duration range.
- Per-part register and polyphony limits.
- Mood, setting, reference descriptors, loop requirement.
- Harmonic strictness (strict / advisory).
- **Locks:** whole track or disjoint tick ranges. Only an explicit user unlock releases them.

Service rejects prohibited operations; never silently reinterprets them.

## Sound profile

Default profile **Retro GM 1997**: pinned synth settings, friendly aliases ("Wooden Flute", "Lute", "Soft Harp", "Warm Strings").

GM has no dedicated lute program. `retro.lute` may map to a nylon/plucked preset; never claim otherwise.

### Soundbank registry entry
- Stable ID, display name, path (internal or user-imported).
- SHA-256 of bank bytes.
- License, author, provenance, redistribution permission.
- Bank/preset/program mappings and aliases; pitch-range guidance; audition samples.

### Persisted render-affecting settings
FluidSynth version, bank ID + checksum, sample rate (48 kHz), interpolation, gain, polyphony, program/bank assignments, pan, expression, velocity curve, reverb/chorus, output gain/limiter, master trim, tail policy.

New bank or engine version ⇒ new render profile. Never silently change a project's saved sound identity.

## Range replacement semantics

- `replace_notes` replaces notes whose **onset** lies in `[startTick, endTick)`.
- A note already sounding across the start boundary keeps its sustain unless explicitly selected.
- Inserted notes crossing a locked range are rejected.
- Result reports exactly what changed.

## Validation levels

**Hard errors (reject):** bad schema, missing bank, invalid pitch/velocity/time, locked-range change, forbidden percussion, track-count overflow.

**Advisory warnings (report, never auto-fix):** extreme range, excess simultaneous notes, out-of-key pitches when not strict, excessive repetition, voice collisions, abrupt loop harmony, impossible breath lengths for wind parts.

### Implemented validation codes (`midimcp.validation`)

Errors: `TRACK_ID_DUPLICATE`, `NOTE_ID_DUPLICATE` (note IDs are project-wide), `SECTION_ID_DUPLICATE`, `TOO_MANY_TRACKS` (12), `BRIEF_MAX_TRACKS_EXCEEDED`, `TOO_MANY_NOTES` (20,000), `SONG_TOO_LONG` (8 min), `DURATION_OUT_OF_RANGE`, `LOOP_INVALID`, `LOOP_REQUIRED`, `SECTION_INVALID` / `_OUTSIDE_TIMELINE` / `_OVERLAP`, `HARMONY_INVALID` / `_OUTSIDE_TIMELINE` / `_OVERLAP`, `NOTE_OUTSIDE_TIMELINE`, `PERCUSSION_FORBIDDEN`, `INSTRUMENT_NOT_ALLOWED`, `UNKNOWN_INSTRUMENT`, `PERCUSSION_INSTRUMENT_MISMATCH`, `NOTE_OUT_OF_KEY` (strict only), `AUTOMATION_OUTSIDE_TIMELINE`.

Warnings: `NOTE_OUT_OF_KEY` (advisory), `NOTE_OUTSIDE_INSTRUMENT_RANGE`, `BREATH_LENGTH` (wind/brass phrase > 10 s without a rest), `LARGE_LEAP` (melody > octave), `MONOTONOUS_MELODY`, `UNIFORM_RHYTHM`, `FLAT_DYNAMICS`, `MELODY_MASKED` (other parts above the melody > 30 % of notes), `LOOP_NOTE_CUT`, `LOOP_MELODY_JUMP` (> a fifth across the seam), `LOOP_ENERGY_JUMP` (first vs last loop bar density), `NOTE_BELOW_REGISTER`, `NOTE_ABOVE_REGISTER`, `POLYPHONY_EXCEEDED`, `HIGH_POLYPHONY` (> 8 without part limit), `UNISON_OVERLAP`, `WIDE_RANGE` (> 36 semitones), `EXCESSIVE_REPETITION` (same bar ≥ 4× in a row), `LOOP_HARMONY_UNRESOLVED`, `TIMELINE_NOT_BAR_ALIGNED`, `MECHANICAL_MELODY` (≥ 16 melody notes, ≥ 95 % on the 16th grid, velocity spread ≤ 6, no automation), `EMPTY_TRACK`, `PART_LIMITS_UNKNOWN_TRACK`, `LOCK_UNKNOWN_TRACK`, `LOCK_OUTSIDE_TIMELINE`.

Soundbank problems are reported by `sound_profile_issues` (feature 7). Melody checks use the track with `role: "melody"`, or the highest part when no roles are set.

Tracks may carry an optional `role` (`melody`, `countermelody`, `accompaniment`, `bass`, `pad`, `percussion`); briefs may carry `templateId`. Both are additive optional fields in schema 1.0.0. Lock enforcement is a mutation-time check (feature 5).
