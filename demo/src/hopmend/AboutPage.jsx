import React from "react";
import { api, useLoad } from "./api.js";
import { Details, Hash, Term, useIntroSwitch } from "./bits.jsx";
import { CAUSE_TEXT, ENDPOINT_NAME, GLOSS, GLOSS_ORDER, ENDPOINT_TEXT, REACH_MODES, REACH_TEXT, RESEARCH_POINTER, SCORER_CHECK, scopeNotice, writeBlock } from "./labels.js";
import ResearchSummary from "./ResearchSummary.jsx";

const CAUSE_ORDER = ["K5", "K4", "K1u", "K1a", "K0", "K2", "K10"];
const ENDPOINT_ORDER = ["ALIGNED", "EMBEDDED", "PARTIAL", "ABSENT", "K0"];

const LONG = { cause: (c) => CAUSE_TEXT[c].long, reach: (c) => REACH_TEXT[c], endpoint: (c) => ENDPOINT_TEXT[c] };

function Words({ title, kind, codes }) {
  return (
    <table className="hm-words">
      <caption>{title}</caption>
      <tbody>
        {codes.map((c) => (
          <tr key={c}>
            <th scope="row">
              <Term kind={kind} code={c} />
            </th>
            <td>{LONG[kind](c)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// What this sample is, which figures were measured under which conditions, and what the words on the screens mean.
export default function AboutPage({ appState }) {
  const notice = scopeNotice(appState);
  const block = writeBlock(appState);
  const [intro, setIntro] = useIntroSwitch();
  // The research summary file is optional. With no metric row the panel is not drawn: one line under the scorer check
  // table points to the paper, so that nothing on this screen reads as a result this screen measured.
  const summary = useLoad(() => api.researchSummary(), []);
  const hasMetrics = Boolean(summary.data && (summary.data.metrics || []).length > 0);
  const kind = appState.synthetic ? "Synthetic sample (invented data)" : appState.sample ? "Sample data" : "Not marked as a sample";
  return (
    <div className="hm-page hm-page-narrow hm-about" data-testid="about-page">
      <h1>About this sample</h1>
      <section className="hm-card" aria-label="This sample">
        <dl className="hm-facts-list">
          <dt>Sample</dt>
          <dd>
            {kind} <span className="hm-muted">run</span> <code data-testid="about-run">{appState.run_id}</code>
          </dd>
          <dt>Judged on</dt>
          <dd data-testid="about-scope">{notice ? notice.text : "The full graph."}</dd>
          <dt>Graph state</dt>
          <dd>
            <span data-testid="state-stamp" data-revision={appState.revision} title={`Revision ${appState.revision}, graph state ${appState.current_state_hash}`}>
              revision {appState.revision} · <Hash value={appState.current_state_hash} n={12} label="graph state" />
            </span>
          </dd>
          <dt>Writable</dt>
          <dd data-testid="about-writable">{block ? `No. ${block.text}` : "Yes: repairs can be applied and reverted."}</dd>
        </dl>
        <Details summary="Details">
          <dl className="hm-kv">
            <dt>Source</dt>
            <dd>{appState.source || "not reported"}</dd>
            <dt>Adapter</dt>
            <dd>{appState.adapter_version || "not reported"}</dd>
            <dt>Chains / proposals</dt>
            <dd>{appState.counts ? `${appState.counts.chains} / ${appState.counts.proposals}` : "not reported"}</dd>
            <dt>Base graph state</dt>
            <dd>
              <Hash value={appState.base_state_hash} n={12} label="base graph state" />
            </dd>
          </dl>
        </Details>
      </section>

      {hasMetrics || summary.error ? <ResearchSummary notice={notice} synthetic={appState.synthetic === true} data={summary.data} error={summary.error} reload={summary.reload} /> : null}

      <section className="hm-card" aria-labelledby="hm-scorer-check-h" data-testid="scorer-check">
        <h2 id="hm-scorer-check-h">{SCORER_CHECK.title}</h2>
        <p className="hm-muted hm-small">
          {SCORER_CHECK.lead} {SCORER_CHECK.fixed}
        </p>
        <table className="hm-check-table">
          <thead>
            <tr>
              {SCORER_CHECK.columns.map((c) => (
                <th key={c} scope="col">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {SCORER_CHECK.rows.map((r) => (
              <tr key={r.build} data-testid="scorer-check-row" data-result={r.result}>
                <th scope="row">{r.build}</th>
                <td data-label={SCORER_CHECK.columns[1]}>{r.scorer}</td>
                <td data-label={SCORER_CHECK.columns[2]}>{r.agreement}</td>
                <td data-label={SCORER_CHECK.columns[3]}>{r.sensitivity}</td>
                <td data-label={SCORER_CHECK.columns[4]}>{r.verdict}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="hm-muted hm-small">{SCORER_CHECK.note}</p>
        {summary.data && !hasMetrics ? (
          <p className="hm-small" data-testid="research-pointer">
            {RESEARCH_POINTER}
          </p>
        ) : null}
      </section>

      <section className="hm-card" aria-labelledby="hm-words-h">
        <h2 id="hm-words-h">What the words mean</h2>
        <p className="hm-muted hm-small">The same text is the tooltip of each name on the other screens. The Codes switch in the top bar shows the code next to each name.</p>
        <table className="hm-words" data-testid="gloss-table">
          <caption>Working words</caption>
          <tbody>
            {GLOSS_ORDER.map((w) => (
              <tr key={w}>
                <th scope="row">{w}</th>
                <td>{GLOSS[w]}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <Words title="Causes of a break" kind="cause" codes={CAUSE_ORDER} />
        <Words title="Ways of reading" kind="reach" codes={REACH_MODES} />
        <Words title="State of a hop end" kind="endpoint" codes={ENDPOINT_ORDER.filter((c) => ENDPOINT_NAME[c])} />
      </section>

      <section className="hm-card hm-intro-again" aria-label="Introduction">
        {intro ? (
          <p className="hm-muted" data-testid="intro-state" role="status">
            The introduction is shown at the top of the Chains screen.
          </p>
        ) : (
          <>
            <p className="hm-muted">The introduction at the top of the Chains screen was closed.</p>
            <button type="button" className="hm-btn" onClick={() => setIntro(true)} data-testid="intro-again">
              Show the introduction again
            </button>
          </>
        )}
      </section>
    </div>
  );
}
