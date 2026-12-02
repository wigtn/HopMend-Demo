import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, newIdempotencyKey, stampOf, useInStep, useLoad } from "./api.js";
import { Details, ErrorBox, Gloss, HmLink as Link, Hash, Loading, ReachTable, StatePill, Term, UncertainBox, focusSoon, useTween } from "./bits.jsx";
import ChainGraph from "./ChainGraph.jsx";
import HopPath, { PathChange } from "./HopPath.jsx";
import { BRIDGE_TEXT, CAUSE_TEXT, NOT_APPLICABLE_TEXT, NOT_COMPUTED_READERS, OUT_OF_SCOPE_CAUSES, REACH_BASIS_TEXT, RESULT_CLASS_TEXT, baselineParts, chainState, scopeNotice, staysBrokenText, verdictParts, verdictText, writeBlock } from "./labels.js";
import { describeRepair, edgeSentences, morphOf, picture, resultClass, shownAt } from "./model.js";
import ProposalCard from "./ProposalCard.jsx";

// Sentence parts from labels.js (strings and { cause } items) as text with the cause names drawn by Term.
function Parts({ parts }) {
  return parts.map((p, i) => (typeof p === "string" ? <React.Fragment key={i}>{p}</React.Fragment> : <Term key={i} kind="cause" code={p.cause} lower />));
}

// The current state of the chain in one sentence, then (only when it differs) the state before any repair.
function Verdict({ chain }) {
  const base = chain.baseline;
  const differs = Boolean(base && (base.connected !== chain.connected || JSON.stringify(base.need) !== JSON.stringify(chain.need)));
  return (
    <p className="hm-verdict">
      <StatePill state={chainState(chain)} />
      <span data-testid="need" data-need={chain.need.join(" ")}>
        <Parts parts={verdictParts(chain)} />
      </span>
      {base ? (
        <span className={differs ? "hm-muted" : "hm-sr"} data-testid="baseline" data-differs={String(differs)}>
          <Parts parts={baselineParts(chain)} />
        </span>
      ) : null}
    </p>
  );
}

// The selected hop: its two ends, why it is broken, and the passages it was read from.
function HopDetail({ chain, hop, index, passages }) {
  // the word "node" is explained once: on end a when it has a node, else on end b
  const glossEnd = hop.a_status === "ALIGNED" ? "a" : hop.b_status === "ALIGNED" ? "b" : "";
  const end = (side, name, status, nodes) => (
    <>
      <dt>{name}</dt>
      <dd>
        <span data-testid="endpoint-status" data-status={status}>
          {side === glossEnd ? (
            <Gloss term="node">
              <Term kind="endpoint" code={status} quiet />
            </Gloss>
          ) : (
            <Term kind="endpoint" code={status} />
          )}
        </span>
        <span className="hm-sr"> {nodes.length ? `(node ${nodes.join(", ")})` : "(no aligned node)"}</span>
      </dd>
    </>
  );
  const bridges = (chain.bridges || []).filter((b) => b.left === hop.hop_id || b.right === hop.hop_id);
  const hopNo = (id) => chain.hops.findIndex((h) => h.hop_id === id) + 1;
  return (
    <section className="hm-hop-detail" data-testid="hop-panel" data-hop={hop.hop_id} aria-label={`Hop ${index + 1}`} aria-live="polite" tabIndex={-1}>
      <h3>
        <Gloss term="hop">Hop</Gloss> {index + 1} ·{" "}
        <span className={hop.fact ? "hm-yes" : "hm-no"}>
          {hop.fact ? "" : "no "}
          <Gloss term="relation" /> in the graph
        </span>
      </h3>
      <dl className="hm-ends">
        {end("a", hop.a, hop.a_status, hop.a_nodes)}
        {end("b", hop.b, hop.b_status, hop.b_nodes)}
      </dl>
      {hop.tags.map((t) => (
        <p key={t} className="hm-why" data-testid="hop-why">
          <b>Why:</b> <Term kind="cause" code={t} />. {CAUSE_TEXT[t]?.long || ""}
        </p>
      ))}
      {hop.fact && hop.tags.length ? <p className="hm-muted hm-small">The cause was assigned when the break was detected. The hop has a relation in the current graph state.</p> : null}
      {bridges.map((b) =>
        b.state === "K2" ? (
          <p key={`${b.left}${b.right}`} className="hm-why" data-testid="hop-why">
            <b>Why:</b> <Term kind="cause" code="K2" />. Hops {hopNo(b.left)} and {hopNo(b.right)} meet at <b>{b.entity}</b>. {BRIDGE_TEXT.K2}
          </p>
        ) : (
          <p key={`${b.left}${b.right}`} className="hm-small hm-muted">
            Where hops {hopNo(b.left)} and {hopNo(b.right)} meet at <b>{b.entity}</b>: {BRIDGE_TEXT[b.state] || b.state}
          </p>
        ),
      )}
      {hop.passage_ids.map((pid, i) => {
        const p = passages.find((x) => x.passage_id === pid);
        return (
          <figure key={pid} className="hm-passage" data-testid="hop-passage" tabIndex={-1}>
            <figcaption>
              Evidence · {i === 0 ? <Gloss term="passage" /> : "passage"} <code>{pid}</code>
              {p && p.title ? ` · ${p.title}` : ""}
            </figcaption>
            <blockquote>{p ? p.text : "The passage text is not in the sample."}</blockquote>
          </figure>
        );
      })}
      {hop.passage_ids.length === 0 ? <p className="hm-muted">No passage is recorded for this hop.</p> : null}
      <Details summary="Details">
        <dl className="hm-kv">
          <dt>Hop id</dt>
          <dd>
            <code>{hop.hop_id}</code>
          </dd>
          <dt>Node of {hop.a}</dt>
          <dd>{hop.a_nodes.length ? hop.a_nodes.map((n) => <code key={n}>{n}</code>) : "no aligned node"}</dd>
          <dt>Node of {hop.b}</dt>
          <dd>{hop.b_nodes.length ? hop.b_nodes.map((n) => <code key={n}>{n}</code>) : "no aligned node"}</dd>
        </dl>
      </Details>
    </section>
  );
}

