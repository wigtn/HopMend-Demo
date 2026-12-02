// Pure helpers that turn API rows into what the screens draw. No React, no DOM.
import { brokenHopText } from "./labels.js";

// Entities along the chain, in reading order. A shared bridge shows one entity; a split bridge shows two with a gap.
// Returns [{type: "entity", name, status, nodes, hopId, side} | {type: "hop", hop, index} | {type: "bridge", bridge}].
export function pathSegments(chain) {
  const hops = chain.hops || [];
  const bridgeAt = {};
  (chain.bridges || []).forEach((b) => {
    bridgeAt[`${b.left}|${b.right}`] = b;
  });
  const out = [];
  hops.forEach((hop, i) => {
    const prev = hops[i - 1];
    const bridge = prev ? bridgeAt[`${prev.hop_id}|${hop.hop_id}`] : null;
    // "undetermined" is what the server reports next to a broken hop; the two hops may still use the same node
    const sameNode = prev && prev.b_nodes.some((n) => hop.a_nodes.includes(n));
    const joined = prev && bridge && (bridge.state === "shared" || (bridge.state === "undetermined" && sameNode));
    if (prev && !joined) out.push({ type: "bridge", bridge: bridge || { left: prev.hop_id, right: hop.hop_id, entity: hop.a, state: "undetermined" } });
    if (!joined) out.push({ type: "entity", name: hop.a, status: hop.a_status, nodes: hop.a_nodes, hopId: hop.hop_id, side: "a" });
    out.push({ type: "hop", hop, index: i });
    out.push({ type: "entity", name: hop.b, status: hop.b_status, nodes: hop.b_nodes, hopId: hop.hop_id, side: "b" });
  });
  return out;
}

export function brokenHopIds(chain) {
  return (chain.hops || []).filter((h) => !h.fact).map((h) => h.hop_id);
}

export function brokenBridges(chain) {
  return (chain.bridges || []).filter((b) => b.state === "K2");
}

// Where the evidence span sits in the passage text: [before, hit, after], or null when it cannot be located.
export function locateSpan(text, evidence) {
  if (!text || !evidence) return null;
  const span = evidence.text_span || "";
  let at = span ? text.indexOf(span) : -1;
  let len = span.length;
  if (at < 0 && Number.isInteger(evidence.sentence_index)) {
    const sentences = text.match(/[^.!?]+[.!?]+(\s+|$)|[^.!?]+$/g) || [];
    const s = sentences[evidence.sentence_index];
    if (s) {
      at = sentences.slice(0, evidence.sentence_index).join("").length;
      len = s.trimEnd().length;
    }
  }
  if (at < 0) return null;
  return [text.slice(0, at), text.slice(at, at + len), text.slice(at + len)];
}

const norm = (s) => String(s || "").trim().toLowerCase();

// Column spacing of the chain graph. Nodes are drawn over the lines and a line's text sits at its middle, so the step between two
// columns leaves room, between the widest node boxes of the two columns, for the longest text written on a line between them and a
// free stretch of line on each side of it. Widths are estimated from the length of the text (the graph's 12 px type is at most about
// 7 px a character, bold included; a node adds 2 x 8 px padding and its border), because the layout is made before anything is drawn.
const CHAR_W = 7;
const NODE_PAD = 22;
const LINE_FREE = 16;
const MIN_STEP = 190;
const textW = (s) => String(s || "").length * CHAR_W;

