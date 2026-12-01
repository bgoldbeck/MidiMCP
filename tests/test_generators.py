from __future__ import annotations

import asyncio
import itertools
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from midimcp.context import AppContext
from midimcp.mcp_server import build_mcp_server
from midimcp.music import generators as gen
from midimcp.music.harmony import check_against_chords
from midimcp.music.theory import scale_pitch_classes
from midimcp.service import CompositionService
from midimcp.service.errors import InvalidOperation
from midimcp.store import ProjectStore

BAR = 3840


def _service(tmp_path: Path, *, mode: str = "dorian", chart: list[str] | None = None):
    svc = CompositionService(ProjectStore(tmp_path))
    svc.create_project(
        title="Gen", tempo_bpm=110, meter=(4, 4), tonic="D", mode=mode, bars=8, project_id="g"
    )
    rev = 1
    if chart:
        harmony = [
            {"startTick": i * BAR, "durationTicks": BAR, "symbol": s} for i, s in enumerate(chart)
        ]
        rev = svc.set_arrangement("g", expected_revision=rev, harmony=harmony).revision
    for track_id, instrument in (("keys", "retro.wooden_flute"), ("bass", "retro.wooden_flute")):
        rev = svc.add_track(
            "g", expected_revision=rev, instrument_id=instrument, name=track_id, track_id=track_id
        ).revision
    return svc, rev


CHART = ["Dm", "G", "C", "F", "Bb", "C/E", "A7", "Dm"]


# ------------------------------------------------------------ progressions


def test_progression_is_seeded_in_key_and_turns_around(tmp_path: Path) -> None:
    svc, _ = _service(tmp_path)
    score = svc.get_project("g").score
    a = gen.suggest_progression(score, start_bar=1, bars=8, mood="heroic", seed=4)
    b = gen.suggest_progression(score, start_bar=1, bars=8, mood="heroic", seed=4)
    assert a == b and len(a) == 8
    assert [c["startTick"] for c in a] == [i * BAR for i in range(8)]
    assert a[-1]["romanNumeral"] not in ("i", "I")  # turnaround back to bar 1
    tonic = gen.suggest_progression(score, start_bar=1, bars=8, ending="tonic", seed=4)
    assert tonic[-1]["romanNumeral"] == "i" and tonic[-1]["symbol"] == "Dm"
    halves = gen.suggest_progression(score, start_bar=3, bars=2, chords_per_bar=2)
    assert [c["startTick"] for c in halves] == [2 * BAR, 2.5 * BAR, 3 * BAR, 3.5 * BAR]
    assert sum(c["durationTicks"] for c in halves) == 2 * BAR


def test_suggest_progression_merges_with_existing_chart(tmp_path: Path) -> None:
    svc, _ = _service(tmp_path, chart=CHART)
    out = svc.suggest_progression("g", start_bar=3, bars=2, mood="calm", seed=1)
    merged = out["mergedHarmony"]
    assert [h["symbol"] for h in merged[:2]] == ["Dm", "G"]
    assert [h["symbol"] for h in merged[4:]] == ["Bb", "C/E", "A7", "Dm"]
    assert merged[2:4] == out["progression"]
    with pytest.raises(Exception, match="8 bars"):
        svc.suggest_progression("g", start_bar=7, bars=4)


# ------------------------------------------------------------------ voicing


def test_voicings_stay_in_range_on_chord_tones_and_move_smoothly(tmp_path: Path) -> None:
    svc, _ = _service(tmp_path, chart=CHART)
    score = svc.get_project("g").score
    hits = gen.voice_chords(score, start=0, end=8 * BAR, voices=4, low=52, high=76)
    chords: dict[int, list[int]] = {}
    for h in hits:
        chords.setdefault(h.start_tick, []).append(h.pitch)
    assert sorted(chords) == [i * BAR for i in range(8)]
    for i, (_tick, pitches) in enumerate(sorted(chords.items())):
        assert len(pitches) == 4 and all(52 <= p <= 76 for p in pitches)
        pcs = set(gen._spans(score, i * BAR, (i + 1) * BAR)[0].pcs)
        assert {p % 12 for p in pitches} <= pcs
    ordered = [sorted(p) for _, p in sorted(chords.items())]
    for a, b in itertools.pairwise(ordered):
        assert max(abs(x - y) for x, y in zip(a, b, strict=True)) <= 5  # voice leading
    assert check_against_chords(score, start=0, end=8 * BAR)["counts"] == {"high": 0, "medium": 0}


