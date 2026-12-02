import React, { useEffect, useLayoutEffect, useRef } from "react";
import cytoscape from "cytoscape";

// Subgraph of one chain, drawn from the server's subgraph only. `morph` overlays two server pictures (model.morphOf):
// t = 0 shows the previous one, t = 1 the current one, and in between an edge that appeared draws itself, one that
// went away fades, and a node that was merged away docks under the node that now carries its name.
// `ghost` ({ kind, s, o, text } or null) is one dashed line for what approving the open preview would add. It is not a
// stored edge: it is drawn on the current picture only and never counted in data-edges, data-added-edges or data-gaps.
// A gap carries its own words from model.js: "no relation", or the cause for a hop broken at a mention boundary (labels.js).

function palette(el) {
  const cs = getComputedStyle(el);
  const v = (name) => cs.getPropertyValue(name).trim();
  return {
    edge: v("--hm-edge"),
    path: v("--hm-text"),
    ok: v("--hm-ok"),
    bad: v("--hm-bad"),
    node: v("--hm-node"),
    nodeBorder: v("--hm-node-border"),
    text: v("--hm-text"),
    bg: v("--hm-surface"),
  };
}

function stylesheet(c, reducedMotion) {
  const move = reducedMotion ? "0s" : "0.2s";
  return [
    {
      selector: "node",
      style: {
        "background-color": c.node,
        "border-color": c.nodeBorder,
        "border-width": 1.5,
        shape: "round-rectangle",
        label: "data(label)",
        color: c.text,
        "font-size": 12,
        "font-family": "Inter, system-ui, sans-serif",
        "text-valign": "center",
        "text-halign": "center",
        width: "label",
        height: 26,
        padding: "8px",
        "transition-property": "border-color, border-width, background-color",
        "transition-duration": move,
      },
    },
    {
      selector: "edge",
      style: {
        label: "data(label)",
        "font-size": 12,
        color: c.text,
        "text-background-color": c.bg,
        "text-background-opacity": 0.9,
        "text-background-padding": "2px",
        "text-rotation": "autorotate",
        width: 2,
        "curve-style": "bezier",
        "target-arrow-shape": "triangle",
        "arrow-scale": 0.9,
        "line-color": c.edge,
        "target-arrow-color": c.edge,
        "underlay-color": c.ok,
        "underlay-opacity": 0,
        "underlay-padding": 6,
        "transition-property": "line-color, target-arrow-color, width",
        "transition-duration": move,
      },
    },
    { selector: "edge.onpath", style: { width: 2.5 } },
    {
      selector: "edge.gap",
      style: { "line-style": "dotted", "line-color": c.bad, "target-arrow-shape": "none", width: 3.5, color: c.bad, "font-size": 12, "font-weight": 700 },
    },
    {
      selector: "edge.ghost",
      // its text is two short lines ("will add:" over the relation): one long line ran under the nodes at its ends
      // it bends further from the straight line than a stored edge does, so that its text clears the "no relation" text of the same pair
      style: { "line-style": "dashed", "line-dash-pattern": [7, 5], "line-color": c.ok, "target-arrow-color": c.ok, width: 2.5, color: c.ok, "font-weight": 700, "text-wrap": "wrap", "line-height": 1.15, "control-point-step-size": 78 },
    },
    { selector: "edge.ghost.merge", style: { "target-arrow-shape": "none" } },
    // between two nodes drawn one above the other the line is short: its text is set level, beside the line
    { selector: "edge.upright", style: { "text-rotation": "none", "text-margin-x": "data(tx)", "text-margin-y": "data(ty)" } },
    { selector: "edge.pathok", style: { "line-color": c.path, "target-arrow-color": c.path } },
    { selector: "edge.added", style: { "line-color": c.ok, "target-arrow-color": c.ok, width: 3 } },
    { selector: "node.sel", style: { "border-color": c.path, "border-width": 3 } },
    { selector: "node.cut", style: { "border-color": c.bad, "border-width": 3 } },
    { selector: "edge.sel", style: { width: 4.5 } },
    { selector: "node.trace", style: { "border-color": c.ok, "border-width": 4 } },
    { selector: "edge.trace", style: { width: 6, "line-color": c.ok, "target-arrow-color": c.ok } },
  ];
}

