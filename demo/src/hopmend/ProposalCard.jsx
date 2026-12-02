import React from "react";
import { Details, Hash, Term } from "./bits.jsx";
import { GATE_TEXT, P3_TEXT, PROPOSAL_STATUS_TEXT, short } from "./labels.js";
import { locateSpan } from "./model.js";

// Evidence sentence marked inside its passage (S3).
export function Evidence({ evidence, passages }) {
  return (
    <div className="hm-evidence">
      {evidence.map((ev, i) => {
        const p = passages.find((x) => x.passage_id === ev.passage_id);
        const parts = p ? locateSpan(p.text, ev) : null;
        return (
          <figure key={`${ev.passage_id}-${i}`} className="hm-passage" data-testid="evidence">
            <figcaption>
              Evidence · passage <code>{ev.passage_id}</code>
              {p && p.title ? ` · ${p.title}` : ""}
            </figcaption>
            {parts ? (
              <blockquote>
                {parts[0]}
                <mark data-testid="evidence-mark">{parts[1]}</mark>
                {parts[2]}
              </blockquote>
            ) : (
              <>
                <blockquote>
                  <mark data-testid="evidence-mark">{ev.text_span}</mark>
                </blockquote>
                <p className="hm-muted hm-small">
                  {p ? "The span could not be located inside the passage text, so it is shown alone." : "The passage is not part of this chain's subgraph, so the span is shown alone."}
                </p>
              </>
            )}
          </figure>
        );
      })}
    </div>
  );
}

function nodeFacts(node, subgraph) {
  const name = (id) => subgraph.nodes.find((n) => n.node_id === id)?.name || id;
  return subgraph.edges
    .filter((e) => e.s === node.node_id || e.o === node.node_id)
    .map((e) => ({ id: e.edge_id, text: `${name(e.s)} — ${e.rel} → ${name(e.o)}` }));
}

// R1: the two nodes with their relations, the one that gives up the mentions above the one that keeps them. `merged`
// (0..1) says which side holds the mentions. Nodes are not deleted by a merge; only the listed mentions change owner.
export function MergeView({ proposal, subgraph, before, merged }) {
  const { keep_node_id: keepId, drop_node_id: dropId, mention_ids: mentions } = proposal.merge;
  // the current subgraph first; a node merged away is looked up in the previous snapshot when there is one
  const find = (id) => {
    const now = subgraph.nodes.find((n) => n.node_id === id);
    if (now) return { node: now, graph: subgraph, past: false };
    const old = before ? before.nodes.find((n) => n.node_id === id) : null;
    return old ? { node: old, graph: before, past: true } : { node: null, graph: subgraph, past: false };
  };
  const keep = find(keepId);
  const drop = find(dropId);
  const on = merged >= 0.5;
  const column = ({ node, graph, past }, id, role) => {
    const holds = role === "keep" ? on : !on;
    return (
      <div className={`hm-merge-col hm-merge-${role}`} data-testid={`merge-${role}`} data-in-graph={String(Boolean(node) && !past)}>
        <p className="hm-label">{role === "keep" ? "Keeps the mentions" : "Gives up the mentions"}</p>
        <h4>{node ? node.name : <code>{id}</code>}</h4>
        {node && node.aliases.length ? <p className="hm-muted hm-small">Also written as: {node.aliases.join(", ")}</p> : null}
        {node ? (
          <ul className="hm-facts" aria-label={past ? "Relations it held before the merge" : "Relations stored on this node"}>
            {nodeFacts(node, graph).map((f) => (
              <li key={f.id}>{f.text}</li>
            ))}
            {nodeFacts(node, graph).length === 0 ? <li className="hm-muted">no relation in this subgraph</li> : null}
          </ul>
        ) : null}
        {!node || past ? (
          <p className="hm-muted hm-small" data-testid="merged-away">
            Not a separate node in the current graph: its mentions belong to the kept node.
          </p>
        ) : null}
        <Details summary="Node and mention ids">
          <p>
            node <code>{id}</code>
          </p>
          <ul className={`hm-mentions ${holds ? "in" : "out"}`} aria-label={holds ? "Mentions held now" : "Mentions not held now"}>
            {mentions.map((m) => (
              <li key={m} title={m}>
                <code>{short(m, 8)}</code>
              </li>
            ))}
          </ul>
        </Details>
      </div>
    );
  };
  return (
    <div className="hm-merge" data-testid="merge-view" data-merged={String(on)}>
      {column(drop, dropId, "drop")}
      <div className="hm-merge-arrow" aria-hidden="true">
        ↓ {mentions.length} mention{mentions.length > 1 ? "s" : ""}
      </div>
      {column(keep, keepId, "keep")}
      <p className="hm-muted hm-small hm-merge-note">
        A merge reassigns the {mentions.length} listed mention(s) to the kept node. The other node is not deleted.
        {on ? " Showing the state after the merge." : " Showing the state before the merge."}
      </p>
    </div>
  );
}