// Move the view and the keyboard focus to one element of the page: the one the earliest selector of the list finds.
// Nothing else happens: no request is sent.
function showAndFocus(selectors, reducedMotion) {
  const el = selectors.map((x) => document.querySelector(x)).find(Boolean);
  if (!el) return;
  el.scrollIntoView({ block: "nearest", behavior: reducedMotion ? "auto" : "smooth" });
  el.focus({ preventScroll: true });
}

// What to do next on this page, decided only from what the page knows: whether a repair is proposed, whether its
// preview is open, whether it is applied. Steps 1 and 2 are marked as done when the page already shows what they ask
// for (the break is the selected hop, its evidence passage is on the page) and a later step is the current one, and step 3 while its preview is open; the
// mark says "shown", not "read". Pressing a step moves the view and the focus; it never asks for a preview and never approves.
function Guide({ proposals, preview, block, reducedMotion, breakShown, evidenceShown, stays }) {
  const open = Boolean(preview);
  const pending = proposals.find((p) => p.status === "PROPOSED");
  const applied = proposals.some((p) => p.status === "APPLIED");
  const step = open ? "4" : pending ? "3" : applied ? "done" : "1";
  const usable = open || Boolean(pending);
  const blocked = usable && block ? block : null;
  const shown1 = step !== "1" && Boolean(breakShown);
  const shown2 = shown1 && Boolean(evidenceShown);
  let note = null;
  if (blocked) note = blocked.text;
  else if (open && stays) note = stays;
  else if (step === "done") note = "This repair is applied. You can undo it in History.";
  else if (step === "1") note = proposals.length ? "No repair of this chain can be previewed now." : "No repair is proposed for this chain.";
  const previewTarget = open ? ["[data-testid='apply-panel']"] : pending ? [`[data-testid='proposal-${pending.proposal_id}'] [data-testid='preview-repair']`] : null;
  const steps = [
    { n: "1", text: "Find the break", to: ["[data-testid='path-card']"], shown: shown1 },
    { n: "2", text: "Check the evidence", to: ["[data-testid='hop-panel'] [data-testid='hop-passage']", "[data-testid='hop-panel']"], shown: shown2 },
    { n: "3", text: "Preview the repair", to: previewTarget, dim: !usable, shown: open },
    { n: "4", text: step === "done" ? "Applied" : "Approve", to: open ? ["[data-testid='approve']"] : null, dim: (!usable && step !== "done") || Boolean(blocked), done: step === "done" },
  ];
  return (
    <nav className="hm-guide" aria-label="How to use this page" data-testid="guide" data-step={step}>
      <span className="hm-guide-title">How to use this page</span>
      <ol>
        {steps.map((x) => (
          <li key={x.n}>
            <button
              type="button"
              className={`hm-guide-step${x.dim ? " dim" : ""}${x.done ? " done" : ""}`}
              aria-current={x.n === step ? "step" : undefined}
              disabled={!x.to}
              onClick={() => showAndFocus(x.to, reducedMotion)}
              title={x.shown ? "Already shown on this page" : undefined}
              data-state={x.n === step ? "current" : x.done || x.shown ? "done" : "todo"}
              data-testid={`guide-step-${x.n}`}
            >
              <span className="hm-guide-n" aria-hidden={x.done ? "true" : undefined}>
                {x.done || x.shown ? "✓" : x.n}
              </span>
              {x.text}
              {x.shown ? <span className="hm-sr"> (already shown on this page)</span> : null}
            </button>
          </li>
        ))}
      </ol>
      {note ? (
        <p className="hm-guide-note" data-testid="guide-note">
          {note}
        </p>
      ) : null}
    </nav>
  );
}

