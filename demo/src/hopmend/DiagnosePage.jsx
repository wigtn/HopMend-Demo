import React, { useRef, useState } from "react";
import { api, useLoad } from "./api.js";
import { Details, Empty, ErrorBox, Gloss, Loading } from "./bits.jsx";

const STATUS_TEXT = {
  candidates_unverified: "Candidates, not verified",
  exploratory_precision_unlabeled: "Exploratory, precision not measured",
  not_run: "Not run",
};
const PAGE = 50;

const pct = (x) => (x === null || x === undefined ? "n/a" : `${(x * 100).toFixed(1)}%`);
const num = (x) => (x === null || x === undefined ? "n/a" : Number.isInteger(x) ? x.toLocaleString("en-US") : x.toFixed(2));
const int = (x) => (x === null || x === undefined ? "n/a" : Number(x).toLocaleString("en-US"));

// Case-insensitive whole-word marks of a name in a text; punctuation between the words of the name is allowed ("John C. Calhoun").
function Marked({ text, name }) {
  const words = String(name || "").split(/[^0-9A-Za-z]+/).filter(Boolean);
  if (!words.length || !text) return <>{text}</>;
  const esc = (w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const re = new RegExp(`(?<![0-9A-Za-z])${words.map(esc).join("[^0-9A-Za-z]{1,3}")}(?![0-9A-Za-z])`, "gi");
  const out = [];
  let at = 0;
  for (const m of text.matchAll(re)) {
    if (m.index > at) out.push(text.slice(at, m.index));
    out.push(<mark key={m.index}>{m[0]}</mark>);
    at = m.index + m[0].length;
  }
  out.push(text.slice(at));
  return <>{out}</>;
}

function Evidence({ x, c }) {
  const ev = x.evidence;
  return (
    <div className="hm-dg-evidence" data-testid="dg-evidence">
      {c.review ? (
        <p className="hm-small">
          <span className="hm-pill hm-dg-review" data-testid="dg-review">{c.review}</span> {c.review_detail || ""}
        </p>
      ) : null}
      <p data-testid="dg-ev-host">
        {ev.host_sentence ? (
          <>
            <span className="hm-muted">
              Sentence with <b>{x.a_name}</b> (passage <code>{ev.host_passage}</code>):
            </span>{" "}
            <Marked text={ev.host_sentence} name={x.a_name} />
          </>
        ) : ev.host_passage ? (
          <>
            Passage of <b>{x.a_name}</b>: <code>{ev.host_passage}</code> (no sentence text: no passages file, or no sentence holds the name)
          </>
        ) : (
          <>No passage recorded for <b>{x.a_name}</b>.</>
        )}
      </p>
      <p data-testid="dg-ev-node">
        {ev.node_passage_text ? (
          <>
            <span className="hm-muted">
              Node <b>{x.b_name}</b> in passage <code>{ev.node_passage}</code>
              {ev.node_passage_title ? ` ${ev.node_passage_title}` : ""}:
            </span>{" "}
            <Marked text={ev.node_passage_text} name={x.b_name} />
          </>
        ) : ev.node_passage ? (
          <>
            Node <b>{x.b_name}</b>: passage <code>{ev.node_passage}</code> (no passage text)
          </>
        ) : (
          <>No passage recorded for node <b>{x.b_name}</b>.</>
        )}
      </p>
    </div>
  );
}

function Stat({ label, value, id }) {
  return (
    <div className="hm-dg-stat" data-testid={`dg-stat-${id}`}>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

// One candidate: the two names and the score, then where it was seen. A buried-name candidate carries its evidence
// (the human-review badge, the sentence with the long name, the passage of the linked node).
function CandidateCard({ x, c }) {
  const buried = Boolean(x.evidence);
  return (
    <li className="hm-card hm-dg-card">
      <p className="hm-dg-row" data-testid="dg-row">
        <b>{x.a_name}</b>
        <span className={`hm-dg-link${buried ? "" : " hm-dg-link-open"}`}>{buried ? "holds the name" : <span aria-label="no relation stored between them">?</span>}</span>
        <b>{x.b_name}</b>
        <span className="hm-dg-score" title="A review order set by rule, not a probability.">
          score {x.score === null || x.score === undefined ? "n/a" : x.score.toFixed(2)}
        </span>
      </p>
      {buried ? (
        <Evidence x={x} c={c} />
      ) : (
        <p className="hm-muted hm-small hm-dg-where">
          {x.passage ? (
            <>
              Named together in passage <code>{x.passage}</code>
              {Number.isInteger(x.sentence) ? `, sentence ${x.sentence + 1}` : ""}
            </>
          ) : (
            "No passage recorded."
          )}
        </p>
      )}
      <Details summary="Rule and ids">
        <dl className="hm-kv">
          <dt>Rule</dt>
          <dd>
            <code>{x.rule}</code>
          </dd>
          <dt>Passage</dt>
          <dd>{x.passage ? <code>{x.passage}</code> : buried && x.evidence.host_passage ? <code>{x.evidence.host_passage}</code> : "none"}</dd>
          {x.a_id ? (
            <>
              <dt>Node ids</dt>
              <dd>
                <code>{x.a_id}</code> <code>{x.b_id}</code>
              </dd>
            </>
          ) : null}
        </dl>
      </Details>
    </li>
  );
}

function CausePanel({ c, selected }) {
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const rules = Object.entries(c.counts_by_rule || {});
  const needle = q.trim().toLowerCase();
  const matching = needle ? c.candidates.filter((x) => String(x.a_name).toLowerCase().includes(needle) || String(x.b_name).toLowerCase().includes(needle)) : c.candidates;
  const shown = matching.slice(0, limit);
  const priority = c.candidates.length > 0 && c.listing === "priority_top_k";
  return (
    <section className="hm-dg-cause" data-testid={`dg-cause-${c.cause_id}`} data-status={c.status} role="tabpanel" id={`dg-panel-${c.cause_id}`} aria-labelledby={`dg-tab-${c.cause_id}`} hidden={!selected}>
      <h2 className="hm-sr">{c.title}</h2>
      <p>
        <span className={`hm-pill hm-dg-status hm-dg-${c.status}`} data-testid={`dg-status-${c.cause_id}`}>
          {STATUS_TEXT[c.status] || c.status}
        </span>{" "}
        <span data-testid={`dg-count-${c.cause_id}`}>
          {c.count === null ? "Not run: no count" : c.listing === "priority_top_k" ? `${int(c.count)} candidates · priority list ${int(c.priority_count)} · ${int(c.shown)} listed` : `${int(c.count)} candidates · ${int(c.shown)} listed`}
        </span>
      </p>
      <p className="hm-muted hm-small" data-testid={`dg-limit-${c.cause_id}`}>
        {c.precision_measured ? "Precision was measured for this list." : "Precision has not been measured for this list."}
      </p>
      {priority ? (
        <p className="hm-dg-order" data-testid={`dg-listing-${c.cause_id}`}>
          <b data-testid={`dg-notvalidated-${c.cause_id}`}>This order has not been validated.</b> On a past dev graph it was no better than a random order at the review budgets measured, and it will not be tuned further.
        </p>
      ) : null}
      <Details summary="About this list">
        {priority ? (
          <p>Priority review list: the best-scoring candidates of each passage, best first. The score is a review order set by rule (exploratory), not a probability. The other candidates are counted, not listed.</p>
        ) : null}
        <p>{c.note}</p>
        {rules.length ? <p data-testid={`dg-rules-${c.cause_id}`}>By rule: {rules.map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ")}</p> : null}
      </Details>
      {c.candidates.length ? (
        <>
          <div className="hm-dg-bar">
            <span className="hm-search">
              <label className="hm-sr" htmlFor={`dg-q-${c.cause_id}`}>
                Filter by name
              </label>
              <input
                id={`dg-q-${c.cause_id}`}
                type="search"
                value={q}
                placeholder="Filter by name"
                autoComplete="off"
                data-testid={`dg-filter-${c.cause_id}`}
                onChange={(e) => {
                  setQ(e.target.value);
                  setLimit(PAGE);
                }}
              />
            </span>
            <span className="hm-muted hm-small" data-testid={`dg-showing-${c.cause_id}`} aria-live="polite">
              {matching.length === 0 ? "showing 0 of 0" : `showing 1-${shown.length} of ${int(matching.length)}`}
            </span>
          </div>
          <ol className="hm-dg-list" data-testid={`dg-table-${c.cause_id}`} aria-label={`Candidates: ${c.title}`}>
            {shown.map((x, i) => (
              <CandidateCard key={i} x={x} c={c} />
            ))}
          </ol>
          {matching.length === 0 ? <p className="hm-muted">No listed candidate has that text in its names.</p> : null}
          {matching.length > shown.length ? (
            <div className="hm-dg-more">
              <button type="button" className="hm-btn" onClick={() => setLimit(limit + PAGE)} data-testid={`dg-more-${c.cause_id}`}>
                Show {Math.min(PAGE, matching.length - shown.length)} more
              </button>
            </div>
          ) : null}
        </>
      ) : c.status === "not_run" ? null : (
        <p className="hm-muted hm-small">No candidate was found by this rule.</p>
      )}
    </section>
  );
}

function CauseTabs({ causes, selected, onSelect }) {
  const refs = useRef({});
  const move = (e, i) => {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    const to = e.key === "Home" ? 0 : e.key === "End" ? causes.length - 1 : step ? (i + step + causes.length) % causes.length : null;
    if (to === null) return;
    e.preventDefault();
    onSelect(causes[to].cause_id);
    refs.current[causes[to].cause_id]?.focus();
  };
  return (
    <div className="hm-tabs" role="tablist" aria-label="Kinds of candidates" data-testid="dg-tabs">
      {causes.map((c, i) => (
        <button
          key={c.cause_id}
          type="button"
          role="tab"
          className="hm-tab"
          id={`dg-tab-${c.cause_id}`}
          aria-selected={selected === c.cause_id}
          aria-controls={`dg-panel-${c.cause_id}`}
          tabIndex={selected === c.cause_id ? 0 : -1}
          ref={(el) => {
            refs.current[c.cause_id] = el;
          }}
          onClick={() => onSelect(c.cause_id)}
          onKeyDown={(e) => move(e, i)}
          data-testid={`dg-tab-${c.cause_id}`}
        >
          {c.title}
          <b>{c.count === null ? "not run" : int(c.count)}</b>
        </button>
      ))}
    </div>
  );
}

export default function DiagnosePage() {
  const load = useLoad(() => api.diagnose(), []);
  const [tab, setTab] = useState(null);
  if (load.error && !load.data) {
    if (load.error.code === "NOT_FOUND")
      return (
        <div className="hm-page">
          <Empty>
            <p data-testid="dg-none">No diagnose report is loaded.</p>
            <p className="hm-muted hm-small">
              Run <code>hopmend diagnose --graph PATH --builder lightrag|hippo|kggen --out DIR</code>, then start the server with{" "}
              <code>--diagnose-report DIR/diagnose-report.json</code>.
            </p>
          </Empty>
        </div>
      );
    return (
      <div className="hm-page">
        <ErrorBox error={load.error} onRetry={load.reload} testid="dg-error" />
      </div>
    );
  }
  if (!load.data)
    return (
      <div className="hm-page">
        <Loading what="the diagnose report" />
      </div>
    );
  const r = load.data;
  const s = r.stats;
  const selected = r.causes.some((c) => c.cause_id === tab) ? tab : r.causes[0]?.cause_id;
  const unmeasured = r.causes.every((c) => !c.precision_measured);
  return (
    <div className="hm-page" data-testid="dg-page">
      <h1>
        <Gloss term="candidate">Candidates</Gloss> for review (no answers used)
      </h1>
      <p className="hm-muted">
        Builder <code data-testid="dg-builder">{r.builder}</code> · report <code>{r.run_id.slice(0, 12)}</code>. No question and no answer was read.
      </p>
      <div className="hm-dg-warn" role="note">
        <p>
          <span aria-hidden="true">! </span>A candidate is not a verified error.{unmeasured ? " Precision has not been measured on this graph." : ""}
        </p>
        <Details summary={`Limits (${r.limits.length})`} testid="dg-limits" className="hm-dg-limits">
          <ul>
            {r.limits.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </Details>
      </div>
      <section aria-label="Graph statistics" className="hm-dg-stats" data-testid="dg-stats">
        <dl className="hm-dg-stats-row">
          <Stat id="nodes" label="Nodes" value={int(s.nodes)} />
          <Stat id="edges" label="Edges" value={int(s.edges)} />
          <Stat id="isolated" label="Isolated nodes" value={`${int(s.isolated_nodes)} (${pct(s.isolated_share)})`} />
          <Stat id="coverage" label="Passages with a node" value={`${int(s.passages_with_nodes)} of ${int(s.passages_total)} (${pct(s.passage_coverage)})`} />
        </dl>
        <Details summary="More graph statistics">
          <dl className="hm-dg-stats-row">
            <Stat id="self_loops" label="Self-loops" value={int(s.self_loops)} />
            <Stat id="degree" label="Degree median / p90 / max" value={`${num(s.degree.median)} / ${num(s.degree.p90)} / ${int(s.degree.max)}`} />
          </dl>
        </Details>
      </section>
      <CauseTabs causes={r.causes} selected={selected} onSelect={setTab} />
      {r.causes.map((c) => (
        <CausePanel key={c.cause_id} c={c} selected={c.cause_id === selected} />
      ))}
    </div>
  );
}
