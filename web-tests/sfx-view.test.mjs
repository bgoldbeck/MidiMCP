import test from "node:test";
import assert from "node:assert/strict";
import { groupTemplates, controlStep, formatControl, usesRandom, changedControls, describeAnalysis } from "../src/midimcp/web/sfx-view.js";

test("templates group retro first, then realistic, by category", () => {
  const groups = groupTemplates([
    { id: "r1", style: "realistic", category: "magic" },
    { id: "c1", style: "retro", category: "ui" },
    { id: "c2", style: "retro", category: "combat" },
    { id: "c3", style: "retro", category: "ui" },
  ]);
  assert.deepEqual(groups.map((g) => g.style), ["retro", "realistic"]);
  assert.deepEqual(groups[0].categories.map((c) => [c.category, c.templates.map((t) => t.id)]), [["combat", ["c2"]], ["ui", ["c1", "c3"]]]);
});

test("slider steps are whole for small integer ranges and round otherwise", () => {
  assert.equal(controlStep({ min: 1, max: 8, default: 4 }), 1);
  assert.equal(controlStep({ min: 0, max: 1, default: 0.5 }), 0.01);
  assert.equal(controlStep({ min: 0.2, max: 3, default: 1 }), 0.03);
  assert.equal(controlStep({ min: 0, max: 100, default: 50 }), 1);
  assert.equal(controlStep({ min: 0, max: 1, default: 0 }), 0.01, "a 0-1 control with a whole default still glides");
  assert.equal(controlStep({ min: 100, max: 2000, default: 400 }), 20);
  assert.equal(formatControl(0.5, 0.01), "0.50");
  assert.equal(formatControl(3, 1), "3");
});

test("new take is offered only when the seed changes the sound", () => {
  assert.equal(usesRandom({ layers: [{ source: "square" }], effects: {} }), false);
  assert.equal(usesRandom({ layers: [{ source: "square", jitter: 0.2 }], effects: {} }), true);
  assert.equal(usesRandom({ layers: [{ source: "noise" }], effects: {} }), true);
  assert.equal(usesRandom({ layers: [{ source: "sine" }], effects: { reverb: { decay: 1 } } }), true);
});

test("only changed controls are saved", () => {
  assert.equal(changedControls({ size: 0.5, heat: 1 }, { size: 0.5, heat: 1 }), null);
  assert.deepEqual(changedControls({ size: 0.5, heat: 1 }, { size: 0.7, heat: 1 }), { size: 0.7 });
  assert.deepEqual(changedControls({}, { size: 0.5 }), { size: 0.5 });
});

test("analysis reads as one plain line", () => {
  const line = describeAnalysis({ audibleSeconds: 0.84, peakDbfs: -1, rmsDbfs: -14.2, attackSeconds: 0.004, spectralCentroidHz: 2450, clippedSamples: 0 });
  assert.equal(line, "0.84 s audible · peak -1 dBFS · loudness -14.2 dBFS RMS · attack 4 ms · brightness 2.5 kHz");
  assert.match(describeAnalysis({ audibleSeconds: 1, peakDbfs: 0, rmsDbfs: -3, attackSeconds: 0, spectralCentroidHz: 300, clippedSamples: 5 }), /300 Hz · 5 clipped samples$/);
});