// What approving the open preview would add, read only from the proposal of that preview: `line` is the dashed line
// to draw (null when its two nodes are not both in the current picture) and `words` the same thing as text.
function ghostOf(proposal, chain, pic) {
  const has = (id) => Boolean(id) && pic.nodes.some((n) => n.id === id);
  const name = (id) => pic.nodes.find((n) => n.id === id)?.label || id;
  if (proposal.kind === "R2_ADD" && proposal.fact) {
    const target = proposal.targets.find((x) => x.qid === chain.qid);
    const hop = target ? chain.hops.find((h) => h.hop_id === target.hop_id) : null;
    // The proposal names mentions, not nodes, and the server decides the nodes when it applies the edit. The line is drawn only when
    // each end of the hop is aligned to exactly one node; with more than one, picking a node would be a guess of this screen.
    const one = (nodes) => (Array.isArray(nodes) && nodes.length === 1 ? nodes[0] : null);
    const s = hop ? one(hop.a_nodes) : null;
    const o = hop ? one(hop.b_nodes) : null;
    const { s_mention: subject, rel, o_mention: object } = proposal.fact;
    return { kind: "add", line: has(s) && has(o) && s !== o ? { s, o, text: `will add: ${rel}` } : null, words: `${subject} — ${rel} → ${object} (would be added by the previewed repair)` };
  }
  if (proposal.kind === "R1_MERGE" && proposal.merge) {
    const { keep_node_id: keep, drop_node_id: drop } = proposal.merge;
    return { kind: "merge", line: has(keep) && has(drop) && keep !== drop ? { s: drop, o: keep, text: "will merge" } : null, words: `${name(drop)} and ${name(keep)} (would be merged by the previewed repair)` };
  }
  return { kind: "", line: null, words: null };
}

function GraphLegend({ preview }) {
  return (
    <ul className="hm-legend" aria-label="Legend">
      <li>
        <span className="hm-legend-line stored" aria-hidden="true" /> stored
      </li>
      <li>
        <span className="hm-legend-line added" aria-hidden="true" /> added by a repair
      </li>
      <li>
        <span className="hm-legend-line missing" aria-hidden="true" /> missing on the path
      </li>
      {preview ? (
        <li data-testid="legend-preview">
          <span className="hm-legend-line ghost" aria-hidden="true" /> after approval (preview)
        </li>
      ) : null}
    </ul>
  );
}

