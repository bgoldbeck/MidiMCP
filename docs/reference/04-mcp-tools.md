# 04 — MCP Tool Contract

MCP is a public adapter over the composition service, never a second data authority. All results carry: project ID (if applicable), success/error code, revision, warnings, summary.

## Tools

| Tool | Key inputs | Result |
|---|---|---|
| `list_capabilities` | — | Schema versions, limits, modes, audio engine status |
| `list_soundbanks` | filter? | Installed banks, IDs, licenses, availability |
| `list_instruments` | bankId / search | Exact instrument IDs, aliases, ranges |
| `list_projects` (optional `search`, every word must match title/tags/usage/template/mood/key/category; optional `category`; returns `categories` with counts) | search / tag | Project IDs + metadata |
| `create_project` | title, meter, tempo, key, profile, brief | New project, revision 1 |
| `get_project` | projectId, section/track filters | Score, locks, current revision |
| `set_arrangement` | projectId, expectedRevision, sections/harmony | New revision |
| `add_track` | projectId, expectedRevision, instrumentId, name | Empty track, new revision |
| `update_track` | projectId, expectedRevision, trackId, props | Instrument/mix/mute/pan, new revision |
| `replace_notes` | projectId, expectedRevision, trackId, range, notes | Atomic range replace |
| `edit_notes` | projectId, expectedRevision, note-ID patch ops | Targeted atomic edits |
| `validate_project` | projectId, strict/advisory | Errors, warnings, rhythm/harmony summary |
| `render_preview` | projectId, revision, range, profile | Render job ID |
| `get_render_status` | jobId | queued / running / completed / failed + asset ref |
| `export_project` | projectId, revision, format, loop policy | MIDI / WAV / OGG / JSON reference |
| `list_revisions` | projectId | History + change summaries |

Read-only **resources**: tool guide, composition schema, instrument registry, active project summary.

## Example edit

```json
{
  "projectId": "example-project",
  "expectedRevision": 4,
  "trackId": "flute-1",
  "range": { "startTick": 23040, "endTick": 46080 },
  "replacementNotes": [ { "pitch": 72, "startTick": 23040, "durationTicks": 960, "velocity": 70 } ]
}
```

## Every mutation must check, in order

1. `expectedRevision` matches head.
2. Project, track, note IDs, instruments, tick range exist.
3. No locked track/range touched.
4. New notes legal (pitch, velocity, duration).
5. Brief hard constraints still satisfied.
6. Whole resulting document validates.
7. Commit atomically, then notify UI subscribers.

Accept caller `operationId` for idempotency.

## Explicitly excluded

Shell commands, arbitrary disk paths, downloading assets, installing unknown banks, deleting other projects, silently changing a pinned sound profile. No stub tools that pretend to succeed.

## Hosts

Streamable HTTP first (`http://<nas>:<port>/mcp`, bearer token) because agents run on the owner's PC and the server runs on TrueNAS; stdio for local development. Document and test each supported release of:
- Claude Code
- OpenAI Codex CLI / IDE
- Google Antigravity IDE / CLI

Config syntax and protocol versions differ — test, don't assume. App gets a **Connections** page: per-host setup, backend health, tool list, last successful call, permission status.

## Reference end-to-end demo prompt

> Create an original 32-bar, loopable medieval town theme for Sparkfall in the character of late-1990s fantasy RPG MIDI music. Wooden flute melody, plucked lute-like accompaniment. No percussion. G# Ionian (A♭ major), 84 quarter-BPM, 6/8. I–vi–IV–V, A/B/A'/closing form, clear 4-bar phrases, rests, modest polyphony, restrained dynamics. Use the Retro GM 1997 profile and exact instrument IDs. Validate, save as "Lanterns of the Vale", render a preview. Don't modify other projects or copy an existing game's melody.

Follow-up: *"Simplify flute measures 9–16; leave lute untouched."* ⇒ bounded `replace_notes` on current revision ⇒ revision 2 with change summary and A/B audition.