// One proposed repair, top to bottom: what kind and its status, what it does, the evidence, the approval condition,
// the action (children), and the folded details. `top` is the result box of an application made on this page.
export default function ProposalCard({ proposal, subgraph, before, chain, merged, top, eventId, children }) {
  const p3 = proposal.gate.p3 || { state: "unknown", per_labeler: [] };
  const hopIndex = chain.hops.findIndex((h) => proposal.targets.some((t) => t.qid === chain.qid && t.hop_id === h.hop_id));
  const hop = hopIndex >= 0 ? chain.hops[hopIndex] : null;
  const g = proposal.generator;
  const gate = proposal.gate.status;
  return (
    <article className="hm-card hm-proposal" data-testid={`proposal-${proposal.proposal_id}`} data-status={proposal.status} data-kind={proposal.kind}>
      {top}
      <header>
        <h3>
          <Term kind="repair" code={proposal.kind} />
        </h3>
        <span className={`hm-pill hm-prop-${proposal.status}`} data-testid="proposal-status">
          {PROPOSAL_STATUS_TEXT[proposal.status] || proposal.status}
        </span>
      </header>

      {proposal.kind === "R2_ADD" && proposal.fact ? (
        <p className="hm-fact" data-testid="proposal-fact" aria-label="Relation to add">
          <b>{proposal.fact.s_mention}</b> <span className="hm-rel">{proposal.fact.rel}</span> <b>{proposal.fact.o_mention}</b>
        </p>
      ) : null}
      {proposal.kind === "R1_MERGE" && proposal.merge && proposal.status !== "PARTIALLY_REVERTED" ? <MergeView proposal={proposal} subgraph={subgraph} before={before} merged={merged} /> : null}
      {proposal.kind === "R1_MERGE" && proposal.merge && proposal.status === "PARTIALLY_REVERTED" ? (
        <div className="hm-note" data-testid="merge-partial">
          <p>
            <b>Partly reverted; ownership of individual mentions is not shown.</b>
          </p>
          <p className="hm-small">
            This merge moves {proposal.merge.mention_ids.length} mention(s) from node <code>{proposal.merge.drop_node_id}</code> to node <code>{proposal.merge.keep_node_id}</code>. Some of those moves were
            reverted and the server does not report which node holds each mention now, so no comparison of the two nodes is drawn. The hop path and the graph show the current server state.
          </p>
        </div>
      ) : null}

      <Evidence evidence={proposal.evidence} passages={subgraph.passages} />

      <p className="hm-gate" data-testid="gate" data-gate={gate} data-p3={p3.state}>
        <Term kind="gate" code={gate} />. {gate === "HUMAN_ONLY" ? "Never applied automatically." : GATE_TEXT[gate] || "Never applied automatically."}
      </p>

      {children}

      <Details summary="Details" testid="proposal-details">
        <dl className="hm-kv">
          <dt>Proposal</dt>
          <dd>
            <code>{proposal.proposal_id}</code>
          </dd>
          {eventId ? (
            <>
              <dt>Event</dt>
              <dd>
                <Hash value={eventId} label="event" />
              </dd>
            </>
          ) : null}
          <dt>Target</dt>
          <dd>
            {hop ? `Hop ${hopIndex + 1} (${hop.a} → ${hop.b})` : `hop ${proposal.targets.map((t) => t.hop_id).join(", ")}`}
          </dd>
          <dt>Approval code</dt>
          <dd>
            <code>{gate}</code>
          </dd>
          <dt>Precision</dt>
          <dd>
            <span className={`hm-pill hm-p3-${p3.state}`} data-testid="p3-state">
              Precision of this repair kind: {P3_TEXT[p3.state] || p3.state}
            </span>
          </dd>
          <dt>Label source</dt>
          <dd>
            {p3.source && p3.source !== "none" ? p3.source : "none"}
            {p3.per_labeler && p3.per_labeler.length ? "" : " · no labeler counts"}
            {p3.scope && p3.scope.repair_kind ? ` · scope ${p3.scope.repair_kind}` : ""}
          </dd>
        </dl>
        {p3.per_labeler && p3.per_labeler.length ? (
          <table className="hm-table">
            <thead>
              <tr>
                <th>Labeler</th>
                <th>n</th>
                <th>correct</th>
                <th>wrong</th>
                <th>unsure</th>
                <th>Wilson lower</th>
              </tr>
            </thead>
            <tbody>
              {p3.per_labeler.map((l) => (
                <tr key={l.labeler_id}>
                  <td>{l.labeler_id}</td>
                  <td>{l.n}</td>
                  <td>{l.correct}</td>
                  <td>{l.wrong}</td>
                  <td>{l.unsure}</td>
                  <td>{l.wilson_lower ?? "undefined"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
        <p className="hm-muted" data-testid="generator">
          Generator: <b>{g.name}</b> version {g.version} · method {g.method} · input <Hash value={g.input_sha256} n={8} label="input hash" />
        </p>
      </Details>
    </article>
  );
}