function ApplyPanel({ preview, proposal, subgraph, block, busy, stale, error, go, onApprove, onCancel, onRefresh, onReloadState }) {
  const ref = useRef(null);
  useEffect(() => {
    if (ref.current) ref.current.focus();
  }, [preview.preview_hash]);
  const qids = Object.keys(preview.paths_after || {});
  const uncertain = error && error.code === "RESULT_UNCERTAIN";
  const canRefresh = error && ["STALE_PREVIEW", "TAMPERED_PREVIEW", "IDEMPOTENCY_CONFLICT", "BAD_TRANSITION"].includes(error.code);
  return (
    <section className="hm-apply" data-testid="apply-panel" aria-label="Repair preview" tabIndex={-1} ref={ref}>
      <h4>What will change</h4>
      <ul className="hm-change-words" data-testid="preview-words">
        {describeRepair(proposal, subgraph).map((line, i) => (
          <li key={i}>{line}</li>
        ))}
      </ul>
      {qids.map((q) => (
        <React.Fragment key={q}>
          <p className="hm-small" data-testid={`preview-class-${q}`} data-class={resultClass(preview.paths_before[q], preview.paths_after[q])}>
            Expected result for <code>{q}</code>: {RESULT_CLASS_TEXT[resultClass(preview.paths_before[q], preview.paths_after[q])]}.
          </p>
          {staysBrokenText(preview.paths_after[q]) ? (
            <p className="hm-note" data-testid={`preview-remaining-${q}`}>
              {staysBrokenText(preview.paths_after[q])}
            </p>
          ) : null}
          <PathChange qid={q} before={preview.paths_before[q]} after={preview.paths_after[q]} />
        </React.Fragment>
      ))}
      {qids.length === 0 ? <p className="hm-muted">No chain of the sample is affected.</p> : null}
      {stale && !uncertain ? (
        <p className="hm-note" data-testid="stale-preview-note">
          The graph changed after this preview was made. The server will refuse it; request a new preview.{" "}
          <button type="button" className="hm-link" onClick={onRefresh}>
            Request a new preview
          </button>
        </p>
      ) : null}
      {uncertain ? (
        <UncertainBox error={error} what="application" go={go} onReload={onReloadState} />
      ) : (
        <ErrorBox error={error} testid="apply-error" onRetry={canRefresh ? onRefresh : null} retryLabel="Request a new preview" />
      )}
      {block ? (
        <p className="hm-note" data-testid="write-block" data-code={block.code}>
          {block.text}
        </p>
      ) : null}
      <p className="hm-small hm-muted hm-before-approve">Nothing is applied until you approve.</p>
      <div className="hm-actions">
        <button type="button" className="hm-btn hm-btn-primary" onClick={onApprove} disabled={busy || Boolean(block) || Boolean(uncertain)} data-testid="approve">
          {busy ? "Applying…" : "Approve and apply"}
        </button>
        <button type="button" className="hm-btn hm-btn-ghost" onClick={onCancel} disabled={busy} data-testid="cancel-preview">
          {uncertain ? "Close" : "Cancel"}
        </button>
      </div>
      <Details summary="Technical details" testid="preview-technical">
        <dl className="hm-kv">
          <dt>Proposal</dt>
          <dd>
            <code>{preview.proposal_id}</code>
          </dd>
          <dt>Edits</dt>
          <dd data-testid="preview-edits">
            {preview.edit_ids.length} ({(preview.edits || []).map((e) => e.op).join(", ") || "no operation listed"}){" "}
            {preview.edit_ids.map((e) => (
              <Hash key={e} value={e} n={8} />
            ))}
          </dd>
          <dt>Changed edges</dt>
          <dd data-testid="changed-edges">
            {preview.changed_edge_ids.length === 0 ? "none (mention reassignment only)" : null}
            {preview.changed_edge_ids.map((e) => (
              <Hash key={e} value={e} n={12} label="changed edge" />
            ))}
          </dd>
          <dt>Graph state</dt>
          <dd>
            <Hash value={preview.state_hash_before} /> → <Hash value={preview.state_hash_after} />
          </dd>
          <dt>preview_hash</dt>
          <dd>
            <code className="hm-hash-full" data-testid="preview-hash">
              {preview.preview_hash}
            </code>
          </dd>
        </dl>
        <p className="hm-muted">The server applies exactly this preview: if the graph changes first, it refuses and asks for a new preview.</p>
      </Details>
    </section>
  );
}