def test_voice_rhythms_restrike(tmp_path: Path) -> None:
    svc, _ = _service(tmp_path, chart=CHART)
    score = svc.get_project("g").score
    beats = gen.voice_chords(score, start=0, end=BAR, rhythm="beats")
    assert sorted({h.start_tick for h in beats}) == [0, 960, 1920, 2880]
    off = gen.voice_chords(score, start=0, end=BAR, rhythm="offbeats")
    assert sorted({h.start_tick for h in off}) == [480, 1440, 2400, 3360]
    assert all(h.duration_ticks <= 480 for h in off)


def test_ceiling_and_missing_chart_are_refused(tmp_path: Path) -> None:
    svc, _ = _service(tmp_path)
    score = svc.get_project("g").score
    with pytest.raises(gen.GeneratorError, match="no chord chart"):
        gen.voice_chords(score, start=0, end=BAR)
    svc2, _ = _service(tmp_path / "b", chart=CHART)
    with pytest.raises(gen.GeneratorError, match="C6"):
        gen.arpeggiate(svc2.get_project("g").score, start=0, end=BAR, high=96)


# -------------------------------------------------------------- arpeggiator


@pytest.mark.parametrize("pattern", ["up", "down", "updown", "downup", "broken", "random"])
def test_arpeggio_patterns_play_chord_tones_on_the_grid(tmp_path: Path, pattern: str) -> None:
    svc, _ = _service(tmp_path, chart=CHART)
    score = svc.get_project("g").score
    hits = gen.arpeggiate(score, start=0, end=2 * BAR, pattern=pattern, rate_ticks=240, seed=2)
    assert [h.start_tick for h in hits] == list(range(0, 2 * BAR, 240))
    dm, g = {2, 5, 9}, {7, 11, 2}
    assert all(h.pitch % 12 in (dm if h.start_tick < BAR else g) for h in hits)
    assert all(55 <= h.pitch <= 79 and h.duration_ticks == 204 for h in hits)
    if pattern == "up":
        assert [h.pitch for h in hits[:4]] == [62, 65, 69, 74]
    if pattern == "broken":
        assert [h.pitch for h in hits[:4]] == [62, 69, 65, 74]
    if pattern == "random":
        assert all(a.pitch != b.pitch for a, b in itertools.pairwise(hits))
        again = gen.arpeggiate(score, start=0, end=2 * BAR, pattern="random", seed=2)
        assert [h.pitch for h in again[:16]] == [h.pitch for h in hits[:16]]


# ----------------------------------------------------------------- basslines


@pytest.mark.parametrize("style", ["roots", "pulse", "root_fifth", "octaves", "walking"])
def test_basslines_follow_the_chart(tmp_path: Path, style: str) -> None:
    svc, _ = _service(tmp_path, chart=CHART)
    score = svc.get_project("g").score
    hits = gen.generate_bassline(score, start=0, end=8 * BAR, style=style, seed=5)
    assert all(33 <= h.pitch <= 55 for h in hits)
    downbeats = {h.start_tick: h.pitch for h in hits if h.start_tick % BAR == 0}
    roots = [2, 7, 0, 5, 10, 4, 9, 2]  # C/E puts E in the bass
    assert [downbeats[i * BAR] % 12 for i in range(8)] == roots
    leaps = [abs(downbeats[(i + 1) * BAR] - downbeats[i * BAR]) for i in range(7)]
    assert max(leaps) <= 9  # the root is placed near the last bass note
    assert hits == gen.generate_bassline(score, start=0, end=8 * BAR, style=style, seed=5)


