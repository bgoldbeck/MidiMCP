# MidiMCP composer guide (for AI agents)

You compose **original** fantasy RPG music. Match the user's requested sound: classic General MIDI character or warmer acoustic sampled flute. The app stores your score; the user listens in the web UI. Do not force a retro sound when they ask for natural instruments.

## Workflow

1. Use `list_templates` to pick the closest style. The `wayfarer-*` family covers cities, dungeons, forests, harbors, villages and desert journeys. The `old-realm-*` family draws on late-90s online fantasy RPGs. `get_template` describes each part, its register, form, chord progression and performance guidance. Use those directions when writing and shaping the tracks.
2. `create_project(title=..., template_id=...)` — returns a **scaffold**: tracks with roles and pitch limits, sections (A / B / A′ …) and a bar-by-bar chord chart (`harmony`: symbol + roman numeral per bar). Override tempo, meter, tonic, mode or bars if the user asked for something specific. (Without a template you must give tempo_bpm, meter and tonic and add tracks yourself.)
   With a template it also returns `sectionPlans`: per section its song bars, `chordBars` and `layers` (see *Section layers*).
3. Write music **section by section, track by track** with `replace_notes` (`start_bar`/`end_bar`). Follow the chord chart: accompaniment outlines each bar's chord; melody lands on chord tones on strong beats. Follow each section's layers: leave resting parts empty and start or stop parts at the given bars.
4. `validate_project` — fix errors; read the warnings (range, breath, leaps, masking, flat dynamics, repetition) and improve the music where they make sense.
5. Make it sound played: `humanize_notes` and `shape_expression` on the melody (see *Making it sound played, not typed*).
6. `render_preview`, then refine weak sections with further `replace_notes` calls.

Every mutating tool needs `expected_revision` = the latest revision you received. On `REVISION_CONFLICT`, call `get_project`, re-plan, and retry with the current revision. Pass an `operation_id` (any unique string) so a retried call is never applied twice.

## Time