// One picture of a chain, taken as-is from the server (GET /chains/{qid}: chain + subgraph of the current State):
// nodes, stored edges (an edge the operator added carries added: true), and what is missing on the path.
// `proposals` (the chain's proposals) only widen the layout: the text a previewed relation addition would draw ("will add:" over
// the relation) gets room between its two columns, so that opening a preview does not move the nodes.
export function picture(chain, subgraph, proposals = []) {
  const nodes = (subgraph.nodes || []).map((n) => ({ id: n.node_id, label: n.name, aliases: n.aliases || [] }));
  const ids = new Set(nodes.map((n) => n.id));
  const hops = chain.hops || [];
  const col = {};
  const rows = {};
  const place = (id, c) => {
    if (!ids.has(id) || col[id] !== undefined) return;
    col[id] = c;
    rows[c] = (rows[c] || 0) + 1;
  };
  hops.forEach((h, i) => {
    h.a_nodes.forEach((n) => place(n, i));
    h.b_nodes.forEach((n) => place(n, i + 1));
  });
  nodes.forEach((n) => place(n.id, hops.length + 1));
  const hopOf = (s, o) =>
    hops.find((h) => (h.a_nodes.includes(s) && h.b_nodes.includes(o)) || (h.a_nodes.includes(o) && h.b_nodes.includes(s)));
  const edges = (subgraph.edges || [])
    .filter((e) => ids.has(e.s) && ids.has(e.o))
    .map((e) => ({ id: e.edge_id, s: e.s, o: e.o, rel: e.rel, added: Boolean(e.added), hopId: hopOf(e.s, e.o)?.hop_id || "" }));
  const gaps = [];
  hops.forEach((h) => {
    if (h.fact) return;
    const s = h.a_nodes.find((n) => ids.has(n));
    const o = h.b_nodes.find((n) => ids.has(n));
    if (s && o && s !== o) gaps.push({ id: `gap:${h.hop_id}`, s, o, label: brokenHopText(h.tags) });
  });
  // the longest text on a line between column c and column c + 1, and the widest node of each column
  const room = {};
  const widest = {};
  const roomFor = (s, o, width) => {
    if (col[s] === undefined || col[o] === undefined || Math.abs(col[s] - col[o]) !== 1) return;
    const c = Math.min(col[s], col[o]);
    room[c] = Math.max(room[c] || 0, width);
  };
  nodes.forEach((n) => {
    widest[col[n.id]] = Math.max(widest[col[n.id]] || 0, textW(n.label) + NODE_PAD);
  });
  edges.forEach((e) => roomFor(e.s, e.o, textW(e.rel)));
  gaps.forEach((g) => roomFor(g.s, g.o, textW(g.label)));
  proposals.forEach((p) => {
    if (p.kind !== "R2_ADD" || !p.fact) return;
    (p.targets || []).filter((x) => x.qid === chain.qid).forEach((x) => {
      const h = hops.find((y) => y.hop_id === x.hop_id);
      if (h && h.a_nodes.length === 1 && h.b_nodes.length === 1) roomFor(h.a_nodes[0], h.b_nodes[0], Math.max(textW("will add:"), textW(p.fact.rel)));
    });
  });
  const xs = [0];
  for (let c = 1; c <= hops.length + 1; c += 1) {
    const need = ((widest[c - 1] || 0) + (widest[c] || 0)) / 2 + (room[c - 1] || 0) + 2 * LINE_FREE;
    xs[c] = xs[c - 1] + Math.max(MIN_STEP, Math.ceil(need));
  }
  const seen = {};
  const positions = {};
  nodes
    .slice()
    .sort((x, y) => col[x.id] - col[y.id])
    .forEach((n) => {
      const c = col[n.id];
      const k = seen[c] || 0;
      seen[c] = k + 1;
      positions[n.id] = { x: xs[c], y: (k - (rows[c] - 1) / 2) * 96 + (c % 2 ? 14 : -14) };
    });
  (chain.bridges || []).forEach((b) => {
    if (b.state === "shared") return;
    const L = hops.find((h) => h.hop_id === b.left);
    const R = hops.find((h) => h.hop_id === b.right);
    if (!L || !R || L.b_nodes.some((n) => R.a_nodes.includes(n))) return;
    const s = L.b_nodes.find((n) => ids.has(n));
    const o = R.a_nodes.find((n) => ids.has(n));
    if (s && o) gaps.push({ id: `split:${b.left}-${b.right}`, s, o, label: b.state === "K2" ? "same entity, two nodes" : "bridge undetermined" });
  });
  const pic = { nodes, positions, edges, gaps, hops, connected: Boolean(chain.connected) };
  pic.sig = JSON.stringify([nodes.map((n) => [n.id, n.label]), edges.map((e) => [e.id, e.s, e.o, e.added]), gaps.map((g) => g.id), pic.connected]);
  return pic;
}

// The node of `pic` that now carries `node` (after a merge the kept node lists the merged name among its aliases).
function hostOf(node, pic) {
  const want = norm(node.label);
  return pic.nodes.find((n) => norm(n.label) === want || n.aliases.some((x) => norm(x) === want)) || null;
}