def test_walking_bass_approaches_next_root_by_step(tmp_path: Path) -> None:
    svc, _ = _service(tmp_path, chart=CHART)
    score = svc.get_project("g").score
    hits = gen.generate_bassline(score, start=0, end=8 * BAR, style="walking", seed=1)
    by_tick = {h.start_tick: h.pitch for h in hits}
    assert len(hits) == 32
    for bar in range(7):
        last, nxt = by_tick[bar * BAR + 2880], by_tick[(bar + 1) * BAR]
        assert 1 <= abs(nxt - last) <= 2
    scale = set(scale_pitch_classes(2, "dorian"))
    assert sum(h.pitch % 12 in scale for h in hits) >= 24


# ------------------------------------------------------------------- service


def test_service_writes_replaces_and_respects_locks(tmp_path: Path) -> None:
    svc, rev = _service(tmp_path, chart=CHART)
    r = svc.voice_chords("g", expected_revision=rev, track_id="keys", voices=3)
    assert r.revision == rev + 1
    assert len(svc.get_project("g").score.track("keys").notes) == 24
    r = svc.voice_chords(
        "g", expected_revision=r.revision, track_id="keys", start_tick=0, end_tick=BAR, voices=4
    )
    assert len(svc.get_project("g").score.track("keys").notes) == 25  # bar 1 replaced
    r = svc.generate_bassline("g", expected_revision=r.revision, track_id="bass", style="roots")
    bass = svc.get_project("g").score.track("bass").notes
    assert [n.pitch % 12 for n in bass] == [2, 7, 0, 5, 10, 4, 9, 2]
    assert len({n.id for n in bass}) == 8
    r = svc.lock("g", expected_revision=r.revision, track_id="bass", start_tick=0, end_tick=BAR)
    with pytest.raises(Exception, match="lock"):
        svc.generate_bassline("g", expected_revision=r.revision, track_id="bass")
    with pytest.raises(InvalidOperation, match="no chord chart"):
        svc2, rev2 = _service(tmp_path / "x")
        svc2.arpeggiate("g", expected_revision=rev2, track_id="keys")


# ----------------------------------------------------------------------- MCP


async def _call(client: Client, tool: str, **args: Any) -> dict:
    result = await client.call_tool(tool, args)
    if result.is_error:
        raise AssertionError(result.content[0].text)
    return result.structured_content


def test_mcp_generator_tools(tmp_path: Path) -> None:
    ctx = AppContext(tmp_path / "data")
    svc = ctx.service
    svc.create_project(
        title="Loop", tempo_bpm=100, meter=(4, 4), tonic="A", mode="aeolian", bars=4, project_id="m"
    )
    for i, track_id in enumerate(("pad", "arp", "bass")):
        svc.add_track(
            "m",
            expected_revision=i + 1,
            instrument_id="retro.wooden_flute",
            name=track_id,
            track_id=track_id,
        )

    async def scenario() -> None:
        async with Client(build_mcp_server(ctx)) as client:
            s = await _call(client, "suggest_progression", project_id="m", mood="sad", seed=3)
            assert len(s["progression"]) == 4 and s["chart"].startswith("Am")
            r = await _call(
                client,
                "set_arrangement",
                project_id="m",
                expected_revision=4,
                harmony=s["mergedHarmony"],
            )
            r = await _call(
                client,
                "voice_chords",
                project_id="m",
                expected_revision=r["revision"],
                track_id="pad",
                rhythm="half",
            )
            r = await _call(
                client,
                "arpeggiate",
                project_id="m",
                expected_revision=r["revision"],
                track_id="arp",
                pattern="updown",
                grid="1/8",
                start_bar=2,
                end_bar=3,
            )
            r = await _call(
                client,
                "generate_bassline",
                project_id="m",
                expected_revision=r["revision"],
                track_id="bass",
                style="walking",
            )
            assert r["revision"] == 8
            bad = await client.call_tool(
                "voice_chords",
                {"project_id": "m", "expected_revision": 8, "track_id": "pad", "high": 90},
            )
            assert bad.is_error

    asyncio.run(scenario())
    score = ctx.service.get_project("m").score
    assert len(score.track("pad").notes) == 4 * 2 * 3
    arp = score.track("arp").notes
    assert len(arp) == 16 and arp[0].start_tick == BAR and arp[1].start_tick == BAR + 480
    assert len(score.track("bass").notes) == 16
