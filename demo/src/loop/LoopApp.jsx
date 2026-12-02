import React, { useCallback, useEffect, useMemo, useState } from "react";
import { LOOP_APP, isNavActive, navFor } from "../routes.js";
import { Link, useRoute } from "../router.js";
import { api } from "./api.js";
import GraphView from "./GraphView.jsx";
import "./loop.css";

function useTheme() {
  const [dark, setDark] = useState(() => window.matchMedia?.("(prefers-color-scheme: dark)").matches);
  useEffect(() => {
    const m = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!m) return undefined;
    const on = (e) => setDark(e.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return dark ? "dark" : "light";
}

// ------------------------------------------------------------------ small parts
const STATUS_LABEL = { MAIN: "MAIN", PROBATION: "PROBATION", DEPRECATED: "DEPRECATED" };

function Status({ value }) {
  if (!value) return <span className="lp-pill lp-pill-none">—</span>;
  return <span className={`lp-pill lp-st-${value.toLowerCase()}`}>{STATUS_LABEL[value] || value}</span>;
}

function Signal({ value }) {
  return <span className="lp-pill lp-signal">{value}</span>;
}

function Triple({ s, p, o }) {
  return (
    <span className="lp-triple">
      <strong>{s}</strong>
      <span className="lp-pred">{p}</span>
      <strong>{o}</strong>
    </span>
  );
}

function Loading() {
  return <div className="lp-empty">Loading…</div>;
}

function ErrorBox({ error }) {
  if (!error) return null;
  return (
    <div className="lp-error" role="alert">
      <strong>{error.code || "ERROR"}</strong> {error.message}
    </div>
  );
}

function useLoad(fn, deps) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  useEffect(() => {
    let live = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    fn()
      .then((data) => live && setState({ data, error: null, loading: false }))
      .catch((error) => live && setState({ data: null, error, loading: false }));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}

function RoundPicker({ rounds, value, onChange }) {
  return (
    <div className="lp-rounds" role="tablist" aria-label="Round">
      {rounds.map((r) => (
        <button
          key={r.step}
          role="tab"
          aria-selected={value === r.round}
          className={value === r.round ? "on" : ""}
          onClick={() => onChange(r.round)}
          title={`condition (${r.condition})${r.valid === false ? " · invalid" : ""}`}
        >
          Round {r.round}
          {r.valid === false && <span className="lp-invalid">invalid</span>}
        </button>
      ))}
    </div>
  );
}

// Effective validity = round-manifest.json valid AND run manifest.json valid/publishable (red when false)
function Validity({ v, valid }) {
  if (!v) return valid ? <span className="lp-pill lp-ok">valid</span> : <span className="lp-pill lp-warn">invalid</span>;
  const yn = (x) => (x == null ? "not recorded" : String(x));
  const title =
    `round manifest valid: ${yn(v.round_valid)} · run manifest valid: ${yn(v.run_valid)} · publishable: ${yn(v.publishable)}` +
    (v.reviewer_failed != null ? ` · reviewer failed calls: ${v.reviewer_failed}` : "");
  return (
    <span title={title}>
      {valid ? <span className="lp-pill lp-ok">valid</span> : <span className="lp-pill lp-warn">invalid</span>}
      <span className="lp-meta lp-validity">
        {" "}round {yn(v.round_valid)} · run {yn(v.run_valid)} · publishable {yn(v.publishable)}
        {v.reviewer_failed ? ` · judge failed ${v.reviewer_failed}` : ""}
      </span>
      {!valid && v.reasons?.length > 0 && <span className="lp-meta lp-invalid-reasons"> ({v.reasons.join("; ")})</span>}
    </span>
  );
}

function qs(path) {
  const i = path.indexOf("?");
  return new URLSearchParams(i >= 0 ? path.slice(i) : "");
}

// ------------------------------------------------------------------ /loop (FR-020 dashboard)
const fmtUsd = (v) => (v == null ? "—" : `$${Number(v).toFixed(2)}`);
const fmtMin = (s) => (s == null ? "—" : `${Math.round(s / 60)} min`);

function LoopPage({ run, go }) {
  const rounds = run.rounds.filter((r) => r.kind === "round");
  const ops = run.rounds.filter((r) => r.kind !== "round");
  const total = rounds.reduce((a, r) => a + (r.run?.cost_usd || 0), 0);
  const last = rounds[rounds.length - 1];
  const rule = last?.run || {};
  return (
    <div className="lp-page">
      <h2>Loop</h2>
      <p className="lp-hint">
        One row per round. Counts come from the round files only; precision and ρ stay locked until the evaluator
        publishes metrics after the experiment.
      </p>
      {rounds.some((r) => !r.valid) && (
        <div className="lp-error lp-run-invalid" role="alert">
          <strong>Invalid run(s) — not results.</strong>{" "}
          {rounds.filter((r) => !r.valid).map((r) => (
            <span key={r.step} className="lp-invalid-line">
              {r.step}: {(r.validity?.reasons || ["invalid"]).join("; ")}
              {r.validity?.reviewer_failed ? ` · ${r.validity.reviewer_failed} reviewer judge calls failed (treated as UNKNOWN and replaced in the sample)` : ""}
            </span>
          ))}
        </div>
      )}
      <div className="lp-kpis">
        <div><b>{rounds.length}</b><span>rounds</span></div>
        <div><b>{last ? (last.status_counts.MAIN || 0).toLocaleString() : "—"}</b><span>MAIN edges now</span></div>
        <div><b>{rounds.reduce((a, r) => a + r.commits, 0)}</b><span>committed edits</span></div>
        <div><b>{fmtUsd(total)}</b><span>LLM cost of these rounds</span></div>
      </div>
      <table className="lp-table lp-dash">
        <thead>
          <tr>
            <th>Round</th><th>Cond.</th><th>Valid</th><th>New edges</th><th>MAIN</th><th>PROBATION</th><th>DEPRECATED</th>
            <th>Conflicts</th><th>Rules</th><th>Gate</th><th>Commits</th><th>Cost</th><th>Time</th>
          </tr>
        </thead>
        <tbody>
          {rounds.map((r) => {
            const c = r.status_counts || {};
            const conf = Object.entries(r.conflicts || {});
            return (
              <tr key={r.step}>
                <td>
                  <Link go={go} to={`/graph?round=${r.round}`}>round {r.round}</Link>
                </td>
                <td>({r.condition})</td>
                <td><Validity v={r.validity} valid={r.valid} /></td>
                <td>{r.new_edges?.toLocaleString() ?? "—"}</td>
                <td>{(c.MAIN || 0).toLocaleString()}</td>
                <td>{(c.PROBATION || 0).toLocaleString()}</td>
                <td>{(c.DEPRECATED || 0).toLocaleString()}</td>
                <td>
                  {conf.length === 0 ? "—" : (
                    <Link go={go} to={`/review?round=${r.round}`}>
                      {conf.map(([k, v]) => `${k.toLowerCase()} ${v}`).join(" · ")}
                    </Link>
                  )}
                </td>
                <td>{r.rules ?? "—"}{r.inferred_new ? ` (+${r.inferred_new} inferred)` : ""}</td>
                <td>
                  {r.gate ? Object.entries(r.gate).map(([k, v]) => (
                    <div key={k} className="lp-gate-cell">
                      <span className={`lp-pill ${v === "PASS" ? "lp-ok" : "lp-warn"}`}>{k.toLowerCase()} {v}</span>
                      <GateCounts s={r.gate_detail?.[k]} />
                    </div>
                  )) : <span className="lp-meta">none</span>}
                </td>
                <td>{r.commits}</td>
                <td>{fmtUsd(r.run?.cost_usd)}</td>
                <td>{fmtMin(r.run?.duration_s)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {ops.length > 0 && <p className="lp-meta">{ops.length} operator edit step(s) after the last round (demo data, not experiment data).</p>}
      <div className="lp-panel lp-locked">
        <h3>Round precision and ρ</h3>
        <p className="lp-meta">
          Locked during the experiment. The screen reads only metrics the evaluator publishes after the run; it never opens
          the gold files.
        </p>
      </div>
      <p className="lp-meta">
        Rules: entity linking {rule.link_rule || "—"} · relation mapping {rule.mapper_rule || "—"} · MiniCheck claims from{" "}
        {rule.templates === "llm" ? "PID templates" : "label templates"}
      </p>
    </div>
  );
}

// ------------------------------------------------------------------ /graph
function NodeSearch({ round, onPick }) {
  const [text, setText] = useState("");
  const [res, setRes] = useState(null);
  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      api.nodes(round, text).then((r) => live && setRes(r)).catch(() => live && setRes(null));
    }, 200);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [round, text]);
  const list = text ? res?.matches || [] : res?.suggestions || [];
  return (
    <div className="lp-search">
      <input
        type="search"
        placeholder="Find a node…"
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-label="Find a node"
      />
      <div className="lp-chips" aria-label={text ? "Matches" : "Nodes in the top conflicts"}>
        {!text && list.length > 0 && <span className="lp-meta">In top conflicts:</span>}
        {list.map((n) => (
          <button key={n.id} className="lp-chip" onClick={() => onPick(n.id)} title={`${n.degree} facts`}>
            {n.label}
          </button>
        ))}
        {text && list.length === 0 && <span className="lp-meta">No node matches.</span>}
      </div>
    </div>
  );
}

function GraphPage({ run, path, go, theme }) {
  const rounds = run.rounds.filter((r) => r.kind === "round");
  const params = qs(path);
  const round = Number(params.get("round")) || rounds[rounds.length - 1].round;
  const seed = params.get("seed") || "";
  const [hops, setHops] = useState(1);
  const [showDiff, setShowDiff] = useState(true);
  const [hideDep, setHideDep] = useState(false);
  const [edgeSel, setEdgeSel] = useState(null);
  const [nodeSel, setNodeSel] = useState(null);
  const g = useLoad(() => api.graph({ round, seed: seed || undefined, hops }), [round, seed, hops]);
  const set = (k, v) => {
    const p = qs(path);
    if (v === null || v === "") p.delete(k);
    else p.set(k, v);
    go(`/graph?${p.toString()}`);
  };
  const focus = (id) => {
    setEdgeSel(null);
    setNodeSel(null);
    set("seed", id);
  };
  const data = useMemo(() => {
    if (!g.data) return null;
    if (!hideDep) return g.data;
    return { ...g.data, edges: g.data.edges.filter((e) => e.status !== "DEPRECATED") };
  }, [g.data, hideDep]);
  const fact = edgeSel && data ? data.edges.find((e) => e.id === edgeSel) : null;
  const node = nodeSel && data ? data.nodes.find((n) => n.id === nodeSel) : null;
  const label = (id) => (g.data?.nodes.find((n) => n.id === id) || {}).label || id;
  const counts = useMemo(() => {
    const c = { MAIN: 0, PROBATION: 0, DEPRECATED: 0, added: 0, changed: 0 };
    (g.data?.edges || []).forEach((e) => {
      c[e.status] += 1;
      if (e.diff === "added") c.added += 1;
      if (e.diff === "status_changed") c.changed += 1;
    });
    return c;
  }, [g.data]);
  const nodeFacts = node && data ? data.edges.filter((e) => e.s === node.id || e.o === node.id) : [];
  const center = seed || g.data?.seed || "";

  return (
    <div className="lp-split">
      <section className="lp-main-pane">
        <div className="lp-toolbar">
          <RoundPicker rounds={rounds} value={round} onChange={(r) => set("round", r)} />
          {center && (
            <span className="lp-seed">
              Around <strong>{label(center)}</strong>
              <select value={g.data?.hops ?? hops} onChange={(e) => setHops(Number(e.target.value))} aria-label="Hops">
                {[1, 2, 3].map((h) => (
                  <option key={h} value={h}>{h} hop{h > 1 ? "s" : ""}</option>
                ))}
              </select>
              {g.data?.auto_seed && <span className="lp-meta">(picked from the top conflict)</span>}
            </span>
          )}
          <label className="lp-check">
            <input type="checkbox" checked={showDiff} onChange={(e) => setShowDiff(e.target.checked)} />
            Changes vs previous round
          </label>
          <label className="lp-check">
            <input type="checkbox" checked={hideDep} onChange={(e) => setHideDep(e.target.checked)} />
            Hide DEPRECATED
          </label>
        </div>
        <NodeSearch round={round} onPick={focus} />
        <ErrorBox error={g.error} />
        {g.data?.truncated > 0 && (
          <p className="lp-meta lp-pad">Showing {data.nodes.length} nodes (direct neighbours first, then the most connected); {g.data.truncated} more are hidden. Search or recentre to see them.</p>
        )}
        {g.loading && !g.data ? <Loading /> : data && data.edges.length === 0 ? (
          <div className="lp-empty">No edges around this node in this round.</div>
        ) : (
          data && (
            <GraphView data={data} showDiff={showDiff} theme={theme} onSelectEdge={setEdgeSel} onSelectNode={setNodeSel}
              onFocusNode={focus} />
          )
        )}
        <p className="lp-meta lp-graph-tip lp-pad">Hover a node to light up its neighbours · click to inspect · double-click to recentre.</p>
      </section>
      <aside className="lp-side">
        <div className="lp-legend">
          <h3>Edge status</h3>
          <div><i className="sw sw-main" /> MAIN <span>{counts.MAIN}</span></div>
          <div><i className="sw sw-prob" /> PROBATION <span>{counts.PROBATION}</span></div>
          <div><i className="sw sw-dep" /> DEPRECATED <span>{counts.DEPRECATED}</span></div>
          <div><i className="sw sw-inf" /> rule-inferred</div>
          {showDiff && (
            <>
              <h3>Since previous round</h3>
              <div><i className="sw sw-add" /> new <span>{counts.added}</span></div>
              <div><i className="sw sw-chg" /> status changed <span>{counts.changed}</span></div>
            </>
          )}
        </div>
        {fact && (
          <div className="lp-panel">
            <h3>Fact</h3>
            <Triple s={label(fact.s)} p={fact.p_label} o={label(fact.o)} />
            <p className="lp-meta">
              <Status value={fact.status} />
              {fact.prev_status && fact.prev_status !== fact.status && <span> was {fact.prev_status} last round</span>}
              {fact.inferred && <span> · rule-inferred</span>}
            </p>
            <h4>{fact.edge_ids.length} mention-level edge{fact.edge_ids.length > 1 ? "s" : ""}</h4>
            <ul className="lp-list">
              {fact.edge_ids.map((id, i) => (
                <li key={id}>
                  <Status value={fact.statuses[i]} />{" "}
                  <Link go={go} to={`/edge/${id}`}>biography</Link>
                </li>
              ))}
            </ul>
          </div>
        )}
        {node && !fact && (
          <div className="lp-panel">
            <h3>{node.label}</h3>
            {node.split_from && <p className="lp-meta">split from {label(node.split_from)}</p>}
            {!node.literal && node.id !== center && (
              <button className="lp-btn" onClick={() => focus(node.id)}>Recentre here</button>
            )}
            <h4>{nodeFacts.length} fact{nodeFacts.length === 1 ? "" : "s"} in view</h4>
            <ul className="lp-list lp-facts">
              {nodeFacts.slice(0, 30).map((f) => (
                <li key={f.id}>
                  <button className="lp-link-btn" onClick={() => setEdgeSel(f.id)}>
                    {f.s === node.id ? <>→ {f.p_label} → {label(f.o)}</> : <>{label(f.s)} → {f.p_label} →</>}
                  </button>{" "}
                  <Status value={f.status} />
                </li>
              ))}
            </ul>
          </div>
        )}
        {!fact && !node && <p className="lp-hint">Click an edge to see its mention-level edges and open a biography.</p>}
      </aside>
    </div>
  );
}

// ------------------------------------------------------------------ /review
function Card({ id, round, go }) {
  const c = useLoad(() => api.card(id, round), [id, round]);
  if (c.loading && !c.data) return <Loading />;
  if (c.error) return <ErrorBox error={c.error} />;
  const { conflict, candidates, proposals, gate, gate_detail: gateDetail } = c.data;
  return (
    <div className="lp-card">
      <header>
        <Signal value={conflict.signal} />
        <span className="lp-meta">found in round {round} · {candidates.length} edges</span>
      </header>
      <h3>Edges in conflict</h3>
      {candidates.map((v) => (
        <div className="lp-cand" key={v.edge_id}>
          <div className="lp-cand-head">
            <Triple s={v.s_label} p={v.p_label} o={v.o_label} />
            <span className="lp-status-pair">
              {v.status_before_round ? <Status value={v.status_before_round} /> : <span className="lp-pill lp-new">new</span>}
              <span aria-hidden="true">→</span>
              <Status value={v.status} />
            </span>
          </div>
          {v.sentence && (
            <blockquote>
              “{v.sentence}” <cite>{v.passage_title}</cite>
            </blockquote>
          )}
          <div className="lp-cand-meta">
            <span>added in round {v.round_added}</span>
            {v.minicheck_score != null && <span>MiniCheck {v.minicheck_score.toFixed(2)}</span>}
            {v.impact && <span>{v.impact.impact_loop} paths and inferred edges depend on it</span>}
            <Link go={go} to={`/edge/${v.edge_id}`}>
              biography →
            </Link>
          </div>
        </div>
      ))}
      <h3>Proposals</h3>
      {proposals.length === 0 && <p className="lp-meta">No proposal for this conflict.</p>}
      {proposals.map(({ proposal: p, committed_event_id: ev }) => (
        <div className="lp-prop" key={p.proposal_id}>
          <strong>{p.kind}</strong>
          <span className="lp-meta">
            {" "}
            origin {p.origin}
            {p.evidence?.credibility != null && <> · target credibility {p.evidence.credibility}</>}
          </span>
          <span className={`lp-pill ${ev ? "lp-ok" : "lp-pill-none"}`}>{ev ? "committed" : "not committed"}</span>
        </div>
      ))}
      <h3>Gate (this round)</h3>
      <div className="lp-gate">
        {Object.entries(gate || {}).filter(([, v]) => v && typeof v === "object").length === 0 && <span className="lp-meta">No gate in this round (condition rule).</span>}
        {Object.entries(gate || {}).filter(([, v]) => v && typeof v === "object").map(([k, v]) => (
          <div key={k} className="lp-gate-cell">
            <span className={`lp-pill ${v?.status === "PASS" ? "lp-ok" : "lp-warn"}`}>
              {k} {v?.status}
              {v?.synthetic && " · synthetic"}
            </span>
            <GateCounts s={gateDetail?.[k]} />
          </div>
        ))}
      </div>
    </div>
  );
}

// FR-032 (r7p D2): a MAIN edge whose re-check failed in every co-mention passage. Display only: its state is unchanged.
function FlagPassages({ passages, threshold }) {
  return (
    <ul className="lp-flag-passages">
      {passages.map((p) => (
        <li key={p.passage_id}>
          <span className={`lp-pill ${p.passes ? "lp-ok" : "lp-warn"}`}>MiniCheck {p.score == null ? "—" : p.score.toFixed(2)}</span>{" "}
          <strong>{p.passage_title || p.passage_id}</strong>
          {threshold != null && <span className="lp-meta"> (threshold {threshold})</span>}
          {p.excerpt && <blockquote>“{p.excerpt}”</blockquote>}
        </li>
      ))}
    </ul>
  );
}

function FlagCard({ flag: f, go }) {
  return (
    <div className="lp-card lp-flag">
      <header>
        <span className="lp-pill lp-warn">flagged by re-check — needs human review</span>
        <span className="lp-meta"> round {f.round} · state unchanged ({f.edge ? f.edge.status : "edge not in this round"})</span>
      </header>
      {f.edge ? <Triple s={f.edge.s_label} p={f.edge.p_label} o={f.edge.o_label} /> : <p>{f.label}</p>}
      {f.claim && <p className="lp-meta">Re-checked claim: “{f.claim}”</p>}
      {f.legacy_proposal_id ? (
        <p className="lp-meta" data-testid="legacy-recheck">
          No co-mention passage supported it. This run predates flag-only re-checks: it was recorded as a RECHECK{" "}
          {f.legacy_proposal_kind || "DELETE"} proposal (claim, threshold and rank not recorded).
        </p>
      ) : (
        <p className="lp-meta">
          No co-mention passage supports it. Rank {f.rank_score} = {f.impact_loop} paths and inferred edges ÷ (1 + {f.support} re-extractions).
        </p>
      )}
      <h3>Passages checked</h3>
      <FlagPassages passages={f.passages} threshold={f.threshold} />
      <Link go={go} to={`/edge/${f.edge_id}`}>
        biography →
      </Link>
    </div>
  );
}

// prereg r7r H4 (D5): suspicious MAIN edges ranked for a person; the loop does not change them.
const REASON_TEXT = { RECHECK: "re-check failed", C2_LOW_RANK: "far property", C0_LLM: "LLM mapping" };

function SuspectActions({ row: r, round, canAct, onDone }) {
  const [pv, setPv] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const deprecated = r.status_now === "DEPRECATED";
  const run = async (fn) => {
    setBusy(true);
    setErr(null);
    try {
      await fn();
    } catch (e) {
      setErr(e);
    }
    setBusy(false);
  };
  const preview = () => run(async () => setPv(await api.deprecatePreview(r.edge_id)));
  const commit = () =>
    run(async () => {
      const done = await api.deprecateCommit(r.edge_id, pv.sealed.preview_hash);
      setPv(null);
      setMsg(`Deprecated in operator step ${done.step}. Revert it from the edge biography.`);
      onDone();
    });
  const keep = () =>
    run(async () => {
      await api.keepEdge(r.edge_id, round);
      setMsg("Marked reviewed (kept). The graph is unchanged; the note is in the operator log.");
      onDone();
    });
  const s = pv?.sealed;
  return (
    <div className="lp-panel lp-suspect-actions">
      <h3>Operator action</h3>
      {r.operator?.kept && <p className="lp-meta">Kept after review {r.operator.kept.length}× (last {r.operator.kept[r.operator.kept.length - 1].at}).</p>}
      {deprecated && <p className="lp-meta"><Status value="DEPRECATED" /> now (operator step). Revert it from the biography.</p>}
      {!canAct && <p className="lp-meta">Read-only server (started without --operator-out): preview works, actions are not saved.</p>}
      <ErrorBox error={err} />
      {msg && <p className="lp-meta">{msg}</p>}
      {!pv ? (
        <div className="lp-gate-actions">
          <button className="lp-btn lp-btn-danger" disabled={busy || deprecated} onClick={preview}>
            Deprecate this edge…
          </button>
          <button className="lp-btn lp-btn-ghost" disabled={busy || !canAct} onClick={keep}
            title="Append a 'reviewed, keep' note; nothing in the graph changes">
            Keep (mark reviewed)
          </button>
        </div>
      ) : (
        <>
          <p className="lp-meta">
            Preview on {pv.on_step}: one transaction, <Status value={pv.edge.status} /> → <Status value="DEPRECATED" />. Other edges keep
            their hash; the commit is refused if the graph changes first. {s.impact_snapshot.paths} paths and{" "}
            {s.impact_snapshot.inferred_edges.length} inferred edges depend on it (downstream impact, shown, not changed). preview <code>{s.preview_hash.slice(0, 12)}</code>
          </p>
          <div className="lp-modal-actions">
            <button className="lp-btn lp-btn-ghost" onClick={() => setPv(null)}>Cancel</button>
            <button className="lp-btn lp-btn-danger" disabled={busy || !canAct} onClick={commit}>
              {busy ? "Committing…" : "Commit deprecation"}
            </button>
          </div>
        </>
      )}
    </div>
  );
}

function SuspectCard({ row: r, round, go, canAct, onDone }) {
  const m = r.mapping || {};
  return (
    <div className="lp-card lp-flag">
      <header>
        <span className="lp-pill lp-warn">suspicious — not auto-fixed</span>
        <span className="lp-meta">
          {" "}queue rank {r.rank} · score {r.score} · impact {r.impact_loop}
          {r.impact_capped && "+"} · state {r.edge.status} (unchanged by the loop){r.status_now && r.status_now !== r.edge.status ? ` · now ${r.status_now} (operator)` : ""}
        </span>
      </header>
      <Triple s={r.edge.s_label} p={r.edge.p_label} o={r.edge.o_label} />
      {r.edge.sentence && <p className="lp-meta">“{r.edge.sentence}” — {r.edge.passage_title || r.edge.passage_id}</p>}
      <h3>Why it is in the queue</h3>
      <ul>
        {r.why.map((w, k) => (
          <li key={k}>{w}</li>
        ))}
      </ul>
      {m.method === "LLM" && (
        <p className="lp-meta">
          Extracted relation “{m.phrase}” ({m.object_kind} object). LLM chose {m.chosen_pid}
          {m.chosen_rank ? ` (embedding rank ${m.chosen_rank})` : ""}; nearest by name: {(m.nearest || []).join(", ")}.
        </p>
      )}
      {r.recheck.map((f) => (
        <div key={f.round}>
          <h3>Re-check, round {f.round}</h3>
          {f.claim && <p className="lp-meta">Claim: “{f.claim}”</p>}
          {f.legacy_proposal_id && <p className="lp-meta">Recorded as a RECHECK {f.legacy_proposal_kind || "DELETE"} proposal (run before flag-only; threshold not recorded).</p>}
          <FlagPassages passages={f.passages} threshold={f.threshold} />
        </div>
      ))}
      <p className="lp-meta">Score = 4 × re-check flag (any round 1..{round}) + 2 × chosen property outside the 3 nearest + 1 × LLM mapping. Ties: impact, then edge id.</p>
      <SuspectActions key={r.edge_id} row={r} round={round} canAct={canAct} onDone={onDone} />
      <Link go={go} to={`/edge/${r.edge_id}`}>
        biography →
      </Link>
    </div>
  );
}

// ------------------------------------------------------------------ operator gate (FR-010 demo gate)
function GateEdgeView({ v, title }) {
  if (!v) return null;
  const [s, p, o] = (v.extracted || "").split(" | ");
  return (
    <div className="lp-cand">
      {title && <h4 className="lp-gate-sub">{title}</h4>}
      <div className="lp-cand-head">
        <Triple s={s} p={p} o={o} />
      </div>
      <p className="lp-meta">
        Stored as <strong>{v.subject_linked_to}</strong> — <strong>{v.property}</strong> → <strong>{v.object_linked_to}</strong>
        {v.pid && <> · <code>{v.pid}</code></>}
      </p>
      {v.property_definition && <p className="lp-meta">Property definition: {v.property_definition}</p>}
      {v.passage && (
        <blockquote>
          “{v.passage}” <cite>{v.document}</cite>
        </blockquote>
      )}
      {v.inferred && (
        <ul className="lp-list">
          {(v.evidence || []).map(([doc, t]) => (
            <li key={doc + t}>
              evidence: {t} <span className="lp-meta">({doc})</span>
            </li>
          ))}
        </ul>
      )}
      {(v.entity_paragraphs || []).map(([name, text]) => (
        <details key={name} className="lp-gate-intro">
          <summary>About {name}</summary>
          <p>{text}</p>
        </details>
      ))}
    </div>
  );
}

const TARGET_TITLE = {
  DELETE: "Edge the proposal would delete",
  DEPRECATE: "Edge the proposal would deprecate",
  REPLACE: "Edge the proposal would change (now)",
};

function GateTrigger({ t }) {
  if (!t) return null;
  return (
    <div className="lp-gate-trigger" data-testid="gate-trigger">
      <h4 className="lp-gate-sub">
        Why the loop proposed this: {t.origin === "RECHECK" ? "re-check" : "conflict"}
        {t.signals?.length ? ` (${t.signals.join(", ")})` : ""}
      </h4>
      {t.origin === "RECHECK" && t.recheck_support != null && (
        <p className="lp-meta">Re-check: {t.recheck_support} passage(s) still support the stored fact.</p>
      )}
      {(t.conflicts || []).map((c, k) => (
        <ul key={k} className="lp-list">
          {c.edges.map((e) => (
            <li key={e.edge_id}>
              {e.is_target ? <strong>{e.fact}</strong> : e.fact}{" "}
              <span className="lp-meta">
                {e.document ? `(${e.document}) ` : ""}
                {e.is_target ? "← the edge in question" : `· ${e.status}`}
              </span>
            </li>
          ))}
        </ul>
      ))}
    </div>
  );
}

function GateItemCard({ card }) {
  const isEdge = card.kind === "EDGE";
  return (
    <div className="lp-gate-item">
      <p className="lp-gate-q">
        <span className="lp-pill lp-signal">{isEdge ? "EDGE" : `Proposal: ${card.kind}`}</span> {card.question}
      </p>
      {!isEdge && card.change && <p className="lp-gate-change">If you say the proposal is right: {card.change}</p>}
      <GateEdgeView v={card.edge} title={isEdge ? null : TARGET_TITLE[card.kind] || "Target edge"} />
      {card.replacement && <GateEdgeView v={card.replacement} title="Replacement fact (after the change)" />}
      {!isEdge && <GateTrigger t={card.trigger} />}
      {card.mentions && (
        <>
          <p>
            Move to <strong>{card.proposed_node}</strong> <span className="lp-meta">(now {card.source_node})</span>
          </p>
          <ul className="lp-list">
            {card.mentions.map((m, i) => (
              <li key={i}>
                “{m.mention}” in <strong>{m.passage_title}</strong>
                {m.sentence && <blockquote>“{m.sentence}”</blockquote>}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

const GATE_STATUS_OK = { PASS: "lp-ok" };

// FR-010 gate honesty: the sample behind a PASS/FAIL (read from the round manifest by the server)
function GateCounts({ s }) {
  if (!s) return null;
  const pct = (v) => (v == null ? "—" : `${Math.round(v)}%`);
  const title =
    `n = ${s.n}, c = ${s.c} · CORRECT ${s.correct ?? "—"} · WRONG ${s.wrong ?? "—"} · UNKNOWN ${s.unknown ?? "—"}` +
    ` of ${s.base ?? "—"} ${s.base_name} · judgeable ${pct(s.judgeable_share_pct)}`;
  return (
    <span className="lp-meta lp-gate-counts" title={title}>
      {" "}{s.text}
    </span>
  );
}

// S10 coverage disclosure: the gate decides on judgeable items only; say how much of the lot it could not judge
const fmtCounts = (o) => Object.entries(o || {}).map(([k, v]) => `${k} ${v}`).join(", ");

function GateCoverage({ c, name }) {
  if (!c) return null;
  const what = name === "EDGE" ? "edges" : "proposals";
  return (
    <p className="lp-meta lp-gate-coverage" data-testid="gate-coverage">
      {c.drawn != null && (
        <>
          drawn <b>{c.drawn}</b> · judged <b>{c.judged}</b> · unsure <b>{c.unsure}</b> · auto-UNKNOWN <b>{c.auto_unknown}</b> ·{" "}
        </>
      )}
      lot: <b>{c.population}</b> {what}, <b>{c.population_not_judgeable}</b> cannot be judged
      {c.population_not_judgeable ? ` (${fmtCounts(c.population_not_judgeable_reasons)})` : ""}. The result covers judgeable{" "}
      {what} only.
    </p>
  );
}

// S9 label provenance: which client (ui = this panel, api = any other client, unknown = older rows) and who
function GateProvenance({ p }) {
  if (!p || Object.keys(p.source || {}).length === 0) return null;
  return (
    <p className="lp-meta" data-testid="gate-provenance">
      labels by source: {fmtCounts(p.source)} · by actor: {fmtCounts(p.actor)}
    </p>
  );
}

// Button text per stratum; the stored labels stay CORRECT / WRONG / UNSURE (scoring unchanged)
const GATE_BUTTONS = {
  EDGE: { CORRECT: "Fact is right (property fits)", WRONG: "Wrong", UNSURE: "Unsure" },
  PROPOSAL: { CORRECT: "Proposal is right", WRONG: "Proposal is wrong", UNSURE: "Unsure" },
};

function GateStratum({ name, s, round, canLabel, onChange }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [saved, setSaved] = useState(null);
  const btn = GATE_BUTTONS[name];
  const put = async (itemId, label) => {
    setBusy(true);
    setErr(null);
    setSaved(null);
    try {
      const row = await api.gateLabel(round, name, itemId, label);
      setSaved(`Saved ${row.label} (${btn[row.label]}) for ${row.item_id.slice(0, 10)} at ${row.at}`);
      onChange();
    } catch (e) {
      setErr(e);
    }
    setBusy(false);
  };
  const labelError = err && (
    <div className="lp-error lp-gate-error" role="alert" data-testid="gate-label-error">
      <strong>Label NOT saved — {err.code || "ERROR"}</strong> {err.message}
    </div>
  );
  if (!s.operator) {
    return (
      <div className="lp-panel">
        <h3>{name === "EDGE" ? "Edge stratum" : "Proposal stratum"}</h3>
        <p className="lp-meta">
          <span className={`lp-pill ${GATE_STATUS_OK[s.status] || "lp-warn"}`}>{s.status || "—"}</span> {s.items ?? 0} items, fewer
          than n = {s.n}: nothing to label (the FR-010 under-powered rule applies).
        </p>
        <GateCounts s={s.summary} />
      </div>
    );
  }
  const res = s.result;
  return (
    <div className="lp-panel lp-gate-stratum">
      <h3>
        {name === "EDGE" ? "Edge stratum" : "Proposal stratum"}{" "}
        <span className={`lp-pill ${res ? GATE_STATUS_OK[res.status] || "lp-warn" : "lp-pill-none"}`}>{res ? res.status : "pending"}</span>
      </h3>
      <div className="lp-gate-progress">
        <div>
          <b>{s.judged}</b> of <b>{s.n}</b> judged
        </div>
        <div>
          <b>{s.correct}</b> CORRECT · pass needs ≥ <b>{s.c}</b>
        </div>
        <div>
          <b>{s.unsure_replaced}</b> UNSURE replaced · {s.items} items in the lot
        </div>
        <div data-testid="gate-auto-skipped" title="UNKNOWN without a label, as for the LLM reviewer (prereg §3)">
          auto-skipped: <b>{s.auto_skipped ?? 0}</b>
          {Object.entries(s.auto_skipped_reasons || {}).map(([why, k]) => ` · ${k} ${why}`).join("")}
        </div>
      </div>
      <GateCoverage c={s.coverage} name={name} />
      <GateProvenance p={s.provenance} />
      <div className="lp-gate-bar" aria-hidden="true">
        <span style={{ width: `${Math.min(100, (100 * s.judged) / s.n)}%` }} />
      </div>
      {!s.next_card && labelError}
      {s.next_card && (
        <>
          <GateItemCard card={s.next_card} />
          <div className="lp-gate-actions">
            <button className="lp-btn" disabled={busy || !canLabel} onClick={() => put(s.next, "CORRECT")}>{btn.CORRECT}</button>
            <button className="lp-btn lp-btn-danger" disabled={busy || !canLabel} onClick={() => put(s.next, "WRONG")}>{btn.WRONG}</button>
            <button className="lp-btn lp-btn-ghost" disabled={busy || !canLabel} onClick={() => put(s.next, "UNSURE")}
              title="Skipped: the next item in the same fixed-seed order replaces it">
              {btn.UNSURE}
            </button>
            {busy && <span className="lp-meta">saving…</span>}
          </div>
          {labelError}
        </>
      )}
      {saved && !err && <p className="lp-meta lp-gate-saved" role="status" data-testid="gate-label-saved">{saved}</p>}
      {res && (
        <p className="lp-meta">
          <GateCounts s={s.summary} />
          Result from the evalside gate rule on your labels: {res.correct ?? "—"} CORRECT of {res.n}
          {res.status === "PASS" && ` · ${res.excluded_from_commit.length} sampled WRONG item(s) left out of the commit`}
          {res.status === "FAIL" && name === "EDGE" && " · the edge lot will be isolated (stays Probation, out of later samples)"}
          {res.status === "GATE_UNDERPOWERED" && " · too few judgeable items; carried to the next round"}
        </p>
      )}
      {s.labelled.length > 0 && (
        <details className="lp-gate-done">
          <summary>{s.labelled.length} labelled (relabel before commit)</summary>
          <ol className="lp-list">
            {s.labelled.map((x) => (
              <li key={x.id}>
                <span className={`lp-pill ${x.label === "CORRECT" ? "lp-ok" : x.label === "WRONG" ? "lp-warn" : "lp-pill-none"}`}>{x.label}</span>{" "}
                {x.summary || x.id.slice(0, 10)}
                {canLabel && (
                  <span className="lp-gate-relabel">
                    {["CORRECT", "WRONG", "UNSURE"].filter((l) => l !== x.label).map((l) => (
                      <button key={l} className="lp-btn lp-btn-ghost lp-btn-small" disabled={busy} onClick={() => put(x.id, l)}>
                        {btn[l].toLowerCase()}
                      </button>
                    ))}
                  </span>
                )}
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}

// S8: a batch preview / commit of a few thousand transactions takes a while; poll the server's k / N while it runs
function useGateProgress(active) {
  const [p, setP] = useState(null);
  useEffect(() => {
    if (!active) {
      setP(null);
      return undefined;
    }
    let stop = false;
    const poll = async () => {
      try {
        const v = await api.gateProgress();
        if (!stop) setP(v);
      } catch {
        /* progress is display only */
      }
    };
    poll();
    const id = setInterval(poll, 1000);
    return () => {
      stop = true;
      clearInterval(id);
    };
  }, [active]);
  return p;
}

function GateBatchProgress({ p, phase }) {
  const running = p && p.running && p.phase === phase;
  return (
    <p className="lp-meta" role="status" data-testid="gate-batch-progress">
      {phase === "preview" ? "Sealing the preview" : "Committing"}
      {running ? `: ${p.done} of ${p.total} transactions` : "…"}
    </p>
  );
}

function GatePanel({ round, run, go, refreshRun }) {
  const [tick, setTick] = useState(0);
  const g = useLoad(() => api.gate(round), [round, tick]);
  const [pv, setPv] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [done, setDone] = useState(null);
  const prog = useGateProgress(previewing || busy);
  const reload = () => {
    setPv(null);
    setTick((t) => t + 1);
  };
  if (g.loading && !g.data) return <Loading />;
  if (g.error) return <ErrorBox error={g.error} />;
  const d = g.data;
  const preview = async () => {
    setErr(null);
    setPreviewing(true);
    try {
      setPv(await api.gatePreview(round));
    } catch (e) {
      setErr(e);
    }
    setPreviewing(false);
  };
  const commit = async () => {
    setBusy(true);
    setErr(null);
    try {
      setDone(await api.gateCommit(round, pv.preview_hash));
      setPv(null);
      setTick((t) => t + 1);
      refreshRun();
    } catch (e) {
      setErr(e);
    }
    setBusy(false);
  };
  return (
    <div className="lp-card lp-gate-panel">
      <header>
        <span className="lp-pill lp-signal">operator gate</span>
        <span className="lp-meta">
          round {d.round} · seed {d.seed} · demo data, not experiment data
        </span>
      </header>
      <p className="lp-meta">
        Items come in a fixed-seed order. Judge each against its paragraph and the linked pages. UNSURE skips an item and the
        next one in the same order takes its place. Labels are appended to the operator log with your name and the time.
      </p>
      {d.resolved_by && (
        <div className="lp-panel">
          Committed in operator step <strong>{d.resolved_by}</strong>. Follow an edge's biography to revert one edit of the batch.
        </div>
      )}
      {!d.can_label && !d.resolved_by && (
        <div className="lp-error" role="alert">Read-only server (started without --operator-out): labels cannot be saved.</div>
      )}
      {d.labels_file && (
        <p className="lp-meta" data-testid="gate-labels-file">
          <b>{d.labels_saved}</b> label(s) saved for this round in <code>{d.labels_file}</code>
        </p>
      )}
      <GateProvenance p={d.label_provenance} />
      <p className="lp-meta">
        Items with no property (or inferred edges) are skipped automatically and count as UNKNOWN, as for the LLM reviewer.
      </p>
      {["EDGE", "PROPOSAL"].map((k) => (
        <GateStratum key={k} name={k} s={d.strata[k]} round={round} canLabel={d.can_label} onChange={reload} />
      ))}
      <ErrorBox error={err} />
      {done && (
        <p className="lp-meta">
          Wrote {done.step}: {done.counts.edges_committed} edges and {done.counts.proposals_committed} proposals committed,{" "}
          {done.counts.edges_isolated} isolated, {done.counts.proposals_carried} carried.
        </p>
      )}
      {d.ready && !d.resolved_by && (
        <div className="lp-gate-commit">
          {!pv ? (
            <>
              <button className="lp-btn" disabled={previewing} onClick={preview}>
                {previewing ? "Sealing preview…" : "Preview commit…"}
              </button>
              {previewing && <GateBatchProgress p={prog} phase="preview" />}
            </>
          ) : (
            <>
              <h3>Preview</h3>
              <p className="lp-meta">
                On {pv.on_step}. One transaction per edge or proposal, so each can be reverted alone. Refused if the graph or the
                labels change first. preview <code>{pv.preview_hash.slice(0, 12)}</code>
              </p>
              <ul className="lp-list">
                <li>{pv.commits.filter((c) => c.stratum === "EDGE").length} Probation edges → MAIN</li>
                <li>{pv.commits.filter((c) => c.stratum === "PROPOSAL").length} proposals applied</li>
                <li>{pv.excluded_wrong} sampled WRONG item(s) left out</li>
                <li>{pv.isolate.length} edges isolated · {pv.carry.length} proposals carried · {pv.skipped.length} skipped</li>
                <li>{pv.commits.reduce((a, c) => a + c.paths, 0)} paths and {pv.commits.reduce((a, c) => a + c.inferred_edges, 0)} inferred edges touched</li>
              </ul>
              {Object.entries(pv.coverage || {}).filter(([, c]) => c.note).map(([k, c]) => (
                <p key={k} className={`lp-meta lp-gate-coverage${c.committed_not_judgeable ? " lp-gate-coverage-warn" : ""}`}
                  data-testid="gate-commit-coverage" title={pv.coverage_rule}>
                  <b>{c.note}</b>. Items with no property and inferred edges are never judged by the sample (auto-UNKNOWN) but
                  are committed with a passing lot.
                </p>
              ))}
              {pv.commits.length > 0 && (
                <details>
                  <summary>Edits</summary>
                  <ol className="lp-list">
                    {pv.commits.map((c) => (
                      <li key={c.preview_hash}>
                        <span className="lp-pill lp-pill-none">{c.kind}</span>{" "}
                        {c.stratum === "EDGE" ? <Link go={go} to={`/edge/${c.id}`}>{c.label}</Link> : c.label}
                      </li>
                    ))}
                  </ol>
                </details>
              )}
              <div className="lp-modal-actions">
                <button className="lp-btn lp-btn-ghost" onClick={() => setPv(null)}>Cancel</button>
                <button className="lp-btn" disabled={busy || !run.can_commit} onClick={commit}>
                  {busy ? "Committing…" : "Commit"}
                </button>
              </div>
              {busy && <GateBatchProgress p={prog} phase="commit" />}
            </>
          )}
        </div>
      )}
    </div>
  );
}

function ReviewPage({ run, path, go, refreshRun }) {
  const rounds = run.rounds.filter((r) => r.kind === "round");
  const params = qs(path);
  const round = Number(params.get("round")) || rounds[rounds.length - 1].round;
  const sel = params.get("c");
  const selFlag = params.get("f");
  const thisRound = rounds.find((r) => r.round === round);
  const opGate = thisRound?.operator_gate;
  // a round waiting for the operator opens on its Sample gate unless something else is picked (g=0 shows conflicts)
  const selGate =
    params.get("g") === "1" ||
    (Boolean(opGate) && !opGate.resolved_by && params.get("g") !== "0" && !params.get("c") && !params.get("f") && !params.get("s"));
  const list = useLoad(() => api.conflicts(round), [round]);
  const flags = useLoad(() => api.recheckFlags(round), [round]);
  const [qTick, setQTick] = useState(0);
  const [topN, setTopN] = useState(100);
  const suspects = useLoad(() => api.reviewQueue(round, topN), [round, qTick, topN]);
  const selSuspect = params.get("s");
  const set = (k, v) => {
    const p = qs(path);
    if (v === null) p.delete(k);
    else p.set(k, v);
    if (k === "round") {
      p.delete("c");
      p.delete("f");
      p.delete("g");
      p.delete("s");
    }
    if (["c", "f", "g", "s"].includes(k)) ["c", "f", "g", "s"].filter((x) => x !== k).forEach((x) => p.delete(x));
    go(`/review?${p.toString()}`);
  };
  const flag = selFlag ? (flags.data?.flags || []).find((f) => f.edge_id === selFlag) : null;
  const suspect = selSuspect ? (suspects.data?.rows || []).find((r) => r.edge_id === selSuspect) : null;
  const current = selFlag || selGate || selSuspect ? null : sel || list.data?.[0]?.conflict_id;
  return (
    <div className="lp-split">
      <section className="lp-queue">
        <div className="lp-toolbar">
          <RoundPicker rounds={rounds} value={round} onChange={(r) => set("round", r)} />
        </div>
        {opGate && (
          <>
            <h2>
              Sample gate <span className="lp-meta">operator labels the FR-010 sample</span>
            </h2>
            <ol className="lp-qlist">
              <li>
                <button className={selGate ? "on" : ""} onClick={() => set("g", "1")}>
                  <span className="lp-qtop">
                    <span className={`lp-pill ${opGate.resolved_by ? "lp-ok" : "lp-warn"}`}>
                      {opGate.resolved_by ? "committed" : "pending operator"}
                    </span>
                  </span>
                  <span className="lp-qlabel">
                    {Object.entries(thisRound.gate || {}).map(([k, v]) => `${k.toLowerCase()} ${v}`).join(" · ")}
                  </span>
                  {Object.entries(thisRound.gate_detail || {}).map(([k, v]) => (
                    <span key={k} className="lp-meta lp-gate-counts">{k.toLowerCase()}: {v.text}</span>
                  ))}
                  <span className="lp-meta">{opGate.resolved_by ? `resolved in ${opGate.resolved_by}` : "label in the browser, then commit"}</span>
                </button>
              </li>
            </ol>
          </>
        )}
        <h2>Conflict queue <span className="lp-meta">sorted by impact</span></h2>
        <ErrorBox error={list.error} />
        {list.loading && !list.data && <Loading />}
        {list.data && list.data.length === 0 && <div className="lp-empty">No conflicts in round {round}.</div>}
        <ol className="lp-qlist">
          {(list.data || []).map((c) => (
            <li key={c.conflict_id}>
              <button className={current === c.conflict_id ? "on" : ""} onClick={() => set("c", c.conflict_id)}>
                <span className="lp-qtop">
                  <Signal value={c.signal} />
                  <span className="lp-impact" title="paths and inferred edges that use the edges of this conflict">impact {c.impact_loop}</span>
                </span>
                {c.labels.map((l) => (
                  <span key={l} className="lp-qlabel">{l}</span>
                ))}
                <span className="lp-meta">
                  {c.proposal_kind ? `proposal ${c.proposal_kind}` : "no proposal"}
                  {c.committed && " · committed"}
                </span>
              </button>
            </li>
          ))}
        </ol>
        <h2>
          Flagged by re-check <span className="lp-meta">needs human review · state unchanged</span>
        </h2>
        <ErrorBox error={flags.error} />
        {flags.data && flags.data.flags.length === 0 && <div className="lp-empty">No re-check flags in round {round}.</div>}
        <ol className="lp-qlist">
          {(flags.data?.flags || []).map((f) => (
            <li key={f.edge_id}>
              <button className={selFlag === f.edge_id ? "on" : ""} onClick={() => set("f", f.edge_id)}>
                <span className="lp-qtop">
                  <span className="lp-pill lp-warn">re-check</span>
                  <span className="lp-impact" title="impact_loop / (1 + re-extraction support)">rank {f.rank_score}</span>
                </span>
                <span className="lp-qlabel">{f.label}</span>
                <span className="lp-meta">{f.passages.length} passages, none passes</span>
              </button>
            </li>
          ))}
        </ol>
        <h2>
          Suspicious edges (not auto-fixed){" "}
          <span className="lp-meta">for a person to look at first</span>
        </h2>
        {suspects.data && (
          <p className="lp-meta lp-queue-honesty" data-testid="queue-header">{suspects.data.header}</p>
        )}
        <label className="lp-meta">
          show top{" "}
          <select value={topN} onChange={(e) => setTopN(Number(e.target.value))} aria-label="queue size">
            {[25, 100, 250, 1000].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>{" "}
          by score
        </label>
        {suspects.error && suspects.error.code === "REVIEW_QUEUE_OFF" ? (
          <div className="lp-empty">Queue off: start the server with --properties.</div>
        ) : (
          <ErrorBox error={suspects.error} />
        )}
        {suspects.loading && !suspects.data && <Loading />}
        {suspects.data && suspects.data.rows.length === 0 && <div className="lp-empty">No suspicious edges in round {round}.</div>}
        <ol className="lp-qlist">
          {(suspects.data?.rows || []).map((r) => (
            <li key={r.edge_id}>
              <button className={selSuspect === r.edge_id ? "on" : ""} onClick={() => set("s", r.edge_id)}>
                <span className="lp-qtop">
                  {r.reasons.map((x) => (
                    <span key={x} className="lp-pill lp-warn">{REASON_TEXT[x] || x}</span>
                  ))}
                  <span className="lp-impact" title="4 re-check + 2 far property + 1 LLM mapping; ties by impact">score {r.score} · impact {r.impact_loop}</span>
                </span>
                <span className="lp-qlabel">{r.edge.s_label} — {r.edge.p_label} — {r.edge.o_label}</span>
                <span className="lp-meta">{r.why[0]}</span>
              </button>
            </li>
          ))}
        </ol>
      </section>
      <section className="lp-card-pane">
        {suspect ? (
          <SuspectCard row={suspect} round={round} go={go} canAct={Boolean(suspects.data?.can_act)}
            onDone={() => {
              setQTick((t) => t + 1);
              refreshRun();
            }} />
        ) : selGate && opGate ? (
          <GatePanel round={round} run={run} go={go} refreshRun={refreshRun} />
        ) : flag ? (
          <FlagCard flag={flag} go={go} />
        ) : (
          current && <Card id={current} round={round} go={go} />
        )}
      </section>
    </div>
  );
}

// ------------------------------------------------------------------ /corrections
function CorrectionsPage({ go }) {
  const list = useLoad(() => api.corrections(), []);
  return (
    <div className="lp-page">
      <h2>Corrections</h2>
      <p className="lp-hint">
        Edges whose status a committed edit changed after they entered the graph. A <em>reverted</em> row was undone by a
        selective revert and is no longer in effect. Open one to follow its biography.
      </p>
      <ErrorBox error={list.error} />
      {list.loading && !list.data && <Loading />}
      {list.data && list.data.length === 0 && <div className="lp-empty">No corrections yet.</div>}
      <table className="lp-table">
        <thead>
          <tr>
            <th>Edge</th>
            <th>Entered</th>
            <th>Corrected</th>
            <th>Change</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {(list.data || []).map((c) => (
            <tr key={c.event_id + c.edge_id}>
              <td>{c.label}</td>
              <td>round {c.round_added}</td>
              <td>round {c.round}</td>
              <td>
                <Status value={c.from} /> → <Status value={c.to} />{" "}
                {c.reverted && (
                  <span
                    className="lp-pill lp-pill-none lp-reverted"
                    title={(c.reverted_by || [])
                      .map((r) => `reverted by ${r.actor || "?"} at ${r.at || "?"} (event ${String(r.event_id).slice(0, 12)})`)
                      .join("; ")}
                  >
                    reverted
                  </span>
                )}
              </td>
              <td>
                <Link go={go} to={`/edge/${c.edge_id}`}>
                  biography →
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------ /edge/:id (FR-019 edge biography)
const SOURCE = { NEW_EXTRACTION: "a new extraction", RULE_INFERRED: "a rule-inferred edge", EXISTING: "an existing edge", UNKNOWN: "an edge" };

function EventBody({ e, go, onRevert, canRevert }) {
  switch (e.kind) {
    case "EXTRACT":
      return (
        <>
          <p>
            Extracted from <strong>{e.passage_title}</strong>
          </p>
          {e.sentence && <blockquote>“{e.sentence}”</blockquote>}
        </>
      );
    case "MINICHECK":
      return <p>MiniCheck support score <strong>{e.score == null ? "—" : e.score.toFixed(2)}</strong></p>;
    case "STATUS":
      return (
        <p>
          {e.from ? <><Status value={e.from} /> → </> : "Entered as "}
          <Status value={e.to} /> <span className="lp-meta">{e.reason === "RESTORE_CANDIDATE" ? "restore candidate" : "entry rule"}</span>
        </p>
      );
    case "INFERRED":
      return <p>Inferred by rule <code>{e.rule_id?.slice(0, 10)}</code> from {e.evidence_edge_ids.length} evidence edges</p>;
    case "INFERRED_FROM":
      return (
        <p>
          Used as evidence for the inferred edge <Link go={go} to={`/edge/${e.inferred_edge_id}`}>{e.label}</Link>
        </p>
      );
    case "CONFLICT":
      return (
        <>
          <p>
            <Signal value={e.signal} /> conflict with {e.others.map((o, i) => (
              <span key={o.edge_id}>
                {i > 0 && ", "}
                {SOURCE[o.source]} <Link go={go} to={`/edge/${o.edge_id}`}>{o.label}</Link>
                {o.round_added != null && <span className="lp-meta"> (round {o.round_added})</span>}
              </span>
            ))}
          </p>
          {e.delayed && (
            <p className="lp-delayed">
              Delayed contradiction: this edge had been in the graph for {e.edge_age_rounds} round{e.edge_age_rounds > 1 ? "s" : ""} before a later finding contradicted it.
            </p>
          )}
        </>
      );
    case "PROPOSAL":
      return (
        <p>
          Proposal <strong>{e.proposal_kind}</strong> {e.targets_this_edge ? "on this edge" : "on one of its nodes"}
          {e.evidence?.credibility != null && <span className="lp-meta"> · credibility {e.evidence.credibility}</span>}
          {e.evidence?.minicheck != null && <span className="lp-meta"> · MiniCheck {e.evidence.minicheck}</span>}
        </p>
      );
    case "RECHECK_FLAG":
      return (
        <>
          <p>
            <span className="lp-pill lp-warn">flagged by re-check — needs human review</span>{" "}
            <span className="lp-meta">
              no co-mention passage supports it · state unchanged · rank {e.rank_score}
            </span>
          </p>
          <FlagPassages passages={e.passages} threshold={e.threshold} />
        </>
      );
    case "GATE":
      return (
        <p>
          {e.stratum === "EDGE" ? "Edge" : "Proposal"} stratum of the sample gate:{" "}
          <span className={`lp-pill ${e.status === "PASS" ? "lp-ok" : "lp-warn"}`}>{e.status || "—"}</span>
          {e.synthetic && <span className="lp-meta"> synthetic gate (fixture)</span>}
          <GateCounts s={e.summary} />
          {e.reviewer === "operator" && (
            <span className="lp-meta">
              {" "}operator gate{e.operator_label ? ` · sampled, labelled ${e.operator_label}` : " · not sampled"}
              {e.excluded ? " · left out of the commit" : ""}
              {e.isolated ? " · lot isolated" : ""}
            </span>
          )}
        </p>
      );
    case "COMMIT":
      return (
        <>
          <p>
            Committed <strong>{e.changes.join(", ")}</strong> <span className="lp-meta">by {e.actor}</span>
          </p>
          {e.impact_before && (
            <p className="lp-meta">
              In the previous round {e.impact_before.paths} k≤4 paths{e.impact_before.paths_capped ? " (capped)" : ""} and{" "}
              {e.impact_before.inferred_edges.length} inferred edges went through this edge.
            </p>
          )}
          {e.batch_size > 1 && (
            <p className="lp-meta">
              Part of a batch of {e.batch_size.toLocaleString()} edits ({e.unreverted.toLocaleString()} not reverted). The edit
              {e.edit_ids_here.length > 1 ? "s" : ""} that changed this edge can be reverted on their own.
            </p>
          )}
          <span className="lp-revert-actions">
            {e.reverted ? (
              <span className="lp-pill lp-pill-none">reverted</span>
            ) : (
              canRevert && (
                <button className="lp-btn lp-btn-ghost" onClick={() => onRevert(e, "edit")}>
                  Revert this edit only…
                </button>
              )
            )}
            {canRevert && e.batch_size > e.edit_ids_here.length && e.unreverted > 0 && (
              <button className="lp-btn lp-btn-ghost lp-btn-batch" onClick={() => onRevert(e, "batch")}>
                Revert whole batch ({e.unreverted.toLocaleString()} edits)…
              </button>
            )}
          </span>
        </>
      );
    case "REVERT":
      return <p>Reverted by <strong>{e.actor}</strong>: {e.changes.join(", ")}</p>;
    case "REVIEW_NOTE":
      return (
        <p>
          Kept after review by <strong>{e.actor}</strong> <span className="lp-meta">({e.at}; state unchanged{e.status_then ? `, ${e.status_then}` : ""})</span>
          {e.note && <span className="lp-meta"> — “{e.note}”</span>}
        </p>
      );
    default:
      return <p>{e.kind}</p>;
  }
}

const ICON = {
  EXTRACT: "✎",
  MINICHECK: "✓",
  STATUS: "●",
  INFERRED: "⇢",
  INFERRED_FROM: "⇢",
  CONFLICT: "▲",
  PROPOSAL: "◆",
  RECHECK_FLAG: "⚑",
  GATE: "▣",
  COMMIT: "■",
  REVERT: "↺",
  REVIEW_NOTE: "✔",
};

function RevertDialog({ event, mode, run, onClose, onDone }) {
  const [pv, setPv] = useState(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  // "edit": only the edit(s) of this event that changed this edge; "batch": every edit of the event not reverted yet
  const opts = mode === "batch" ? { remaining: true } : { edit_ids: event.edit_ids_here };
  useEffect(() => {
    api.revertPreview(event.event_id, opts).then(setPv).catch(setErr);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event.event_id, mode]);
  const commit = async () => {
    setBusy(true);
    try {
      await api.revertCommit(event.event_id, pv.sealed.preview_hash, opts);
      onDone();
    } catch (e) {
      setErr(e);
      setBusy(false);
    }
  };
  const s = pv?.sealed;
  return (
    <div className="lp-modal-back" role="dialog" aria-modal="true" aria-labelledby="revert-title">
      <div className="lp-modal">
        <h3 id="revert-title">{mode === "batch" ? "Revert whole batch" : "Revert this edit only"}</h3>
        {pv && (
          <p className="lp-meta">
            {pv.edit_ids.length.toLocaleString()} of {pv.event_edits.toLocaleString()} edits of this event
            {mode === "batch" ? " (every edit not reverted yet)" : ""}.
          </p>
        )}
        <ErrorBox error={err} />
        {!s && !err && <Loading />}
        {s && (
          <>
            <p className="lp-meta">Preview on {pv.on_step}. Other edges keep their hash; the commit is refused if the graph changes first.</p>
            <ul className="lp-list">
              {s.changes.map((c, i) => (
                <li key={i}>
                  {c.table === "edge" ? (
                    <>
                      edge <code>{c.key.slice(0, 10)}</code>: <Status value={c.before?.status} /> → <Status value={c.after?.status} />
                    </>
                  ) : (
                    <>
                      {c.table} <code>{String(c.key).slice(0, 10)}</code> restored
                    </>
                  )}
                </li>
              ))}
            </ul>
            <p>
              Edge-local revert: only the edge(s) listed above change. Downstream impact shown in the preview:{" "}
              {s.impact_snapshot.paths} paths{s.impact_snapshot.any_capped ? " (capped)" : ""} and {s.impact_snapshot.inferred_edges.length} inferred
              edges depend on it (shown, not changed).
            </p>
            <p className="lp-meta">
              preview <code>{s.preview_hash.slice(0, 12)}</code>
            </p>
          </>
        )}
        <div className="lp-modal-actions">
          <button className="lp-btn lp-btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button
            className="lp-btn"
            disabled={!s || busy || !run.can_commit}
            title={run.can_commit ? "" : "The server is read-only (started without --operator-out)"}
            onClick={commit}
          >
            {busy ? "Committing…" : "Commit revert"}
          </button>
        </div>
      </div>
    </div>
  );
}

function EdgePage({ id, run, go, refreshRun }) {
  const [tick, setTick] = useState(0);
  const h = useLoad(() => api.history(id), [id, tick]);
  const [revert, setRevert] = useState(null);
  if (h.loading && !h.data) return <Loading />;
  if (h.error) return <div className="lp-page"><ErrorBox error={h.error} /></div>;
  const { edge, events } = h.data;
  const byStep = [];
  events.forEach((e) => {
    const last = byStep[byStep.length - 1];
    if (last && last.step === e.step) last.items.push(e);
    else byStep.push({ step: e.step, round: e.round, kindOfStep: e.kind_of_step, items: [e] });
  });
  return (
    <div className="lp-page lp-bio">
      <header className="lp-bio-head">
        <span className="lp-eyebrow">Edge biography</span>
        <h2>
          <Triple s={edge.s_label} p={edge.p_label} o={edge.o_label} />
        </h2>
        <p className="lp-meta">
          now <Status value={edge.status} /> · {edge.kind === "INFERRED" ? "rule-inferred" : `mention-level edge from “${edge.passage_title}”`} ·{" "}
          <code title={edge.edge_id}>{edge.edge_id.slice(0, 12)}</code>
        </p>
      </header>
      <ol className="lp-timeline">
        {byStep.map((g) => (
          <li key={g.step} className="lp-tl-step">
            <div className="lp-tl-round">{g.kindOfStep === "operator" ? "Operator" : `Round ${g.round}`}</div>
            <ol>
              {g.items.map((e, i) => (
                <li key={i} className={`lp-ev lp-ev-${e.kind.toLowerCase()}`}>
                  <span className="lp-ev-icon" aria-hidden="true">{ICON[e.kind] || "•"}</span>
                  <div className="lp-ev-body">
                    <EventBody e={e} go={go} onRevert={(ev, m) => setRevert({ event: ev, mode: m })} canRevert />
                  </div>
                </li>
              ))}
            </ol>
          </li>
        ))}
      </ol>
      {revert && (
        <RevertDialog
          event={revert.event}
          mode={revert.mode}
          run={run}
          onClose={() => setRevert(null)}
          onDone={() => {
            setRevert(null);
            setTick((t) => t + 1);
            refreshRun();
          }}
        />
      )}
    </div>
  );
}

// ------------------------------------------------------------------ shell
export default function LoopApp() {
  const [path, go] = useRoute();
  const theme = useTheme();
  const [runTick, setRunTick] = useState(0);
  const run = useLoad(() => api.state(), [runTick]);
  const route = path.split("?")[0];
  const nav = navFor(LOOP_APP);
  let body;
  if (run.loading && !run.data) body = <Loading />;
  else if (run.error) body = <div className="lp-page"><ErrorBox error={run.error} /></div>;
  else if (route.startsWith("/edge/")) {
    body = <EdgePage id={decodeURIComponent(route.slice(6))} run={run.data} go={go} refreshRun={() => setRunTick((t) => t + 1)} />;
  } else if (route.startsWith("/review")) {
    body = <ReviewPage run={run.data} path={path} go={go} refreshRun={() => setRunTick((t) => t + 1)} />;
  }
  else if (route.startsWith("/corrections")) body = <CorrectionsPage go={go} />;
  else if (route.startsWith("/graph")) body = <GraphPage run={run.data} path={path} go={go} theme={theme} />;
  else body = <LoopPage run={run.data} go={go} />;
  return (
    <div className="lp-app">
      <header className="lp-top">
        <div className="lp-brand">
          <span className="lp-dot" aria-hidden="true" />
          Self-evolving KG loop
          {run.data && <span className="lp-run">{run.data.run_id}</span>}
        </div>
        <nav>
          {nav.map(({ to, label }) => (
            <Link key={to} go={go} to={to} className={isNavActive(route, to) ? "on" : ""}>
              {label}
            </Link>
          ))}
        </nav>
      </header>
      {run.data?.synthetic && (
        <div className="lp-banner" role="note">
          Synthetic fixture — {run.data.fixture_note}
        </div>
      )}
      <main>{body}</main>
    </div>
  );
}
