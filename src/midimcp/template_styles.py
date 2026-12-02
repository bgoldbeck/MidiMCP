"""Style template families: "Old Realm" and retro game eras.

* ``old-realm-*``: in the spirit of late-1990s online fantasy RPG soundtracks
  (General MIDI, renaissance/medieval colour, modal harmony, long gentle loops).
* ``retro-*``: classic console and home-computer game eras (8-bit chip channels,
  16-bit JRPG and action soundtracks, early PC FM-synth adventures).

Like every template these describe *genre traits* only (ensemble, registers,
tempo, form, chord plans, playing patterns). They contain no melodies and must
not be used to recreate music from any specific game: the agent writes
original material.
"""

from __future__ import annotations

from typing import Final

from midimcp.templates import Layer, SectionPlan, Template, _part

_ORIGINAL = "Don't copy or paraphrase melodies from existing games"


def _play(track_id: str, note: str = "") -> Layer:
    return Layer(track_id, "play", 1, note)


def _rest(track_id: str, note: str = "") -> Layer:
    return Layer(track_id, "rest", 1, note)


def _enter(track_id: str, bar: int, note: str = "") -> Layer:
    return Layer(track_id, "enter", bar, note)


def _exit(track_id: str, bar: int, note: str = "") -> Layer:
    return Layer(track_id, "exit", bar, note)


