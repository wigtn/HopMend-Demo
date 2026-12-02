import React from "react";
import { Details, ErrorBox, Loading, Term } from "./bits.jsx";
import { BASIS_TEXT, CAUSE_TEXT, CAVEAT_TEXT, METRIC_STATUS_TEXT, METRIC_TEXT } from "./labels.js";

const NO_VALUE = new Set(["unknown", "not_evaluated"]);

function value(m) {
  if (NO_VALUE.has(m.status)) return null;
  if (m.value === null || m.value === undefined) return null;
  const pct = `${(m.value * 100).toFixed(1)}%`;
  return m.numerator !== null && m.denominator !== null && m.numerator !== undefined && m.denominator !== undefined ? `${m.numerator}/${m.denominator} (${pct})` : pct;
}

// Research aggregates injected through research-summary.json (spec 4.4b). They are a different data set from the
// figures the screens compute on the sample, so they sit on the About screen and are never mixed into the chain list.
// The About screen loads the file and draws this panel only when it carries metric rows (or failed to load): with no
// rows it shows one line that points to the paper instead (spec section 17). On a synthetic sample the rows are
// invented, so the heading says so and every value carries the words "synthetic sample" next to it.
export default function ResearchSummary({ notice, synthetic, data, error, reload }) {
  const metrics = data?.metrics || [];
  return (
    <section className="hm-card hm-research" aria-labelledby="hm-research-h" data-testid="research-summary" data-metrics={data ? metrics.length : ""} data-synthetic={String(Boolean(synthetic))}>
      <h2 id="hm-research-h" data-testid="research-heading">
        {synthetic ? "Example values of the synthetic sample (not research results)" : "Measured on the research data"}
      </h2>
      <p className="hm-muted hm-small">
        {synthetic ? "These values are invented for the synthetic sample to show how a research summary is displayed. They are not results of the paper. " : ""}
        These figures were loaded from a separate file{data && data.summary_revision !== undefined ? ` (revision ${data.summary_revision})` : ""}. They are not computed from the chains listed in this server.
      </p>
      {notice ? (
        <p className="hm-muted hm-small" data-testid="research-scope" data-kind={notice.kind}>
          {notice.text}
        </p>
      ) : null}
      {error ? <ErrorBox error={error} onRetry={reload} testid="research-error" /> : null}
      {!data && !error ? <Loading what="research summary" /> : null}
      <ul className="hm-metrics">
        {metrics.map((m, i) => {
          const v = value(m);
          return (
            <li key={i} data-testid="metric" data-status={m.status} data-metric={m.metric_id}>
              <p className="hm-metric-head">
                <b>
                  {METRIC_TEXT[m.metric_id] || m.metric_id}
                  {m.subject && m.subject !== "ALL" ? <> · {CAUSE_TEXT[m.subject] ? <Term kind="cause" code={m.subject} /> : m.subject}</> : null}
                </b>
                <span className={`hm-metric-value${v ? "" : " none"}`} data-testid="metric-value">
                  {v || `No value: ${METRIC_STATUS_TEXT[m.status] || m.status}`}
                </span>
                {synthetic ? (
                  <span className="hm-pill hm-synthetic-mark" data-testid="metric-synthetic">
                    synthetic sample, not a result
                  </span>
                ) : null}
                <span className={`hm-pill hm-mstatus-${m.status}`}>{METRIC_STATUS_TEXT[m.status] || m.status}</span>
              </p>
              <p className="hm-muted hm-small">
                {m.dataset} · {m.split} · {BASIS_TEXT[m.basis] || m.basis}
              </p>
              <Details summary="Conditions and source">
                {(m.caveats || []).length ? (
                  <dl className="hm-caveats">
                    {m.caveats.map((c) => (
                      <React.Fragment key={c}>
                        <dt>
                          <span className="hm-caveat" data-testid="caveat" data-code={c}>
                            {CAVEAT_TEXT[c]?.short || c}
                          </span>
                        </dt>
                        <dd>{CAVEAT_TEXT[c]?.long || "No fixed description for this code."}</dd>
                      </React.Fragment>
                    ))}
                  </dl>
                ) : (
                  <p className="hm-muted">No condition is attached to this figure.</p>
                )}
                <p className="hm-muted">
                  Variant <code>{m.variant}</code>
                  {m.generator ? ` · generator ${m.generator.name} ${m.generator.version}` : ""}
                </p>
                {m.evidence ? (
                  <p className="hm-muted">
                    Source: <code>{m.evidence.path}</code> @ {String(m.evidence.commit).slice(0, 10)}
                  </p>
                ) : (
                  <p className="hm-muted">Source: none recorded</p>
                )}
              </Details>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
