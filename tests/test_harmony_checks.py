from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.music.harmony import parse_chord_symbol
from midimcp.music.theory import TheoryError
from midimcp.service import CompositionService

BAR = 3840  # 4/4 at PPQ 960


@pytest.mark.parametrize(
    ("symbol", "pcs"),
    [
        ("C", {0, 4, 7}),
        ("Fm", {5, 8, 0}),
        ("Eb7", {3, 7, 10, 1}),
        ("Bdim", {11, 2, 5}),
        ("Gsus4", {7, 0, 2}),
        ("F#m7b5", {6, 9, 0, 4}),
        ("C/E", {0, 4, 7}),
        ("Am/G", {9, 0, 4, 7}),
    ],
)
def test_parse_chord_symbol(symbol: str, pcs: set[int]) -> None:
    assert set(parse_chord_symbol(symbol)) == pcs


def test_parse_chord_symbol_refuses_nonsense() -> None:
    with pytest.raises(TheoryError):
        parse_chord_symbol("H7")


def _song(ctx: AppContext) -> CompositionService:
    svc = ctx.service
    svc.create_project(
        title="Clash", tempo_bpm=100, meter=(4, 4), tonic="C", bars=2, project_id="c"
    )
    svc.set_arrangement(
        "c",
        expected_revision=1,
        harmony=[
            {"startTick": 0, "durationTicks": BAR, "symbol": "C", "romanNumeral": "I"},
            {"startTick": BAR, "durationTicks": BAR, "symbol": "F", "romanNumeral": "IV"},
        ],
    )
    for rev, (track, notes) in enumerate(
        [
            (
                "lead",
                [
                    (64, 0, 960),  # E over C: chord tone
                    (65, 960, 1920),  # F held two beats over C: high
                    (72, 2880, 960),  # C: a leap, so the F does not resolve by step
                    (71, BAR, 480),  # B on beat over F, half a beat, steps up to C: medium
                    (72, BAR + 480, 480),
                    (66, BAR + 960, 240),  # F# off-beat-length short: ignored as passing
                ],
            ),
            ("pad", [(48, 0, BAR), (53, BAR, BAR), (60, BAR, BAR)]),
        ],
        start=2,
    ):
        svc.add_track(
            "c",
            expected_revision=rev * 2 - 2,
            instrument_id="retro.wooden_flute",
            name=track,
            track_id=track,
        )
        svc.replace_notes(
            "c",
            expected_revision=rev * 2 - 1,
            track_id=track,
            start_tick=0,
            end_tick=2 * BAR,
            notes=[
                {"pitch": p, "startTick": s, "durationTicks": d, "velocity": 80}
                for p, s, d in notes
            ],
        )
    return svc


def test_check_against_chords_finds_held_non_chord_tones(tmp_path: Path) -> None:
    svc = _song(AppContext(tmp_path / "data"))
    report = svc.check_against_chords("c")
    found = {(c["kind"], c["noteId"], c["severity"]) for c in report["clashes"]}
    lead = svc.get_project("c").score.track("lead").notes
    f_held = next(n for n in lead if n.pitch == 65)
    b_note = next(n for n in lead if n.pitch == 71)
    assert ("NON_CHORD_TONE", f_held.id, "high") in found
    assert ("NON_CHORD_TONE", b_note.id, "medium") in found
    assert not any(
        c["pitchName"] == "F#4" and c["kind"] == "NON_CHORD_TONE" for c in report["clashes"]
    )
    clash = next(c for c in report["clashes"] if c["kind"] == "VOICE_CLASH")
    assert {clash["trackId"], clash["otherTrackId"]} == {"lead", "pad"}
    assert clash["bar"] == 2  # B against the pad's C over F
    assert 0 < report["chordToneShare"]["lead"] < 1
    assert report["chordToneShare"]["pad"] == 1.0


def test_snap_to_chord_fixes_held_notes_and_keeps_passing_tones(tmp_path: Path) -> None:
    svc = _song(AppContext(tmp_path / "data"))
    head = svc.get_project("c").revision
    result, moved = svc.snap_to_scale(
        "c",
        expected_revision=head,
        track_id="lead",
        target="chord",
        min_duration_ticks=480,
    )
    assert result.revision == head + 1
    pitches = [n.pitch for n in svc.get_project("c").score.track("lead").notes]
    assert pitches == [64, 64, 72, 72, 72, 66]  # F->E, B->C, short F# kept
    assert {m["from"] for m in moved} == {"F4", "B4"}
    after = svc.check_against_chords("c")
    assert after["counts"]["high"] == 0


def test_snap_to_scale_fixes_out_of_key(tmp_path: Path) -> None:
    svc = _song(AppContext(tmp_path / "data"))
    head = svc.get_project("c").revision
    _, moved = svc.snap_to_scale("c", expected_revision=head, track_id="lead", prefer="up")
    assert [(m["from"], m["to"]) for m in moved] == [("F#4", "G4")]


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_check_and_snap(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    _song(ctx)
    head = ctx.service.get_project("c").revision

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            report = await _call(
                client, "check_against_chords", project_id="c", start_bar=1, end_bar=1
            )
            assert report["counts"]["high"] >= 1
            assert all(c["bar"] == 1 for c in report["clashes"])
            snapped = await _call(
                client,
                "snap_to_scale",
                project_id="c",
                expected_revision=head,
                track_id="lead",
                target="chord",
                min_duration_ticks=480,
            )
            assert snapped["movedCount"] == 2

    asyncio.run(scenario())