// The box is as tall as what it draws: the extent of the two pictures at the zoom the width allows, between these bounds (px).
const BOX_MIN = 150;
const BOX_MAX = 360;
const BOX_PAD = 36;
const ZOOM_CAP = 1.25;
const ZOOM_MIN = 0.3;

const lerp = (a, b, t) => a + (b - a) * t;
// Whether a line between two points runs more up-down than sideways, and where its text then goes (left of the line).
const upright = (p, q) => Boolean(p && q) && Math.abs(p.x - q.x) < Math.abs(p.y - q.y);
const beside = (text, ty) => ({ tx: -(String(text).length * 3.5 + 24), ty });

export default function ChainGraph({ morph, t, theme, selectedHop, traceTick, reducedMotion, onSelectHop, view, shown, ghost }) {
  const box = useRef(null);
  const cyRef = useRef(null);
  const prevT = useRef(null);
  const onSelect = useRef(onSelectHop);
  onSelect.current = onSelectHop;

  // Before the first paint, so the box is never seen at another height. It runs again only when the server picture changes.
  useLayoutEffect(() => {
    if (!box.current || !morph) return undefined;
    const elements = [
      ...morph.nodes.map((n) => ({ data: { id: n.id, label: n.label }, position: { ...n.to } })),
      ...morph.edges.map((e) => ({
        data: { id: `e:${e.key}`, source: e.s, target: e.o, label: e.rel, hopA: e.hopA, hopB: e.hopB },
        classes: e.added ? "added" : "",
      })),
      ...morph.gaps.map((g) => {
        const text = g.label;
        const at = (id) => morph.pos(id, g.where === "a" ? 0 : 1);
        return { data: { id: `g:${g.key}`, source: g.s, target: g.o, hopA: "", hopB: "", ...beside(text, -9), label: text }, classes: upright(at(g.s), at(g.o)) ? "gap upright" : "gap" };
      }),
    ];
    const cy = cytoscape({
      container: box.current,
      elements,
      style: stylesheet(palette(box.current), reducedMotion),
      layout: { name: "preset" },
      autoungrabify: true,
      boxSelectionEnabled: false,
      wheelSensitivity: 0.25,
      minZoom: ZOOM_MIN,
      maxZoom: 2.5,
    });
    // Height, zoom and centre from the drawn extent of both ends of the before / after slider: "Previous" and the slider move the
    // nodes to their earlier places in this same box (after a merge the earlier picture can be the wider one), and moving the slider
    // does not resize the box. The elements are measured at the earlier places, then put back at the current ones.
    const extentAt = (key) => {
      cy.batch(() => morph.nodes.forEach((n) => cy.getElementById(n.id).position({ ...n[key] })));
      return cy.elements().boundingBox();
    };
    const earlier = extentAt("from");
    const current = extentAt("to");
    const drawn = { x1: Math.min(earlier.x1, current.x1), x2: Math.max(earlier.x2, current.x2), y1: Math.min(earlier.y1, current.y1), y2: Math.max(earlier.y2, current.y2) };
    let top = drawn.y1;
    let bottom = drawn.y2;
    morph.nodes.forEach((n) =>
      [n.from, n.to].forEach((p) => {
        top = Math.min(top, p.y - 22);
        bottom = Math.max(bottom, p.y + 22);
      }),
    );
    const wide = Math.max(1, drawn.x2 - drawn.x1);
    const room = Math.max(1, box.current.clientWidth - 2 * BOX_PAD);
    const zoom = Math.min(ZOOM_CAP, room / wide);
    const tall = cy.elements().empty() ? BOX_MIN : Math.round(Math.min(BOX_MAX, Math.max(BOX_MIN, (bottom - top) * zoom + 2 * BOX_PAD)));
    box.current.style.height = `${tall}px`;
    box.current.dataset.fitHeight = String(tall);
    cy.resize();
    // A wide chain in a narrow box needs a smaller zoom than the wheel may reach: the first fit gets the zoom it needs, so that both
    // ends of the chain are in the box. The fit is made to the extent of both pictures (as cy.fit does for one: padding BOX_PAD, then
    // at most ZOOM_CAP, centred).
    if (!cy.elements().empty()) {
      const fitZoom = Math.min((cy.width() - 2 * BOX_PAD) / wide, (cy.height() - 2 * BOX_PAD) / Math.max(1, drawn.y2 - drawn.y1));
      if (fitZoom > 0 && fitZoom < ZOOM_MIN) cy.minZoom(fitZoom);
      const z = Math.max(cy.minZoom(), Math.min(ZOOM_CAP, fitZoom));
      cy.viewport({ zoom: z, pan: { x: (cy.width() - z * (drawn.x1 + drawn.x2)) / 2, y: (cy.height() - z * (drawn.y1 + drawn.y2)) / 2 } });
    }
    cy.on("tap", "edge", (ev) => {
      const hop = ev.target.data("hopB") || ev.target.data("hopA");
      if (hop && onSelect.current) onSelect.current(hop);
    });
    cyRef.current = cy;
    prevT.current = null;
    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, [morph]);

  useEffect(() => {
    const cy = cyRef.current;
    if (cy && box.current) cy.style(stylesheet(palette(box.current), reducedMotion));
  }, [theme, reducedMotion]);

  // place every element for the requested t
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !morph) return;
    const fade = (ele, where) => {
      const o = where === "both" ? 1 : where === "a" ? 1 - t : t;
      ele.style("display", o > 0 ? "element" : "none");
      ele.style("opacity", o);
    };
    cy.batch(() => {
      morph.nodes.forEach((n) => {
        const ele = cy.getElementById(n.id);
        ele.position({ x: lerp(n.from.x, n.to.x, t), y: lerp(n.from.y, n.to.y, t) });
        fade(ele, n.where);
      });
      morph.edges.forEach((e) => {
        const ele = cy.getElementById(`e:${e.key}`);
        ele.removeStyle();
        if (e.where === "b" && !e.moved && t > 0 && t < 1) {
          // a new edge draws itself from its source
          const p = morph.pos(e.s, t);
          const q = morph.pos(e.o, t);
          const len = Math.hypot(p.x - q.x, p.y - q.y);
          ele.style({ "line-style": "dashed", "line-dash-pattern": [Math.max(1, len * t), len * 2], "target-arrow-shape": "none", opacity: 0.4 + 0.6 * t });
        } else fade(ele, e.where);
        const hop = t >= 0.5 ? e.hopB : e.hopA;
        ele.toggleClass("onpath", Boolean(hop));
        ele.toggleClass("pathok", Boolean(hop) && (t >= 1 ? morph.b.connected : t <= 0 ? morph.a.connected : false));
      });
      // the two nodes on either side of something missing get a red border while that gap is the one shown
      const cut = new Set();
      morph.gaps.forEach((g) => {
        fade(cy.getElementById(`g:${g.key}`), g.where);
        if (g.where === "both" || (g.where === "a" ? t < 0.5 : t >= 0.5)) cut.add(g.s).add(g.o);
      });
      morph.nodes.forEach((n) => cy.getElementById(n.id).toggleClass("cut", cut.has(n.id)));
    });
    // a short pulse on what has just appeared
    const before = prevT.current;
    prevT.current = t;
    if (!reducedMotion && before !== null && before < 1 && t >= 1) {
      morph.edges
        .filter((e) => e.where === "b")
        .forEach((e) => {
          const ele = cy.getElementById(`e:${e.key}`);
          ele.style("underlay-opacity", 0.55);
          ele.animate({ style: { "underlay-opacity": 0 } }, { duration: 900 });
        });
    }
  }, [morph, t, reducedMotion]);

  // the previewed repair as one dashed line, only on the current picture and only while both of its nodes are drawn
  const ghostKind = ghost && t >= 1 ? ghost.kind : "";
  const ghostFrom = ghost ? ghost.s : "";
  const ghostTo = ghost ? ghost.o : "";
  const ghostText = ghost ? ghost.text : "";
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !ghostKind || cy.getElementById(ghostFrom).empty() || cy.getElementById(ghostTo).empty()) return undefined;
    const side = upright(cy.getElementById(ghostFrom).position(), cy.getElementById(ghostTo).position()) ? " upright" : "";
    const lines = ghostText.split(/: (.*)/s).filter(Boolean).map((x, k, all) => (k === 0 && all.length > 1 ? `${x}:` : x));
    const widest = lines.reduce((a, b) => (b.length > a.length ? b : a), "");
    const drawn = cy.add({ group: "edges", data: { id: "ghost", source: ghostFrom, target: ghostTo, hopA: "", hopB: "", ...beside(widest, 9), label: lines.join("\n") }, classes: `ghost ${ghostKind}${side}` });
    return () => {
      if (cyRef.current === cy) drawn.remove();
    };
  }, [morph, ghostKind, ghostFrom, ghostTo, ghostText]);

  const hopKey = t >= 0.5 ? "hopB" : "hopA";
  const pic = morph ? (t >= 0.5 ? morph.b : morph.a) : null;

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.elements().removeClass("sel");
    if (!selectedHop || !pic) return;
    const hop = pic.hops.find((h) => h.hop_id === selectedHop);
    if (!hop) return;
    cy.edges().filter((e) => e.data(hopKey) === selectedHop).addClass("sel");
    [...hop.a_nodes, ...hop.b_nodes].forEach((id) => cy.getElementById(id).addClass("sel"));
  }, [morph, selectedHop, hopKey, pic]);

  // highlight that travels along the chain, hop by hop
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !pic || !traceTick || reducedMotion) return undefined;
    const timers = [];
    const steps = [];
    pic.hops.forEach((h, i) => {
      if (i === 0) steps.push(h.a_nodes);
      steps.push(cy.edges().filter((e) => e.data(hopKey) === h.hop_id && e.visible()).map((e) => e.id()));
      steps.push([...h.b_nodes, ...(pic.hops[i + 1]?.a_nodes || [])]);
    });
    steps.forEach((ids, i) => {
      timers.push(setTimeout(() => ids.forEach((id) => cy.getElementById(id).addClass("trace")), i * 240));
    });
    timers.push(setTimeout(() => cy.elements().removeClass("trace"), steps.length * 240 + 900));
    return () => {
      timers.forEach(clearTimeout);
      if (cyRef.current) cyRef.current.elements().removeClass("trace");
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [morph, traceTick, reducedMotion]);

  return (
    <div
      ref={box}
      className="hm-graph"
      role="img"
      aria-label={`Subgraph of the chain from the server: ${shown.nodes.length} nodes, ${shown.edges.length} stored edges (${shown.added.length} added by a repair), ${shown.gaps} gap(s). Every stored edge is listed as text below the graph.${ghostKind ? " One dashed line previews the repair whose preview is open; it is not stored." : ""}`}
      aria-describedby="hm-graph-text"
      data-testid="chain-graph"
      data-view={view}
      data-style-transition={reducedMotion ? "0s" : "0.2s"}
      data-nodes={shown.nodes.join(" ")}
      data-edges={shown.edges.join(" ")}
      data-added-edges={shown.added.join(" ")}
      data-gaps={shown.gaps}
      data-ghost-edges={ghostKind}
    />
  );
}