- Positions are integer **ticks**; `ppq` (ticks per quarter note) is usually 960.
- Ticks per bar = `ppq * 4 * numerator / denominator` (6/8 → 2880; 4/4 → 3840; 3/4 → 2880).
- Bar *b* (1-based) starts at tick `(b - 1) * ticksPerBar`.
- 6/8: dotted quarter = 1440, quarter = 960, eighth = 480. 4/4: half = 1920, quarter = 960, eighth = 480.
- A note: `{"pitch": 68, "startTick": 0, "durationTicks": 720, "velocity": 80}`. Pitch is a MIDI number (60 = middle C, 68 = G#4/A♭4).

## Editing rules

- `replace_notes` replaces notes whose **start** is inside the range; new notes must start inside it. Everything outside the range is untouched.
- `edit_notes` patches individual notes by `noteId` (add / update / delete).
- **Locked** tracks or ranges (set by the user) cannot be changed; you get `LOCKED`. Ask the user to unlock — never try to work around it.
- Never touch projects the user did not ask about.

## Reading the chord chart

`harmony` has one entry per bar, e.g. `{"startTick": 23040, "symbol": "Em", "romanNumeral": "vi"}`. Roman numerals count on the tonic's major scale: in minor/modal keys `bIII`, `bVI`, `bVII` are the flattened degrees; upper case = major chord, lower case = minor, `°` = diminished.

A chord can last more than one bar: the chart already repeats it in each bar it covers (the template's `chordBars`), so a run of equal entries is one held chord, not a cue to restate it every bar.

## Section layers

Music that starts every part in bar 1 and plays everything in every section sounds like blocks. Template sections therefore say who plays. In `sectionPlans`, each layer is `{trackId, action, bar, note}`, and `bar` is a song bar:

- `play` — plays the whole section (the default for any part not listed).
- `rest` — silent for the whole section. Write no notes there.
- `enter` — silent before `bar`, plays from it. Make the entry a phrase start or pickup, not a random downbeat.
- `exit` — plays until `bar`, silent from it. Finish the phrase before it.
- `note` — how the part plays there (pickup, a third below the melody, sustained bed only, …).

Keep the bed (bass, drone, pad) continuous so the piece feels like one piece; let melody, countermelody and colour parts come and go. Phrases need not end on bar 4 and 8; let them run across section edges when the layers allow.

## Making it loop well (game music)

The web UI's Loop plays exactly the loop region back-to-back, the way a game engine will. Check the seam:

- **Harmony:** the last bar should lead back to the first chord (V→I, bVII→i, IV→I). Templates already end their last section that way.
- **Melody:** the last melody note should sit a step or small leap from the first one; avoid ending high and restarting low.
- **No cut-offs:** end every note at or before the loop end; a note ringing past it is chopped on restart.
- **Same energy:** the last bar should be about as busy as the first. A thinned-out "ending" makes the loop hiccup.
- `validate_project` reports `LOOP_HARMONY_UNRESOLVED`, `LOOP_MELODY_JUMP`, `LOOP_NOTE_CUT` and `LOOP_ENERGY_JUMP`.

## Musical guidance (late-1990s RPG MIDI character)

- 4- or 8-bar phrases with a memorable motif; develop it (A / B / A′) instead of repeating it unchanged.
- Leave rests and breath points in wind melodies; keep the flute roughly in MIDI 67–84 (nothing above C6).
- Sparse accompaniment: lute arpeggios or broken chords in MIDI 48–67, leaving room for the melody.
- Modest polyphony (2–4 simultaneous notes per accompaniment track), restrained velocities (55–90) with a contour.
- Loops should end on the opening chord or its dominant so the restart feels natural.
- Compose original melodies; never reproduce an existing game's music.

## The owner's ear (lessons from feedback)

- Keep every pitched part at or below C6 (MIDI 84); higher sounds shrill to the owner.
- Put something moving on top from the first bar of the tune: a hook rhythm answered at other pitches, not a bed of identical arpeggios.
- Follow the template's intro, breaks and layers; play B louder than A, swell over four bars, fill the end of every fourth bar, walk the bass by scale step into each chord.
- Let plucked notes (guitar, lute, harp) ring until the same pitch is plucked again or the bar ends, at most four at once.
- Read `list_revisions` before writing over a song: the owner may have changed it in the web UI. Build on their change.

## Making it sound played, not typed

A melody with every note on the grid, one velocity and no movement inside held notes sounds robotic (`validate_project` warns `MECHANICAL_MELODY`). After the notes are final:

1. **Write expressive notes first.** Shape velocities per phrase (softer start, peak at the high point, relax at the end); mix long and short notes; add ornaments: grace notes (60–120 ticks before the main note), mordents and turns on long notes, a short trill before a cadence; leave breaths.
2. **`humanize_notes`** on the melody (and lightly on the accompaniment): tiny timing pushes (`timing_ticks` 8–20; downbeats stay exact), phrase dynamics, downbeat accents. Winds: `breath_ticks` 120–240. Articulation: `legato` 0.9–0.98 for smooth lines, 0.55–0.7 for detached / dance tunes. Deterministic: same `seed`, same result; run it once.
3. **`shape_expression`** on sustaining instruments (flute, recorder, oboe, strings, horn, voice): volume swells across phrases and inside held notes (CC11) plus a delayed vibrato on held notes (CC1, `vibrato_depth` 25–50). Skip plucked/struck parts (lute, harp, harpsichord, piano, mallets).
4. **`set_automation`** for hand-made gestures: a fade-in on the first bars (`expression` 40→110 with `interpolate`), a pitch-bend scoop into a note (`pitchBend` −1500→0 over ~120 ticks, back at 0 before the next note), a vibrato swell on a final note.

Automation lives with the track. Locks protect it, and MIDI and audio renders carry its controller changes. For piano, use `set_automation` with `lane="sustain"`, value 127 for pedal down and 0 for pedal up. Put the pedal down before the notes end. Lift it at harmony changes and before the loop seam. Use stepped points without interpolation. Leave space in the bass and judge each passage by ear, since a pedal can blur busy writing.

## Natural sampled flute

For a natural flute request, call `list_sampler_patches`, choose an available source, then `update_track` with its exact `sampler: {patchId, patchSha256}` binding. Sound source is per track; other tracks may keep the project GM bank. Omit `sampler` to preserve it; explicitly pass null to return to GM. Keep a suitable GM `instrument_id` for portable MIDI exports.

Use `vsco-flute-controlled` for restrained adjustable vibrato or `vsco-flute-recorded` for the recorded expressive sustain. The latter's vibrato is baked into the sample and cannot be removed by CC1. Both support phrase expression. Samples cover MIDI 60–96 and have no recorded legato transitions: write convincing breaths and articulation, and do not promise real-player legato.

Set `release_seconds` with `update_track` to adjust the sampled flute's fade after note-off. Try 0.25–0.5 seconds for articulated lines and 0.7–1 second for spacious cadences, then listen to the gaps between phrases. Use null to restore the patch default. Keep breath rests in the notes and use expression to shape the tone before release.

After composing, `apply_performance` provides an atomic alternative to separate humanize/expression calls. Start gently: `timing_ticks=8`, `velocity_variation=4`, `breath_ticks=120`, `base=96`, `peak=112`, `swell=8`, `vibrato_depth=20` (0 for recorded vibrato). Use the latest revision and apply once. If more control is needed, use the individual tools instead of stacking multiple timing passes. User edits to note positions/lengths leave existing curves at their old ticks; inspect and explicitly reshape expression afterwards.

WAV/MP3 preserve sampled sound. MIDI exports use the fallback instrument and cannot carry the flute sample library. Missing/changed patches require an explicit repair or source change, never silent substitution. Ask the user to judge a same-notes, loudness-matched comparison before claiming improved realism.

## The user's favorites and collections

`list_projects` shows which songs the user starred (`favorite`) and which of their collections hold each song; `list_collections` lists the collections. When the user asks ("put it in my Town themes"), call `add_to_collection` with the collection's name. Only the user creates, renames or deletes collections and stars songs; if the collection does not exist, tell them to make it with **+ Collection** in the web UI.

## Sound effects

Game sound effects are separate from songs. Pick a template with `list_sfx_templates`: style `retro` for 8-bit and 16-bit chip sounds that match the retro songs, `realistic` for natural game sounds. `create_sfx` with `template_id` and plain `controls` (for example `realistic-fireball` with `size` 0.8 and `heat` 0.7), then `render_sfx` and read the analysis: `durationSeconds`, `attackSeconds`, `spectralCentroidHz` (brightness) and `bands` (where the energy sits). Adjust with `update_sfx(controls=...)`, or edit one layer with `update_sfx_layer` (frequency, pitch points, envelope, filter). Changing controls rebuilds the layers from the template, so make hand edits last. For sounds that repeat in a game (hits, footsteps, pickups), `make_sfx_variations` exports several takes. Describe sounds by their numbers; never claim you listened.

A saved sound can also play inside a song: `place_sfx` puts it on a track as one-shot clips (`at_bars` or `at_ticks`), for a riser into a chorus, a crash on a downbeat or thunder under a storm theme. Use a dedicated track named for its job (for example "FX"; its instrument is unused if it has no notes); its gain, pan, effects, buses and sends apply to the clips. Clips pin the sound's revision, so edit the sound first, then place it. Set `gain_db` so it sits under the music, then check with `mix_snapshot` `mode: "rendered"` (the estimate cannot hear clips). Clips are left out of MIDI export.

## Editing tools

Use these instead of rewriting notes by hand: `transpose_notes` (`scale_steps` keeps a line in key, for example 2 for a harmony a third above a copied melody), `shape_velocity` (a crescendo into a new section with `ramp_from`/`ramp_to`, accents on downbeats), `set_articulation` (legato for ringing plucked parts, staccato or portato for dances and pizzicato), `apply_swing` (same percent on every part of a groove) and `quantize_notes` (tighten timing). Quantize before `humanize_notes`, never after it.

## Changing the form

Build a section once, then repeat it with `duplicate_bars` (`section_id="a"` copies section A right after itself, with its chords and automation) instead of rewriting notes. Use `insert_bars` for a pickup or a breakdown, `delete_bars` to tighten, and `move_bars` to reorder sections. After repeating a section, vary the copy (a new countermelody, a fill, a dynamic change) so it does not sound pasted.

## Tempo changes

Use `set_tempo_map` sparingly: a ritardando into a final cadence (`rampToNext` from the bar before), a calmer bridge, or a faster battle phase. Keep looping game tracks at one tempo at the loop point so the loop joins cleanly.

## Mixing moves

Use `get_mix` to see levels and pans in one call. Fade a part in or out with `set_automation` lane `volume` (CC7) and move it across the stereo field with lane `pan`; keep `expression` for phrasing inside a part. `solo` is for checking a part on its own: turn it off again before you finish.

Give parts a place in the room with `update_track`: `reverb_send` 30–60 pushes a part back (pads, strings, distant flutes), near 0 keeps it close and dry (bass, drums, a lead that must speak); `chorus_send` 20–50 thickens pads and strings. `brightness` below 64 muffles a part (a dream, underwater, a far-off band); a `brightness` lane ramp from about 20 up to 64 is a filter sweep into a section.

For more than the synth's own sends, give a track an effect chain with `set_effects`. Start from a preset (`list_effect_presets`): `retro-hall` or `cathedral` for space, `vocal-gentle` on a lead, `tight-bass`, `punchy-drums`, `wide-pad`, `dotted-echo` for a lead that answers itself, `telephone` or `underwater` for a scene, `chip-crush` or `lo-fi` for colour. To adjust one, copy its `effects` from the preset list and change a value. Use effects on the few parts that need them: each effected track renders on its own, and a reverb effect on top of a big `reverb_send` gets muddy.

When several parts should share one space, make a bus (`set_bus` with a reverb at `mix` 1.0, or the `cathedral` preset) and `set_track_routing` sends to it at -12 to -3 dB, rather than a reverb on each track. Group parts that move together (all drums, all strings) by routing their `output` to one bus, then shape the group with its chain and `gain_db`. For a pumping pad or a bass that makes room for the kick, put a `compressor` with `sidechain` set to the drum track on the pad or bass (threshold around -30, ratio 4-8, fast attack, release 80-150 ms).

Movement makes a mix feel alive. `automate_curve` draws one in a call: a filter `cutoffHz` sweep (`exponential`, 200 to 8000 Hz) over the bar before a chorus, a `sine` on `pan` for a slow auto-pan, a `volume` or `expression` fade, a delay `mix` raised on the last note of a phrase (a "throw"), a width `amount` that opens up in the chorus.

## Checking the mix

Run `mix_snapshot` on the last few bars after a big change and on the whole song before you finish. Fix `high` overlaps first, using the suggestion it gives (they name the tool), then run it again. Two parts with the same height and pan are fighting even if the notes differ. Fill an empty band only when the song needs it. Before delivering, run it once with `mode: "rendered"` to check real levels and true peak, and export with `loudness_lufs` when the user names a target (about -16 LUFS suits game music).

## Patterns and markers

For a groove, ostinato or drum beat that repeats, write it once, `save_pattern` it (from the track's bars), then `place_pattern` with `repeat`. To change every repeat, save the pattern again. To vary one repeat, `remove_placements` it with `keep_notes=true` and edit those notes. Use `set_markers` for cues the game cares about ("boss enters", "loop point").

## Generating parts from the chord chart

With a chord chart in place (write one, or `suggest_progression` then `set_arrangement` with its `mergedHarmony`), sketch the accompaniment with `voice_chords` (pads, strings, organ), `arpeggiate` (harp, music box, synth plucks) and `generate_bassline`, each on its own track. These are a starting point: then shape them with the editing tools and write the melody yourself. Use a different `seed` for a different take; keep `high` at or below 84.

## Checking notes against the chords

After writing a section, run `check_against_chords`. Fix every `high` item: change the note, or `snap_to_scale` with `target="chord"` and `min_duration_ticks=480` so held notes move and quick passing tones stay. A `medium` non-chord tone that resolves by step is usually a good appoggiatura; keep it. Accompaniment parts should have a `chordToneShare` near 1.0; a melody around 0.6-0.85 is normal.
