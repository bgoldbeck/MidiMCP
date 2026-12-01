import test from "node:test";
import assert from "node:assert/strict";
import { mixMapLayout, pocketRows, bandLabel, overlapLines, renderMix } from "../src/midimcp/web/mix-view.js";

const snapshot = {
  mode: "estimate",
  bandsHz: [63, 125, 250, 1000],
  tracks: [
    { trackId: "bass", name: "Bass", pan: 0, levelDb: -6, height: 36, width: 0 },
    { trackId: "lead", name: "Lead", pan: 0.5, levelDb: -12, height: 84, width: 0.4 },
    { trackId: "pad", name: "Pad", pan: -1, levelDb: -50, height: 60, width: 1 },
  ],
  pockets: { bass: [-6, -10, -30, -90], lead: [-90, -40, -20, -8], pad: [] },
  overlaps: [{ tracks: ["bass", "lead"], bandHz: 125, bars: [2, 3], severity: "high", suggestions: [{ text: "Pan Lead right" }] }],
  totals: { emptyBandsHz: [1000] },
};

test("map places pan left to right, pitch bottom to top, and size by level", () => {
  const [bass, lead, pad] = mixMapLayout(snapshot, { width: 480, height: 260, pad: 28 });
  assert.equal(bass.x, 240);
  assert.equal(pad.x, 28);
  assert.ok(lead.x > bass.x);
  assert.ok(lead.y < bass.y, "higher pitch sits higher");
  assert.ok(bass.r > lead.r && lead.r > pad.r, "louder is bigger");
  assert.equal(pad.r, 6, "30 dB below the loudest is the smallest dot");
  assert.ok(pad.rx > pad.r * 3 && bass.rx === bass.r, "width stretches the dot sideways");
});

test("map prefers measured LUFS and keeps dots inside the frame", () => {
  const measured = { tracks: [{ trackId: "a", name: "A", pan: 3, lufs: -14, levelDb: -99, height: 200 }] };
  const [dot] = mixMapLayout(measured, { width: 100, height: 100, pad: 10 });
  assert.equal(dot.level, -14);
  assert.equal(dot.x, 90);
  assert.equal(dot.y, 10);
});

test("pockets shade each track against its own loudest band; silent cells are empty", () => {
  const [bass, lead, pad] = pocketRows(snapshot);
  assert.deepEqual(bass.cells.map((c) => c.shade), [1, 1 - 4 / 48, 1 - 24 / 48, 0]);
  assert.equal(lead.cells[0].shade, 0);
  assert.equal(lead.cells[3].shade, 1);
  assert.ok(pad.cells.every((c) => c.shade === 0 && c.db === -90));
});

test("band labels and overlap lines read in plain language", () => {
  assert.equal(bandLabel(125), "125");
  assert.equal(bandLabel(2500), "2.5k");
  const [line] = overlapLines(snapshot);
  assert.equal(line.text, "Bass and Lead crowd 125 Hz in bars 2–3");
  assert.deepEqual(line.fixes, ["Pan Lead right"]);
  assert.deepEqual(overlapLines({ tracks: [], overlaps: [{ tracks: ["x", "y"], bandHz: 4000, bars: [1, 1], severity: "low" }] })[0].text,
    "x and y crowd 4k Hz in bars 1–1");
});

class Node {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.style = {}; this.dataset = {}; this.textContent = ""; }
  setAttribute(k, v) { this.attrs[k] = v; }
  append(...n) { this.children.push(...n); }
  replaceChildren(...n) { this.children = n; }
  all(tag) { return [this, ...this.children.flatMap((c) => c.all(tag))].filter((n) => n.tag === tag); }
}
const doc = { createElement: (t) => new Node(t), createElementNS: (_, t) => new Node(t) };

test("renderMix draws the map, a pockets row per track, clash lines and the overlap list", () => {
  const box = new Node("div");
  renderMix(box, snapshot, ["#111", "#222"], doc);
  assert.equal(box.all("ellipse").length, 3);
  assert.equal(box.all("ellipse")[2].attrs.fill, "#111", "colors cycle like the track list");
  const clashes = box.all("line").filter((l) => l.attrs.class?.startsWith("mix-clash"));
  assert.deepEqual(clashes.map((l) => l.attrs.class), ["mix-clash high"]);
  assert.equal(box.all("tr").length, 4, "header + one row per track");
  const items = box.all("li");
  assert.equal(items.length, 1);
  assert.equal(items[0].className, "error-item");
  assert.match(items[0].textContent, /Bass and Lead crowd 125 Hz.*Try: Pan Lead right/);
  assert.match(box.all("p")[0].textContent, /Estimated.*Empty bands: 1k Hz/);
});

test("renderMix says so when nothing crowds, and labels measured totals", () => {
  const box = new Node("div");
  renderMix(box, { ...snapshot, mode: "rendered", overlaps: [], totals: { integratedLufs: -15.2, truePeakDbtp: -1.4, clippedSamples: 0 } }, ["#111"], doc);
  assert.equal(box.all("li")[0].className, "ok-item");
  assert.equal(box.all("p")[0].textContent, "Measured: -15.2 LUFS integrated, true peak -1.4 dBTP.");
  assert.match(box.all("title")[0].textContent, /LUFS/);
});