export default function ChainDetail({ qid, go, appState, onChanged, registerEsc, theme, reducedMotion, snapshots }) {
  const load = useLoad(() => api.chain(qid), [qid]);
  const { data, error, loading, reload } = load;
  const events = useLoad(() => api.events(), [qid]);
  const [pickedHop, setPickedHop] = useState(null); // null: the default hop (the first broken one, else the first)
  const [preview, setPreview] = useState(null); // { data, key, proposalId }
  const [applyError, setApplyError] = useState(null);
  const [previewError, setPreviewError] = useState(null);
  const [busy, setBusy] = useState(false);
  // { eventId, proposalId, before, after, confirmed }: before / after come from the sealed preview of the commit;
  // confirmed is null while the follow-up read runs, false when it failed, or { connected } from the server.
  const [result, setResult] = useState(null);
  const [travel, setTravel] = useState(0);
  const [pair, setPair] = useState(null); // { prev, cur }: the last two server snapshots of this chain seen here
  const [t, tweenTo, setT] = useTween(1, reducedMotion);
  const headRef = useRef(null);

  const chain = data?.chain;
  const proposals = data?.proposals || [];
  const block = writeBlock(appState);

  // The graph is the server's subgraph. When a new snapshot differs from the one seen before (a repair was applied
  // or reverted, here or elsewhere), keep both so the change can be animated and looked at again with the slider.
  // A snapshot is identified by run, revision and state hash together, never by the hash alone.
  useEffect(() => {
    if (!data) return undefined;
    const statuses = Object.fromEntries(data.proposals.map((p) => [p.proposal_id, p.status]));
    const cur = { key: `${appState?.run_id}|${stampOf(data)}`, pic: picture(data.chain, data.subgraph, data.proposals), subgraph: data.subgraph, statuses };
    const cached = snapshots.current[qid];
    if (cached && cached.cur.key === cur.key) {
      setPair({ prev: cached.prev, cur: cached.cur });
      setT(1);
      return undefined;
    }
    const prev = cached && cached.cur.pic.sig !== cur.pic.sig ? cached.cur : null;
    snapshots.current[qid] = { prev, cur };
    setPair({ prev, cur });
    if (!prev || reducedMotion) {
      setT(1);
      return undefined;
    }
    setT(0);
    const id = setTimeout(() => {
      tweenTo(1, 1300);
      setTravel((n) => n + 1);
    }, 350);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  // stale data: the chain, the events and /state must describe the same (revision, state hash)
  const updating = useInStep([load, events], appState, onChanged, busy);

  useEffect(() => {
    if (chain && headRef.current) headRef.current.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chain?.qid]);

  const hops = chain?.hops || [];
  const defaultHop = (hops.find((h) => !h.fact) || hops[0])?.hop_id || null;
  const selectedHop = pickedHop && hops.some((h) => h.hop_id === pickedHop) ? pickedHop : defaultHop;
  const closePreview = () => {
    if (preview) focusSoon(`[data-testid='proposal-${preview.proposalId}'] [data-testid='preview-repair']`);
    setPreview(null);
    setApplyError(null);
  };

  // Esc closes the open preview; else it puts the selection back on the default hop; else it goes back to the list.
  useEffect(
    () =>
      registerEsc(() => {
        if (preview && !busy) {
          closePreview();
          return true;
        }
        if (preview) return true; // a commit is running: stay on the page
        if (selectedHop !== defaultHop) {
          setPickedHop(null);
          focusSoon(`[data-testid='hop-${defaultHop}']`);
          return true;
        }
        return false;
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [registerEsc, selectedHop, defaultHop, preview, busy],
  );

  // j / k walk the hops of the path
  useEffect(() => {
    const on = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented || (e.key !== "j" && e.key !== "k")) return;
      const tag = (e.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable) return;
      if (document.querySelector("[data-hm-modal]") || hops.length === 0) return;
      const at = hops.findIndex((h) => h.hop_id === selectedHop);
      const next = hops[Math.min(hops.length - 1, Math.max(0, at + (e.key === "j" ? 1 : -1)))].hop_id;
      setPickedHop(next);
      focusSoon(`[data-testid='hop-${next}']`);
      e.preventDefault();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedHop, hops.length]);

  const morph = useMemo(() => (pair ? morphOf((pair.prev || pair.cur).pic, pair.cur.pic) : null), [pair]);

  if (error && !data) {
    return (
      <div className="hm-page">
        <ErrorBox error={error} onRetry={reload}>
          <Link className="hm-btn hm-btn-ghost" go={go} to="/hopmend">
            Back to the chain list
          </Link>
        </ErrorBox>
      </div>
    );
  }
  if (!data || !morph) {
    return (
      <div className="hm-page">
        <Loading what={`chain ${qid}`} />
      </div>
    );
  }

  const hasPrev = Boolean(pair.prev);
  const view = t >= 1 ? "current" : t <= 0 ? "previous" : "between";
  const viewText = view === "current" ? "Current graph state (from the server)" : view === "previous" ? "Previous graph state (before the last change seen here)" : "Between the previous and the current state";
  const shown = shownAt(morph, t);
  const shownPic = t >= 0.5 ? morph.b : morph.a;
  const stalePreview = Boolean(preview && appState && preview.data.state_hash_before !== appState.current_state_hash);
  // 0..1 for the merge view of a proposal: where its mentions are, following the slider across the last change.
  // Only for states the server describes fully (proposed, applied, reverted); a partial state draws no comparison.
  const mergedOf = (p) => {
    const now = p.status === "APPLIED" ? 1 : 0;
    const before = hasPrev ? pair.prev.statuses[p.proposal_id] : null;
    const was = before === "APPLIED" ? 1 : before === "PROPOSED" || before === "REVERTED" ? 0 : now;
    return was + (now - was) * t;
  };

  const applyEvent = (pid) =>
    (events.data?.events || [])
      .slice()
      .reverse()
      .find((e) => e.kind === "COMMIT" && e.proposal_id === pid);

  const requestPreview = async (p) => {
    setPreviewError(null);
    setApplyError(null);
    setResult(null);
    setBusy(true);
    try {
      const pv = await api.preview(p.proposal_id);
      setPreview({ data: pv, key: newIdempotencyKey(), proposalId: p.proposal_id });
    } catch (e) {
      setPreview(null);
      setPreviewError({ error: e, proposalId: p.proposal_id });
    } finally {
      setBusy(false);
    }
  };

  const confirmState = async () => {
    const fresh = await reload();
    events.reload();
    onChanged();
    setResult((r) => (r ? { ...r, confirmed: fresh.ok ? { connected: Boolean(fresh.data.chain.connected) } : false } : r));
  };

  const approve = async () => {
    if (!preview || block) return;
    const sealed = preview;
    setBusy(true);
    setApplyError(null);
    let res;
    try {
      res = await api.commit(sealed.proposalId, sealed.data.preview_hash, sealed.key);
    } catch (e) {
      setApplyError(e);
      setBusy(false);
      onChanged(); // the server state decides what is possible next (writes may now be disabled)
      return;
    }
    // The commit succeeded. What it did is known from the sealed preview; the current state is a separate read.
    setResult({ eventId: res.event_id, proposalId: sealed.proposalId, before: sealed.data.paths_before[qid] || null, after: sealed.data.paths_after[qid] || null, confirmed: null });
    setPreview(null);
    await confirmState();
    setBusy(false);
  };

  const hopIndex = chain.hops.findIndex((h) => h.hop_id === selectedHop);
  const hop = chain.hops[hopIndex];
  // What the page already shows without a click (guide strip): the selected hop is where the chain breaks, and its passage text is drawn.
  const breakShown = Boolean(hop) && !chain.connected && (!hop.fact || (chain.bridges || []).some((b) => b.state === "K2" && (b.left === hop.hop_id || b.right === hop.hop_id)));
  const evidenceShown = Boolean(hop) && hop.passage_ids.some((pid) => Boolean(data.subgraph.passages.find((x) => x.passage_id === pid)?.text));
  const sentences = edgeSentences(shownPic);
  const notice = scopeNotice(appState);
  const basis = REACH_BASIS_TEXT[chain.reach_basis];
  // The previewed repair on the graph: only while its preview is open and still matches the graph state.
  const previewed = preview && !stalePreview ? proposals.find((p) => p.proposal_id === preview.proposalId) || null : null;
  const ghost = previewed ? ghostOf(previewed, chain, pair.cur.pic) : null;
  const ghostLine = ghost && ghost.line ? { kind: ghost.kind, ...ghost.line } : null;
  const ghostShown = Boolean(ghostLine) && t >= 1;
  const linked = chain.connected && chain.status !== "excluded";
  // A previewed repair that leaves this chain broken says so wherever the preview is described (panel, caption, guide strip).
  const stays = previewed ? staysBrokenText(preview.data.paths_after?.[qid]) : "";
  const caption = ghostShown
    ? stays
      ? `Preview: the dashed line is what approving would add. ${stays} Nothing is applied yet.`
      : "Preview: what the graph will look like after you approve. Nothing is applied yet."
    : t < 0.5
      ? "The graph before the last change seen here."
      : linked
        ? "Every hop is linked."
        : verdictText(chain);
  const primaryPid = preview ? null : proposals.find((p) => p.status === "PROPOSED")?.proposal_id || null;
  const outOfScope = chain.need.some((c) => OUT_OF_SCOPE_CAUSES.includes(c));

  return (
    <div className="hm-page hm-detail" data-testid="chain-detail" data-qid={chain.qid} data-connected={String(Boolean(chain.connected))} data-state-hash={data.current_state_hash} data-revision={data.revision}>
      <p className="hm-crumbs">
        <Link go={go} to="/hopmend">
          ← Chains
        </Link>
        <span className="hm-muted hm-small">
          <code>{chain.qid}</code> · {chain.hops.length} hops
        </span>
      </p>
      <header className="hm-detail-head">
        <h1 tabIndex={-1} ref={headRef} data-testid="question">
          {chain.question}
        </h1>
        <Verdict chain={chain} />
        <Guide proposals={proposals} preview={preview} block={block} reducedMotion={reducedMotion} breakShown={breakShown} evidenceShown={evidenceShown} stays={stays} />
        {notice ? (
          <p className="hm-muted hm-small" data-testid="scope-note" data-kind={notice.kind}>
            {notice.text}
          </p>
        ) : null}
        {updating ? (
          <p className="hm-muted hm-small" role="status" data-testid="updating">
            Updating to the latest server state…
          </p>
        ) : null}
        {error ? <ErrorBox error={error} onRetry={reload} testid="refresh-error" retryLabel="Reload the chain" /> : null}
      </header>

      <div className="hm-detail-cols">
        <section aria-labelledby="hm-path-h" className="hm-card hm-col-main" tabIndex={-1} data-testid="path-card">
          <div className="hm-card-head">
            <h2 id="hm-path-h">Path</h2>
            <span className="hm-muted">
              of the <Gloss term="chain" />
            </span>
          </div>
          <p className="hm-muted hm-small hm-path-lead">The question is answered hop by hop. A red gap is a hop the graph cannot follow.</p>
          <HopPath chain={chain} selectedHop={selectedHop} onSelectHop={setPickedHop} travelKey={travel} />
          {hop ? <HopDetail chain={chain} hop={hop} index={hopIndex} passages={data.subgraph.passages} /> : <p className="hm-muted">This chain has no hops.</p>}
        </section>

        <aside className="hm-col-side" aria-labelledby="hm-prop-h">
          <h2 id="hm-prop-h">Proposed repair{proposals.length > 1 ? "s" : ""}</h2>
          {proposals.length === 0 ? (
            <div className="hm-card" data-testid="no-proposal">
              <p>No repair is proposed for this chain.</p>
              {outOfScope ? <p className="hm-muted">This cause is outside what HopMend repairs.</p> : null}
            </div>
          ) : null}
          {proposals.map((p) => {
            const ev = p.status !== "PROPOSED" ? applyEvent(p.proposal_id) : null;
            const mine = result && result.proposalId === p.proposal_id;
            const cls = mine ? resultClass(result.before, result.after) : null;
            const undoable = p.status === "APPLIED" || p.status === "PARTIALLY_REVERTED";
            const top = cls ? (
              <div
                className={`hm-result ${cls === "full" ? "ok" : ""}`}
                role="status"
                data-testid="apply-result"
                data-event-class={cls}
                data-confirmed={result.confirmed === null ? "pending" : result.confirmed ? "yes" : "no"}
                data-connected={result.confirmed ? String(result.confirmed.connected) : "unknown"}
              >
                <p>
                  <b>Applied.</b>
                </p>
                <p data-testid="event-result">Event result, from the sealed preview of this commit: {RESULT_CLASS_TEXT[cls]}.</p>
                {result.confirmed === null ? <p className="hm-muted">Reading the current chain state…</p> : null}
                {result.confirmed === false ? (
                  <p data-testid="unconfirmed">
                    <b>Could not confirm the current chain state.</b> The follow-up read failed, so what this page shows may be older than the commit.{" "}
                    <button type="button" className="hm-btn hm-btn-small" onClick={confirmState} data-testid="confirm-reload">
                      Reload
                    </button>
                  </p>
                ) : null}
                {result.confirmed ? (
                  <p data-testid="current-state">
                    Current chain state, read from the server after the commit: <b>{result.confirmed.connected ? "connected" : "broken"}</b>.
                    {cls !== "full" && !result.confirmed.connected ? " A repair that does not connect the chain is a valid result." : ""}
                  </p>
                ) : null}
                <Link className="hm-btn hm-btn-small" go={go} to={`/hopmend/events?event=${result.eventId}`} data-testid="undo-in-history">
                  Undo in History
                </Link>
              </div>
            ) : null;
            return (
              <ProposalCard key={p.proposal_id} proposal={p} subgraph={data.subgraph} before={pair.prev ? pair.prev.subgraph : null} chain={chain} merged={mergedOf(p)} top={top} eventId={mine ? result.eventId : ev ? ev.event_id : null}>
                {previewError && previewError.proposalId === p.proposal_id ? (
                  <ErrorBox error={previewError.error} testid="preview-error" onRetry={() => requestPreview(p)} retryLabel="Try the preview again" />
                ) : null}
                {preview && preview.proposalId === p.proposal_id ? (
                  <ApplyPanel
                    preview={preview.data}
                    proposal={p}
                    subgraph={data.subgraph}
                    block={block}
                    busy={busy}
                    stale={stalePreview}
                    error={applyError}
                    go={go}
                    onApprove={approve}
                    onRefresh={() => requestPreview(p)}
                    onCancel={closePreview}
                    onReloadState={() => {
                      onChanged();
                      reload();
                      events.reload();
                    }}
                  />
                ) : (
                  <div className="hm-actions hm-actions-main">
                    {undoable && ev && !mine ? (
                      <Link className="hm-btn" go={go} to={`/hopmend/events?event=${ev.event_id}`} data-testid="go-revert">
                        {p.status === "APPLIED" ? "Undo in History" : "Revert the rest in History"}
                      </Link>
                    ) : null}
                    <button
                      type="button"
                      className={`hm-btn${p.proposal_id === primaryPid ? " hm-btn-primary" : ""}`}
                      onClick={() => requestPreview(p)}
                      disabled={busy || p.status !== "PROPOSED"}
                      hidden={undoable}
                      aria-describedby={p.status !== "PROPOSED" ? `why-${p.proposal_id}` : undefined}
                      data-testid="preview-repair"
                    >
                      Preview this repair
                    </button>
                    {p.status !== "PROPOSED" ? (
                      <span className="hm-muted hm-small" id={`why-${p.proposal_id}`} data-testid="not-applicable">
                        {NOT_APPLICABLE_TEXT[p.status] || `This proposal is ${p.status} and cannot be applied.`}
                      </span>
                    ) : null}
                  </div>
                )}
              </ProposalCard>
            );
          })}
        </aside>

        <section aria-labelledby="hm-graph-h" className="hm-card hm-col-main">
          <div className="hm-graph-head">
            <h2 id="hm-graph-h">Graph around this chain</h2>
            <span className="hm-graph-tools">
              {hasPrev ? (
                <span className="hm-seg" role="group" aria-label="Graph state shown">
                  <button type="button" className={t < 0.5 ? "on" : ""} aria-pressed={t < 0.5} onClick={() => tweenTo(0)} data-testid={t >= 0.5 ? "play-morph" : undefined}>
                    Before
                  </button>
                  <button type="button" className={t >= 0.5 ? "on" : ""} aria-pressed={t >= 0.5} onClick={() => tweenTo(1)} data-testid={t >= 0.5 ? undefined : "play-morph"}>
                    After
                  </button>
                </span>
              ) : null}
              <button type="button" className="hm-btn hm-btn-ghost hm-btn-small" onClick={() => setTravel((n) => n + 1)} disabled={reducedMotion} title={reducedMotion ? "Off because reduced motion is requested" : "Run a highlight along the chain"}>
                Trace path
              </button>
            </span>
          </div>
          <div className={`hm-graph-frame${ghostShown ? " preview" : ""}${ghostShown && stays ? " stays" : ""}`}>
            <p className="hm-graph-caption" data-testid="graph-caption">
              {caption}
            </p>
            <ChainGraph morph={morph} t={t} theme={theme} selectedHop={selectedHop} traceTick={travel} reducedMotion={reducedMotion} onSelectHop={setPickedHop} view={view} shown={shown} ghost={ghostLine} />
          </div>
          {ghost && !ghostLine ? (
            <p className="hm-muted hm-small" data-testid="ghost-none">
              The preview cannot be drawn for this repair. See What will change.
            </p>
          ) : null}
          <div className="hm-graph-foot">
            <GraphLegend preview={Boolean(previewed)} />
            <span className={hasPrev ? "hm-view" : "hm-sr"} data-testid="graph-view-label" aria-live="polite">
              {viewText}
            </span>
          </div>
          <div className="hm-slider" hidden={!hasPrev}>
            <label htmlFor="hm-ba">Before</label>
            <input
              id="hm-ba"
              type="range"
              min="0"
              max="100"
              step="1"
              value={Math.round(t * 100)}
              disabled={!hasPrev}
              onChange={(e) => setT(Number(e.target.value) / 100)}
              aria-label="Between the previous and the current graph state"
              aria-valuetext={view === "current" ? "current state" : view === "previous" ? "previous state" : `${Math.round(t * 100)} percent toward the current state`}
              data-testid="before-after"
            />
            <span aria-hidden="true">After</span>
          </div>
          {hasPrev ? null : (
            <p className="hm-muted hm-small" data-testid="no-previous">
              The slider works after a repair is applied or reverted: it compares the two graph states the server returned.
            </p>
          )}
          <Details summary={`Edges as text (${sentences.length})${view === "previous" ? ", previous state" : ""}`} testid="graph-text" id="hm-graph-text" className="hm-graph-text">
            <ul>
              {sentences.map((e) => (
                <li key={e.id} data-added={String(e.added)}>
                  {e.text} {e.added ? <b>(added by a repair)</b> : <span className="hm-muted">(stored)</span>}
                </li>
              ))}
              {sentences.length === 0 ? <li className="hm-muted">no stored edge in this subgraph</li> : null}
              {ghost && ghost.words ? (
                <li data-ghost="true" data-testid="graph-text-ghost">
                  {ghost.words}
                </li>
              ) : null}
            </ul>
          </Details>
        </section>

        <section aria-labelledby="hm-reach-h" className="hm-card hm-col-main">
          <h2 id="hm-reach-h">Can a reader still get through?</h2>
          <ReachTable reach={chain.reach} basis={chain.reach_basis} />
          <p className="hm-muted hm-small hm-reach-foot">
            {basis ? `${basis.short}.` : `Basis: ${chain.reach_basis || "unknown"}.`}{" "}
            <span data-testid="not-computed">Not computed on this sample: {NOT_COMPUTED_READERS.join(", ")}.</span>
          </p>
          <Details summary="Details">
            <dl className="hm-kv">
              <dt>Chain</dt>
              <dd>
                <code>{chain.qid}</code>
              </dd>
              <dt>Split</dt>
              <dd>{chain.split}</dd>
              <dt>Graph state</dt>
              <dd>
                revision {data.revision} · <Hash value={data.current_state_hash} label="graph state" />
              </dd>
            </dl>
          </Details>
        </section>
      </div>
      {loading ? <p className="hm-sr">Refreshing…</p> : null}
    </div>
  );
}