OLD_REALM: Final[tuple[Template, ...]] = (
    Template(
        id="old-realm-title",
        name="Old Realm: Title / Login",
        summary="Stately opening theme for a login or title screen: horn call, "
        "flowing harp, warm strings, a flute line rising over it.",
        mood="noble, wistful, the promise of a large world",
        setting="title screen, character login, the first view of the realm",
        tempo_range=(64, 84),
        default_tempo=72,
        meter=(4, 4),
        mode="aeolian",
        default_tonic="D",
        alternative_modes=("dorian", "ionian"),
        parts=(
            _part(
                "melody",
                "flute",
                "Wooden Flute",
                "retro.wooden_flute",
                -3,
                0.15,
                1,
                "Long, singing phrases (half and whole notes with dotted-quarter pickups); "
                "enters in A, climbs to its highest note in B.",
                low=62,
                high=84,
            ),
            _part(
                "countermelody",
                "horn",
                "French Horn",
                "retro.french_horn",
                -6,
                -0.2,
                2,
                "Opens the piece with a 2-bar call built on the 1st and 5th of the key; "
                "later answers the flute at phrase ends.",
                low=48,
                high=72,
            ),
            _part(
                "accompaniment",
                "harp",
                "Harp",
                "retro.harp",
                -8,
                -0.3,
                3,
                "Rising eighth-note arpeggios across two octaves, one pattern per chord.",
                low=43,
                high=79,
            ),
            _part(
                "pad",
                "strings",
                "Warm Strings",
                "retro.warm_strings",
                -11,
                0.25,
                4,
                "Whole-note chords; crescendo across B.",
                low=45,
                high=76,
            ),
            _part(
                "bass",
                "bass",
                "Contrabass",
                "retro.contrabass",
                -10,
                0.0,
                1,
                "Roots in whole notes; step down by scale degrees between chords.",
                low=28,
                high=50,
            ),
            _part(
                "percussion",
                "timpani",
                "Timpani",
                "retro.timpani",
                -12,
                0.0,
                1,
                "A soft roll into each section and a single stroke on its first downbeat.",
                low=40,
                high=55,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("i", "bVI", "bVII", "i"),
                "Horn call over harp; the floor arrives under it.",
                layers=(
                    _rest("flute"),
                    _enter("strings", 2, "fade in under the horn's second phrase"),
                    _enter("bass", 3, "long tonic, the floor arrives"),
                    _enter("timpani", 4, "soft roll into A"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("i", "bVI", "bIII", "bVII", "i", "iv", "bVI", "V"),
                "The flute presents the main theme; the horn starts answering halfway.",
                layers=(
                    _enter("horn", 4, "answer the flute's first phrase end, then keep trading"),
                    _rest("timpani"),
                ),
            ),
            SectionPlan(
                "B",
                6,
                ("bVI", "bVII", "bIII", "bVI", "iv", "V"),
                "Lift: flute at its highest, horn answers, strings swell; a 6-bar phrase.",
                layers=(
                    _play("strings", "crescendo across the section"),
                    _enter("timpani", 6, "roll into the interlude"),
                ),
            ),
            SectionPlan(
                "Interlude",
                4,
                ("bVI", "bVII"),
                "No flute: the horn carries a fragment of the theme over long chords.",
                chord_bars=2,
                layers=(
                    _rest("flute"),
                    _play("horn", "a fragment of the theme, not a new tune"),
                    _play("harp", "slower arpeggio, quarter notes"),
                    _rest("timpani"),
                ),
            ),
            SectionPlan(
                "A'",
                8,
                ("i", "bVI", "bIII", "bVII", "iv", "bVI", "V", "V"),
                "Theme returns fuller; it thins at the end so the intro can follow.",
                layers=(
                    _play("horn", "harmony a sixth below the flute in bars 5-7"),
                    _exit("flute", 8, "finish the theme in bar 7; the last bar is harp and horn"),
                    _enter("timpani", 7, "one stroke, then a soft roll back to the intro"),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Broad and memorable: a 2-bar motif in long values, developed by sequence. "
        "One expressive leap (a 6th) per phrase, resolved stepwise.",
        accompaniment="Harp arpeggios carry the motion; strings and bass stay sustained.",
        dos=(
            "Let the horn call and the flute theme share a rhythm",
            "Use the major V before returning to i",
            "Keep the intro under 20 seconds",
        ),
        donts=("No busy runs", "No percussion beyond timpani", _ORIGINAL),
        patterns={
            "harp 4/4 arpeggio (ticks)": "Every 480: root, 5th, octave, 10th, 12th, 10th, octave, "
            "5th. Use 600-tick lengths within a chord and shorten the last note before changes."
        },
        expression="Give the horn an audible swell and taper on its opening call. On flute, use "
        "humanize_notes (legato 0.95, breath_ticks 200, timing_ticks 12) then shape_expression "
        "(base 90, peak 116, swell 12, vibrato_depth 30, vibrato_delay_ticks 360). If using "
        "sampled flute, start with release_seconds 0.45 and shorten it if the breath gaps "
        "blur. Ride string expression from 50 to 104 across the intro. Roll the harp from "
        "a slightly firmer bass note into lighter upper notes. Let same-chord notes overlap. "
        "If the harp patch benefits from CC64 sustain, use it for one chord and lift before "
        "the next harmony. Keep pedal up on horn, flute and bass.",
    ),
    Template(
        id="old-realm-town",
        name="Old Realm: Town / City",
        summary="Bustling renaissance-dance town theme: recorder tune, plucked lute, "
        "harpsichord answers, cello bass in a lilting 3/4.",
        mood="busy, friendly, mercantile",
        setting="market square, crafters' street, a city gate by day",
        tempo_range=(96, 120),
        default_tempo=108,
        meter=(3, 4),
        mode="mixolydian",
        default_tonic="G",
        alternative_modes=("ionian", "dorian"),
        parts=(
            _part(
                "melody",
                "recorder",
                "Recorder",
                "retro.recorder",
                -4,
                0.15,
                1,
                "Dance tune: quarter + two eighths figures, dotted rhythms on beat 1; "
                "4-bar phrases in question/answer pairs.",
                low=72,
                high=84,
            ),
            _part(
                "countermelody",
                "harpsichord",
                "Harpsichord",
                "retro.harpsichord",
                -9,
                -0.25,
                2,
                "Answers the recorder in the gaps with short scale runs in thirds.",
                low=55,
                high=84,
            ),
            _part(
                "accompaniment",
                "lute",
                "Lute",
                "retro.lute",
                -7,
                -0.1,
                3,
                "Strum on 1, broken chord on 2 and 3; keep below the recorder.",
                low=45,
                high=69,
            ),
            _part(
                "bass",
                "bass",
                "Cello",
                "retro.cello",
                -9,
                0.1,
                1,
                "Root on beat 1 (half note), 5th on beat 3.",
                low=36,
                high=57,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                2,
                ("I", "bVII"),
                "Lute and bass set the dance step alone.",
                layers=(_rest("recorder"), _rest("harpsichord")),
            ),
            SectionPlan(
                "A",
                8,
                ("I", "bVII", "I", "V", "I", "bVII", "IV", "I"),
                "Main dance tune; the harpsichord joins on the second phrase.",
                layers=(_enter("harpsichord", 5, "answer in the recorder's gaps"),),
            ),
            SectionPlan(
                "A'",
                8,
                ("I", "bVII", "I", "V", "IV", "bVII", "V", "I"),
                "Tune repeated with harpsichord answers at every phrase end.",
                layers=(_play("harpsichord", "answers at every phrase end, short runs in thirds"),),
            ),
            SectionPlan(
                "B",
                6,
                ("IV", "I", "bVII", "I", "ii", "V"),
                "Contrasting 6-bar strain: the harpsichord leads, then hands the tune back.",
                layers=(
                    _play("harpsichord", "leads bars 1-2 with its own tune, then answers"),
                    _enter("recorder", 3, "back in on a pickup, lower and stepwise"),
                    _play("lute", "lighter: broken chords only"),
                ),
            ),
            SectionPlan(
                "A''",
                8,
                ("I", "bVII", "I", "V", "I", "bVII", "IV", "V"),
                "Return; the last bar thins to lead back into the intro.",
                layers=(
                    _play("harpsichord", "a third below the recorder in bars 1-4, then answers"),
                    _exit("recorder", 8, "end the tune in bar 7; harpsichord leads the turnaround"),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Folk-dance character with the flattened 7th of mixolydian; repeated rhythmic "
        "cells make it catchy, the pitches vary.",
        accompaniment="Light and dry; the lute keeps the 3/4 lilt, the cello marks the bar.",
        dos=(
            "Accent beat 1 of every bar",
            "Use the bVII chord for the old-world colour",
            "Leave a 1-beat gap at phrase ends for the harpsichord",
        ),
        donts=("No drums", "No sustained pads", _ORIGINAL),
        patterns={
            "lute 3/4 (ticks)": "0: chord (root+5th+octave) 400 long; 960: 3rd 400; 1920: 5th 400"
        },
        expression="On recorder, use humanize_notes (legato 0.7, timing_ticks 10, "
        "breath_ticks 120) then shape_expression (swell 6, vibrato_depth 15). Let the first beat "
        "land, ease the second, and lift the third into the pickup. Stagger lute strum attacks "
        "by 10-20 ticks at 960 PPQ. Vary harpsichord lengths and leave space between answers. "
        "Keep CC64 up on the lute, harpsichord and recorder so the dance stays clear. If a "
        "piano is substituted, reserve a short pedal for the cadential chord and lift before "
        "the next downbeat.",
    ),
    Template(
        id="old-realm-forest",
        name="Old Realm: Deep Forest",
        summary="Hushed, mysterious woodland: flute and oboe trade phrases over a rippling "
        "harp and a soft pad.",
        mood="mysterious, green, gently alive",
        setting="old forest paths, moss and ruins, travelling between towns",
        tempo_range=(66, 84),
        default_tempo=74,
        meter=(6, 8),
        mode="dorian",
        default_tonic="E",
        alternative_modes=("aeolian", "mixolydian"),
        parts=(
            _part(
                "melody",
                "flute",
                "Wooden Flute",
                "retro.wooden_flute",
                -3,
                0.2,
                1,
                "Floating phrases with long held notes and turns; uses the raised 6th of dorian.",
                low=64,
                high=84,
            ),
            _part(
                "countermelody",
                "oboe",
                "Oboe",
                "retro.oboe",
                -7,
                -0.25,
                1,
                "Answers the flute low from the second phrase of A, leads the start of B and plays "
                "a countermelody under A'; rests in the intro and the clearing.",
                low=60,
                high=81,
            ),
            _part(
                "accompaniment",
                "harp",
                "Harp",
                "retro.harp",
                -9,
                -0.1,
                3,
                "Rippling 6/8 arpeggios (6 eighths per bar), sometimes skipping a note.",
                low=40,
                high=76,
            ),
            _part(
                "pad",
                "pad",
                "Warm Pad",
                "retro.warm_pad",
                -15,
                0.0,
                3,
                "Two-bar chords, very soft.",
                low=40,
                high=72,
            ),
            _part(
                "bass",
                "bass",
                "Contrabass",
                "retro.contrabass",
                -12,
                0.0,
                1,
                "Root on beat 1 of every other bar; let it ring.",
                low=28,
                high=48,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("i", "IV"),
                "Harp and bass alone; the pad fades in. No melody yet.",
                chord_bars=2,
                layers=(
                    _rest("flute"),
                    _rest("oboe"),
                    _enter("pad", 3, "fade in from silence"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("i", "IV", "i", "bVII", "i", "IV", "bIII", "bVII"),
                "Flute theme; the oboe joins for the second phrase.",
                layers=(_enter("oboe", 5, "answer the flute's phrase ends, low and soft"),),
            ),
            SectionPlan(
                "B",
                6,
                ("bVI", "bVII", "i", "IV", "v", "IV"),
                "The oboe leads two bars, then the flute takes over; 6-bar phrase.",
                layers=(
                    _play("oboe", "leads bars 1-2 with its own idea, then answers"),
                    _enter("flute", 3, "take over on a pickup"),
                ),
            ),
            SectionPlan(
                "Clearing",
                4,
                ("bIII", "IV", "bVII", "bVII"),
                "No melody: an open harp passage over the pad, room to breathe.",
                layers=(
                    _rest("flute"),
                    _rest("oboe"),
                    _play("harp", "more open arpeggio, skip notes, let it ring"),
                ),
            ),
            SectionPlan(
                "A'",
                8,
                ("i", "IV", "i", "bVII", "bIII", "IV", "bVII", "bVII"),
                "Theme returns with the oboe under it; thins out to loop into the intro.",
                layers=(
                    _play("oboe", "countermelody under the whole return, a third or sixth below"),
                    _exit("flute", 8, "finish the theme in bar 7; harp leads back"),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Unhurried, with ornaments (mordents, a short trill before cadences). The "
        "major IV chord gives the dorian forest colour.",
        accompaniment="Harp never stops; pad and bass are barely there.",
        dos=("Leave long rests in the flute", "Use grace notes on held notes"),
        donts=("No percussion", "No loud dynamics", _ORIGINAL),
        expression="For flute and oboe, use humanize_notes (legato 0.94, breath_ticks 240, "
        "timing_ticks 14) then shape_expression (base 85, peak 109, swell 14, vibrato_depth 28). "
        "Let the oboe answer more softly after a rest. Try release_seconds 0.55 on sampled "
        "flute and listen for a clean breath before each answer. Let the harp decay within "
        "each harmony. "
        "Try a short CC64 sustain pulse on the occasional resolving harp chord if its patch "
        "responds, lifting before harmony changes. Ease the pad down where the winds speak. "
        "Keep pedal up on winds, pad and bass.",
    ),
    Template(
        id="old-realm-sailing",
        name="Old Realm: Open Sea",
        summary="Rolling sailing theme: oboe melody over pizzicato and harp swells, "
        "strings like wind in the sails.",
        mood="free, adventurous, rocking",
        setting="sailing between islands, a harbour departure",
        tempo_range=(84, 104),
        default_tempo=92,
        meter=(6, 8),
        mode="mixolydian",
        default_tonic="D",
        alternative_modes=("ionian", "dorian"),
        parts=(
            _part(
                "melody",
                "oboe",
                "Oboe",
                "retro.oboe",
                -4,
                0.15,
                1,
                "Sea-shanty swing: dotted-quarter + eighth figures, phrases that rise "
                "and fall like waves.",
                low=62,
                high=84,
            ),
            _part(
                "accompaniment",
                "pizz",
                "Pizzicato Strings",
                "retro.pizzicato",
                -9,
                -0.2,
                3,
                "Rocking bass-chord-chord pattern on the two dotted-quarter beats.",
                low=43,
                high=72,
            ),
            _part(
                "countermelody",
                "harp",
                "Harp",
                "retro.harp",
                -10,
                0.3,
                2,
                "Upward glissando-like runs at section starts, otherwise sparse chords.",
                low=48,
                high=84,
            ),
            _part(
                "pad",
                "strings",
                "Strings",
                "retro.strings",
                -12,
                0.0,
                4,
                "Swelling 2-bar chords: soft, grow, fade.",
                low=45,
                high=76,
            ),
            _part(
                "bass",
                "bass",
                "Cello",
                "retro.cello",
                -10,
                -0.1,
                1,
                "Root then 5th, one per dotted-quarter beat.",
                low=36,
                high=55,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("I", "bVII"),
                "Pizzicato and bass rock the boat; strings swell in, a harp run casts off.",
                chord_bars=2,
                layers=(
                    _rest("oboe"),
                    _enter("strings", 3, "swell in"),
                    _enter("harp", 4, "one rising run into A"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("I", "bVII", "IV", "I", "I", "bVII", "IV", "V"),
                "Setting sail: the oboe shanty.",
                layers=(_play("harp", "sparse chords on downbeats only"),),
            ),
            SectionPlan(
                "B",
                8,
                ("IV", "I", "bVII", "IV", "ii", "IV", "bVII", "V"),
                "Open water: higher; the harp answers each oboe phrase.",
                layers=(_play("harp", "answer the oboe at phrase ends"),),
            ),
            SectionPlan(
                "Calm",
                4,
                ("IV", "I"),
                "The oboe rests; the harp sings a short tune of its own over slow chords.",
                chord_bars=2,
                layers=(
                    _rest("oboe"),
                    _play("harp", "lead a short tune of its own"),
                    _play("strings", "hold and fade"),
                ),
            ),
            SectionPlan(
                "A'",
                6,
                ("I", "bVII", "IV", "I", "bVII", "V"),
                "Shortened return; the oboe ends early so the loop restarts on the bed.",
                layers=(_exit("oboe", 6, "finish the tune in bar 5"),),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Simple, singable, shanty-like; repeat the rhythm, vary the contour.",
        accompaniment="Pizzicato rocks steadily; strings provide the swell.",
        dos=("Give each 2-bar wave a crescendo and decrescendo",),
        donts=("No drums", _ORIGINAL),
        expression="On oboe, use humanize_notes (legato 0.90, timing_ticks 14, breath_ticks 160) "
        "and shape_expression (swell 14, vibrato_depth 28). Shape each two-bar swell on strings "
        "with set_automation on expression (60 to 108 to 60, interpolate). Lean on the first "
        "dotted beat in the bass and make the second lighter. Keep pizzicato short, with "
        "small velocity changes on its inner notes. Let harp rolls decay between entries. If "
        "adding CC64 to a responsive harp patch, use it on a section-opening roll and lift "
        "before the next chord. Keep pedal up on oboe, bowed strings and cello.",
        mix="Production (audio renders; MIDI export keeps only the sends). One shared "
        "sea-air hall: set_bus 'hall' with a reverb (decay about 2.6 s, damping 0.55, "
        "predelay 25 ms, mix 1.0) and send to it with set_track_routing: strings -6 dB, "
        "harp -8, oboe -12, pizzicato -14; keep the cello dry so the low end stays clear. "
        "Harp: a ping-pong delay of one dotted-quarter beat (beats 1.5, feedback 0.25, mix "
        "0.2) so its runs spray across the stereo like sea spray. Strings: a low-pass filter "
        "whose cutoff opens with the swells: automate_curve exponential from about 700 Hz to "
        "9000 Hz over bars 3-4 as they swell in, close to about 1800 Hz through Calm, and "
        "open again into A'. Pizzicato: chorus_send about 30 for a gentle rocking shimmer. "
        "Oboe: eq low cut about 220 Hz so it does not crowd the cello. Add markers for game "
        "cues at A (set-sail), B (open-water), Calm (calm) and A' (loop-restart). Then run "
        "mix_snapshot on the whole song, fix high overlaps first, and before finishing run "
        "it with mode rendered; export WAV/MP3 with loudness_lufs -16. If the MIDI file will "
        "be used in a game, use reverb_send about 50 on strings and harp instead of the bus. "
        "Sound effect clips only if asked (a looping theme repeats them every pass).",
    ),
    Template(
        id="old-realm-dungeon",
        name="Old Realm: Dungeon Depths",
        summary="Dark, sparse dungeon ambience: low drones, a lonely English horn, distant bells.",
        mood="oppressive, cold, watchful",
        setting="caves, catacombs, a lich's halls",
        tempo_range=(50, 70),
        default_tempo=58,
        meter=(4, 4),
        mode="phrygian",
        default_tonic="E",
        alternative_modes=("aeolian", "locrian"),
        parts=(
            _part(
                "melody",
                "eh",
                "English Horn",
                "retro.english_horn",
                -5,
                0.2,
                1,
                "Few notes, long silences; lean on the b2 half step above the tonic.",
                low=52,
                high=76,
            ),
            _part(
                "pad",
                "choir",
                "Voice Oohs",
                "retro.voice_oohs",
                -13,
                0.0,
                3,
                "Drone on tonic + 5th; shift by a half step in B.",
                low=48,
                high=69,
            ),
            _part(
                "accompaniment",
                "tremolo",
                "Tremolo Strings",
                "retro.tremolo_strings",
                -15,
                -0.3,
                2,
                "Very soft trembling clusters that fade in and out every 2 bars.",
                low=40,
                high=64,
            ),
            _part(
                "countermelody",
                "bells",
                "Tubular Bells",
                "retro.tubular_bells",
                -14,
                0.4,
                1,
                "A single distant toll, only where the section layers ask for one.",
                low=60,
                high=72,
            ),
            _part(
                "bass",
                "bass",
                "Contrabass",
                "retro.contrabass",
                -9,
                0.0,
                1,
                "Low tonic pedal in whole notes.",
                low=28,
                high=43,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("i",),
                "Low pedal and a distant toll; the choir breathes in.",
                chord_bars=4,
                layers=(
                    _rest("eh"),
                    _rest("tremolo"),
                    _enter("choir", 3, "drone fades in"),
                    _play("bells", "one toll on bar 1"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("i", "bII", "biii", "bII"),
                "Drone + horn; the trembling strings creep in.",
                chord_bars=2,
                layers=(_enter("tremolo", 5, "fade in, barely audible"),),
            ),
            SectionPlan(
                "B",
                6,
                ("iv", "bII", "iv", "v°", "bII", "bII"),
                "Darker: the drone shifts a half step, the horn sits lower.",
                layers=(
                    _play("eh", "lower, longer silences"),
                    _play("choir", "shift by a half step"),
                    _rest("bells"),
                ),
            ),
            SectionPlan(
                "Silence",
                4,
                ("bII", "i"),
                "Almost nothing: pedal, choir and one toll lead back to the start.",
                chord_bars=2,
                layers=(
                    _rest("eh"),
                    _exit("tremolo", 3, "fade away"),
                    _enter("bells", 3, "a single toll"),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Fragmentary: 2-4 note cells separated by rests; never resolve too sweetly.",
        accompaniment="Drones, not chords; movement comes from fades and the bells.",
        dos=("Keep velocities 35-70", "Leave silence"),
        donts=("No tune you could whistle", "No fast notes", _ORIGINAL),
        expression="On English horn, use humanize_notes (timing_ticks 16, phrase_dynamics 8, "
        "breath_ticks 240), then shape_expression (base 70, peak 100, swell 18, vibrato_depth "
        "15). Taper individual calls into silence. Alternate choir and tremolo swells using "
        "expression from 35 to 84 over two bars, fading one as the other enters. Vary toll "
        "velocity gently and leave enough room for each bell's decay. Keep CC64 up throughout. "
        "Shape the contrabass drone with note length and a quiet release before a pitch change.",
    ),
    Template(
        id="old-realm-battle",
        name="Old Realm: Battle",
        summary="Urgent combat loop: driving low strings, war drums, brass calls.",
        mood="urgent, dangerous, heroic under pressure",
        setting="combat in the wilds or a city under attack",
        tempo_range=(126, 152),
        default_tempo=138,
        meter=(4, 4),
        mode="aeolian",
        default_tonic="A",
        alternative_modes=("phrygian", "dorian"),
        parts=(
            _part(
                "melody",
                "brass",
                "Brass Section",
                "retro.brass_section",
                -5,
                0.1,
                2,
                "Short heroic calls (dotted rhythms) answered by rests; doubled in 5ths at peaks.",
                low=55,
                high=79,
            ),
            _part(
                "accompaniment",
                "ostinato",
                "Strings",
                "retro.strings",
                -8,
                -0.2,
                2,
                "Relentless eighth-note ostinato on root/5th; accents on 1 and the and of 2.",
                low=45,
                high=69,
            ),
            _part(
                "percussion",
                "drums",
                "Taiko",
                "retro.taiko",
                -7,
                0.0,
                2,
                "War-drum pattern: 1, the and of 2, 3, 4 — two pitches (low/high).",
                low=41,
                high=55,
            ),
            _part(
                "countermelody",
                "horns",
                "French Horn",
                "retro.french_horn",
                -9,
                -0.1,
                2,
                "Sustained counter-line from B on, moving by half steps; rests in A.",
                low=45,
                high=70,
            ),
            _part(
                "bass",
                "bass",
                "Contrabass",
                "retro.contrabass",
                -9,
                0.0,
                1,
                "Eighths doubling the ostinato root an octave lower.",
                low=28,
                high=48,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                2,
                ("i",),
                "The ostinato starts alone; bass and drums crash in.",
                chord_bars=2,
                layers=(
                    _rest("brass"),
                    _rest("horns"),
                    _enter("bass", 2, "doubles the ostinato"),
                    _enter("drums", 2, "fill into A"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("i", "i", "bVI", "bVII", "i", "i", "iv", "V"),
                "Calls.",
                layers=(_rest("horns"),),
            ),
            SectionPlan(
                "B",
                8,
                ("bVI", "bVII", "i", "i", "bVI", "bVII", "V", "V"),
                "Climb: the horns enter with a sustained counter-line.",
                layers=(
                    _play("horns", "counter-line moving by half steps"),
                    _play("brass", "doubled in 5ths at the peak"),
                ),
            ),
            SectionPlan(
                "Break",
                4,
                ("bVI", "bVII"),
                "Drum break: brass silent, horns hold, the ostinato drives.",
                chord_bars=2,
                layers=(
                    _rest("brass"),
                    _play("horns", "long held notes"),
                    _play("drums", "full pattern with fills"),
                ),
            ),
            SectionPlan(
                "A'",
                6,
                ("i", "i", "bVI", "bVII", "iv", "V"),
                "Shortened return of the calls; the horns rejoin for the turnaround.",
                layers=(_enter("horns", 5, "rise into the loop"),),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Rhythm first: 1-bar calls built from a repeated note and a leap of a 4th or 5th.",
        accompaniment="The ostinato never stops; drums and bass lock to it.",
        dos=("Crescendo through B", "Use the major V for tension"),
        donts=("No lyrical legato lines", _ORIGINAL),
        expression="Use detached brass calls (humanize_notes legato 0.7, timing_ticks 6, "
        "keep_downbeats). Accent the first call and weaken the answer. Keep drums and the "
        "string ostinato on the same pulse, with timing_ticks 4 and velocity_variation 6. "
        "Keep CC64 up so attacks and rests remain sharp. On the long horn response in B, use "
        "shape_expression (base 85, peak 116, vibrato_depth 20) and taper before the loop. "
        "Pull back the ostinato under the horn peak to make space without raising the whole mix.",
    ),
    Template(
        id="old-realm-castle",
        name="Old Realm: Castle Hall",
        summary="Regal court music: horn melody, harpsichord continuo, strings, "
        "a measured processional 3/4.",
        mood="regal, ceremonial, proud",
        setting="throne room, castle courtyard, the royal court",
        tempo_range=(76, 96),
        default_tempo=84,
        meter=(3, 4),
        mode="ionian",
        default_tonic="D",
        alternative_modes=("mixolydian", "lydian"),
        parts=(
            _part(
                "melody",
                "horn",
                "French Horn",
                "retro.french_horn",
                -4,
                0.1,
                1,
                "Noble melody in half and quarter notes; dotted figures at cadences.",
                low=53,
                high=77,
            ),
            _part(
                "accompaniment",
                "harpsichord",
                "Harpsichord",
                "retro.harpsichord",
                -8,
                -0.25,
                3,
                "Continuo: chords on beats 1 and 3, passing notes in the bass line.",
                low=41,
                high=72,
            ),
            _part(
                "pad",
                "strings",
                "Strings",
                "retro.strings",
                -11,
                0.25,
                4,
                "Sustained harmony; doubles the melody in thirds in A'.",
                low=48,
                high=79,
            ),
            _part(
                "bass",
                "bass",
                "Cello",
                "retro.cello",
                -9,
                0.0,
                1,
                "Walking quarter notes between chord roots.",
                low=36,
                high=57,
            ),
        ),
        form=(
            SectionPlan(
                "A",
                8,
                ("I", "V", "vi", "IV", "I", "ii", "V", "I"),
                "Processional: horn over continuo; strings join on the second phrase.",
                layers=(_enter("strings", 5, "sustained harmony"),),
            ),
            SectionPlan(
                "B",
                6,
                ("vi", "iii", "IV", "I", "ii", "V"),
                "Court dance: the harpsichord leads, the horn answers from bar 3.",
                layers=(
                    _play("harpsichord", "leads bars 1-2 with a dance figure"),
                    _enter("horn", 3, "answer the harpsichord"),
                ),
            ),
            SectionPlan(
                "Interlude",
                4,
                ("IV", "I", "ii", "V"),
                "No horn: the strings carry a fragment of the processional.",
                layers=(
                    _rest("horn"),
                    _play("strings", "carry a fragment of the processional"),
                ),
            ),
            SectionPlan(
                "A'",
                8,
                ("I", "V", "vi", "IV", "ii", "V", "I", "V"),
                "Grand return; end on V to loop.",
                layers=(_play("strings", "double the horn a third below"),),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Dignified, stepwise with occasional 4ths; clear 4-bar cadences.",
        accompaniment="Baroque-flavoured continuo; avoid rock-like repeated chords.",
        dos=("End phrases with V-I cadences", "Use suspensions (4-3) in the strings"),
        donts=("No percussion", _ORIGINAL),
        expression="On horn, use humanize_notes (legato 0.9, timing_ticks 10, breath_ticks 180) "
        "then shape_expression (base 90, peak 113, vibrato_depth 20). Taper the fourth bar of each "
        "call. Roll the harpsichord chords lightly and shorten their notes at cadences. Give "
        "string suspensions a slight swell, then ease the resolution. Keep CC64 up on horn, "
        "strings and continuo. If using piano for continuo, pedal the last chord of a phrase "
        "and lift before the walking bass moves.",
    ),
    Template(
        id="old-realm-shrine",
        name="Old Realm: Shrine / Magic",
        summary="Ethereal shrine or moongate magic: ocarina melody, celesta sparkles, "
        "choir pad, harp, in bright lydian.",
        mood="sacred, magical, weightless",
        setting="a shrine of virtue, a magic portal, a mage's tower",
        tempo_range=(58, 76),
        default_tempo=66,
        meter=(4, 4),
        mode="lydian",
        default_tonic="F",
        alternative_modes=("ionian", "mixolydian"),
        parts=(
            _part(
                "melody",
                "ocarina",
                "Ocarina",
                "retro.ocarina",
                -4,
                0.1,
                1,
                "Slow, pure phrases; feature the raised 4th of lydian on long notes.",
                low=62,
                high=84,
            ),
            _part(
                "countermelody",
                "celesta",
                "Celesta",
                "retro.celesta",
                -11,
                0.35,
                2,
                "Sparkling high arpeggios once per 2 bars.",
                low=72,
                high=84,
            ),
            _part(
                "accompaniment",
                "harp",
                "Harp",
                "retro.harp",
                -10,
                -0.3,
                3,
                "Slow rolled chords on beat 1, a second roll on beat 3 in B.",
                low=41,
                high=79,
            ),
            _part(
                "pad",
                "choir",
                "Choir",
                "retro.choir",
                -13,
                0.0,
                4,
                "Whole-note chords, open voicing.",
                low=48,
                high=76,
            ),
            _part(
                "bass",
                "bass",
                "Cello",
                "retro.cello",
                -13,
                0.0,
                1,
                "Root in whole notes, sometimes silent.",
                low=36,
                high=53,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                2,
                ("I", "II"),
                "Harp rolls alone; the choir breathes in.",
                layers=(
                    _rest("ocarina"),
                    _rest("celesta"),
                    _rest("bass"),
                    _enter("choir", 2, "open voicing, very soft"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("I", "II", "I", "II", "IV", "II", "vii°", "I"),
                "Floating ocarina phrases; the bass arrives under the first long note.",
                layers=(
                    _rest("celesta"),
                    _enter("bass", 3, "root under the first long ocarina note"),
                ),
            ),
            SectionPlan(
                "B",
                6,
                ("vi", "II", "iii", "II", "IV", "V"),
                "Brighter: celesta sparkles, harp rolls twice per bar.",
                layers=(
                    _play("celesta", "a sparkle once per 2 bars"),
                    _play("harp", "second roll on beat 3"),
                ),
            ),
            SectionPlan(
                "A'",
                6,
                ("I", "II", "IV", "II", "vii°", "V"),
                "Short return; the sparkle and then the melody fall away.",
                layers=(
                    _exit("celesta", 5, "last sparkle in bar 4"),
                    _exit("ocarina", 6, "finish in bar 5; V leads home"),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Few notes, long values; the II major chord is the lydian magic colour.",
        accompaniment="Everything rolled or sustained; no rhythmic drive.",
        dos=("Keep velocities 50-85", "Let notes ring"),
        donts=("No percussion", "No minor-key turns", _ORIGINAL),
        expression="On ocarina, use humanize_notes (legato 0.95, breath_ticks 240) and "
        "shape_expression (base 85, peak 110, swell 16, vibrato_depth 22, "
        "vibrato_delay_ticks 360). Give the choir a slow rise and fall under each held note. "
        "Lower it where celesta answers. Let "
        "celesta and harp ring into rests. For a responsive celesta patch, use CC64 down (127) "
        "just for the isolated sparkle, then up (0) before the next harmony and the loop seam. "
        "Keep pedal up on ocarina, choir and bass to retain separate releases.",
    ),
    Template(
        id="old-realm-wilderness",
        name="Old Realm: Wilderness Road",
        summary="Lonely travelling music: solo recorder over a lute drone, strings at a "
        "distance, open fifths.",
        mood="lonely, wide, reflective",
        setting="plains and hills between settlements, a long road",
        tempo_range=(70, 90),
        default_tempo=80,
        meter=(4, 4),
        mode="aeolian",
        default_tonic="A",
        alternative_modes=("dorian",),
        parts=(
            _part(
                "melody",
                "recorder",
                "Recorder",
                "retro.recorder",
                -4,
                0.1,
                1,
                "Folk-song phrases of 2 bars with a long final note; mostly stepwise.",
                low=72,
                high=84,
            ),
            _part(
                "accompaniment",
                "lute",
                "Lute",
                "retro.lute",
                -8,
                -0.2,
                2,
                "Drone in open 5ths (root + 5th) on beats 1 and 3; changes rarely.",
                low=40,
                high=64,
            ),
            _part(
                "pad",
                "strings",
                "Warm Strings",
                "retro.warm_strings",
                -15,
                0.3,
                3,
                "Rest in A; soft open chords in B and at camp; fade out halfway through A'.",
                low=45,
                high=72,
            ),
            _part(
                "bass",
                "bass",
                "Cello",
                "retro.cello",
                -12,
                -0.1,
                1,
                "Tonic pedal; moves only at section changes.",
                low=36,
                high=52,
            ),
        ),
        form=(
            SectionPlan(
                "A",
                8,
                ("i", "i", "bVII", "i", "i", "bVI", "bVII", "i"),
                "Alone: recorder over the lute drone; the bass arrives halfway.",
                layers=(
                    _rest("strings"),
                    _enter("bass", 5, "tonic pedal arrives"),
                ),
            ),
            SectionPlan(
                "B",
                8,
                ("bVI", "bVII", "i", "v", "bVI", "bIII", "bVII", "bVII"),
                "Wider: soft open string chords enter.",
                layers=(_play("strings", "soft open chords"),),
            ),
            SectionPlan(
                "Camp",
                4,
                ("i", "bVII"),
                "Resting by the fire: no recorder, slow single lute strums.",
                chord_bars=2,
                layers=(
                    _rest("recorder"),
                    _play("lute", "slow single strums"),
                    _play("strings", "hold, then fade"),
                ),
            ),
            SectionPlan(
                "A'",
                8,
                ("i", "i", "bVII", "i", "bVI", "bVII", "v", "i"),
                "Back on the road; the strings fall away again.",
                layers=(_exit("strings", 5, "fade out"),),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Plain folk melody; the natural minor v (not V) keeps it old and open.",
        accompaniment="Drone first, chords only in B.",
        dos=("Use open 5ths", "End phrases on long notes"),
        donts=("No percussion", "No thick chords", _ORIGINAL),
        expression="On recorder, use humanize_notes (legato 0.93, timing_ticks 14, "
        "breath_ticks 200) and shape_expression (base 88, peak 110, vibrato_depth 24). Let the "
        "last note of each call fade before the next breath. Make the first pluck firmer, then "
        "let the lighter answer decay. Leave pedal up while the drone repeats. Bring strings "
        "in slowly with CC11 in B and fade out early enough to expose the lone recorder again. "
        "Hold the cello pedal tone with an actual note and taper its end before a chord change.",
    ),
    Template(
        id="old-realm-glade",
        name="Old Realm: Woodland Glade",
        summary="Gentle wandering theme for open woodland: an ocarina tune over a harp ostinato "
        "that never stops, a second ocarina joining in thirds, a melody-free clearing and a "
        "late guitar colour.",
        mood="calm, curious, sunlit and a little lonely",
        setting="forest paths, glades and meadows between towns; long stretches of walking",
        tempo_range=(84, 112),
        default_tempo=96,
        meter=(3, 4),
        mode="aeolian",
        default_tonic="G",
        alternative_modes=("dorian",),
        parts=(
            _part(
                "melody",
                "ocarina",
                "Ocarina",
                "retro.ocarina",
                -4,
                0.1,
                1,
                "Long phrases (8-16 bars) in a narrow range (about a 6th to a 9th), mostly "
                "eighths and quarters with held dotted halves where the chord changes. Starts on "
                "a pickup, rests in the clearing and the guitar section.",
                low=64,
                high=81,
            ),
            _part(
                "countermelody",
                "ocarina2",
                "Second Ocarina",
                "retro.ocarina",
                -7,
                -0.15,
                1,
                "Only in A': moves with the melody a 3rd (sometimes a 6th) away, joining phrase "
                "by phrase. Rests everywhere else.",
                low=64,
                high=81,
            ),
            _part(
                "accompaniment",
                "harp",
                "Harp",
                "retro.harp",
                -9,
                -0.3,
                2,
                "The bed: a continuous eighth-note broken-chord ostinato in a narrow mid "
                "register, the same shape every bar, following the chord. Never stops.",
                low=53,
                high=67,
            ),
            _part(
                "accompaniment",
                "guitar",
                "Guitar",
                "retro.lute",
                -9,
                0.3,
                4,
                "New colour for the last section only, fingerpicked (not a new tune): a thumb "
                "root on the downbeat that rings through the bar, a two-note pinch on beat 2 "
                "rolled by 20-30 ticks, then a lighter high note; vary the second bar of each "
                "chord and let notes overlap instead of stopping them short.",
                low=52,
                high=69,
            ),
            _part(
                "bass",
                "bass",
                "Acoustic Bass",
                "retro.acoustic_bass",
                -8,
                0.0,
                1,
                "One note per bar, struck an eighth before the downbeat and held through the "
                "bar, so each chord arrives a little early: the root on a chord's first bar, "
                "its 3rd or a step toward the next root on the second.",
                low=36,
                high=55,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                2,
                ("i",),
                "Harp ostinato alone; the bass joins with its first early note.",
                chord_bars=2,
                layers=(
                    _rest("ocarina", "at most a pickup into A at the end of bar 2"),
                    _rest("ocarina2"),
                    _rest("guitar"),
                    _enter("bass", 2, "first anticipated root"),
                ),
            ),
            SectionPlan(
                "A",
                16,
                ("i", "bVII"),
                "The ocarina's tune: two long phrases over the slow two-chord sway.",
                chord_bars=2,
                layers=(_rest("ocarina2"), _rest("guitar")),
            ),
            SectionPlan(
                "Turn",
                2,
                ("iv",),
                "A held iv chord: the tune finishes and breathes.",
                chord_bars=2,
                layers=(
                    _exit("ocarina", 2, "finish the phrase in bar 1"),
                    _rest("ocarina2"),
                    _rest("guitar"),
                ),
            ),
            SectionPlan(
                "A'",
                16,
                ("i", "bVII"),
                "The tune again almost unchanged; the second ocarina is the variation.",
                chord_bars=2,
                layers=(
                    _play("ocarina", "repeat A, change only the phrase endings"),
                    _play("ocarina2", "a 3rd away from the melody, joining phrase by phrase"),
                    _rest("guitar"),
                ),
            ),
            SectionPlan(
                "Turn",
                2,
                ("iv",),
                "The held iv again; both ocarinas let go.",
                chord_bars=2,
                layers=(_rest("ocarina"), _rest("ocarina2"), _rest("guitar")),
            ),
            SectionPlan(
                "Clearing",
                8,
                ("i", "bVI", "iv", "bVII"),
                "No melody: harp and bass alone; the chords keep moving and the bass walks "
                "between roots so the bed never repeats one note for long.",
                chord_bars=2,
                layers=(_rest("ocarina"), _rest("ocarina2"), _rest("guitar")),
            ),
            SectionPlan(
                "A''",
                8,
                ("i", "bVII"),
                "A fragment of the tune returns, alone, and fades early.",
                chord_bars=2,
                layers=(
                    _exit("ocarina", 8, "one phrase from the tune; end it in bar 7"),
                    _rest("ocarina2"),
                    _rest("guitar"),
                ),
            ),
            SectionPlan(
                "Guitar",
                12,
                ("i", "bVII"),
                "New colour, no tune: the guitar joins the harp; loops back to the intro.",
                chord_bars=2,
                layers=(
                    _rest("ocarina"),
                    _rest("ocarina2"),
                    _play(
                        "guitar",
                        "fingerpicked: thumb, rolled pinch, high note; roll the last chord",
                    ),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="One original tune, long-breathed and narrow, repeated rather than "
        "developed; variety comes from who plays with it and from the sections without it.",
        accompaniment="The harp ostinato and the early bass never stop: they are the piece. "
        "Everything else comes and goes over them.",
        dos=(
            "Let chords last two bars",
            "Keep the harp shape identical bar to bar",
            "Leave whole sections without a melody",
        ),
        donts=(
            "No percussion",
            "Don't start every part in bar 1",
            "Don't write a new tune for the guitar",
            _ORIGINAL,
        ),
        patterns={
            "harp 3/4 ostinato (ticks)": "Six eighths per bar (every 480): root, 5th, octave, "
            "10th, octave, 5th; 240-tick notes so the harp stays light.",
            "bass anticipation (ticks)": "Strike the next bar's note (root, or the chord's 3rd "
            "on its second bar) 480 ticks before the bar line and hold it through that bar.",
        },
        expression="On both ocarinas, use humanize_notes (legato 0.9, timing_ticks 10, "
        "breath_ticks 160) and shape_expression (base 88, peak 108, swell 10, vibrato_depth "
        "20, vibrato_delay_ticks 480). Keep the second ocarina 6-8 velocity below the first. "
        "Humanize the harp lightly (timing_ticks 6, velocity variation only) so the ostinato "
        "stays steady, with a slightly firmer first eighth. Keep pedal up on the harp and "
        "bass. Give the guitar a little more timing play than the harp (timing_ticks 14) and "
        "keep its thumb notes firmer than the upper strings.",
    ),
    Template(
        id="old-realm-lament",
        name="Old Realm: Lament of the Ruins",
        summary="Slow 6/8 minor lament for ruins and memorials: a harp melody of rippling "
        "flourishes over a choir that opens alone, rolled nylon-guitar chords in two blocks, "
        "low-harp arpeggios only at the edges and a soft low pizzicato bass in the middle.",
        mood="mournful, mystical, tender; old grief rather than danger",
        setting="ruined chapels, graveyards, fallen cities, memorials, a hero's tomb",
        tempo_range=(54, 76),
        default_tempo=66,
        meter=(6, 8),
        mode="aeolian",
        default_tonic="E",
        alternative_modes=("dorian",),
        parts=(
            _part(
                "melody",
                "harp",
                "Harp",
                "retro.harp",
                -5,
                0.2,
                2,
                "The tune is plucked: each phrase starts with a quick rippling flourish of 3-5 "
                "notes (120-180 ticks each) late in the bar that lands on a held note on the "
                "next downbeat. Short 1-2 bar phrases in A, one long unbroken phrase in C; "
                "silent for the last bars of A'. Even in C keep the line mostly stepwise "
                "with held notes: no broken-chord leaps, and reach the high note only once.",
                low=64,
                high=84,
            ),
            _part(
                "accompaniment",
                "lowharp",
                "Low Harp",
                "retro.harp",
                -9,
                -0.25,
                2,
                "Steady eighth-note broken chords below the tune. Only at the edges: A, the "
                "first half of B and the coda.",
                low=43,
                high=69,
            ),
            _part(
                "accompaniment",
                "guitar",
                "Guitar",
                "retro.lute",
                -9,
                0.3,
                5,
                "Rolled chords that ring: bass note on the downbeat, then the chord rising string "
                "by string across the bar (eighths), every note held to the bar line. Only in B "
                "and A'.",
                low=40,
                high=71,
            ),
            _part(
                "pad",
                "choir",
                "Choir",
                "retro.choir",
                -10,
                -0.1,
                2,
                "Two voices in long notes (dotted halves and longer) moving by step; opens the "
                "piece alone and stays almost throughout.",
                low=50,
                high=74,
            ),
            _part(
                "countermelody",
                "pizz",
                "Pizzicato",
                "retro.pizzicato",
                -8,
                0.0,
                1,
                "A soft low bass, never a line: one pluck on the downbeat (velocity 45-55, "
                "about 1100 ticks) on the chord root or 5th. Every bar in C, where it is the "
                "only bass; every other bar in A'. No high plucks.",
                low=36,
                high=52,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                2,
                ("i",),
                "The choir alone; the harp's first flourish at the very end leads into A.",
                chord_bars=2,
                layers=(
                    _enter("harp", 2, "one flourish in the last beat"),
                    _rest("lowharp"),
                    _rest("guitar"),
                    _rest("pizz"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("i", "bVII", "bVI", "V"),
                "The lament: short harp phrases over low-harp arpeggios and the choir.",
                layers=(_rest("guitar"), _rest("pizz")),
            ),
            SectionPlan(
                "B",
                8,
                ("i", "bVII", "bVI", "V"),
                "The guitar enters with rolled chords; the low harp hands over to it halfway.",
                layers=(
                    _play("guitar", "rolled chords that ring through each bar"),
                    _exit("lowharp", 5, "hand the bed to the guitar"),
                    _play("choir", "thinner: one voice may hold while the other rests"),
                    _rest("pizz"),
                ),
            ),
            SectionPlan(
                "C",
                8,
                ("i", "bVII", "bVI", "i", "i", "bVII", "bVI", "V"),
                "No guitar or low harp: one long stepwise harp phrase over both choir voices, "
                "with soft low pizzicato as the bass.",
                layers=(
                    _play("harp", "one unbroken stepwise phrase, peaking once"),
                    _rest("lowharp"),
                    _rest("guitar"),
                    _play("pizz", "soft low root on every downbeat; the only bass"),
                ),
            ),
            SectionPlan(
                "A'",
                10,
                ("i", "bVII", "bVI", "V"),
                "The guitar returns; the melody falls silent for the last bars.",
                layers=(
                    _exit("harp", 8, "end the tune in bar 7; guitar and choir alone after"),
                    _rest("lowharp"),
                    _play("guitar", "rolled chords, a little fuller than in B"),
                    _play("pizz", "a soft low pluck every other bar, under the guitar"),
                ),
            ),
            SectionPlan(
                "Coda",
                6,
                ("i", "bVII", "bVI", "V"),
                "The low harp and a last fragment of the tune return, softer; back to the intro.",
                layers=(
                    _enter("harp", 3, "a short fragment of the tune, softer"),
                    _play("lowharp", "the arpeggios return, slowing in feel"),
                    _rest("guitar"),
                    _rest("pizz"),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Plucked and ornamental: flourish into a held note, then space. Keep it in a "
        "narrow band (an octave or so) and let the harmonic-minor leading tone (raised 7th "
        "over V) carry the sadness.",
        accompaniment="Choir always there; harp, guitar and low harp take turns as the "
        "moving bed, never all three at once.",
        dos=(
            "Use the major V before returning to i",
            "Let the guitar's rolled chords ring to the bar line",
            "Leave the melody silent before the coda",
        ),
        donts=(
            "No percussion",
            "Don't let the pizzicato play a line, go high or pluck loudly",
            "Don't leave C without a bass",
            "Don't run guitar and low harp together for long",
            _ORIGINAL,
        ),
        patterns={
            "harp flourish (ticks)": "From 2 beats before the downbeat: 3-5 notes, 120-180 ticks "
            "each, rising or turning, into a held note (1440-2880) on the downbeat.",
            "guitar roll 6/8 (ticks)": "Bass note at 0 held to the bar line, then chord tones "
            "every 480 rising string by string, each held to the bar line.",
            "low harp 6/8 (ticks)": "Six eighths per bar (every 480): root, 5th, 10th, 5th, "
            "octave, 5th; 480-tick notes.",
        },
        expression="The original style breathes with tempo rubato; until tempo maps exist, "
        "suggest it with longer held notes at phrase ends. Humanize the harp melody "
        "(timing_ticks 16, velocity variation 6, phrase dynamics 12) so flourishes lean into "
        "their target notes. Humanize the guitar (timing_ticks 12) and keep its bass notes "
        "firmer. Shape the choir with shape_expression (base 70, peak 100, swell 14, "
        "vibrato_depth 0) so each long note swells and fades. Keep pedal up throughout.",
    ),
    Template(
        id="old-realm-mining-town",
        name="Old Realm: Mining Town",
        summary="Sturdy 4/4 mixolydian town theme for a mountain mining town: a galloping "
        "open-fifth guitar that never stops, horn, flute and oboe taking turns on the tune, "
        "decaying woodblock rolls and a pair of taiko strokes at every phrase's midpoint.",
        mood="hard-working, proud, steady; a busy town under the mountain",
        setting="mining town, smithy, forge district, a quarry road, a dwarven hall",
        tempo_range=(80, 100),
        default_tempo=90,
        meter=(4, 4),
        mode="mixolydian",
        default_tonic="D",
        alternative_modes=("dorian",),
        parts=(
            _part(
                "melody",
                "horn",
                "French Horn",
                "retro.french_horn",
                -6,
                -0.2,
                1,
                "The first tune: a proud call in a narrow mid range. A held note, then short "
                "detached notes (about 150 ticks) leading into a held note on beat 3; dotted "
                "rhythms, mostly steps and 4ths. 2-bar phrases in question/answer pairs.",
                low=55,
                high=77,
            ),
            _part(
                "countermelody",
                "flute",
                "Flute",
                "retro.wooden_flute",
                -7,
                0.3,
                1,
                "The second tune, higher and lighter: held quarter notes decorated with quick "
                "two- or three-note grace pickups (about 100 ticks each) from below; leaves "
                "space on beats 2 and 4 for the guitar. In A' it plays above the horn.",
                low=62,
                high=84,
            ),
            _part(
                "countermelody",
                "oboe",
                "Oboe",
                "retro.oboe",
                -7,
                0.15,
                1,
                "The third tune, lower and busier: running stepwise eighths that wind down "
                "through the chord and turn back up, ending each 2-bar phrase on a held note.",
                low=60,
                high=74,
            ),
            _part(
                "accompaniment",
                "guitar",
                "Guitar",
                "retro.lute",
                -9,
                -0.1,
                3,
                "The engine, from the second bar to the end: a gallop of three sixteenths "
                "(root, 5th, octave: open fifths, no 3rd) and a sixteenth rest, four times a "
                "bar, each note about 720 ticks so they overlap. The chord changes at beat 3 "
                "when the progression moves, so a bVII bar returns to I halfway.",
                low=45,
                high=67,
            ),
            _part(
                "percussion",
                "perc",
                "Woodblock",
                "retro.woodblock",
                -10,
                0.0,
                1,
                "No kit groove. In tune sections: a woodblock roll of ten sixteenths on one "
                "pitch from the downbeat, falling from velocity 100 to about 20, then silence "
                "to the bar line. Under the oboe: one light, higher click on each off-beat "
                "eighth instead.",
                low=60,
                high=84,
            ),
            _part(
                "percussion",
                "taiko",
                "Taiko",
                "retro.taiko",
                -8,
                0.0,
                2,
                "Only two strokes per 8-bar phrase: a low and a high taiko together on beat 2 "
                "of bar 5, then again on beat 2 of bar 6. Nothing else.",
                low=38,
                high=60,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                2,
                ("I", "bVII"),
                "The guitar gallop alone sets the pace.",
                layers=(
                    _rest("horn"),
                    _rest("flute"),
                    _rest("oboe"),
                    _rest("perc"),
                    _rest("taiko"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("I", "bVII", "I", "bVII", "I", "bVII", "v", "I"),
                "The horn's call over the gallop, with no percussion but the taiko pair.",
                layers=(
                    _rest("flute"),
                    _rest("oboe"),
                    _rest("perc"),
                    _enter("taiko", 5, "two strokes, beat 2 of bars 5 and 6"),
                ),
            ),
            SectionPlan(
                "B",
                8,
                ("I", "bVII", "I", "bVII", "IV", "I", "bVII", "I"),
                "The flute takes the tune; the woodblock rolls start.",
                layers=(
                    _rest("horn"),
                    _rest("oboe"),
                    _play("perc", "woodblock roll every bar"),
                    _play("taiko", "two strokes, beat 2 of bars 5 and 6"),
                ),
            ),
            SectionPlan(
                "C",
                8,
                ("I", "bVII", "I", "bVII", "I", "bVII", "bVI", "bVII"),
                "The oboe's busy turn, lower; the percussion switches to light off-beats.",
                layers=(
                    _rest("horn"),
                    _rest("flute"),
                    _play("perc", "light off-beat clicks, no rolls"),
                    _play("taiko", "two strokes, beat 2 of bars 5 and 6"),
                ),
            ),
            SectionPlan(
                "A'",
                8,
                ("i", "bVII", "i", "bVII", "i", "bVII", "IV", "I"),
                "The horn's call returns darker (minor 3rd), the flute above it.",
                layers=(
                    _play("horn", "the call again over the minor colour"),
                    _play("flute", "a third or sixth above, or answering in the gaps"),
                    _rest("oboe"),
                    _play("perc", "woodblock roll every bar"),
                    _play("taiko", "two strokes, beat 2 of bars 5 and 6"),
                ),
            ),
            SectionPlan(
                "C'",
                8,
                ("I", "bVII", "I", "bVII", "I", "bVII", "bVI", "bVII"),
                "Everyone: the oboe's line with horn and flute holding long notes above; "
                "back to the intro.",
                layers=(
                    _play("oboe", "its running line again"),
                    _play("horn", "long held notes under the flute"),
                    _play("flute", "long held notes, a few grace pickups"),
                    _play("perc", "woodblock roll every bar"),
                    _play("taiko", "two strokes, beat 2 of bars 5 and 6"),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Three wind voices take turns, one tune each, never all leading at once: the "
        "horn proud and dotted, the flute high and ornamented, the oboe low and running. "
        "Use the flat 7th (C in D) freely; the 3rd may turn minor in A'.",
        accompaniment="Only the guitar gallop and percussion under the tune; no bass part, the "
        "guitar's low root is the bass.",
        dos=(
            "Keep the guitar gallop going from the second bar to the end",
            "Hand the tune from horn to flute to oboe",
            "Make each woodblock roll fade within the bar",
        ),
        donts=(
            "No drum-kit backbeat",
            "Don't put a 3rd in the guitar gallop",
            "Don't let two winds play different tunes at once",
            _ORIGINAL,
        ),
        patterns={
            "guitar gallop 4/4 (ticks)": "Notes at 0, 240, 480 (root, 5th, octave), rest "
            "720; repeat from 960, 1920, 2880. Each note about 720 ticks long.",
            "woodblock roll (ticks)": "One pitch every 240 from 0 to 2160 (ten notes), velocity "
            "100, 100, 90, 90, 80, 80, 70, 60, 50, 40 or similar, 100-tick notes.",
            "taiko pair (ticks)": "In bars 5 and 6 of a phrase: low and high taiko together "
            "at 960, about 840 ticks long, velocity 110.",
            "horn call rhythm (ticks)": "Held note 0-540, short notes at 720, 960, 1440 "
            "(150-tick staccato), then a held note from 1920 to the bar line.",
        },
        expression="Humanize the winds (timing_ticks 12, velocity variation 6, phrase "
        "dynamics 10, accent downbeats) with breaths of 120 ticks between phrases. Keep the "
        "guitar tight (timing_ticks 6, velocity variation 4) with the root of each gallop a "
        "little firmer. Leave the percussion unhumanized so the rolls fade evenly; vary the "
        "woodblock and guitar pan slightly left and right for space.",
    ),
    Template(
        id="old-realm-elven-town",
        name="Old Realm: Elven Town",
        summary="Brisk 4/4 D-minor town theme for an elven or mage town: a harp root-fifth "
        "pendulum, a twinkling music-box ostinato, a flute tune answered by a second harp, a "
        "drone dance with woodblock, a tolling-bell bridge through the flat II and an ocarina "
        "strain over rippling harp arpeggios.",
        mood="graceful, mysterious, quietly busy; old magic in daily life",
        setting="elven town, mage quarter, a moonlit market, a city in the trees",
        tempo_range=(112, 140),
        default_tempo=128,
        meter=(4, 4),
        mode="aeolian",
        default_tonic="D",
        alternative_modes=("dorian", "phrygian"),
        parts=(
            _part(
                "melody",
                "flute",
                "Flute",
                "retro.wooden_flute",
                -5,
                0.15,
                1,
                "The tune: a held note on the downbeat, then a quick turn (two sixteenths) "
                "into a dotted note on beat 3; 2-bar phrases that sigh down by step. In the "
                "drone dance it plays a light repeated-note tune in the octave above.",
                low=62,
                high=84,
            ),
            _part(
                "countermelody",
                "harp",
                "Harp Answer",
                "retro.harp",
                -8,
                0.3,
                2,
                "Answers the flute with one quick falling figure of four sixteenths on beat 2 "
                "(top of the chord stepping down), then rests. In the ocarina strain it plays "
                "rippling sixteenth broken chords instead.",
                low=58,
                high=84,
            ),
            _part(
                "accompaniment",
                "lowharp",
                "Low Harp",
                "retro.harp",
                -8,
                -0.3,
                2,
                "The pulse: quarter notes swinging root, 5th, root, 5th on each chord, plain "
                "and steady. In the drone dance it stays on the tonic.",
                low=36,
                high=62,
            ),
            _part(
                "accompaniment",
                "musicbox",
                "Music Box",
                "retro.music_box",
                -12,
                0.4,
                1,
                "A twinkling quarter-note ostinato high above everything: 5th, root, 3rd, root "
                "of the chord, the same shape every bar. Soft.",
                low=72,
                high=84,
            ),
            _part(
                "accompaniment",
                "guitar",
                "Guitar",
                "retro.lute",
                -9,
                -0.1,
                5,
                "One slowly rolled open chord per bar (low root, octave, 4th or 5th, octave "
                "again; eighths apart), every string left ringing to the bar line. Avoid the "
                "3rd in the drone dance so it rings like an open tuning.",
                low=40,
                high=72,
            ),
            _part(
                "countermelody",
                "ocarina",
                "Ocarina",
                "retro.ocarina",
                -6,
                0.1,
                1,
                "Its own strain, only in C: a short call of pickups into a long note, two "
                "bars at a time, low and breathy.",
                low=60,
                high=81,
            ),
            _part(
                "percussion",
                "perc",
                "Woodblock",
                "retro.woodblock",
                -12,
                0.2,
                1,
                "Only in the drone dance: two light eighth clicks on beat 2 and its off-beat, "
                "and again on beat 4 and its off-beat. One pitch.",
                low=60,
                high=72,
            ),
            _part(
                "percussion",
                "bells",
                "Tubular Bells",
                "retro.tubular_bells",
                -8,
                0.0,
                1,
                "Only in the bridge: three tolls rising through the first chord, then one long "
                "toll on the flat-II chord.",
                low=60,
                high=77,
            ),
        ),
        form=(
            SectionPlan(
                "A",
                8,
                ("i", "i", "bVI", "i", "i", "i", "bVII", "i"),
                "The pulse, the music box and the flute's tune, each bar answered by the harp.",
                layers=(_rest("guitar"), _rest("ocarina"), _rest("perc"), _rest("bells")),
            ),
            SectionPlan(
                "A'",
                8,
                ("i", "bII", "i", "bvii", "i", "bII", "i", "bVII"),
                "The tune again, darkened by the flat II; the guitar takes over the shimmer.",
                layers=(
                    _enter("guitar", 2, "one rolled chord per bar"),
                    _exit("musicbox", 2, "drops out as the colour darkens"),
                    _rest("ocarina"),
                    _rest("perc"),
                    _rest("bells"),
                ),
            ),
            SectionPlan(
                "B",
                16,
                ("i", "i", "i", "bVII"),
                "The drone dance: the bass holds the tonic and the guitar rings open chords; "
                "halfway in, the flute's light repeated-note tune and the woodblock join.",
                layers=(
                    _play("guitar", "rolled open chords, no 3rd"),
                    _play("lowharp", "tonic drone in quarters"),
                    _exit("musicbox", 5, "a short sparkle at the start only"),
                    _exit("harp", 5, "one last answer, then rests"),
                    _enter("perc", 5, "clicks on 2 and 4 with their off-beats"),
                    _enter("flute", 5, "repeated-note dance tune, an octave up"),
                    _rest("ocarina"),
                    _rest("bells"),
                ),
            ),
            SectionPlan(
                "Bridge",
                4,
                ("iv", "bVI", "bVII", "bII"),
                "Everything stops for tolling bells and big held chords that lean on the flat "
                "II before the tune returns.",
                layers=(
                    _play("bells", "three rising tolls, then one long one"),
                    _play("guitar", "big held chords"),
                    _play("flute", "one falling line from the top, held"),
                    _rest("musicbox"),
                    _rest("harp"),
                    _rest("perc"),
                    _rest("ocarina"),
                ),
            ),
            SectionPlan(
                "A''",
                8,
                ("i", "i", "bVI", "i", "i", "i", "bVII", "i"),
                "The opening returns in full: pulse, music box, tune and answers.",
                layers=(
                    _rest("guitar"),
                    _rest("ocarina"),
                    _rest("perc"),
                    _rest("bells"),
                ),
            ),
            SectionPlan(
                "C",
                8,
                ("bVI", "i", "bVI", "i", "bVI", "i", "iv", "v"),
                "The ocarina's strain over rippling harp sixteenths; the flute rests.",
                layers=(
                    _play("ocarina", "its own strain, two bars at a time"),
                    _play("harp", "rippling sixteenth broken chords"),
                    _rest("flute"),
                    _rest("musicbox"),
                    _rest("guitar"),
                    _rest("perc"),
                    _rest("bells"),
                ),
            ),
            SectionPlan(
                "Coda",
                4,
                ("i", "bVI", "bVII", "i"),
                "A last phrase of the tune over the pulse and music box; loops to A.",
                layers=(
                    _rest("ocarina"),
                    _rest("guitar"),
                    _rest("perc"),
                    _rest("bells"),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Graceful minor tune with quick sixteenth turns into dotted notes; lean on the "
        "6th (B flat) and touch the flat II (E flat) in A' and the bridge for an old, "
        "otherworldly colour.",
        accompaniment="Light and plucked: harp pulse and music box in A, guitar drone and "
        "woodblock in B, harp ripples under the ocarina. Never a full kit.",
        dos=(
            "Keep the low harp's quarter-note pulse going in every tune section",
            "Answer every bar of the flute with the harp's four-note figure in A",
            "Stop the texture for the bells in the bridge",
        ),
        donts=(
            "No drum kit",
            "Don't put a 3rd in the guitar's drone chords",
            "Don't let the music box play over the ocarina",
            _ORIGINAL,
        ),
        patterns={
            "low harp pulse (ticks)": "Quarters at 0, 960, 1920, 2880: root, 5th, root, 5th; "
            "about 700 ticks each.",
            "harp answer (ticks)": "Four sixteenths at 960, 1200, 1440, 1680 falling by step "
            "from the chord's top note, about 200 ticks each.",
            "music box ostinato (ticks)": "Quarters at 0, 960, 1920, 2880 (5th, root, 3rd, "
            "root, an octave or two up), about 300 ticks each.",
            "woodblock (ticks)": "Clicks at 960, 1440, 2880, 3360; 100-tick notes.",
            "guitar roll (ticks)": "Root at 0, octave at 240, 4th or 5th at 480, octave above "
            "at 720 and 960; each held to the bar line.",
        },
        expression="Humanize the flute (timing_ticks 10, velocity variation 6, phrase dynamics "
        "10) with 120-tick breaths between phrases, and the ocarina the same. Keep the harps and "
        "music box tight (timing_ticks 6, velocity variation 4). Let the bridge's bells and "
        "chords ring their full length.",
    ),
    Template(
        id="old-realm-character-creation",
        name="Old Realm: Character Creation",
        summary="Quiet 3/4 E-minor piece for one fingerpicked guitar, for character creation "
        "and menu screens: a low bass held for the bar under a rolling arpeggio that climbs "
        "and falls back, every string left to ring, a second guitar doubling it a few ticks "
        "late on the other side, and a sparse singing top line only in the middle.",
        mood="calm, inward, expectant; a new life about to begin",
        setting="character creation, a menu screen, a hearth before the journey",
        tempo_range=(84, 108),
        default_tempo=96,
        meter=(3, 4),
        mode="aeolian",
        default_tonic="E",
        alternative_modes=("dorian",),
        parts=(
            _part(
                "accompaniment",
                "guitar",
                "Guitar",
                "retro.nylon_guitar",
                -4,
                -0.35,
                4,
                "The piece itself: the chord's root low on beat 1, then a rolling arpeggio of "
                "eighths that climbs and falls back. The two highest picks in each bar (beat "
                "2-and and 3-and) are a tune of their own: they move from bar to bar, never the "
                "same pair twice in a row. Let every note ring until its string is picked "
                "again (at most four at once); walk the bass by step into the next chord on "
                "beat 3 where it can; flick up a step and back on the last eighth every fourth "
                "bar. In B the thumb adds the 5th on beat 3.",
                low=40,
                high=71,
            ),
            _part(
                "accompaniment",
                "echo",
                "Guitar Double",
                "retro.nylon_guitar",
                -9,
                0.35,
                4,
                "A second guitar playing exactly the same notes 10-20 ticks late and a little "
                "softer, panned to the other side: it widens the one guitar into a shimmer. "
                "Never plays anything the first guitar does not.",
                low=40,
                high=71,
            ),
            _part(
                "melody",
                "voice",
                "Guitar Voice",
                "retro.lute",
                -5,
                0.0,
                1,
                "A singing top line above the picking, only in B: built on one hook rhythm "
                "(dotted quarter, eighth, quarter) answered at other pitches, with a held "
                "dotted half every second or fourth bar; land on chord tones on beat 1.",
                low=64,
                high=79,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                2,
                ("i", "i"),
                "The guitar alone: low bass and the rolling arpeggio.",
                layers=(_rest("echo"), _rest("voice")),
            ),
            SectionPlan(
                "A",
                8,
                ("i", "bIII", "bVII", "iv", "i", "bVI", "iv", "V"),
                "The chords climb to the relative major and fall back to a major V; halfway "
                "in the double joins on the other side.",
                layers=(_enter("echo", 5, "doubles a few ticks late"), _rest("voice")),
            ),
            SectionPlan(
                "A'",
                8,
                ("i", "bIII", "bVII", "iv", "bVI", "bIII", "iv", "V"),
                "The same climb, turning through the flat VI before the V.",
                layers=(_play("echo"), _rest("voice")),
            ),
            SectionPlan(
                "B",
                12,
                ("iv", "iv", "i", "i", "bVI", "bVII", "bIII", "bIII", "iv", "V", "i", "i"),
                "Starts away from home on iv; the thumb adds a second bass note and the "
                "singing top line enters above the picking.",
                layers=(_play("echo"), _play("voice", "sparse long notes, rests between")),
            ),
            SectionPlan(
                "A''",
                8,
                ("i", "bIII", "bVII", "iv", "i", "bVI", "iv", "V"),
                "The opening climb returns; the top line says one last phrase and leaves.",
                layers=(_play("echo"), _exit("voice", 5, "one last phrase")),
            ),
            SectionPlan(
                "Coda",
                2,
                ("i", "i"),
                "The guitar alone again, ending on a held low tonic with the 5th and the "
                "octave ringing; loops to the intro.",
                layers=(_exit("echo", 2, "lets the first guitar end alone"), _rest("voice")),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Most of the tune lives in the arpeggio's top note; the separate top line is "
        "rare and slow. Natural minor with the relative major (bIII) and a major V (raised "
        "7th) at phrase ends.",
        accompaniment="One guitar, doubled: bass held the bar, a rolling arpeggio above it, "
        "every note left to ring. No other instruments, no percussion.",
        dos=(
            "Keep the arpeggio going in every bar but the last",
            "Make the arpeggio's top notes a tune that moves from the first bar",
            "Swell each four-bar phrase and play B a little louder",
            "Let each picked note ring until its string is picked again",
            "Double the guitar 10-20 ticks late and pan the two apart",
        ),
        donts=(
            "No percussion and no other instruments",
            "Don't hold one fixed pedal note through the chord changes",
            "Don't let the top line play in the opening or the coda",
            "Don't strum: every note is picked on its own",
            _ORIGINAL,
        ),
        patterns={
            "picking (ticks)": "Root at 0 held about 2800; eighths at 480, 960, 1440, 1920, "
            "2400 climbing 5th, 3rd, top, then falling 3rd, 5th; each rings until that "
            "pitch is picked again or the bar ends (about 900-2300 ticks).",
            "B thumb (ticks)": "Add the 5th below the arpeggio at 1920, ringing to the bar end.",
            "top tune (ticks)": "The picks at 1440 and 2400 carry the melody (chord tones or "
            "passing tones, a 2nd to a 4th apart, changing every bar).",
            "bass walk (ticks)": "A passing bass note at 1920 a step from the next root, e.g. "
            "E-F#-G or C-B-A.",
            "flourish (ticks)": "Every fourth bar: the step above the last top note at 2640 and "
            "back at 2760, short.",
            "top line hook": "In B the top line repeats one rhythm cell: dotted quarter, eighth, "
            "quarter, answered at other pitches.",
            "double (ticks)": "Copy every guitar note 10-20 ticks later, velocity about 10 lower.",
            "last bar (ticks)": "Root at 0, 5th at 480, octave at 960, all held to the bar end.",
        },
        expression="Humanize the guitar lightly (timing_ticks 6, velocity variation 5, phrase "
        "dynamics 6) with the bass a little firmer; humanize the double with a different seed "
        "so the two never line up exactly. The top line gets timing_ticks 10, velocity "
        "variation 6, phrase dynamics 10.",
    ),
    Template(
        id="old-realm-bazaar",
        name="Old Realm: Bazaar",
        summary="Brisk 3/4 G-minor market theme: a pizzicato pulse on the tonic, a tremolo "
        "drone, choir and high strings in open fifths, a staccato flute tune full of "
        "chromatic neighbour notes that the horn takes over an octave down, piccolo echoes, "
        "tolling bells near the end and a tambourine shaking on beats 2 and 3 of every bar.",
        mood="bustling, sly, a little exotic; haggling under bright awnings",
        setting="a bazaar, a busy market square, a desert or port town, a traders' quarter",
        tempo_range=(138, 168),
        default_tempo=150,
        meter=(3, 4),
        mode="aeolian",
        default_tonic="G",
        alternative_modes=("phrygian", "dorian"),
        parts=(
            _part(
                "melody",
                "flute",
                "Flute",
                "retro.wooden_flute",
                -5,
                0.2,
                1,
                "The tune, short and staccato: a dotted note on the downbeat curled by a "
                "chromatic neighbour turn (up a half step, back, down a step), then a "
                "detached note on beat 2 or 3. Climbs in a short run every fourth bar and "
                "ends phrases on a shaken half-step trill. Stay mostly between G4 and C6; "
                "the tune should sparkle, not pierce.",
                low=67,
                high=84,
            ),
            _part(
                "countermelody",
                "piccolo",
                "Piccolo",
                "retro.piccolo",
                -9,
                0.35,
                1,
                "Echoes the flute's last bar of each phrase a bar later, in the flute's own "
                "octave or a 3rd above; very short, soft notes, never more than two bars at a "
                "time. Keep it low in its range so it never shrieks.",
                low=74,
                high=84,
            ),
            _part(
                "countermelody",
                "horn",
                "Horn",
                "retro.french_horn",
                -6,
                -0.2,
                1,
                "Takes the tune an octave below the flute in B over the subdominant, the "
                "same curled neighbour-note figure; joins the flute an octave down in the "
                "last A for weight.",
                low=55,
                high=74,
            ),
            _part(
                "bass",
                "pizz",
                "Pizzicato",
                "retro.pizzicato",
                -6,
                -0.1,
                1,
                "The pulse: five even eighths on the chord's root, very low, starting on the "
                "downbeat and leaving the last eighth of the bar empty. In C it plays every "
                "other bar only.",
                low=31,
                high=50,
            ),
            _part(
                "pad",
                "drone",
                "Tremolo Drone",
                "retro.tremolo_strings",
                -12,
                0.0,
                1,
                "One very low tremolo note held for whole phrases (four to twelve bars) on the "
                "section's home note; changes only when the bass's root changes for good.",
                low=31,
                high=50,
            ),
            _part(
                "pad",
                "choir",
                "Choir",
                "retro.choir",
                -10,
                -0.3,
                2,
                "Open fifths only (root and 5th, no 3rd): a long held fifth for two bars, then "
                "a one-beat fifth on beat 3 that slides a step or a 3rd up and back.",
                low=55,
                high=76,
            ),
            _part(
                "pad",
                "highstrings",
                "High Strings",
                "retro.strings",
                -14,
                0.3,
                2,
                "A soft open fifth that shadows the choir one octave up (never two); only in C "
                "and the last A.",
                low=67,
                high=84,
            ),
            _part(
                "percussion",
                "bells",
                "Tubular Bells",
                "retro.tubular_bells",
                -10,
                0.1,
                1,
                "Only in the last A and the coda: one short toll on the 5th of the key on "
                "the downbeat of every second bar.",
                low=60,
                high=77,
            ),
            _part(
                "percussion",
                "tamb",
                "Tambourine",
                "gm.drums",
                -8,
                0.25,
                1,
                "GM drum kit. Tambourine (note 54) shakes four eighths on beats 2, 2-and, 3 "
                "and 3-and, each softer than the last; an open triangle (81) lightly marks "
                "the downbeat. Every fourth bar the tambourine shakes from the downbeat "
                "instead, as a small fill.",
                low=54,
                high=81,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("i", "i", "i", "i"),
                "The market wakes: tambourine, pizzicato pulse, drone and the choir's first fifth.",
                layers=(
                    _rest("flute"),
                    _rest("piccolo"),
                    _rest("horn"),
                    _rest("highstrings"),
                    _rest("bells"),
                ),
            ),
            SectionPlan(
                "A",
                12,
                ("i", "i", "bII", "i", "i", "i", "bII", "i", "iv", "iv", "V", "i"),
                "The flute's curled tune over the pulse; the piccolo starts echoing in the "
                "second half.",
                layers=(
                    _enter("piccolo", 9, "echoes the flute's phrase ends"),
                    _rest("horn"),
                    _rest("highstrings"),
                    _rest("bells"),
                ),
            ),
            SectionPlan(
                "B",
                12,
                ("iv", "iv", "iv", "iv", "bII", "bII", "i", "i", "iv", "iv", "V", "V"),
                "The horn takes the tune an octave down over the subdominant; the flute rests.",
                layers=(
                    _play("horn", "the tune, an octave down"),
                    _rest("flute"),
                    _rest("piccolo"),
                    _rest("highstrings"),
                    _rest("bells"),
                ),
            ),
            SectionPlan(
                "C",
                12,
                ("i", "bIII", "i", "bIII", "v", "bVI", "v", "bVI", "V", "iv", "V", "V"),
                "The street between the stalls: no tune, just the choir's sliding fifths, the "
                "pizzicato every other bar and the tambourine; the high strings shimmer in "
                "halfway.",
                layers=(
                    _enter("highstrings", 5, "soft fifths far above the choir"),
                    _rest("flute"),
                    _rest("piccolo"),
                    _rest("horn"),
                    _rest("bells"),
                ),
            ),
            SectionPlan(
                "A'",
                12,
                ("i", "i", "bII", "i", "i", "i", "bII", "i", "iv", "iv", "V", "i"),
                "The tune returns with everything: the horn doubles an octave down, bells "
                "toll every second bar, the piccolo echoes.",
                layers=(
                    _play("horn", "doubles the flute an octave down"),
                    _play("bells", "a toll every second bar"),
                    _play("highstrings"),
                    _exit("piccolo", 9, "falls away before the coda"),
                ),
            ),
            SectionPlan(
                "Coda",
                4,
                ("i", "bII", "V", "i"),
                "The flute's half-step trill over the last tolls; the pulse stops on a "
                "downbeat and the market loops back to its wake-up.",
                layers=(
                    _rest("piccolo"),
                    _rest("horn"),
                    _exit("tamb", 4, "one last shake on the downbeat"),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Short staccato phrases built from one curled figure: a note, its upper "
        "chromatic neighbour, back, then a step down. G minor with the raised 7th (F sharp) "
        "and the flat 2nd (A flat) as colour; end phrases on a shaken half-step trill.",
        accompaniment="Everything is open fifths, drones and a five-eighth pizzicato pulse; "
        "the tambourine gives the bar its lilt. No chordal comping and no drum kit beyond "
        "the tambourine and triangle.",
        dos=(
            "Keep the tambourine shaking on beats 2 and 3 in every bar except the last",
            "Voice the choir and high strings in bare fifths",
            "Hand the tune to the horn in B so the flute can rest",
        ),
        donts=(
            "No full drum kit: tambourine and triangle only",
            "Don't put 3rds in the choir or high strings",
            "Keep every part at or below C6 so the high end never turns shrill",
            "Don't let the pizzicato play on the last eighth of the bar",
            _ORIGINAL,
        ),
        patterns={
            "tambourine (ticks)": "Note 54 at 960, 1440, 1920, 2400 with falling velocities "
            "(about 70, 60, 50, 35), 100 ticks each; open triangle 81 at 0, soft. Fill bar: "
            "54 at 0, 480, 960, 1920.",
            "pizzicato pulse (ticks)": "The root at 0, 480, 960, 1440, 1920; about 200 ticks "
            "each; nothing at 2400.",
            "choir fifths (ticks)": "A fifth held from 0 for two bars (about 5700 ticks), "
            "then a one-beat fifth at 1920 of the second bar a step or a 3rd higher.",
            "bells (ticks)": "One toll at 0 of every second bar, about 400 ticks.",
        },
        expression="Humanize the flute, piccolo and horn (timing_ticks 8, velocity variation "
        "6, phrase dynamics 10) and keep them detached (legato 0.6). Keep the pizzicato and "
        "tambourine tight (timing_ticks 4, velocity variation 5) so the lilt stays crisp. "
        "Leave the drone, choir and high strings unhumanized and soft.",
    ),
    Template(
        id="old-realm-noble-city",
        name="Old Realm: Noble City",
        summary="Stately 3/4 A-minor waltz for a proud walled city: rolled nylon-guitar "
        "chords with a harpsichord's broken eighths, an ocarina tune of long held notes and "
        "quick pickups answered by flute and oboe, falling harp sequences, a brighter "
        "section on the major IV with congas, and a tambourine shake into every other "
        "downbeat.",
        mood="proud, graceful, a little wistful; banners over white stone",
        setting="a walled city of knights, a palace courtyard, a city of honour and pageantry",
        tempo_range=(132, 160),
        default_tempo=148,
        meter=(3, 4),
        mode="aeolian",
        default_tonic="A",
        alternative_modes=("dorian",),
        parts=(
            _part(
                "melody",
                "ocarina",
                "Ocarina",
                "retro.ocarina",
                -5,
                0.15,
                1,
                "The tune: long notes held a bar or more, reached by quick stepwise eighth "
                "pickups on beats 2 and 3; it leans on the 5th and the 9th. Keep it between E4 "
                "and C6.",
                low=64,
                high=84,
            ),
            _part(
                "countermelody",
                "flute",
                "Flute",
                "retro.wooden_flute",
                -7,
                -0.25,
                1,
                "Answers while the ocarina holds: a short eighth-note scale run up into a "
                "held note, then silence until the next long ocarina note.",
                low=62,
                high=81,
            ),
            _part(
                "countermelody",
                "oboe",
                "Oboe",
                "retro.oboe",
                -6,
                0.3,
                1,
                "Takes the tune in the bright section: scale runs up to a long note, then a "
                "slow step down; joins again for the last return.",
                low=60,
                high=79,
            ),
            _part(
                "accompaniment",
                "guitar",
                "Guitar",
                "retro.nylon_guitar",
                -6,
                -0.15,
                5,
                "The waltz bed: the root low on beat 1 held for the bar, a rolled triad above "
                "it (strings 30-60 ticks apart), the 5th on beat 2 and two upper chord tones "
                "on beat 3.",
                low=40,
                high=69,
            ),
            _part(
                "accompaniment",
                "harpsichord",
                "Harpsichord",
                "retro.harpsichord",
                -10,
                0.2,
                3,
                "Six even eighths a bar that swing between the chord's upper notes and one "
                "fixed note in the middle (the 4th or 5th of the key), like a lute drone. "
                "Quiet, under the guitar.",
                low=50,
                high=74,
            ),
            _part(
                "countermelody",
                "harp",
                "Harp",
                "retro.harp",
                -9,
                0.0,
                1,
                "Falling sequences of eighths: a three-note climb and a step back (for example "
                "up, up, down, up, up), each bar starting a step lower than the last. In C it "
                "turns into a rising arpeggio and a step down.",
                low=55,
                high=84,
            ),
            _part(
                "pad",
                "strings",
                "Strings",
                "retro.warm_strings",
                -12,
                0.0,
                2,
                "Only in the bright section, C and the coda: low held notes, a root and the "
                "3rd or 5th, a bar or two each, swelling in.",
                low=38,
                high=62,
            ),
            _part(
                "percussion",
                "perc",
                "Tambourine & Congas",
                "gm.drums",
                -8,
                0.25,
                1,
                "GM drum kit. Tambourine (54) on the downbeat of every other bar, with a quick "
                "three-note shake on the last beat of the bar before it. In the bright section "
                "congas (62 muted, 63 open) answer on beats 2 and 3.",
                low=54,
                high=63,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                2,
                ("i", "i"),
                "Guitar and harpsichord set the waltz; the tambourine shakes in.",
                layers=(
                    _rest("ocarina"),
                    _rest("flute"),
                    _rest("oboe"),
                    _rest("harp"),
                    _rest("strings"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("i", "bVI", "bVI", "bVII", "i", "bVI", "bVI", "bVII"),
                "The ocarina's tune; the flute answers in its held notes.",
                layers=(
                    _enter("flute", 3, "answers the long notes"),
                    _rest("oboe"),
                    _rest("harp"),
                    _rest("strings"),
                ),
            ),
            SectionPlan(
                "A'",
                8,
                ("i", "bVI", "bVI", "bVII", "i", "bVI", "iv", "V"),
                "The tune again with the harp's falling sequences underneath.",
                layers=(
                    _enter("harp", 3, "falling eighth sequences"),
                    _rest("oboe"),
                    _rest("strings"),
                ),
            ),
            SectionPlan(
                "B",
                16,
                (
                    "IV",
                    "IV",
                    "bVI",
                    "bVII",
                    "IV",
                    "IV",
                    "bVI",
                    "bVII",
                    "IV",
                    "IV",
                    "bVI",
                    "bVII",
                    "IV",
                    "IV",
                    "bVI",
                    "V",
                ),
                "Brighter, on the major IV (the dorian raised 6th): the oboe takes the tune, "
                "the strings swell in and congas answer the tambourine; the ocarina rests.",
                layers=(
                    _play("oboe", "the tune"),
                    _enter("strings", 5, "low held swells"),
                    _rest("ocarina"),
                    _rest("harp"),
                    _exit("flute", 9, "one last answer"),
                ),
            ),
            SectionPlan(
                "C",
                12,
                ("I", "I", "iv", "iv", "bVI", "iv", "iv", "iv", "bVI", "bVII", "iv", "V"),
                "A major-chord lift, then the subdominant: the ocarina's second strain over the "
                "harp's rising arpeggios and held strings.",
                layers=(
                    _play("ocarina", "a second strain, higher and longer"),
                    _play("harp", "rising arpeggios"),
                    _play("strings"),
                    _rest("flute"),
                    _rest("oboe"),
                ),
            ),
            SectionPlan(
                "A''",
                8,
                ("i", "bVI", "bVI", "bVII", "i", "bVI", "bVI", "bVII"),
                "The tune returns with the flute's answers and the oboe doubling below.",
                layers=(
                    _play("oboe", "doubles the tune a 3rd or 6th below"),
                    _rest("harp"),
                    _exit("strings", 3, "fades out"),
                ),
            ),
            SectionPlan(
                "Coda",
                6,
                ("iv", "bVI", "bVII", "V", "i", "i"),
                "A slow cadence; the ocarina holds the last tonic and the tambourine gives one "
                "final shake; loops to the intro.",
                layers=(_rest("flute"), _rest("oboe"), _rest("harp")),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Long held notes approached by quick stepwise pickups; natural minor with the "
        "dorian raised 6th (F sharp) in the bright section and a major I before C.",
        accompaniment="A real waltz: guitar bass on 1, chord on 2 and 3, the harpsichord's "
        "eighths underneath; harp sequences add motion between the tune's long notes.",
        dos=(
            "Roll every guitar chord a little, low to high",
            "Let a counter-line move only while the tune holds a long note",
            "Shake the tambourine into every other downbeat",
        ),
        donts=(
            "No drum kit beyond tambourine and congas",
            "Keep every part at or below C6 so the high end never turns shrill",
            "Don't let the harp and the flute run at the same time",
            _ORIGINAL,
        ),
        patterns={
            "guitar (ticks)": "Root at 0 held about 2700; triad at 30, 60, 90 held about 1800; "
            "5th at 960 (about 900); two upper chord tones at 1920 (about 700).",
            "harpsichord (ticks)": "Eighths at 0, 480, ... 2400 alternating an upper chord "
            "tone and one fixed middle note; about 420 ticks each.",
            "tambourine (ticks)": "Note 54 at 0 of every odd bar; a shake at 2400, 2560, 2720 "
            "of the bar before; about 120 ticks each.",
            "congas (ticks)": "In B: 62 at 960 and 63 at 1920 (or 1440 and 1920), soft.",
        },
        expression="Humanize the ocarina, flute and oboe (timing_ticks 10, velocity variation "
        "6, phrase dynamics 12) with 120-tick breaths; the source sways its tempo, so push "
        "phrase peaks a touch late. Keep guitar and harpsichord tight (timing_ticks 6, "
        "velocity variation 4); the harp gets velocity variation 6 and phrase dynamics 8.",
    ),
    Template(
        id="old-realm-island-town",
        name="Old Realm: Island Town",
        summary="Driving 4/4 A-minor theme for a mystic island town: two harps in canon on a "
        "rising three-note figure, a high ocarina call, bells on the downbeat, low string "
        "drones, a timpani ostinato over long tonic and subdominant pedals, a flute side tune "
        "and bongo eighths in the outro.",
        mood="mysterious, restless, hopeful; sea wind and old magic",
        setting="an island town of mages and rangers, a misty harbour, a ruined college",
        tempo_range=(156, 184),
        default_tempo=172,
        meter=(4, 4),
        mode="aeolian",
        default_tonic="A",
        alternative_modes=("dorian",),
        parts=(
            _part(
                "melody",
                "ocarina",
                "Ocarina",
                "retro.ocarina",
                -5,
                0.1,
                1,
                "The call: a high note on the downbeat, a drop of a 4th or 5th, then quick "
                "eighths that climb and turn back; every other bar ends on a long note. "
                "Stay between E4 and C6. Anchor strong beats and held notes to the current "
                "chord; keep non-chord tones brief, weak-beat passing notes that resolve "
                "by step before the next strong beat.",
                low=64,
                high=84,
            ),
            _part(
                "countermelody",
                "flute",
                "Flute",
                "retro.wooden_flute",
                -7,
                -0.3,
                1,
                "A woody side voice: in A it answers with three rising chord tones (one "
                "per beat); in C and the outro it carries its own tune of long chord tones "
                "ornamented by a brief neighbour turn that resolves. Do not hold scale "
                "steps against the pad merely because they are in key.",
                low=64,
                high=81,
            ),
            _part(
                "accompaniment",
                "harp1",
                "Harp",
                "retro.harp",
                -8,
                -0.35,
                1,
                "The canon's leader: three rising chord-tone eighths on beat 1, then rest; "
                "the next bar changes inversion or falls back. Use the chord-tone examples "
                "in patterns, not three consecutive scale steps. Avoid recurring F against "
                "the pad's E over Am or E major.",
                low=59,
                high=76,
            ),
            _part(
                "accompaniment",
                "harp2",
                "Harp Echo",
                "retro.harp",
                -10,
                0.35,
                1,
                "The canon's follower: the same three-note figure two beats later (on beat 3), "
                "panned to the other side, so the bar ripples left then right. Check the "
                "echo against the chord and melody sounding at its own entrance; do not "
                "repeat a dissonance just to preserve imitation.",
                low=59,
                high=79,
            ),
            _part(
                "pad",
                "pad",
                "Halo Pad",
                "retro.halo_pad",
                -12,
                0.0,
                4,
                "The misty bed: in the intro it plays the chords with a slow falling line on "
                "top together with the harpsichord; later it holds soft chords, two to four "
                "voices, entering on the downbeat.",
                low=45,
                high=76,
            ),
            _part(
                "bass",
                "strings",
                "Low Strings",
                "retro.warm_strings",
                -9,
                0.0,
                2,
                "Very low held roots in octaves, a bar or a whole pedal at a time; they carry "
                "the long tonic and subdominant pedals.",
                low=33,
                high=52,
            ),
            _part(
                "percussion",
                "timpani",
                "Timpani",
                "retro.timpani",
                -8,
                0.0,
                1,
                "Only over the pedals: the root on beat 1 and the 'and' of 2, the 3rd or 5th on "
                "beat 4, with a four-sixteenth roll into every second bar.",
                low=45,
                high=52,
            ),
            _part(
                "percussion",
                "bells",
                "Tubular Bells",
                "retro.tubular_bells",
                -10,
                0.15,
                1,
                "A toll on the root at the downbeat of every second bar in the tune sections, "
                "sometimes a second toll an octave up on beat 3.",
                low=60,
                high=77,
            ),
            _part(
                "accompaniment",
                "harpsichord",
                "Harpsichord",
                "retro.harpsichord",
                -10,
                0.2,
                4,
                "Only in the intro and the second half of the outro: the chords and the slow "
                "falling line, doubled with the pad.",
                low=45,
                high=76,
            ),
            _part(
                "percussion",
                "bongos",
                "Bongos",
                "gm.drums",
                -9,
                0.25,
                1,
                "GM drum kit, outro only: running eighths alternating a high bongo (60) and a "
                "muted conga (62), the first of each beat a little louder.",
                low=60,
                high=62,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                8,
                ("i", "bVI", "i", "bVII", "i", "bVI", "V", "V"),
                "Harpsichord and pad together: chords with a slow falling line on top.",
                layers=(
                    _rest("ocarina"),
                    _rest("flute"),
                    _rest("harp1"),
                    _rest("harp2"),
                    _rest("strings"),
                    _rest("timpani"),
                    _rest("bells"),
                    _rest("bongos"),
                ),
            ),
            SectionPlan(
                "A",
                16,
                (
                    "i",
                    "bVI",
                    "i",
                    "bVII",
                    "i",
                    "bVI",
                    "V",
                    "V",
                    "i",
                    "bVI",
                    "i",
                    "bVII",
                    "i",
                    "bVI",
                    "V",
                    "V",
                ),
                "The harps' canon starts, the low strings and bells come in and the ocarina "
                "calls; halfway the flute answers with rising chord tones.",
                layers=(
                    _exit("harpsichord", 2, "lets the harps take over"),
                    _enter("flute", 9, "rising chord-tone answers in the ocarina's gaps"),
                    _rest("timpani"),
                    _rest("bongos"),
                ),
            ),
            SectionPlan(
                "B",
                12,
                ("i", "i", "i", "i", "iv", "iv", "i", "i", "bVII", "bVI", "V", "V"),
                "The tonic pedal: the timpani ostinato drives under shorter ocarina calls and "
                "the canon; the pad holds.",
                layers=(
                    _play("timpani", "ostinato over the pedal"),
                    _rest("flute"),
                    _rest("harpsichord"),
                    _rest("bongos"),
                ),
            ),
            SectionPlan(
                "C",
                8,
                ("iv", "iv", "iv", "iv", "bVII", "bVII", "i", "i"),
                "The subdominant pedal: the flute's own tune of long notes; the ocarina and the "
                "echo harp rest, the timpani keep going.",
                layers=(
                    _play("flute", "its own tune"),
                    _rest("ocarina"),
                    _rest("harp2"),
                    _rest("harpsichord"),
                    _rest("bongos"),
                ),
            ),
            SectionPlan(
                "A'",
                8,
                ("i", "bVI", "i", "bVII", "i", "bVI", "V", "V"),
                "The ocarina's call returns over the full canon and bells.",
                layers=(
                    _rest("timpani"),
                    _rest("harpsichord"),
                    _rest("bongos"),
                ),
            ),
            SectionPlan(
                "Outro",
                12,
                ("iv", "bVII", "i", "i", "iv", "bVII", "i", "i", "iv", "bVII", "i", "i"),
                "Bongo eighths drive the flute's tune over the canon; the harpsichord returns "
                "and the ocarina gives a last call before the loop.",
                layers=(
                    _play("bongos", "running eighths"),
                    _enter("harpsichord", 5, "the chords return"),
                    _exit("ocarina", 9, "a last call"),
                    _rest("timpani"),
                ),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="A short restless call built on a drop and a climb; harmonic minor (G sharp "
        "over the V chord) for an old, eastern-tinged colour. Held notes and strong beats "
        "belong to the sounding chord. Resolve brief passing or neighbour tones by step; "
        "do not sustain A against the E chord's G sharp.",
        accompaniment="Two harps in canon are the engine; long low pedals, timpani and bells "
        "give it weight. Build the canon from each chord's triad, with different inversions "
        "for variety; a note being in the scale does not make it consonant with the pad. "
        "The bongos only in the outro.",
        dos=(
            "Keep the harp canon going in every tune section",
            "Hold the low strings through each pedal",
            "Raise the 7th (G sharp) over the V chord",
            "Check both harps, the pad and the active wind together at each chord change; "
            "strong beats and held wind notes should agree with that chord",
            "Render and audition the combined voices, especially Am and E-major bars; "
            "validation success alone does not prove the harmony sounds cohesive",
        ),
        donts=(
            "No drum kit: timpani, bells and bongos only",
            "Keep every part at or below C6 so the high end never turns shrill",
            "Don't let the flute and ocarina play tunes at the same time",
            "Don't repeat E-F-G or E-F-G sharp harp figures over a sustained E; avoid "
            "exposed semitone or minor-ninth clashes with the pad",
            _ORIGINAL,
        ),
        patterns={
            "harp canon (ticks)": "Leader: three eighths at 0, 480, 960 (about 400 each). "
            "Echo: the same three at 1920, 2400, 2880. Choose pitches from the current "
            "chord, using the chord-tone examples below; preserve the rhythm, not a fixed "
            "scale fragment across every harmony.",
            "harp chord-tone examples (MIDI)": "In the default key of A: Am C4-E4-A4 "
            "(60,64,69) or E4-A4-C5 (64,69,72); F C4-F4-A4 (60,65,69); "
            "G B3-D4-G4 (59,62,67); E B3-E4-G sharp4 (59,64,68); "
            "Dm D4-F4-A4 (62,65,69). Transpose with the key and keep each part in range.",
            "timpani (ticks)": "Root at 0 and 1440, 3rd or 5th at 2880; roll of sixteenths at "
            "2880, 3120, 3360, 3600 into every second bar.",
            "bells (ticks)": "Root at 0 of every second bar (about 600); optional octave at 1920.",
            "bongos (ticks)": "Eighths at 0, 480, ... 3360 alternating 60 and 62, about 100 "
            "each; louder on each beat.",
        },
        expression="Humanize the ocarina and flute (timing_ticks 10, velocity variation 6, "
        "phrase dynamics 10) with 120-tick breaths. Keep both harps tight (timing_ticks 4, "
        "velocity variation 5) with different seeds. Timpani and bongos: timing_ticks 4, "
        "velocity variation 6. Leave pad and low strings unhumanized.",
    ),
)


RETRO_GAMES: Final[tuple[Template, ...]] = (
    Template(
        id="retro-8bit-overworld",
        name="8-bit Overworld Adventure",
        summary="Chiptune adventure theme in the 8-bit console style: a square-wave hook, a "
        "second square that changes job each section (harmony, echo, arpeggios), a walking "
        "triangle-style bass and a noise-channel kit, with an intro groove, a break and a "
        "turnaround into the loop.",
        mood="bright, brave, bouncy",
        setting="an overworld map, the first adventure",
        tempo_range=(130, 168),
        default_tempo=150,
        meter=(4, 4),
        mode="ionian",
        default_tonic="C",
        alternative_modes=("mixolydian", "dorian"),
        parts=(
            _part(
                "melody",
                "pulse1",
                "Square Lead 1",
                "retro.square_lead",
                -6,
                0.1,
                1,
                "One note at a time (chip channel). The hook: dotted quarter, eighth, two "
                "quarters, answered at other pitches; heroic 4th/5th leaps, short repeated "
                "notes for energy, a long note to end every second bar. Stay between C4 and C6.",
                low=60,
                high=84,
            ),
            _part(
                "countermelody",
                "pulse2",
                "Square Lead 2",
                "retro.square_lead",
                -11,
                -0.25,
                1,
                "The second chip channel changes job each section: a 3rd or 6th under the "
                "hook in A, an echo of the lead an eighth late in A', fast chord arpeggios in "
                "the intro, B and the break.",
                low=52,
                high=79,
            ),
            _part(
                "bass",
                "triangle",
                "Triangle Bass",
                "retro.synth_bass",
                -6,
                0.0,
                1,
                "Triangle-channel bass: root eighths jumping the octave, walking by step into "
                "the next chord on the last beat.",
                low=33,
                high=57,
            ),
            _part(
                "percussion",
                "noise",
                "Noise Drums",
                "gm.drums",
                -12,
                0.0,
                1,
                "GM drum kit standing in for the noise channel, one hit at a time: kick 36, "
                "snare 38, closed hat 42, open hat 46.",
                low=36,
                high=46,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("I", "IV", "I", "V"),
                "The groove before the tune: square-2 arpeggios and the triangle bass, hats "
                "joining in bar 3.",
                layers=(_rest("pulse1"), _enter("noise", 3, "hat ticks, snare fill into A")),
            ),
            SectionPlan(
                "A",
                8,
                ("I", "V", "vi", "IV", "I", "V", "IV", "V"),
                "The hook; square 2 harmonises a 3rd or 6th below.",
            ),
            SectionPlan(
                "A'",
                8,
                ("I", "V", "vi", "IV", "I", "iii", "IV", "V"),
                "The hook again with a new ending; square 2 becomes an echo an eighth late.",
            ),
            SectionPlan(
                "B",
                8,
                ("IV", "V", "iii", "vi", "IV", "V", "bVI", "bVII"),
                "Bridge, louder: the lead climbs to its peak, square 2 arpeggiates; the "
                "bVI-bVII lift launches the return.",
            ),
            SectionPlan(
                "Break",
                4,
                ("vi", "IV", "ii", "V"),
                "The lead rests: square 2 plays a fragment of the hook over the walking bass; "
                "the drums drop out and come back with a snare roll.",
                layers=(_rest("pulse1"), _enter("noise", 4, "snare roll into the return")),
            ),
            SectionPlan(
                "A''",
                8,
                ("I", "V", "vi", "IV", "I", "V", "IV", "I"),
                "The hook a last time, square 2 back on harmony.",
            ),
            SectionPlan(
                "Turnaround",
                2,
                ("IV", "V"),
                "Both squares run up the scale in 3rds into bar 1 of the loop.",
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Catchy 2-bar hook with a rhythm you can whistle; vary its ending each time and "
        "save the highest note for B.",
        accompaniment="Only 4 voices, like the hardware: every part one note at a time. Square "
        "2 never doubles the lead in unison.",
        dos=(
            "Keep every part monophonic",
            "Start with an intro groove before the tune",
            "Give square 2 a new job each section: harmony, echo, arpeggio",
            "Walk the bass by step into each new chord",
            "Fill with the snare at the end of every fourth bar",
            "Play B louder than A",
        ),
        donts=(
            "No pads or sustained chords",
            "Keep every pitched part at or below C6 so the squares never turn shrill",
            "Don't let both squares play the same note at the same time",
            _ORIGINAL,
        ),
        patterns={
            "lead hook (ticks)": "Bar 1: 0 (1440), 1440 (480), 1920 (960), 2880 (960). Bar 2: "
            "the same rhythm a step higher, or one long note from 0 (about 3600).",
            "square 2 arpeggio (ticks)": "Every 120: root, 3rd, 5th, octave repeating, 110 long.",
            "square 2 echo (ticks)": "Copy the lead 240 ticks late, 25 softer.",
            "triangle bass (ticks)": "Eighths: root at 0, 960, 1920; octave above at 480, "
            "1440, 2400; at 2880 and 3360 two steps walking to the next root.",
            "noise kit (ticks)": "Kick 36 at 0 and 1920, snare 38 at 960 and 2880, closed hat "
            "42 on the other eighths; open hat 46 at 3360 every second bar.",
            "fill (ticks)": "Every fourth bar: snare 38 at 2880, 3120, 3360, 3600.",
            "turnaround (ticks)": "Eight eighths from 0 climbing the scale; square 2 a 3rd under.",
        },
        expression="Chip music is tight: humanize only velocity (timing_ticks 0, "
        "velocity_variation 4, phrase_dynamics 8) with four-bar swells. On lead notes of a "
        "half note or longer, add a delayed vibrato with set_automation on modulation (0 for "
        "the first 240 ticks, then 40) and an optional pitchBend scoop (-2048 to 0 over 90 "
        "ticks).",
    ),
    Template(
        id="retro-8bit-dungeon",
        name="8-bit Dungeon / Cave",
        summary="Tense chiptune maze music: a minor square-wave riff over a creeping bass and "
        "nervous arpeggios, opening on a heartbeat intro, with a phrygian B, a bare break "
        "and a short tag back into the loop.",
        mood="tense, puzzling, claustrophobic",
        setting="dungeon, cave, labyrinth",
        tempo_range=(110, 140),
        default_tempo=124,
        meter=(4, 4),
        mode="aeolian",
        default_tonic="E",
        alternative_modes=("phrygian", "dorian"),
        parts=(
            _part(
                "melody",
                "pulse1",
                "Square Lead",
                "retro.square_lead",
                -7,
                0.1,
                1,
                "Short riff-like phrases with chromatic neighbour notes; the riff repeats with "
                "one note changed each time. Stay at or below C6.",
                low=57,
                high=84,
            ),
            _part(
                "accompaniment",
                "pulse2",
                "Square Arpeggio",
                "retro.square_lead",
                -13,
                -0.25,
                1,
                "Sixteenth-note arpeggios of the bar's chord; in A' it echoes the riff an "
                "eighth late instead.",
                low=52,
                high=76,
            ),
            _part(
                "bass",
                "triangle",
                "Triangle Bass",
                "retro.synth_bass",
                -6,
                0.0,
                1,
                "Steady eighths creeping by half steps between chord roots; never a leap "
                "bigger than a 4th.",
                low=28,
                high=52,
            ),
            _part(
                "percussion",
                "noise",
                "Noise Drums",
                "gm.drums",
                -13,
                0.0,
                1,
                "GM drum kit as the noise channel, sparse: a heartbeat of kick 36, a snare 38 "
                "on the and of 3, closed hat 42 ticks.",
                low=36,
                high=46,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("i", "i", "bVI", "V"),
                "A heartbeat kick and the creeping bass; the arpeggio slides in at bar 3.",
                layers=(_rest("pulse1"), _enter("pulse2", 3, "arpeggios slide in")),
            ),
            SectionPlan("A", 8, ("i", "i", "bVI", "V", "i", "i", "iv", "V"), "The riff."),
            SectionPlan(
                "A'",
                8,
                ("i", "bVI", "iv", "V", "i", "bVI", "bII", "V"),
                "The riff varied; square 2 echoes it an eighth late.",
            ),
            SectionPlan(
                "B",
                8,
                ("iv", "iv", "i", "i", "bVI", "bII", "V", "V"),
                "Deeper and louder: the riff moves down a 4th, the bII adds menace.",
            ),
            SectionPlan(
                "Break",
                4,
                ("i", "bII", "i", "bII"),
                "Only the arpeggio and the bass; the riff returns in the last bar.",
                layers=(
                    _rest("noise"),
                    _enter("pulse1", 4, "a pickup back into the riff"),
                ),
            ),
            SectionPlan("A''", 8, ("i", "i", "bVI", "V", "i", "i", "iv", "V"), "The riff."),
            SectionPlan(
                "Tag",
                2,
                ("bII", "V"),
                "Both squares fall chromatically onto the dominant; bar 1 of the loop follows.",
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="A minor riff with a hooky rhythm; one changed note per repeat keeps it alive.",
        accompaniment="The arpeggio never stops outside the intro; the bass never leaps more "
        "than a 4th.",
        dos=(
            "Keep every part monophonic",
            "Open with the heartbeat intro before the riff",
            "Fill with the snare at the end of every fourth bar",
            "Change one note of the riff each time it repeats",
            "Play B louder than A",
            "Loop seamlessly: the player hears it for minutes",
        ),
        donts=(
            "Keep every pitched part at or below C6",
            "Don't let both squares play the same note at the same time",
            _ORIGINAL,
        ),
        patterns={
            "riff (ticks)": "Eighths at 0, 480, 960, a quarter at 1440, a chromatic neighbour "
            "at 2400 and back at 2880 (about 420 each).",
            "arpeggio (ticks)": "Every 240: root, 3rd, 5th, 3rd; 220 long.",
            "bass (ticks)": "Eighths from 0; on the last two eighths (2880, 3360) creep by "
            "half steps to the next root.",
            "heartbeat (ticks)": "Kick 36 at 0 and 240, again at 1920 and 2160; snare 38 at "
            "2400; hat 42 at 960 and 2880.",
            "tag (ticks)": "Four quarters from 0 falling by half steps onto the 5th.",
            "fill (ticks)": "Every fourth bar: snare 38 at 3120 and 3600, kick 36 at 3360.",
        },
        expression="Keep chip parts tight: humanize velocity only (timing_ticks 0, "
        "velocity_variation 3, phrase_dynamics 6) with four-bar swells. Delayed vibrato on "
        "long lead notes with set_automation on modulation (0 for 240 ticks, then 30).",
    ),
    Template(
        id="retro-16bit-jrpg-town",
        name="16-bit JRPG Village",
        summary="Cosy 16-bit era role-playing village: a music-box and harp intro, a flute "
        "tune answered by oboe and marimba, ringing harp arpeggios, pizzicato oom-pah, warm "
        "strings in the bridge and a walking bass.",
        mood="cosy, homely, a little bittersweet",
        setting="hometown village, inn, item shop",
        tempo_range=(92, 120),
        default_tempo=104,
        meter=(4, 4),
        mode="ionian",
        default_tonic="F",
        alternative_modes=("mixolydian", "lydian"),
        parts=(
            _part(
                "melody",
                "flute",
                "Flute",
                "retro.wooden_flute",
                -4,
                0.1,
                1,
                "Sweet, singable tune in 4-bar phrases built on one hook rhythm (dotted "
                "quarter, eighth, two quarters); a long note ends each phrase. Stay at or "
                "below C6.",
                low=65,
                high=84,
            ),
            _part(
                "countermelody",
                "oboe",
                "Oboe",
                "retro.oboe",
                -9,
                -0.25,
                1,
                "Answers the flute in the gaps of A' and sings a slow line under it in B.",
                low=60,
                high=79,
            ),
            _part(
                "countermelody",
                "marimba",
                "Marimba",
                "retro.marimba",
                -11,
                0.35,
                2,
                "Short two-note answers at phrase ends; carries the tune in the interlude.",
                low=60,
                high=84,
            ),
            _part(
                "accompaniment",
                "harp",
                "Harp",
                "retro.harp",
                -10,
                -0.35,
                4,
                "Rising broken chords in eighths; every note rings until it is plucked again "
                "or the bar ends.",
                low=48,
                high=79,
            ),
            _part(
                "accompaniment",
                "pizz",
                "Pizzicato Strings",
                "retro.pizzicato",
                -10,
                0.2,
                3,
                "Oom-pah: bass note on 1 and 3, a short chord on 2 and 4.",
                low=48,
                high=72,
            ),
            _part(
                "pad",
                "strings",
                "Strings",
                "retro.warm_strings",
                -14,
                0.0,
                3,
                "Soft held chords in B and under the last A only.",
                low=48,
                high=76,
            ),
            _part(
                "bass",
                "bass",
                "Acoustic Bass",
                "retro.acoustic_bass",
                -9,
                0.0,
                1,
                "Root-5th quarter notes that walk by step into each new chord.",
                low=28,
                high=52,
            ),
            _part(
                "accompaniment",
                "musicbox",
                "Music Box",
                "retro.music_box",
                -13,
                0.3,
                1,
                "A sparkling line of eighths in the intro and interlude, quarter-note "
                "sparkles at the end.",
                low=72,
                high=84,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("IVmaj7", "iii7", "ii7", "Vsus4"),
                "Music box and ringing harp alone; the bass steps in at bar 3.",
                layers=(
                    _rest("flute"),
                    _rest("oboe"),
                    _rest("marimba"),
                    _rest("pizz"),
                    _rest("strings"),
                    _enter("bass", 3),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("I", "vi", "IV", "V", "I", "vi", "ii", "V"),
                "The village tune over pizzicato and harp; marimba answers at phrase ends.",
                layers=(
                    _exit("musicbox", 2, "hands over to the flute"),
                    _rest("oboe"),
                    _rest("strings"),
                ),
            ),
            SectionPlan(
                "A'",
                8,
                ("I", "vi", "IV", "V", "I", "iii", "IV", "V"),
                "The tune again with a new ending; the oboe answers in its gaps.",
                layers=(_rest("musicbox"), _rest("strings"), _rest("marimba")),
            ),
            SectionPlan(
                "B",
                8,
                ("IVmaj7", "iii7", "vi", "I", "IVmaj7", "iii7", "ii7", "Vsus4"),
                "Warmth: strings come in, the flute climbs to its highest note, the oboe "
                "sings under it; a little louder.",
                layers=(_rest("musicbox"), _rest("pizz"), _rest("marimba")),
            ),
            SectionPlan(
                "Interlude",
                4,
                ("vi", "IV", "ii", "V"),
                "The flute rests: marimba and music box trade the hook over the harp.",
                layers=(
                    _rest("flute"),
                    _rest("oboe"),
                    _rest("strings"),
                    _rest("pizz"),
                ),
            ),
            SectionPlan(
                "A''",
                8,
                ("I", "vi", "IV", "V", "IV", "V", "I", "V"),
                "Everyone home: the tune with strings underneath.",
                layers=(_rest("musicbox"),),
            ),
            SectionPlan(
                "Coda",
                2,
                ("IVmaj7", "Vsus4"),
                "Music box sparkles over held chords; the loop begins again.",
                layers=(_rest("flute"), _rest("oboe"), _rest("pizz")),
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Simple and warm, one hook rhythm answered at other pitches; the major 7th "
        "chords in B give the 16-bit era sweetness.",
        accompaniment="Bouncy and light: harp rings, pizzicato bounces, nothing louder than "
        "the flute.",
        dos=(
            "Open with the music box and harp before the tune",
            "Let every harp note ring until it is plucked again",
            "Walk the bass by step into each new chord",
            "Use maj7 and sus4 colours",
            "Let the oboe and marimba answer, never talk over the flute",
            "Keep the loop around 60-90 seconds",
        ),
        donts=(
            "No drums",
            "Keep every part at or below C6 so the flute and music box never turn shrill",
            "Don't let flute and oboe play tunes at the same time",
            _ORIGINAL,
        ),
        patterns={
            "flute hook (ticks)": "0 (1440), 1440 (480), 1920 (960), 2880 (960); the next bar "
            "answers it at another pitch or holds one long note.",
            "harp (ticks)": "Eighths at 0, 480 ... 3360 rising root, 5th, octave, 3rd, then "
            "falling; each rings to the bar end or until re-plucked, at most four at once.",
            "pizzicato (ticks)": "Bass note at 0 and 1920, chord at 960 and 2880, about 300 long.",
            "bass walk (ticks)": "Root at 0, 5th at 1920 (900 each); at 2880 a step toward "
            "the next root.",
            "marimba answer (ticks)": "Two notes at 2880 and 3360 in the bar a flute phrase ends.",
            "music box (ticks)": "Eighths from 0, chord tones and passing notes, 400 long.",
        },
        expression="Flute: humanize (legato 0.85, timing_ticks 12, breath_ticks 160, "
        "phrase_dynamics 10) and shape_expression (vibrato_depth 30) with four-bar swells. "
        "Oboe the same with another seed. Harp, pizzicato and marimba: humanize timing_ticks "
        "6, velocity_variation 5. Leave strings unhumanized.",
    ),
    Template(
        id="retro-16bit-jrpg-battle",
        name="16-bit JRPG Battle",
        summary="Driving 16-bit era turn-based battle theme: an orchestra-hit and drum-roll "
        "intro, a synth-brass hook, overdrive guitar stabs, synth-string runs, octave synth "
        "bass and a full drum kit with fills, a breakdown and a turnaround into the loop.",
        mood="exciting, energetic, confident",
        setting="random encounters, standard battles",
        tempo_range=(150, 176),
        default_tempo=162,
        meter=(4, 4),
        mode="aeolian",
        default_tonic="D",
        alternative_modes=("dorian", "phrygian"),
        parts=(
            _part(
                "melody",
                "brass",
                "Synth Brass",
                "retro.synth_brass",
                -5,
                0.1,
                2,
                "Punchy hook: syncopated eighths rising in sequence, a held note at each phrase "
                "peak. Stay at or below C6.",
                low=58,
                high=84,
            ),
            _part(
                "accompaniment",
                "guitar",
                "Overdrive Guitar",
                "retro.overdrive_guitar",
                -10,
                -0.3,
                2,
                "Power-chord stabs (root + 5th) on the off-beats; palm-muted eighths in the "
                "breakdown.",
                low=40,
                high=67,
            ),
            _part(
                "pad",
                "strings",
                "Synth Strings",
                "retro.synth_strings",
                -13,
                0.3,
                3,
                "A fast scale run into every section, held chords otherwise; the tune in the "
                "breakdown.",
                low=48,
                high=84,
            ),
            _part(
                "bass",
                "bass",
                "Synth Bass",
                "retro.synth_bass",
                -6,
                0.0,
                1,
                "Driving octave-jumping eighths, walking into each new chord.",
                low=26,
                high=52,
            ),
            _part(
                "percussion",
                "drums",
                "Drum Kit",
                "gm.drums",
                -9,
                0.0,
                3,
                "GM drum kit: kick 36, snare 38, closed hat 42, toms 45, 47, 48, 50 for fills, "
                "crash 49 on section downbeats.",
                low=36,
                high=50,
            ),
            _part(
                "accompaniment",
                "hits",
                "Orchestra Hit",
                "retro.orchestra_hit",
                -12,
                0.0,
                3,
                "Chord stabs in the intro and on the downbeat of each new section.",
                low=48,
                high=72,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("i", "bVII", "bVI", "V"),
                "Orchestra hits and a snare build, a string run in the last bar; the hook waits.",
                layers=(_rest("brass"), _rest("guitar"), _enter("bass", 3, "eighths start")),
            ),
            SectionPlan(
                "A",
                8,
                ("i", "bVII", "bVI", "bVII", "i", "bVII", "bVI", "V"),
                "The hook over the full band.",
                layers=(_exit("hits", 2),),
            ),
            SectionPlan(
                "A'",
                8,
                ("i", "bVII", "bVI", "bVII", "iv", "bVII", "bVI", "V"),
                "The hook a step higher in sequence, a new ending.",
                layers=(_rest("hits"),),
            ),
            SectionPlan(
                "B",
                8,
                ("iv", "bVII", "bIII", "bVI", "iv", "bVII", "V", "V"),
                "Counter-attack, louder: long brass notes over driving bass and drums.",
                layers=(_exit("hits", 2),),
            ),
            SectionPlan(
                "Breakdown",
                4,
                ("bVI", "bVII", "bVI", "bVII"),
                "The brass rests: strings take a short tune over palm-muted guitar and toms.",
                layers=(_rest("brass"), _rest("hits")),
            ),
            SectionPlan(
                "A''",
                8,
                ("i", "bVII", "bVI", "bVII", "i", "bVII", "bVI", "V"),
                "The hook a last time.",
                layers=(_exit("hits", 2),),
            ),
            SectionPlan(
                "Turnaround",
                2,
                ("bVI", "V"),
                "Unison run and a tom fill back to A (the intro plays once).",
                layers=(_rest("hits"),),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="A hook you remember after one fight: repeated rhythm, rising sequence, held "
        "peak notes.",
        accompaniment="Bass and kick lock together; guitar fills the off-beats; strings run "
        "into every section.",
        dos=(
            "Build the intro from hits and a snare roll before the hook",
            "Loop from the end of the turnaround back to A (skip the intro)",
            "Use the bVI-bVII-i drive",
            "Tom or snare fill at the end of every fourth bar",
            "Crash on every section downbeat",
            "Play B louder than A",
        ),
        donts=(
            "Keep every pitched part at or below C6",
            "Don't let the strings and brass play tunes at the same time",
            _ORIGINAL,
        ),
        patterns={
            "brass hook (ticks)": "Eighths at 0, 480, 1440, 1920 (420 each), a held note at "
            "2400 (1300); the next bar repeats the rhythm a step higher.",
            "guitar stabs (ticks)": "Root + 5th at 480, 1440, 2400, 3360 (about 300).",
            "bass (ticks)": "Eighths from 0 alternating root and octave; the last two "
            "eighths walk to the next root.",
            "kit (ticks)": "Kick 36 at 0, 1440, 1920; snare 38 at 960 and 2880; hat 42 every "
            "eighth; crash 49 at 0 of each section.",
            "fill (ticks)": "Every fourth bar: toms 50, 48, 47, 45 at 2880, 3120, 3360, 3600.",
            "string run (ticks)": "In the bar before a section: sixteenths from 1920 up the "
            "scale an octave.",
        },
        expression="Brass: humanize (legato 0.75, timing_ticks 6, phrase_dynamics 10) and "
        "shape_expression on held peak notes (long_note_ticks 960, vibrato_depth 30). Bass "
        "and drums: humanize timing_ticks 3, velocity_variation 6 (tight). Strings: "
        "shape_expression swells into each section.",
    ),
    Template(
        id="retro-16bit-boss",
        name="16-bit Boss Battle",
        summary="Climactic boss fight in dark phrygian: tolling bells and choir in the intro, "
        "church organ theme, galloping distortion-guitar riff, war taiko under a full kit, a "
        "bare riff break and a slam back into the loop.",
        mood="epic, menacing, desperate",
        setting="final boss, demon lord, the tower's top",
        tempo_range=(132, 168),
        default_tempo=148,
        meter=(4, 4),
        mode="phrygian",
        default_tonic="C",
        alternative_modes=("aeolian", "locrian"),
        parts=(
            _part(
                "melody",
                "organ",
                "Church Organ",
                "retro.church_organ",
                -6,
                0.0,
                3,
                "Grand theme in octaves and 5ths; long notes over the riff. Stay at or below C6.",
                low=48,
                high=84,
            ),
            _part(
                "accompaniment",
                "guitar",
                "Distortion Guitar",
                "retro.distortion_guitar",
                -9,
                -0.3,
                2,
                "Galloping riff (eighth + two sixteenths) on root/5th with b2 neighbour notes.",
                low=40,
                high=64,
            ),
            _part(
                "pad",
                "choir",
                "Choir",
                "retro.choir",
                -10,
                0.3,
                4,
                "Choir 'aah' chords in the intro, on section changes and at peaks.",
                low=48,
                high=76,
            ),
            _part(
                "bass",
                "bass",
                "Synth Bass",
                "retro.synth_bass",
                -7,
                0.0,
                1,
                "Doubles the riff an octave lower.",
                low=24,
                high=48,
            ),
            _part(
                "percussion",
                "drums",
                "Drum Kit",
                "gm.drums",
                -9,
                0.0,
                3,
                "GM drum kit: double-time kick 36 and snare 38, crash 49 on downbeats, toms "
                "45-50 for fills.",
                low=36,
                high=50,
            ),
            _part(
                "percussion",
                "taiko",
                "Taiko",
                "retro.taiko",
                -9,
                0.0,
                1,
                "War drums: low hits on 1 and 3 in the intro and the C section.",
                low=36,
                high=55,
            ),
            _part(
                "percussion",
                "bells",
                "Tubular Bells",
                "retro.tubular_bells",
                -10,
                0.2,
                1,
                "A doom toll on the root in the intro and at the start of C.",
                low=60,
                high=72,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("i", "bII", "i", "bII"),
                "Bells toll over choir and taiko; the guitar riff starts at bar 3.",
                layers=(
                    _rest("organ"),
                    _rest("bass"),
                    _rest("drums"),
                    _enter("guitar", 3, "the riff starts"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("i", "bII", "i", "bII", "i", "bVII", "bVI", "bII"),
                "Riff and organ theme.",
                layers=(_rest("taiko"), _rest("bells"), _exit("choir", 2)),
            ),
            SectionPlan(
                "A'",
                8,
                ("i", "bII", "i", "bVII", "i", "bVI", "bVII", "bII"),
                "The organ theme in octaves, the choir answers its peaks.",
                layers=(_rest("taiko"), _rest("bells")),
            ),
            SectionPlan(
                "B",
                8,
                ("iv", "bII", "bVII", "i", "iv", "bVI", "v°", "bII"),
                "The choir rises; louder.",
                layers=(_rest("taiko"), _rest("bells")),
            ),
            SectionPlan(
                "Break",
                4,
                ("i", "i", "bII", "bII"),
                "Only the riff, bass and kick; the organ comes back in the last bar.",
                layers=(
                    _rest("choir"),
                    _rest("taiko"),
                    _rest("bells"),
                    _enter("organ", 4, "a rising pickup"),
                ),
            ),
            SectionPlan(
                "C",
                8,
                ("bVI", "bVII", "i", "i", "bVI", "bVII", "bII", "bII"),
                "Desperate peak: bells toll again, taiko under the kit, organ at its highest.",
            ),
            SectionPlan(
                "Slam",
                2,
                ("bII", "i"),
                "Everyone hits the b2 then the root together and slams back into bar 1.",
                layers=(_rest("bells"),),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Big intervals (octaves, 5ths, a tritone once), slow against a fast riff.",
        accompaniment="Riff, bass and kick form one machine; the choir and bells only punctuate.",
        dos=(
            "Open with bells, choir and taiko before the riff",
            "Use the b2 (Db in C) everywhere",
            "Fill with toms at the end of every fourth bar",
            "Make the last bar slam back into bar 1",
        ),
        donts=(
            "No sweet major chords",
            "Keep every pitched part at or below C6",
            _ORIGINAL,
        ),
        patterns={
            "gallop riff (ticks)": "Each beat: eighth at 0, sixteenths at 480 and 720 (about "
            "200 each); b2 neighbour on the last sixteenth of beats 2 and 4.",
            "kit (ticks)": "Kick 36 every eighth, snare 38 at 960 and 2880, crash 49 at 0 of "
            "each section.",
            "taiko (ticks)": "Low hits at 0 and 1920; a double at 2880 and 3120 every second bar.",
            "bells (ticks)": "Root at 0 of every second bar, about 1500 long.",
            "fill (ticks)": "Every fourth bar: toms 50, 48, 47, 45 at 2880, 3120, 3360, 3600.",
        },
        expression="Guitar, bass, drums: humanize timing_ticks 3, velocity_variation 6. Organ: "
        "humanize timing_ticks 4, phrase_dynamics 10. Choir: shape_expression (base 80, peak "
        "125, swell 20, vibrato_depth 20).",
    ),
    Template(
        id="retro-16bit-world-map",
        name="16-bit World Map",
        summary="Sweeping 16-bit era world-map theme: a ringing harp and timpani-roll intro, "
        "heroic horn melody, running strings, brass fanfare answers, a flute countermelody "
        "in the bridge and a lift back into the loop.",
        mood="sweeping, heroic, open",
        setting="the airship / world map, setting off on the big journey",
        tempo_range=(100, 128),
        default_tempo=116,
        meter=(4, 4),
        mode="mixolydian",
        default_tonic="Bb",
        alternative_modes=("ionian", "lydian"),
        parts=(
            _part(
                "melody",
                "horn",
                "French Horn",
                "retro.french_horn",
                -3,
                0.1,
                1,
                "Heroic theme: rising 4ths and 5ths, one hook rhythm answered at other "
                "pitches, long notes at phrase peaks.",
                low=53,
                high=77,
            ),
            _part(
                "countermelody",
                "brass",
                "Brass Section",
                "retro.brass_section",
                -9,
                -0.2,
                3,
                "Fanfare answers in triads at phrase ends.",
                low=48,
                high=76,
            ),
            _part(
                "countermelody",
                "flute",
                "Flute",
                "retro.wooden_flute",
                -8,
                0.35,
                1,
                "A soaring counter-line of long notes over the horn in B; the tune in the "
                "interlude.",
                low=65,
                high=84,
            ),
            _part(
                "accompaniment",
                "strings",
                "Strings",
                "retro.strings",
                -9,
                0.3,
                3,
                "Running eighths (arpeggios and scale runs) that keep the journey moving.",
                low=48,
                high=84,
            ),
            _part(
                "accompaniment",
                "harp",
                "Harp",
                "retro.harp",
                -11,
                -0.35,
                4,
                "Rolled chords in the intro and interlude, every note left to ring.",
                low=43,
                high=79,
            ),
            _part(
                "bass",
                "bass",
                "Contrabass",
                "retro.contrabass",
                -9,
                0.0,
                1,
                "Half-note roots walking by step into each new chord.",
                low=28,
                high=50,
            ),
            _part(
                "percussion",
                "timpani",
                "Timpani",
                "retro.timpani",
                -10,
                0.0,
                1,
                "Root and 5th on the downbeats of phrase starts; a roll into A and B.",
                low=40,
                high=55,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("I", "bVII", "IV", "V"),
                "Ringing harp chords and a string swell; a timpani roll in the last bar.",
                layers=(
                    _rest("horn"),
                    _rest("brass"),
                    _rest("flute"),
                    _enter("timpani", 4, "roll into A"),
                ),
            ),
            SectionPlan(
                "A",
                8,
                ("I", "bVII", "IV", "I", "I", "bVII", "IV", "V"),
                "Departure: the horn theme over running strings.",
                layers=(_rest("brass"), _rest("flute"), _exit("harp", 2)),
            ),
            SectionPlan(
                "A'",
                8,
                ("I", "bVII", "IV", "I", "vi", "bVII", "IV", "V"),
                "The theme again with brass fanfares answering each phrase.",
                layers=(_rest("flute"), _rest("harp")),
            ),
            SectionPlan(
                "B",
                8,
                ("vi", "IV", "I", "V", "vi", "IV", "bVI", "bVII"),
                "Horizon, louder: the horn climbs to its peak, the flute soars above.",
                layers=(_rest("harp"),),
            ),
            SectionPlan(
                "Interlude",
                4,
                ("IV", "bVII", "IV", "V"),
                "The horn rests: flute tune over harp and soft strings.",
                layers=(_rest("horn"), _rest("brass"), _rest("timpani")),
            ),
            SectionPlan(
                "A''",
                8,
                ("I", "bVII", "IV", "I", "IV", "bVII", "V", "V"),
                "Onward: the full theme with fanfares.",
                layers=(_rest("flute"), _rest("harp")),
            ),
            SectionPlan(
                "Lift",
                2,
                ("bVI", "bVII"),
                "Brass and strings rise on bVI-bVII into the loop's first I.",
                layers=(_rest("flute"), _rest("harp")),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Heroic and wide; the bVII-IV-I mixolydian motion is the 'open sky' sound.",
        accompaniment="Strings never stop moving; brass only answers; the harp rings in the "
        "quiet sections.",
        dos=(
            "Open with ringing harp and a timpani roll before the horn",
            "Climb to the melody's highest note in B",
            "Use bVI-bVII-I for the big lift",
            "Walk the bass by step into each new chord",
        ),
        donts=(
            "Keep every part at or below C6",
            "Don't let the flute and horn both play the tune at once",
            _ORIGINAL,
        ),
        patterns={
            "horn hook (ticks)": "0 (1440), 1440 (480), 1920 (1900); the next bar answers a "
            "4th or 5th higher.",
            "strings (ticks)": "Eighths from 0: arpeggio up then a scale run down, 440 each.",
            "harp roll (ticks)": "Chord notes at 0, 60, 120, 180 from the bottom, each "
            "ringing to the bar end.",
            "brass answer (ticks)": "Triads at 2880 and 3360 of each phrase's last bar.",
            "timpani (ticks)": "Root at 0, 5th at 1920 at phrase starts; roll of sixteenths "
            "from 2880 in the bar before A and B.",
        },
        expression="Horn: humanize (legato 0.92, timing_ticks 10, breath_ticks 160) and "
        "shape_expression (base 92, peak 124, swell 12, vibrato_depth 30). Flute the same "
        "with another seed. Strings and harp: humanize timing_ticks 6.",
    ),
    Template(
        id="retro-platformer-stage",
        name="16-bit Platformer Stage",
        summary="Upbeat side-scrolling stage music: a drum-and-bass intro groove, a catchy "
        "saw lead, funky synth bass, electric piano stabs, steel-drum answers, a full drum "
        "kit, a bass breakdown and a turnaround into the loop.",
        mood="fast, sunny, cheeky",
        setting="a green hills / beach / carnival stage",
        tempo_range=(132, 160),
        default_tempo=144,
        meter=(4, 4),
        mode="dorian",
        default_tonic="A",
        alternative_modes=("ionian", "mixolydian"),
        parts=(
            _part(
                "melody",
                "lead",
                "Saw Lead",
                "retro.saw_lead",
                -7,
                0.1,
                1,
                "Syncopated hook with sixteenth pickups and a held peak note per phrase. Stay "
                "at or below C6.",
                low=60,
                high=84,
            ),
            _part(
                "countermelody",
                "steel",
                "Steel Drums",
                "retro.steel_drums",
                -11,
                0.35,
                2,
                "Bright answers in the melody's gaps.",
                low=60,
                high=84,
            ),
            _part(
                "accompaniment",
                "epiano",
                "Electric Piano",
                "retro.electric_piano",
                -11,
                -0.3,
                4,
                "Off-beat chord stabs (7th chords), short.",
                low=48,
                high=76,
            ),
            _part(
                "bass",
                "bass",
                "Synth Bass",
                "retro.synth_bass",
                -6,
                0.0,
                1,
                "Funky octave-jumping sixteenths with ghost notes; slides into each new chord.",
                low=28,
                high=55,
            ),
            _part(
                "percussion",
                "drums",
                "Drum Kit",
                "gm.drums",
                -10,
                0.0,
                3,
                "GM drum kit: kick 36, snare 38, closed hat 42, open hat 46, crash 49, toms 45-50.",
                low=36,
                high=50,
            ),
        ),
        form=(
            SectionPlan(
                "Intro",
                4,
                ("i7", "IV7", "i7", "IV7"),
                "Drums and bass lay down the groove; the electric piano joins at bar 3.",
                layers=(_rest("lead"), _rest("steel"), _enter("epiano", 3)),
            ),
            SectionPlan(
                "A",
                8,
                ("i7", "IV7", "i7", "IV7", "bIII", "IV", "v7", "IV"),
                "The hook.",
                layers=(_rest("steel"),),
            ),
            SectionPlan(
                "A'",
                8,
                ("i7", "IV7", "i7", "IV7", "bIII", "IV", "bVII", "IV"),
                "The hook again; steel drums answer in its gaps.",
            ),
            SectionPlan(
                "B",
                8,
                ("bVImaj7", "bVII", "i7", "IV7", "bVImaj7", "bVII", "IV", "V"),
                "Run! Louder, the lead climbs to its peak.",
            ),
            SectionPlan(
                "Breakdown",
                4,
                ("i7", "i7", "IV7", "IV7"),
                "Bass and drums alone; the lead comes back with a pickup in the last bar.",
                layers=(
                    _rest("steel"),
                    _rest("epiano"),
                    _enter("lead", 4, "sixteenth pickup"),
                ),
            ),
            SectionPlan(
                "A''",
                8,
                ("i7", "IV7", "i7", "IV7", "bIII", "IV", "v7", "IV"),
                "The hook with everyone.",
            ),
            SectionPlan(
                "Turnaround",
                2,
                ("bVII", "V"),
                "Unison stab run and a tom fill back to A.",
                layers=(_rest("steel"),),
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Short, cheeky, very rhythmic; the dorian i7-IV7 groove is the engine.",
        accompaniment="Funky and tight: everything short except the lead's peak notes.",
        dos=(
            "Start with the drum-and-bass groove before the hook",
            "Use 7th chords",
            "Fill at the end of every fourth bar",
            "Play B louder than A",
            "Keep the loop short (45-60 s)",
        ),
        donts=(
            "Keep every pitched part at or below C6 so the saw lead never turns shrill",
            _ORIGINAL,
        ),
        patterns={
            "lead hook (ticks)": "Sixteenth pickup at 3600 of the bar before; 0 (360), 480 "
            "(360), 1200 (240), 1440 (1300 held peak).",
            "bass (ticks)": "Sixteenths from 0: root, ghost (velocity 40), octave, root; "
            "slide by step into the next chord at 3600.",
            "epiano stabs (ticks)": "7th chords at 480, 1440, 2400, 3360 (about 200).",
            "kit (ticks)": "Kick 36 at 0, 1440, 1920; snare 38 at 960 and 2880; hat 42 "
            "every eighth, open hat 46 at 3360; crash 49 at section starts.",
            "fill (ticks)": "Every fourth bar: snare 38 at 2880, 3120, toms 48, 45 at 3360, 3600.",
        },
        expression="Lead: humanize (legato 0.75, timing_ticks 6) and pitchBend scoops into "
        "peak notes with set_automation. Bass and drums: humanize timing_ticks 3, "
        "velocity_variation 8 for groove.",
    ),
    Template(
        id="retro-puzzle-game",
        name="Retro Puzzle Game",
        summary="Bouncy, hypnotic puzzle-game loop: calliope/marimba tune, pizzicato chords, "
        "walking synth bass.",
        mood="playful, focused, hypnotic",
        setting="falling-block or match puzzle board, a menu screen",
        tempo_range=(120, 150),
        default_tempo=132,
        meter=(4, 4),
        mode="aeolian",
        default_tonic="A",
        alternative_modes=("dorian", "ionian"),
        parts=(
            _part(
                "melody",
                "lead",
                "Calliope Lead",
                "retro.calliope",
                -8,
                0.1,
                1,
                "Folk-dance-like tune in steady quarters and eighths; repeat the first "
                "phrase faster in the return.",
                low=60,
                high=84,
            ),
            _part(
                "countermelody",
                "marimba",
                "Marimba",
                "retro.marimba",
                -10,
                0.3,
                2,
                "Parallel 3rds under the melody in A', otherwise rests.",
                low=55,
                high=79,
            ),
            _part(
                "accompaniment",
                "pizz",
                "Pizzicato Strings",
                "retro.pizzicato",
                -10,
                -0.3,
                3,
                "Chord on beats 2 and 4.",
                low=48,
                high=72,
            ),
            _part(
                "bass",
                "bass",
                "Synth Bass",
                "retro.synth_bass",
                -7,
                0.0,
                1,
                "Root-5th on 1 and 3, walking notes in between.",
                low=28,
                high=52,
            ),
        ),
        form=(
            SectionPlan("A", 8, ("i", "V", "i", "V", "i", "iv", "V", "i"), "Tune."),
            SectionPlan("B", 8, ("iv", "i", "V", "i", "iv", "i", "V", "V"), "Answer."),
            SectionPlan("A'", 8, ("i", "V", "i", "V", "iv", "i", "V", "V"), "Tune with marimba."),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Simple minor dance tune, very regular so it does not distract from playing.",
        accompaniment="Steady oom-pah; never busier than the tune.",
        dos=("Make it loop seamlessly", "Keep velocities even-ish (60-95)"),
        donts=("No drums", _ORIGINAL),
        expression="Humanize lightly: timing_ticks 6, velocity_variation 4, legato 0.75 on the "
        "lead. No vibrato.",
    ),
    Template(
        id="retro-space-shooter",
        name="Retro Space Shooter",
        summary="Fast scrolling-shooter stage: saw lead, synth brass stabs, sixteenth "
        "synth bass, halo pad.",
        mood="fast, determined, electronic",
        setting="space stage, asteroid field, enemy fleet",
        tempo_range=(150, 180),
        default_tempo=168,
        meter=(4, 4),
        mode="aeolian",
        default_tonic="F",
        alternative_modes=("dorian", "phrygian"),
        parts=(
            _part(
                "melody",
                "lead",
                "Saw Lead",
                "retro.saw_lead",
                -7,
                0.1,
                1,
                "Soaring lead with long notes over the fast bass; sixteenth runs into peaks.",
                low=60,
                high=84,
            ),
            _part(
                "countermelody",
                "brass",
                "Synth Brass",
                "retro.synth_brass",
                -10,
                -0.25,
                3,
                "Off-beat chord stabs.",
                low=48,
                high=76,
            ),
            _part(
                "pad",
                "pad",
                "Halo Pad",
                "retro.halo_pad",
                -15,
                0.3,
                3,
                "Wide chords, one per 2 bars.",
                low=45,
                high=79,
            ),
            _part(
                "bass",
                "bass",
                "Synth Bass",
                "retro.synth_bass",
                -6,
                0.0,
                1,
                "Pulsing sixteenths on the root, octave jumps on beat 4.",
                low=26,
                high=52,
            ),
            _part(
                "percussion",
                "drums",
                "Synth Drum",
                "retro.synth_drum",
                -10,
                0.0,
                2,
                "Four-on-the-floor low hits, snare-like hits on 2 and 4.",
                low=36,
                high=64,
            ),
        ),
        form=(
            SectionPlan("A", 8, ("i", "bVI", "bVII", "i", "i", "bVI", "bVII", "V"), "Launch."),
            SectionPlan("B", 8, ("bVI", "bVII", "bIII", "i", "bVI", "bVII", "V", "V"), "Fleet."),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Long heroic notes against motion underneath; climax in B.",
        accompaniment="Bass and drums never stop; stabs keep it punchy.",
        dos=("Keep everything below the lead", "Use pitchBend dives on long lead notes"),
        donts=(_ORIGINAL,),
        expression="Lead: shape_expression (long_note_ticks 960, vibrato_depth 45) plus "
        "set_automation pitchBend dives at phrase ends. Bass and drums: humanize timing_ticks 2.",
    ),
    Template(
        id="retro-gothic-castle",
        name="Retro Gothic Castle",
        summary="Gothic action-platformer castle stage: violin melody, harpsichord "
        "arpeggios, church organ, driving bass.",
        mood="dark, dramatic, romantic",
        setting="vampire castle halls, clock tower, moonlit courtyard",
        tempo_range=(120, 150),
        default_tempo=136,
        meter=(4, 4),
        mode="aeolian",
        default_tonic="D",
        alternative_modes=("phrygian", "dorian"),
        parts=(
            _part(
                "melody",
                "violin",
                "Violin",
                "retro.violin",
                -4,
                0.15,
                1,
                "Passionate melody with dramatic leaps and fast turns; uses the harmonic-minor V.",
                low=62,
                high=84,
            ),
            _part(
                "accompaniment",
                "harpsichord",
                "Harpsichord",
                "retro.harpsichord",
                -9,
                -0.3,
                2,
                "Baroque sixteenth-note arpeggios.",
                low=50,
                high=79,
            ),
            _part(
                "pad",
                "organ",
                "Church Organ",
                "retro.church_organ",
                -13,
                0.2,
                4,
                "Held chords at phrase starts.",
                low=45,
                high=76,
            ),
            _part(
                "bass",
                "bass",
                "Synth Bass",
                "retro.synth_bass",
                -7,
                0.0,
                1,
                "Driving eighths on the root with chromatic approach notes.",
                low=26,
                high=52,
            ),
            _part(
                "percussion",
                "drums",
                "Synth Drum",
                "retro.synth_drum",
                -11,
                0.0,
                2,
                "Rock beat: low on 1 and 3, high on 2 and 4.",
                low=36,
                high=64,
            ),
        ),
        form=(
            SectionPlan("A", 8, ("i", "bVII", "bVI", "V", "i", "bVII", "bVI", "V"), "Main theme."),
            SectionPlan(
                "B", 8, ("iv", "i", "bVI", "bIII", "iv", "bII", "V", "V"), "Climb the tower."
            ),
        ),
        loop=True,
        percussion_allowed=True,
        melody="Romantic and dramatic; the i-bVII-bVI-V descending line is the gothic engine.",
        accompaniment="Harpsichord motion + rock rhythm section = the genre's signature blend.",
        dos=("Use the major V (C# in D minor)", "End B on V for a hard restart"),
        donts=(_ORIGINAL,),
        expression="Violin: humanize (legato 0.9, timing_ticks 8) and shape_expression (base 90, "
        "peak 124, swell 12, vibrato_depth 45, vibrato_delay_ticks 120). Harpsichord: humanize "
        "timing_ticks 4.",
    ),
    Template(
        id="retro-pc-adventure",
        name="Early PC Adventure (FM synth)",
        summary="Early-90s PC point-and-click adventure in the FM-synth sound-card style: "
        "chiff lead, electric piano, fretless bass, vibraphone.",
        mood="curious, quirky, a little melancholic",
        setting="exploring a town or a ship, talking to characters",
        tempo_range=(88, 112),
        default_tempo=100,
        meter=(4, 4),
        mode="dorian",
        default_tonic="D",
        alternative_modes=("mixolydian", "aeolian"),
        parts=(
            _part(
                "melody",
                "lead",
                "Chiff Lead",
                "retro.chiff_lead",
                -6,
                0.1,
                1,
                "Quirky, conversational tune with chromatic passing notes.",
                low=60,
                high=84,
            ),
            _part(
                "countermelody",
                "vibes",
                "Vibraphone",
                "retro.vibraphone",
                -10,
                0.3,
                2,
                "Answers and arpeggios in the gaps.",
                low=55,
                high=84,
            ),
            _part(
                "accompaniment",
                "epiano",
                "Electric Piano",
                "retro.electric_piano",
                -10,
                -0.3,
                4,
                "Swung chords on the off-beats.",
                low=48,
                high=76,
            ),
            _part(
                "pad",
                "pad",
                "New Age Pad",
                "retro.new_age_pad",
                -16,
                0.0,
                3,
                "Background colour, one chord per 2 bars.",
                low=45,
                high=76,
            ),
            _part(
                "bass",
                "bass",
                "Fretless Bass",
                "retro.fretless_bass",
                -7,
                0.0,
                1,
                "Walking quarters with slides.",
                low=28,
                high=55,
            ),
        ),
        form=(
            SectionPlan("A", 8, ("i7", "IV7", "i7", "IV7", "bVII", "IV", "i7", "v7"), "Explore."),
            SectionPlan(
                "B", 8, ("bIIImaj7", "IV7", "bVII", "i7", "bVImaj7", "bVII", "IV", "V"), "Puzzle."
            ),
        ),
        loop=True,
        percussion_allowed=False,
        melody="Light jazz-tinged dorian tune; playful rhythms, not heroic.",
        accompaniment="Relaxed swing feel; the fretless bass carries the groove.",
        dos=("Use 7th chords", "Swing the eighths (long-short 2:1)"),
        donts=("No drums", _ORIGINAL),
        expression="Lead: humanize (legato 0.8, timing_ticks 12) and shape_expression "
        "(vibrato_depth 25). Bass: set_automation pitchBend slides into some notes.",
    ),
    Template(
        id="retro-victory-fanfare",
        name="Retro Victory Fanfare",
        summary="Short victory jingle after a won battle: trumpet fanfare, brass chords, "
        "timpani; plays once, no loop.",
        mood="triumphant, brief",
        setting="battle won, level complete, item obtained",
        tempo_range=(120, 150),
        default_tempo=132,
        meter=(4, 4),
        mode="ionian",
        default_tonic="C",
        alternative_modes=("mixolydian",),
        parts=(
            _part(
                "melody",
                "trumpet",
                "Trumpet",
                "retro.trumpet",
                -4,
                0.1,
                1,
                "Triplet pickup into a long high note, then a rising arpeggio to the tonic.",
                low=60,
                high=84,
            ),
            _part(
                "accompaniment",
                "brass",
                "Brass Section",
                "retro.brass_section",
                -8,
                -0.2,
                4,
                "Block chords on the fanfare's long notes.",
                low=48,
                high=76,
            ),
            _part(
                "bass",
                "bass",
                "Contrabass",
                "retro.contrabass",
                -9,
                0.0,
                1,
                "Roots on the chord changes.",
                low=28,
                high=50,
            ),
            _part(
                "percussion",
                "timpani",
                "Timpani",
                "retro.timpani",
                -9,
                0.0,
                1,
                "Roll under the last chord.",
                low=40,
                high=55,
            ),
        ),
        form=(
            SectionPlan(
                "Fanfare", 4, ("I", "bVI", "bVII", "I"), "The jingle; the last bar rings out."
            ),
        ),
        loop=False,
        percussion_allowed=True,
        melody="4-8 seconds total. The bVI-bVII-I cadence is the classic victory sound.",
        accompaniment="Everything hits together on the last chord and rings out.",
        dos=("Let the final chord ring 1-2 bars", "Keep it under 10 seconds"),
        donts=("No loop", _ORIGINAL),
        expression="Trumpet: shape_expression on the last note (vibrato_depth 50, swell 16). "
        "Humanize everything with timing_ticks 4.",
    ),
)