// Two server pictures laid over each other so the screen can move from one to the other (t = 0 is a, t = 1 is b).
// Each element says where it exists: "both", "a" (disappears) or "b" (appears).
export function morphOf(a, b) {
  const an = new Map(a.nodes.map((n) => [n.id, n]));
  const bn = new Map(b.nodes.map((n) => [n.id, n]));
  const dock = (host, own) => (host ? { x: host.x, y: host.y + (own.y >= host.y ? 46 : -46) } : own);
  const nodes = [];
  new Set([...an.keys(), ...bn.keys()]).forEach((id) => {
    const inA = an.has(id);
    const inB = bn.has(id);
    const n = bn.get(id) || an.get(id);
    let from = a.positions[id];
    let to = b.positions[id];
    if (inA && !inB) {
      const host = hostOf(n, b);
      to = dock(host ? b.positions[host.id] : null, from);
    } else if (!inA && inB) {
      const host = hostOf(n, a);
      from = dock(host ? a.positions[host.id] : null, to);
    }
    nodes.push({ id, label: n.label, where: inA && inB ? "both" : inA ? "a" : "b", from, to });
  });
  const pos = (id, t) => {
    const n = nodes.find((x) => x.id === id);
    return { x: n.from.x + (n.to.x - n.from.x) * t, y: n.from.y + (n.to.y - n.from.y) * t };
  };
  const edges = [];
  const ae = new Map(a.edges.map((e) => [e.id, e]));
  const be = new Map(b.edges.map((e) => [e.id, e]));
  new Set([...ae.keys(), ...be.keys()]).forEach((id) => {
    const x = ae.get(id);
    const y = be.get(id);
    if (x && y && x.s === y.s && x.o === y.o) edges.push({ ...y, key: id, where: "both", hopA: x.hopId, hopB: y.hopId });
    else {
      // an edge whose end moved to another node (merge) is drawn twice and cross-faded
      if (x) edges.push({ ...x, key: y ? `${id}@a` : id, where: "a", moved: Boolean(y), hopA: x.hopId, hopB: "" });
      if (y) edges.push({ ...y, key: x ? `${id}@b` : id, where: "b", moved: Boolean(x), hopA: "", hopB: y.hopId });
    }
  });
  const ag = new Map(a.gaps.map((g) => [g.id, g]));
  const bg = new Map(b.gaps.map((g) => [g.id, g]));
  const gaps = [];
  new Set([...ag.keys(), ...bg.keys()]).forEach((id) => {
    const x = ag.get(id);
    const y = bg.get(id);
    if (x && y && x.s === y.s && x.o === y.o) gaps.push({ ...y, key: id, where: "both" });
    else {
      if (x) gaps.push({ ...x, key: y ? `${id}@a` : id, where: "a" });
      if (y) gaps.push({ ...y, key: x ? `${id}@b` : id, where: "b" });
    }
  });
  return { a, b, nodes, edges, gaps, pos, same: a.sig === b.sig };
}

// What is on screen at t: ids of the nodes and stored edges, and counts (used for the text alternative and tests).
export function shownAt(morph, t) {
  const on = (where) => where === "both" || (where === "a" ? t < 1 : t > 0);
  const edges = morph.edges.filter((e) => on(e.where));
  return {
    nodes: morph.nodes.filter((n) => on(n.where)).map((n) => n.id),
    edges: [...new Set(edges.map((e) => e.id))],
    added: [...new Set(edges.filter((e) => e.added).map((e) => e.id))],
    gaps: morph.gaps.filter((g) => on(g.where)).length,
  };
}

// Reverted edits per COMMIT event, from the REVERT events that point at it.
export function revertedEdits(events) {
  const out = {};
  (events || []).forEach((e) => {
    if (e.kind !== "REVERT" || !e.reverts_event_id) return;
    out[e.reverts_event_id] = out[e.reverts_event_id] || new Set();
    (e.edit_ids || []).forEach((id) => out[e.reverts_event_id].add(id));
  });
  return out;
}

// "full" | "partial" | "none" | "unknown" for one chain, from two path rows (preview or event).
export function resultClass(before, after) {
  if (!before || !after) return "unknown";
  if (!before.connected && after.connected) return "full";
  const breaks = (p) => (p.hops || []).filter((h) => !h.fact).length + (p.bridges || []).filter((b) => b.state === "K2").length;
  if (!after.connected && breaks(after) < breaks(before)) return "partial";
  return "none";
}

// The change in words, from the fields the proposal already carries (fact, merge, evidence). Returns text lines.
export function describeRepair(proposal, subgraph) {
  const passage = (id) => (subgraph.passages || []).find((p) => p.passage_id === id);
  const where = (proposal.evidence || [])
    .map((ev) => {
      const p = passage(ev.passage_id);
      return p && p.title ? `"${p.title}" (${ev.passage_id})` : ev.passage_id;
    })
    .join(", ");
  if (proposal.kind === "R2_ADD" && proposal.fact) {
    return [`Adds the relation "${proposal.fact.rel}" between "${proposal.fact.s_mention}" and "${proposal.fact.o_mention}" in passage ${where || "(none listed)"}.`];
  }
  if (proposal.kind === "R1_MERGE" && proposal.merge) {
    const name = (id) => {
      const n = (subgraph.nodes || []).find((x) => x.node_id === id);
      return n ? `"${n.name}" (${id})` : id;
    };
    const lines = proposal.merge.mention_ids.map((m) => `Moves mention ${String(m).slice(0, 8)} from node ${name(proposal.merge.drop_node_id)} to node ${name(proposal.merge.keep_node_id)}.`);
    lines.push(`The server gives mention ids, not the text of each mention. Evidence: ${(proposal.evidence || []).map((e) => `"${e.text_span}"`).join(" ")} in passage ${where || "(none listed)"}.`);
    return lines;
  }
  return ["This kind of repair has no description on this screen."];
}

// Stored edges of a picture as sentences (the text alternative of the graph).
export function edgeSentences(pic) {
  const name = (id) => pic.nodes.find((n) => n.id === id)?.label || id;
  return pic.edges.map((e) => ({ id: e.id, added: e.added, text: `${name(e.s)} — ${e.rel} → ${name(e.o)}` }));
}
