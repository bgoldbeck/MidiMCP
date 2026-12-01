// Mix map and frequency pockets drawn from a mix_snapshot (estimate or rendered).
// Layout helpers are pure so they can be tested without a DOM.

const SVG_NS = "http://www.w3.org/2000/svg";
const LOW_PITCH = 24;
const HIGH_PITCH = 108;
const POCKET_RANGE_DB = 48;

const clamp = (value, lo, hi) => Math.min(hi, Math.max(lo, value));

function level(track) {
  return track.lufs ?? track.levelDb ?? -60;
}

/** Dots for the mix map: x = pan, y = height (pitch), size = level, spread = width. */
export function mixMapLayout(snapshot, { width = 480, height = 260, pad = 28 } = {}) {
  const tracks = snapshot.tracks || [];
  const levels = tracks.map(level);
  const top = Math.max(...levels, -60);
  return tracks.map((track, index) => {
    const pitch = track.height ?? 40; // drums sit low
    const loudness = clamp((level(track) - (top - 30)) / 30, 0, 1);
    const r = 6 + 18 * loudness;
    return {
      trackId: track.trackId,
      name: track.name,
      index,
      x: pad + ((clamp(track.pan, -1, 1) + 1) / 2) * (width - 2 * pad),
      y: pad + (1 - clamp((pitch - LOW_PITCH) / (HIGH_PITCH - LOW_PITCH), 0, 1)) * (height - 2 * pad),
      r,
      rx: r * (1 + 2.5 * clamp(track.width ?? 0, 0, 1)),
      level: level(track),
    };
  });
}

/** Rows of shaded cells: 1 = this track's loudest band, 0 = 48 dB below or silent. */
export function pocketRows(snapshot) {
  const bands = snapshot.bandsHz || [];
  return (snapshot.tracks || []).map((track) => {
    const values = snapshot.pockets?.[track.trackId] || [];
    const peak = Math.max(...values, -90);
    return {
      trackId: track.trackId,
      name: track.name,
      cells: bands.map((hz, i) => {
        const db = values[i] ?? -90;
        return { hz, db, shade: db <= -90 ? 0 : clamp((db - (peak - POCKET_RANGE_DB)) / POCKET_RANGE_DB, 0, 1) };
      }),
    };
  });
}

export function bandLabel(hz) {
  return hz >= 1000 ? `${hz / 1000}k` : `${hz}`;
}

/** Plain-language lines for the flagged overlaps. */
export function overlapLines(snapshot) {
  const names = Object.fromEntries((snapshot.tracks || []).map((t) => [t.trackId, t.name]));
  return (snapshot.overlaps || []).map((o) => ({
    severity: o.severity,
    text: `${names[o.tracks[0]] ?? o.tracks[0]} and ${names[o.tracks[1]] ?? o.tracks[1]} crowd ${bandLabel(o.bandHz)} Hz in bars ${o.bars[0]}–${o.bars[1]}`,
    fixes: (o.suggestions || []).map((s) => s.text),
  }));
}

function svgNode(doc, tag, attrs) {
  const node = doc.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  return node;
}

/** Fill ``container`` with the map, the pockets grid and the overlap list. */
export function renderMix(container, snapshot, colors, doc = document) {
  container.replaceChildren();
  const width = 480;
  const height = 260;
  const dots = mixMapLayout(snapshot, { width, height });
  const map = svgNode(doc, "svg", { viewBox: `0 0 ${width} ${height}`, class: "mix-map", role: "img", "aria-label": "Mix map: left to right is pan, up is pitch, size is level" });
  map.append(svgNode(doc, "line", { x1: width / 2, y1: 10, x2: width / 2, y2: height - 10, class: "mix-axis" }));
  for (const [x, text] of [[14, "L"], [width - 20, "R"]]) {
    const label = svgNode(doc, "text", { x, y: height / 2, class: "mix-label" });
    label.textContent = text;
    map.append(label);
  }
  const where = Object.fromEntries(dots.map((d) => [d.trackId, d]));
  for (const overlap of snapshot.overlaps || []) {
    const [a, b] = overlap.tracks.map((id) => where[id]);
    if (a && b) map.append(svgNode(doc, "line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: `mix-clash ${overlap.severity}` }));
  }
  for (const dot of dots) {
    const color = colors[dot.index % colors.length];
    const shape = svgNode(doc, "ellipse", { cx: dot.x, cy: dot.y, rx: dot.rx, ry: dot.r, fill: color, "fill-opacity": 0.45, stroke: color, "data-track": dot.trackId });
    const title = svgNode(doc, "title", {});
    title.textContent = `${dot.name}: ${dot.level.toFixed(1)} ${snapshot.mode === "rendered" ? "LUFS" : "dB (estimate)"}`;
    shape.append(title);
    const label = svgNode(doc, "text", { x: dot.x, y: dot.y + 4, class: "mix-name" });
    label.textContent = dot.name;
    map.append(shape, label);
  }

  const grid = doc.createElement("table");
  grid.className = "pockets";
  const head = doc.createElement("tr");
  head.append(doc.createElement("th"));
  (snapshot.bandsHz || []).forEach((hz, i) => {
    const th = doc.createElement("th");
    th.className = "band";
    if (i % 3 === 0) {
      const tag = doc.createElement("span");
      tag.textContent = bandLabel(hz); // positioned over the column so labels do not widen it
      th.append(tag);
    }
    head.append(th);
  });
  grid.append(head);
  pocketRows(snapshot).forEach((row, index) => {
    const tr = doc.createElement("tr");
    tr.dataset.track = row.trackId;
    const name = doc.createElement("th");
    name.textContent = row.name;
    tr.append(name);
    const color = colors[index % colors.length];
    for (const cell of row.cells) {
      const td = doc.createElement("td");
      td.style.background = color;
      td.style.opacity = String(0.08 + 0.92 * cell.shade);
      td.title = `${row.name} ${bandLabel(cell.hz)} Hz: ${cell.db <= -90 ? "silent" : `${cell.db} dB`}`;
      tr.append(td);
    }
    grid.append(tr);
  });

  const list = doc.createElement("ul");
  list.className = "issues mix-overlaps";
  const lines = overlapLines(snapshot);
  if (!lines.length) {
    const li = doc.createElement("li");
    li.className = "ok-item";
    li.textContent = "✔ No parts crowd each other here.";
    list.append(li);
  }
  for (const line of lines) {
    const li = doc.createElement("li");
    li.className = line.severity === "high" ? "error-item" : "warning-item";
    li.textContent = `${line.severity === "high" ? "✖" : "⚠"} ${line.text}. Try: ${line.fixes.join("; ") || "spread them apart"}.`;
    list.append(li);
  }

  const totals = doc.createElement("p");
  totals.className = "hint";
  const t = snapshot.totals || {};
  totals.textContent = snapshot.mode === "rendered"
    ? `Measured: ${t.integratedLufs} LUFS integrated, true peak ${t.truePeakDbtp} dBTP${t.clippedSamples ? `, ${t.clippedSamples} clipped samples` : ""}.`
    : `Estimated from the notes (instant). Use Measure for real loudness.${t.emptyBandsHz?.length ? ` Empty bands: ${t.emptyBandsHz.map(bandLabel).join(", ")} Hz.` : ""}`;
  container.append(map, grid, totals, list);
}
