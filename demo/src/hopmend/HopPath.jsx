import React from "react";
import { BRIDGE_TEXT, CAUSE_TEXT, ENDPOINT_NAME, ENDPOINT_TEXT, REACH_MODES, REACH_PHRASE, REACH_BASIS_TEXT, brokenHopText } from "./labels.js";
import { pathSegments } from "./model.js";

const BRIDGE_WORD = { shared: "one node", K2: "two nodes (split)", undetermined: "not determined" };

// The chain as a horizontal path: entity, hop, entity, ... Broken hops and split bridges are drawn as gaps.
// `travelKey` restarts the highlight that runs along a connected chain.
export default function HopPath({ chain, selectedHop, onSelectHop, travelKey, compact }) {
  const segs = pathSegments(chain);
  const travel = chain.connected && travelKey ? " hm-travel" : "";
  return (
    <ol className={`hm-path${compact ? " hm-path-compact" : ""}${travel}`} key={travel ? travelKey : "still"} data-testid="hop-path" data-connected={String(Boolean(chain.connected))}>
      {segs.map((s, i) => {
        const style = { "--i": i };
        if (s.type === "entity") {
          return (
            <li key={`e${i}`} className={`hm-ent hm-ent-${s.status}`} style={style} title={`${ENDPOINT_NAME[s.status] || s.status}. ${ENDPOINT_TEXT[s.status] || ""}`} data-status={s.status}>
              <span className="hm-ent-name">{s.name}</span>
            </li>
          );
        }
        if (s.type === "bridge") {
          const split = s.bridge.state === "K2";
          return (
            <li key={`b${i}`} className={`hm-bridge hm-bridge-${s.bridge.state}`} style={style} data-testid="bridge-gap" data-state={s.bridge.state} title={BRIDGE_TEXT[s.bridge.state] || ""}>
              <span aria-hidden="true">{split ? "≠" : "?"}</span>
              <span className="hm-bridge-text">{split ? "split" : "not determined"}</span>
            </li>
          );
        }
        const { hop } = s;
        const broken = !hop.fact;
        const causes = hop.tags.map((t) => (CAUSE_TEXT[t] ? CAUSE_TEXT[t].short : t)).join(", ");
        const label = `Hop ${s.index + 1}: ${hop.a} to ${hop.b}. ${broken ? "Broken: no relation in the graph" : "Relation in the graph"}${causes ? `. Cause: ${causes}` : ""}`;
        const inner = (
          <>
            {compact ? null : <span className="hm-hop-id">hop {s.index + 1}</span>}
            <span className="hm-hop-line" aria-hidden="true">
              <span className="hm-hop-mark">{broken ? "✕" : "→"}</span>
            </span>
            <span className="hm-hop-note">{broken ? brokenHopText(hop.tags) : "relation"}</span>
          </>
        );
        return (
          <li key={`h${i}`} className={`hm-hop ${broken ? "broken" : "ok"}${selectedHop === hop.hop_id ? " on" : ""}`} style={style}>
            {onSelectHop ? (
              <button type="button" aria-label={label} aria-pressed={selectedHop === hop.hop_id} data-testid={`hop-${hop.hop_id}`} data-broken={String(broken)} onClick={() => onSelectHop(hop.hop_id)}>
                {inner}
              </button>
            ) : (
              <span className="hm-hop-static" aria-label={label} data-broken={String(broken)}>
                {inner}
              </span>
            )}
          </li>
        );
      })}
    </ol>
  );
}

// before -> after of one chain inside a preview or an event (rows of /repairs/preview paths_before / paths_after)
export function PathChange({ qid, before, after }) {
  const st = (p) => (p ? (p.connected ? "connected" : "broken") : "unknown");
  const ref = after || before;
  const hops = ref?.hops || [];
  const fact = (p, id) => p?.hops?.find((h) => h.hop_id === id)?.fact;
  const bridges = ref?.bridges || [];
  const bstate = (p, b) => p?.bridges?.find((x) => x.left === b.left && x.right === b.right)?.state;
  const bword = (v) => (v ? BRIDGE_WORD[v] || v : "unknown");
  const hopNo = (id) => hops.findIndex((h) => h.hop_id === id) + 1;
  const reach = (p) => {
    if (!p?.reach) return "unknown";
    const on = REACH_MODES.filter((m) => p.reach[m]);
    return on.length === REACH_MODES.length ? "all four ways of reading" : on.map((m) => REACH_PHRASE[m]).join(", ") || "none";
  };
  const basis = ref?.reach_basis;
  return (
    <div className="hm-change" data-testid={`path-change-${qid}`} data-before={st(before)} data-after={st(after)}>
      <p>
        <span className="hm-muted">Chain</span> <code>{qid}</code> <span className={`hm-pill hm-state-${st(before)}`}>{st(before)}</span>
        <span aria-hidden="true"> → </span>
        <span className="hm-sr"> becomes </span>
        <span className={`hm-pill hm-state-${st(after)}`}>{st(after)}</span>
        {st(before) === st(after) ? <span className="hm-muted"> (no change in connection; this is a valid result)</span> : null}
      </p>
      <ul className="hm-change-rows">
        {hops.map((h, i) => (
          <li key={h.hop_id} className={fact(before, h.hop_id) !== fact(after, h.hop_id) ? "changed" : ""}>
            Hop {i + 1} relation: {fact(before, h.hop_id) ? "yes" : "no"} → {fact(after, h.hop_id) ? "yes" : "no"}
          </li>
        ))}
        {bridges.map((b) => (
          <li key={`${b.left}${b.right}`} className={bstate(before, b) !== bstate(after, b) ? "changed" : ""}>
            Hops {hopNo(b.left)} and {hopNo(b.right)} at {b.entity}: {bword(bstate(before, b))} → {bword(bstate(after, b))}
          </li>
        ))}
        <li className={reach(before) !== reach(after) ? "changed" : ""} title={REACH_BASIS_TEXT[basis]?.long || ""}>
          Readable by: {reach(before)} → {reach(after)}
          {basis === "static" ? ` (${REACH_BASIS_TEXT.static.short.toLowerCase()})` : ""}
        </li>
      </ul>
    </div>
  );
}
