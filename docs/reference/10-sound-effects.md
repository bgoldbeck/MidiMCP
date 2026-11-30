# 10 — Sound effects

Game sound effects (fireballs, sword clanks, coins, footsteps) are their own kind of document, separate from songs. They share the data volume, immutable revisions, `expectedRevision` checks, the event stream and the download routes.

## Patch format (`sfx-1.0.0`)

A patch is a short layered synth recipe, at most 10 seconds and 8 layers:

| Part | Fields |
|---|---|
| Patch | `sfxId`, `title`, `style` (`retro` / `realistic`), `category`, `templateId`, `controls`, `seed`, `gainDb`, `tail`, `layers`, `effects`, `tags` |
| Layer source | `sine`, `square`, `triangle`, `saw`, `pulse` (`pulseWidth`), `noise` (`noiseColor`: `white`, `pink`, `brown`, `chip`), `fm` (`fm.ratio`, `fm.index`, `fm.indexDecay`) |
| Layer pitch | `frequency` (Hz) plus `pitch` points in semitones over time; `pitchMode` `glide` or `step` (arpeggios); `vibratoRate`, `vibratoDepth` |
| Layer amplitude | `envelope`: `attack`, `hold`, `decay`, `sustain`, `sustainTime`, `release`, `curve`; `start`, `gainDb`, `pan` |
| Layer filter | `filter.type` (`lowpass`, `highpass`, `bandpass`), `filter.cutoff` points (time, Hz), `filter.resonance` |
| Effects (in order) | `drive`, `bitcrush` (`bits`, `sampleRate`), `lowCut` / `highCut`, `delay` (`time`, `feedback`, `mix`), `reverb` (`decay`, `damping`, `predelay`, `mix`), `normalizeDb` (peak target, default −1 dBFS) |

The JSON Schema is the MCP resource `midimcp://schema/sfx`.

## Engine

`midimcp.sfx.engine` is plain NumPy in float64 at 48 kHz, written to 16-bit stereo WAV.

- Filters with moving cutoffs run as short-time spectral filters (1024-sample Hann frames, 75% overlap), so sweeps stay smooth with no per-sample Python loops.
- Reverb convolves with a seeded noise impulse that decays 60 dB over `decay` seconds and darkens with `damping`.
- Every layer draws its random numbers from its own PCG64 stream (patch `seed` + layer id), so editing one layer never changes another layer's noise.
- Renders are cached under `sfx-renders/` by a hash of the patch content and `ENGINE_VERSION`. Bump the version whenever the DSP output changes.

`render_sfx` returns numbers instead of asking the agent to listen: duration, audible length, peak and RMS dBFS, attack time, spectral centroid and the share of energy in octave bands from 31.5 Hz to 16 kHz.

## Templates and style

Each template sets its `style`. **Retro** templates use chip sources (square, pulse, triangle, saw, clocked `chip` noise), stepped pitch and bitcrush, and no reverb, to match the 8-bit and 16-bit songs. **Realistic** templates use layered noise and FM partials, smooth filter sweeps and room reverb. A test enforces the retro rules.

Templates expose plain controls (`size`, `heat`, `material`, `ring`, `surface`...) with ranges. `update_sfx(controls=...)` rebuilds the layers and effects from the template, replacing hand edits; `update_sfx_layer` edits one layer.

| Category | Retro | Realistic |
|---|---|---|
| combat | laser, explosion, sword clank, hurt | sword clank, sword swing, explosion |
| magic | fireball, heal | fireball, magic heal |
| movement | jump | footstep |
| ui | coin, level up, menu select | UI click |
| environment | | door creak, water splash |

## Variations

`make_sfx_variations` exports up to 12 seeded takes with new noise and small pitch, level, timing, decay and filter differences (`amount` 0–1), so a sound repeated in a game does not sound mechanical. The saved sound is not changed.

## MCP tools

`list_sfx_templates`, `get_sfx_template`, `create_sfx`, `list_sfx`, `get_sfx`, `list_sfx_revisions`, `update_sfx`, `update_sfx_layer`, `render_sfx`, `export_sfx` (WAV or MP3), `make_sfx_variations`.

## Web API

`GET /api/sfx-templates`, `GET|POST /api/sfx`, `GET|PATCH /api/sfx/{id}`, `GET /api/sfx/{id}/revisions`, `POST /api/sfx/{id}/render`, `POST /api/sfx/{id}/exports` (with `variations` for a pack), `GET /api/sfx/{id}/exports/{file}`, `GET /api/sfx-renders/{file}`. A browser tab is roadmap item 55.
