import React, { useEffect, useRef } from "react";
import cytoscape from "cytoscape";

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function styles() {
  const c = {
    main: cssVar("--lp-main"),
    prob: cssVar("--lp-probation"),
    dep: cssVar("--lp-deprecated"),
    inf: cssVar("--lp-inferred"),
    add: cssVar("--lp-added"),
    chg: cssVar("--lp-changed"),
    node: cssVar("--lp-node"),
    nodeBorder: cssVar("--lp-node-border"),
    text: cssVar("--lp-text"),
    bg: cssVar("--lp-bg"),
    sel: cssVar("--lp-accent"),
  };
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
        "font-size": 11,
        "font-family": "Inter, system-ui, sans-serif",
        "text-valign": "center",
        "text-halign": "center",
        width: "label",
        height: 24,
        padding: "6px",
      },
    },
    { selector: "node[?literal]", style: { shape: "rectangle", "border-style": "dotted" } },
    { selector: "node[?split]", style: { "border-style": "dashed", "border-width": 2.5, "border-color": c.chg } },
    { selector: "node:selected", style: { "border-color": c.sel, "border-width": 3 } },
    {
      selector: "edge",
      style: {
        width: 2,
        "curve-style": "bezier",
        "target-arrow-shape": "triangle",
        "arrow-scale": 0.9,
        label: "",
        "font-size": 11,
        color: c.text,
        "text-background-color": c.bg,
        "text-background-opacity": 0.85,
        "text-background-padding": "2px",
        "text-rotation": "autorotate",
        "line-color": c.main,
        "target-arrow-color": c.main,
      },
    },
    { selector: "edge[status = 'PROBATION']", style: { "line-style": "dashed", "line-color": c.prob, "target-arrow-color": c.prob } },
    {
      selector: "edge[status = 'DEPRECATED']",
      style: { "line-style": "dashed", "line-color": c.dep, "target-arrow-color": c.dep, opacity: 0.55, color: c.dep },
    },
    { selector: "edge[?inferred]", style: { "line-style": "dotted", "line-color": c.inf, "target-arrow-color": c.inf } },
    { selector: "edge[diff = 'added']", style: { "underlay-color": c.add, "underlay-opacity": 0.35, "underlay-padding": 5 } },
    { selector: "edge[diff = 'status_changed']", style: { "underlay-color": c.chg, "underlay-opacity": 0.35, "underlay-padding": 5 } },
    { selector: "edge:selected", style: { width: 4, "line-color": c.sel, "target-arrow-color": c.sel } },
    { selector: ".faded", style: { opacity: 0.12 } },
    { selector: "edge.lbl, edge:selected", style: { label: "data(label)" } },
    { selector: "node.seed", style: { "border-width": 3, "font-weight": 700 } },
    { selector: "node.hl", style: { "border-color": c.sel, "border-width": 2.5 } },
  ];
}

export default function GraphView({ data, showDiff, onSelectEdge, onSelectNode, onFocusNode, theme }) {
  const box = useRef(null);
  const cy = useRef(null);

  useEffect(() => {
    if (!box.current || !data) return undefined;
    const elements = [
      ...data.nodes.map((n) => ({ data: { id: n.id, label: n.label, literal: n.literal, split: Boolean(n.split_from) } })),
      ...data.edges.map((e) => ({
        data: {
          id: e.id,
          source: e.s,
          target: e.o,
          label: e.p_label,
          status: e.status,
          inferred: e.inferred,
          diff: showDiff ? e.diff || "" : "",
        },
      })),
    ];
    const inst = cytoscape({
      container: box.current,
      elements,
      style: styles(),
      layout: { name: "preset" },
      wheelSensitivity: 0.25,
      minZoom: 0.2,
      maxZoom: 3,
    });
    if (data.seed && inst.getElementById(data.seed).nonempty()) {
      // seed in the middle, rings by hop distance (deterministic)
      const seedNode = inst.getElementById(data.seed);
      seedNode.addClass("seed");
      const dist = {};
      inst.elements().bfs({ roots: seedNode, directed: false, visit: (v, e, u, i, depth) => { dist[v.id()] = depth; } });
      const ring = {};
      inst.nodes().sort((x, y) => (x.id() < y.id() ? -1 : 1)).forEach((n, i) => { ring[n.id()] = i % 2; });
      inst
        .layout({ name: "concentric", animate: false, padding: 30, minNodeSpacing: 8, avoidOverlap: true, nodeDimensionsIncludeLabels: true,
          // neighbours alternate between two rings so a hub's ring stays small enough to read
          concentric: (n) => {
            const d = dist[n.id()] ?? 3;
            if (d === 0) return 100;
            return 100 - d * 10 - (ring[n.id()] || 0) * 5;
          },
          levelWidth: () => 1 })
        .run();
    } else {
      // deterministic: start from a circle in id order, then force-directed refinement
      inst.layout({ name: "circle", sort: (a, b) => (a.id() < b.id() ? -1 : 1), animate: false }).run();
      inst
        .layout({ name: "cose", animate: false, randomize: false, padding: 40, nodeRepulsion: () => 400000, idealEdgeLength: () => 170, gravity: 0.15, numIter: 2000, nodeDimensionsIncludeLabels: true,
          nodeOverlap: 20, componentSpacing: 80 })
        .run();
    }
    // keep labels readable: never zoom out below 0.6 (pan to see the rest), never blow up past 1.1
    if (inst.zoom() > 1.1) {
      inst.zoom(1.1);
      inst.center();
    } else if (inst.zoom() < 0.6) {
      inst.zoom(0.6);
      const seedNode = data.seed ? inst.getElementById(data.seed) : null;
      if (seedNode && seedNode.nonempty()) inst.center(seedNode);
      else inst.center();
    }
    inst.on("tap", "edge", (ev) => onSelectEdge(ev.target.id()));
    inst.on("tap", "node", (ev) => onSelectNode(ev.target.id()));
    if (onFocusNode) inst.on("dbltap", "node", (ev) => !ev.target.data("literal") && onFocusNode(ev.target.id()));
    // hover: light up the node's neighbourhood, fade the rest
    inst.on("mouseover", "node", (ev) => {
      const hood = ev.target.closedNeighborhood();
      inst.elements().not(hood).addClass("faded");
      ev.target.addClass("hl");
      ev.target.connectedEdges().addClass("lbl");
    });
    inst.on("mouseout", "node", () => inst.elements().removeClass("faded hl lbl"));
    inst.on("mouseover", "edge", (ev) => ev.target.addClass("lbl"));
    inst.on("mouseout", "edge", (ev) => ev.target.removeClass("lbl"));
    inst.on("tap", (ev) => {
      if (ev.target === inst) {
        onSelectEdge(null);
        onSelectNode(null);
      }
    });
    cy.current = inst;
    return () => inst.destroy();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, showDiff, theme]);

  return <div className="lp-graph" ref={box} role="img" aria-label="Knowledge graph of the selected round" />;
}