## Music-quality guidance for agents

- 4- or 8-bar phrases with recognizable motifs.
- A / B / A' development, not static repetition.
- Rests, breath points, sensible range, velocity contour.
- Sparse accompaniment that leaves room for melody.
- Loops resolve back into the opening harmony.
- Real melodic contour, not random in-key notes.

Templates (character, never copied melodies): peaceful medieval town, forest exploration, ruined crypt, tavern/minstrel, sea travel, tense borderlands. Each gives tempo range, meter, palette, density, form, phrase length, register, typical harmony; user can override.

Preview WAV may be inspected by audio-capable hosts; never promise AI listening where the host can't.

## Implemented server (feature 9)

- Module `midimcp.mcp_server` (MCP Python SDK 2.x `MCPServer`), served by `python -m midimcp serve` at `/mcp` (Streamable HTTP, `Authorization: Bearer $MIDIMCP_TOKEN`) or `python -m midimcp stdio` for local development.
- Tools: `list_templates` (optional `category` filter; returns `categories` with counts), `get_template`, `list_capabilities`, `list_soundbanks`, `list_instruments`, `list_projects`, `get_project` (track/bar filters, historic revision), `list_revisions`, `create_project`, `set_arrangement`, `update_brief`, `add_track`, `update_track`, `remove_track`, `replace_notes`, `edit_notes`, `humanize_notes` (seeded timing/velocity/articulation/breaths), `shape_expression` (phrase swells + delayed vibrato on held notes), `set_automation` (hand-drawn expression / modulation / pitch-bend points, optional ramps), `restore_revision`, `list_collections`, `add_to_collection` (file a song into one of the user's existing collections), `validate_project` (incl. soundbank checks), `render_preview`, `get_render_status`, `export_project` (`midi` / `wav` / `mp3` with `bitrate` 128–320 / `json`).
- `create_project(template_id=...)` scaffolds tracks (with roles and pitch limits), sections and a bar-by-bar chord chart in revision 1; tempo/meter/key/bars become optional overrides. The response adds `sectionPlans`: per section `sectionId`, `label`, `startBar`/`endBar` (1-based song bars), `intent`, `chordBars` (bars each chord lasts) and `layers` — `{trackId, action, bar, note}` with action `play` / `rest` / `enter` / `exit` and `bar` as a song bar. Parts a section does not list play throughout. Layers are guidance in the template, not stored in the score.
- Template form sections (built-in and user JSON) take optional `chord_bars` (default 1) and `layers` (`[{track_id, action, bar, note}]`; `bar` counts from 1 inside the section, `enter`/`exit` need bar ≥ 2, `play`/`rest` keep bar 1, one layer per part per section). When a song is shorter than the form, a cut section turns enters past the cut into rests and exits past it into plays.
- Resources: `midimcp://guide` (composer guide), `midimcp://templates`, `midimcp://schema/score`, `midimcp://schema/brief`.
- Ranges can be given in **bars** (`start_bar`/`end_bar`, 1-based inclusive) or ticks.
- Errors return `isError` with a JSON body `{"code": ..., "message": ..., ...}` (e.g. `REVISION_CONFLICT` with `currentRevision`, `LOCKED` with `lockIds`, `VALIDATION_FAILED` with the report).
- Not exposed to agents: lock/unlock, soundbank install/import/removal, deleting projects, arbitrary files.
- Downloads: `GET /api/renders/<key>.wav`, `GET /api/projects/<id>/exports/<file>` (bearer header or `?token=`).

## Sound effects (feature 54)

Tools: `list_sfx_templates`, `get_sfx_template`, `create_sfx`, `list_sfx`, `get_sfx`, `list_sfx_revisions`, `update_sfx`, `update_sfx_layer`, `render_sfx`, `export_sfx`, `make_sfx_variations`; resource `midimcp://schema/sfx`. Same rules as songs: changes need `expected_revision`, revisions are immutable, renders are deterministic. Details in [10-sound-effects.md](10-sound-effects.md).

## Piano-roll edit tools (feature 41)

One revision per call, with the usual `expected_revision`, lock checks and optional `operation_id`; ranges by bars or ticks, default the whole song.

| Tool | Does |
|---|---|
| `quantize_notes` | Snap starts (and optionally ends) toward `grid` (`1/4`...`1/32`, triplets `1/8t`, `1/16t`, or `grid_ticks`), `strength` 0-1 |
| `apply_swing` | Delay off-beat eighths or sixteenths; `percent` 50 straight, 66.7 triplet, 75 dotted. Off notes keep their end |
| `transpose_notes` | `semitones`, or `scale_steps` in the song's key and mode (chromatic notes keep their offset); refuses pitches outside 0-127 |
| `shape_velocity` | `ramp_from`/`ramp_to` crescendo or decrescendo, `scale_percent`, accents on `downbeats`/`beats`/`offbeats`, clamped to `floor`/`ceiling` |
| `set_articulation` | `legato` (until the next note, `max_legato_ticks` keeps rests), `tenuto`/`portato`/`staccato`/`staccatissimo` (95/75/50/25% of the gap), or `percent` of current length; never under 60 ticks |

Pure functions live in `midimcp.music.edits`.

## Harmony checks (feature 42)

- `check_against_chords` (read-only): `NON_CHORD_TONE` for notes starting on a beat, outside the sounding chord and at least half a beat long (`high` when a beat or longer and not stepping into a chord tone); `VOICE_CLASH` for two parts a minor second or major seventh apart (any octave) for a quarter beat or more where at least one note is outside the chord. Returns bar and beat, severity counts and each track's `chordToneShare`. Roman numerals win over symbols when both exist.
- `snap_to_scale`: `target` `scale` (key and mode) or `chord` (sounding chord, scale where there is none); `min_duration_ticks` leaves passing tones; returns every move.

Code: `midimcp.music.harmony` (also `parse_chord_symbol`: triads, 6, 7, maj7, m7, m7b5, dim7, 9, sus, add9, power chords, slash bass).

## Generators from the chord chart (feature 43)

Seeded and deterministic: the same song, settings and `seed` give the same notes. Pitched output stays at or below C6 (MIDI 84); a `high` above it is refused.

| Tool | What it does |
|---|---|
| `suggest_progression` | Read-only chord chart in the song's key from a `mood` phrase pool (`heroic`, `calm`, `sad`, `mysterious`, `tense`, `town`), plus a colour phrase for dorian, mixolydian, lydian and phrygian. `ending` `turnaround` (last chord leads back to bar 1), `tonic` or `free`; 1 or 2 `chords_per_bar`. Returns `progression` and `mergedHarmony` (the existing chart with these bars replaced) for `set_arrangement` |
| `voice_chords` | 2-5 voices per chord between `low` and `high`, each chord voiced nearest the last (smallest total movement, compact spread); `rhythm` `sustain`, `half`, `beats`, `offbeats` or `eighths` |
| `arpeggiate` | One chord tone per `grid` step, `pattern` `up`, `down`, `updown`, `downup`, `broken` (1-3-2-4) or `random` (seeded, no repeats), across 1-3 `octaves`, restarting per chord |
| `generate_bassline` | `style` `roots`, `pulse`, `root_fifth`, `octaves` or `walking` (quarter notes through chord and scale tones, approaching the next root by step); slash chords give the bass note; each root lands near the last bass note |

The three writers replace the track's notes that start in the range (`replace=false` adds instead), respect locks, refuse percussion tracks and need a chord chart. Code: `midimcp.music.generators`.

## Bar and section editing (feature 44)

All tracks move together with their automation, the chord chart, sections and the loop. Ranges are bars (1-based, inclusive) or a `section_id`.

| Tool | What it does |
|---|---|
| `insert_bars` | Empty bars at `at_bar`; later music moves back; a chord or section spanning the point stretches; automation in the gap holds the value before it |
| `delete_bars` | Cut bars or a section and close the gap; notes ringing into the cut are shortened; the automation value in force after the cut is kept |
| `duplicate_bars` | Copy to `to_bar` (default right after the original). `insert` pushes later music back; `overwrite` replaces what is there and grows the song if needed. A whole section copied in insert mode gets a section entry (`<id>-2`, same label) |
| `move_bars` | Move bars or a section so it starts at `to_bar`, counted before the move; the song length stays the same |

Copies get new note ids. Locks are enforced: shifting locked material is refused, so unlock first or edit after the locked range. Code: `midimcp.music.arrange`.

## Patterns (clips) and markers (feature 45)

| Tool | What it does |
|---|---|
| `save_pattern` | Create or replace a pattern from a track's bars (`from_track_id`, `start_bar`, `end_bar`) or from `notes`. Replacing it rewrites every placement |
| `place_pattern` | Stamp a pattern on a track at `at_bar` (or `at_tick`), `repeat` times back to back, with `transpose`; `replace` clears the notes underneath. Returns `placementIds` |
| `remove_placements` | Unlink placements (`keep_notes=true`, the notes stay as plain notes) or delete them with their notes |
| `delete_pattern` | Delete a pattern and every placement of it |
| `set_markers` | Replace the song's point markers (`id`, `tick`, `label`), exported to MIDI as cue markers and imported back |

Placed notes are real notes, so playback, export and the checking tools need nothing special. A pattern edit replaces hand edits to placed notes; unlink first to keep them. Bar editing moves placements and markers with the music. Code: `midimcp.music.patterns`.

## Mixer (feature 46)

- `update_track` takes `solo`: while any track is soloed, only soloed tracks play and render (mute still wins). Full MIDI export keeps every track.
- `set_automation` lanes `volume` (CC7, fades over a section) and `pan` (CC10, movement); they start from the track's `gainDb` and `pan`, export to MIDI and import back.
- `get_mix` (read-only): each track's gain, pan, mute, solo, whether it is heard, note range, and its volume, pan and expression automation ranges.

Stereo width is the `width` effect in a track's effect chain (feature 48).

## MIDI sends (feature 47)

- `update_track` takes `reverb_send` (CC91) and `chorus_send` (CC93), 0–127 with 0 dry, and `brightness` (CC74, 64 = as sampled, lower is darker). FluidSynth applies them in renders and playback renders, and MIDI export keeps them (imported back as the track's values).
- `set_automation` lanes `reverb`, `chorus` and `brightness` change them over time (a filter sweep is a `brightness` ramp); they start from the track's values.
- Brightness is also sent as the SoundFont 2.01 filter-cutoff NRPN (MSB 120, LSB 8), since FluidSynth has no default CC74 mapping. Below 64 darkens every instrument; above 64 only brightens instruments whose samples are filtered.
- Sampled (sfizz) tracks refuse these; a GM track switched to a sample with sends set gets the `SENDS_IGNORED_BY_SAMPLER` warning.
- `get_mix` reports each track's sends and brightness and their lane ranges.

## Track effect chains (feature 48)

| Tool | What it does |
|---|---|
| `list_effect_presets` | The named chains with a sentence on what each is for and their full settings |
| `set_effects` | Replace a track's chain with a `preset` or an explicit `effects` list (max 8, in order; `[]` clears) |

Effects: `eq`, `compressor`, `delay` (ms, or `beats` synced to the starting tempo; `pingPong`), `reverb`, `distortion`, `bitcrush`, `filter` and `width` (mid/side; above 1 also adds an 11 ms Haas copy so a mono part widens). Presets: small-room, retro-hall, cathedral, vocal-gentle, punchy-drums, tight-bass, warm, bright, lo-fi, chip-crush, slapback, dotted-echo, telephone, underwater, overdrive, wide-pad.

How it renders: GM tracks without effects still share one FluidSynth pass; each effected track renders as its own stem (FluidSynth or sfizz), the chain runs over it in NumPy (linear-phase FIR filters, block convolution reverb with a seeded impulse, block-level peak compressor), and the stems are summed. Renders stay byte-reproducible, and the effect code version is part of the render cache key (`midimcp.effects.EFFECTS_VERSION`). WAV, MP3, stems and browser playback carry the effects; MIDI export stays dry with an `EFFECTS_AUDIO_ONLY` warning. `get_mix` lists each track's effect types.

## Buses, sends and sidechain (feature 49)

| Tool | What it does |
|---|---|
| `set_bus` | Create or change a bus: `name`, `preset` or `effects`, `gain_db`, `mute` (omitted settings keep their value) |
| `remove_bus` | Delete a bus; tracks routed to it return to the master mix and their sends to it go |
| `set_track_routing` | A track's `output` (a bus id or `"master"`) and its `sends` (`busId`, `levelDb`) |

A bus is a mix channel with no notes. A shared effect return is a bus with a fully wet chain (for example `reverb` with `mix` 1.0) that tracks send to; a group is a bus that tracks route their output to, so one chain and one fader treat them together. A routed track no longer reaches the master directly. Sends are taken after the track's own effects, gain and pan. Buses output to the master mix.

Sidechain: a `compressor` effect (on a track or a bus) with `sidechain: "<track id>"` uses that track's dry sound as its detector, so the kick can duck the pad. The source can be muted (a ghost kick) and still drive it.

Rendering: every track with effects, an output bus or sends renders as its own stem; each bus sums its inputs as floating point, runs its chain and gain, and joins the master sum. Plain routing changes nothing audible beyond rounding. Buses are audio only: MIDI export ignores them (`EFFECTS_AUDIO_ONLY` warning). Stems export solos each track in turn, so a track routed through a bus with a compressor will not add up exactly. `get_mix` shows each track's output and sends, and each bus with its inputs and senders.

## Effect automation and curves (feature 50)

| Tool | What it does |
|---|---|
| `set_effect_automation` | Points for one effect parameter (`effect` index, `param`) on a track or bus in a bar/tick range; values glide between points |
| `automate_curve` | A shaped curve over a range in one call, on a MIDI `lane` of a track or an `effect`/`param` of a track or bus: `linear`, `exponential` (even in ratio, best for Hz), `sine`, `triangle`, `square` (LFOs with `cycles`), `steps` |

Automatable parameters: filter `cutoffHz` (a sweep, rendered with short-time spectra), reverb, delay and bitcrush `mix`, distortion `drive` and `mix`, width `amount`. MIDI lanes from `automate_curve` are whole numbers with repeats dropped (they are steps). `set_effects` and `set_bus` keep a lane while the effect at its index keeps its type, and drop it otherwise. Insert, delete, duplicate and move bars carry effect lanes with the music.

## Mix snapshot (feature 51)

`mix_snapshot` (read-only; a bar range or the whole song) estimates the mix from the notes alone, instantly and without a render (`mode: "estimate"`):

- `tracks`: per audible track `pan`, `levelDb` (relative: dB against one full-velocity note at 0 dB), `height` (mean pitch), `lowest`/`highest`, `width` (0-1, from sends and width/reverb effects), `activity` (share of beats sounding), `notes`. Together these are the mix map: x = pan, y = height, size = level.
- `pockets`: per track, dB in each of 31 third-octave bands (`bandsHz`, 20 Hz to 20 kHz) on the same scale; -90 is nothing.
- `overlaps`: pairs of parts whose energy shares bands at the same time (scaled down by pan separation), with `score`, `severity`, the busiest `bandHz`, the worst `bars`, and `suggestions` naming the tool and arguments (low cut, pan, octave move, darken). The suggestion targets the less important part by role.
- `totals`: overall `levelDb`, `bands`, and `emptyBandsHz` (gaps between 40 Hz and 12.5 kHz).

How it estimates: each note's harmonics roll off by instrument family (pipes darkest, synth leads and brass brightest), shifted by the track's `brightness`; drum notes map to kit-piece bands; velocity and `gainDb` set the level; static EQ and filter effects shape the bands. It does not hear reverb, automation or the sampled sources' real timbre. Code: `midimcp.mixmap`.

## Rendered measurement and loudness targets (feature 52)

`mix_snapshot` with `mode: "rendered"` renders the range (no decay tail) as the full mix and once per audible track (soloed, so buses and effects apply) and measures them (`midimcp.loudness`, ITU-R BS.1770-4):

- `tracks`: measured `pan` (left/right balance), `width` (side vs mid energy), `lufs`, `truePeakDbtp`, plus `height` and `activity`.
- `pockets`: real band levels in dB (mean power, full scale 1.0) in the same 31 bands.
- `overlaps`: the same pair analysis on the measured audio per beat, using the measured pans.
- `totals`: `integratedLufs` (400 ms blocks, -70 LUFS absolute and -10 LU relative gates), `shortTermMaxLufs`, `momentaryMaxLufs`, `samplePeakDbfs`, `truePeakDbtp` (4x oversampled), `bands`, `clippedSamples`.

It costs one render per track (cached), so use the estimate while writing and the rendered mode to check. The web UI's **Mix** card draws either mode (map of pan, height, level and width with clash lines, a pockets grid, the overlap list) through `GET /api/projects/<id>/mix?mode=estimate|rendered&startBar=&endBar=`.

`export_project` takes `loudness_lufs` (-30 to -5) for `wav` and `mp3`: the mix is measured and scaled to that integrated loudness, with the gain capped so the true peak stays at or under -1 dBTP. The file name gains `-16lufs` (for example) and the result has `loudness` (`targetLufs`, `measuredLufs`, `gainDb`, `resultLufs`, `truePeakDbtp`, `peakLimited`). The web API export accepts `loudnessLufs`. Common targets: -14 for streaming, -16 to -18 for game music.

## Sound effects in songs (feature 56)

`place_sfx` places a saved sound effect on a track as one-shot audio clips: `sfx_id`, `at_bars` (downbeats, 1-based) or `at_ticks`, optional `sfx_revision` (default: the latest, which the clips pin) and `gain_db`. It returns `clipIds`. Each clip plays the whole rendered sound from its start at its own pitch and length; tempo and preview speed move it, never stretch it. The track's `gainDb`, `pan` (balance), effect chain, output bus and sends apply to its clips; MIDI volume and pan lanes do not. `remove_sfx_clips` removes clips by `clip_ids` or every clip starting in `start_bar`..`end_bar`. `get_mix` lists each track's `audioClips`. Bar edits move clips like notes (a cut removes the clips that start in it; a copy copies them with new ids), and range locks protect clips that start inside them. `mix_snapshot` estimates list `audioClipsNotEstimated`; the rendered mode measures them. Clips are audio only: MIDI export leaves them out and warns `AUDIO_CLIPS_AUDIO_ONLY`. The web UI's overview marks each clip start with a flag.

## Tempo map (feature 23)

`set_tempo_map` replaces the tempo changes: points by `bar` or `tick` with `bpm`; `rampToNext` glides in a straight line (in BPM) to the next point, stored as steps every beat (`resolution_ticks`). A point at bar 1 sets the starting tempo. Durations, renders, browser playback and MIDI export (`set_tempo` events, imported back) follow the map, and bar editing moves it with the music. Meter changes are not supported yet.

## Stems export (feature 20)

`export_project` with `format="stems"` writes a zip with one full-length WAV per unmuted track that has notes (`01-flute.wav`, ...), rendered with the same settings as the mix, so the stems add up to the mixed WAV. The result lists each stem with its track and clipped-sample count. The web UI has a **Stems** download button. Reproducible: the same revision gives the same zip bytes.
