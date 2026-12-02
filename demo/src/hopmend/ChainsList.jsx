import React, { useEffect, useRef, useState } from "react";
import { api, useInStep, useLoad } from "./api.js";
import { Empty, ErrorBox, Gloss, HmLink as Link, Loading, ReachTable, StatePill, Term, useCodes, useIntroSwitch } from "./bits.jsx";
import HopPath from "./HopPath.jsx";
import { CAUSES, CAUSE_TEXT, REACH_BASIS_TEXT, REACH_MODES, REACH_NAME, REACH_TEXT, chainState } from "./labels.js";

export const NO_FILTERS = { cause: [], reach: [], status: [], q: "" };
const STATUSES = ["broken", "connected", "excluded"];
const STATUS_NAME = { broken: "Broken", connected: "Connected", excluded: "Excluded" };

function Chip({ value, on, onToggle, title, children }) {
  return (
    <button type="button" className={`hm-chip${on ? " on" : ""}`} aria-pressed={on} title={title} data-value={value} onClick={onToggle}>
      {children}
    </button>
  );
}

export default function ChainsList({ go, filters, setFilters, lastOpened, registerEsc, appState, onChanged }) {
  const codes = useCodes();
  const [intro, setIntro] = useIntroSwitch();
  const [q, setQ] = useState(filters.q);
  const [more, setMore] = useState(filters.reach.length > 0);
  const [seenCauses, setSeenCauses] = useState([]);
  const search = useRef(null);
  useEffect(() => {
    const id = setTimeout(() => {
      if (q !== filters.q) setFilters({ ...filters, q });
    }, 200);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);
  const key = JSON.stringify(filters);
  const { data, error, loading, reload } = useLoad(() => api.chains(filters), [key]);
  const updating = useInStep([{ data, reload }], appState, onChanged, false);
  const active = filters.cause.length + filters.reach.length + filters.status.length + (filters.q ? 1 : 0);
  const clear = () => {
    setQ("");
    setFilters(NO_FILTERS);
  };

  useEffect(
    () =>
      registerEsc(() => {
        if (document.activeElement === search.current) {
          search.current.blur();
          return true;
        }
        if (active) {
          clear();
          return true;
        }
        return true; // already on the list: nothing to go back to
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [registerEsc, active],
  );

  // "/" jumps to the search box
  useEffect(() => {
    const on = (e) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = (e.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") return;
      e.preventDefault();
      search.current?.focus();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  // coming back from a chain: put the focus on the card that was opened
  const restored = useRef(false);
  useEffect(() => {
    if (!data || restored.current || !lastOpened) return;
    restored.current = true;
    document.querySelector(`[data-kbitem][data-qid="${CSS.escape(lastOpened)}"]`)?.focus();
  }, [data, lastOpened]);

  const toggle = (dim) => (v) => {
    const cur = filters[dim];
    setFilters({ ...filters, [dim]: cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v] });
  };
  const s = data?.summary;
  // The cause chips are the causes this sample has. The summary describes the listed chains only, so a cause seen in
  // an earlier answer (or selected now) stays offered while a filter hides its chains.
  const causeKeys = s ? Object.keys(s.cause_counts) : [];
  const causeKey = causeKeys.join(",");
  useEffect(() => {
    if (causeKeys.some((c) => !seenCauses.includes(c))) setSeenCauses((old) => [...new Set([...old, ...causeKeys])]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [causeKey]);
  const known = [...new Set([...seenCauses, ...causeKeys, ...filters.cause])];
  const causes = [...CAUSES.filter((c) => known.includes(c)), ...known.filter((c) => !CAUSES.includes(c))];
  const nConnected = data ? data.chains.filter((c) => chainState(c) === "connected").length : null;
  const causeLabel = (c) => (CAUSE_TEXT[c] ? CAUSE_TEXT[c].short : c);

  return (
    <div className="hm-page hm-list-page" data-testid="chains-page">
      <h1>Chains</h1>
      <p className="hm-muted hm-lead">
        Each card is one question and the <Gloss term="chain" /> of hops that answers it.
      </p>
      {intro ? (
        <section className="hm-intro" aria-label="Introduction" data-testid="intro">
          <p>
            <b>What am I looking at?</b> Each card is a question that needs several facts in a row. HopMend checks whether a graph built from the passages can link those facts. A red gap marks where the link is missing and why.
            Open a card to see the evidence and, when a repair is proposed, to preview and approve it.
          </p>
          <button type="button" className="hm-btn hm-btn-ghost hm-btn-small" onClick={() => setIntro(false)} data-testid="intro-close">
            Got it
          </button>
        </section>
      ) : null}

      <section className="hm-card hm-summary" aria-label="Summary of the listed chains" data-testid="summary">
        <p className="hm-summary-counts">
          <span>
            <b data-testid="sum-total">{s ? s.total : "–"}</b> chains
          </span>
          <span className="hm-sum-broken">
            <b data-testid="sum-broken">{s ? s.broken : "–"}</b> broken
          </span>
          <span className="hm-sum-connected">
            <b data-testid="sum-connected">{nConnected === null ? "–" : nConnected}</b> connected
          </span>
        </p>
        <p className="hm-summary-causes">
          <span className="hm-muted">Why the broken chains break:</span>{" "}
          <span className="hm-row" data-testid="sum-causes">
            {s && Object.keys(s.cause_counts).length === 0 ? <span className="hm-muted">none</span> : null}
            {s
              ? Object.entries(s.cause_counts).map(([c, n]) => (
                  <span key={c} className="hm-count" data-cause={c}>
                    <Term kind="cause" code={c} /> <b>{n}</b>
                  </span>
                ))
              : "–"}
          </span>
        </p>
      </section>

      <section className="hm-filters" aria-label="Filters">
        <div className="hm-filter-row">
          <div className="hm-search">
            <label htmlFor="hm-q" className="hm-sr">
              Search question or id
            </label>
            <input id="hm-q" ref={search} type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search question or id" data-testid="search" autoComplete="off" />
          </div>
          <fieldset className="hm-filter" data-testid="filter-status">
            <legend>State</legend>
            <button type="button" className={`hm-chip${filters.status.length === 0 ? " on" : ""}`} aria-pressed={filters.status.length === 0} onClick={() => setFilters({ ...filters, status: [] })} data-value="">
              All
            </button>
            {STATUSES.map((o) => (
              <Chip key={o} value={o} on={filters.status.includes(o)} onToggle={() => toggle("status")(o)}>
                {STATUS_NAME[o]}
              </Chip>
            ))}
          </fieldset>
        </div>
        <div className="hm-filter-row">
          <fieldset className="hm-filter" data-testid="filter-cause">
            <legend>Cause</legend>
            {causes.length === 0 ? <span className="hm-muted hm-small">none in this sample</span> : null}
            {causes.map((c) => (
              <Chip key={c} value={c} on={filters.cause.includes(c)} onToggle={() => toggle("cause")(c)} title={CAUSE_TEXT[c]?.long}>
                {causeLabel(c)}
                {codes && CAUSE_TEXT[c] ? <code className="hm-code"> {c}</code> : null}
              </Chip>
            ))}
          </fieldset>
          <span className="hm-filter-end">
            {active ? (
              <button type="button" className="hm-link" onClick={clear} data-testid="clear-filters">
                Clear {active} filter(s)
              </button>
            ) : null}
            <button type="button" className="hm-btn hm-btn-ghost hm-btn-small" aria-expanded={more} aria-controls="hm-more-filters" onClick={() => setMore(!more)} data-testid="more-filters">
              More filters <span aria-hidden="true">{more ? "▴" : "▾"}</span>
            </button>
          </span>
        </div>
        <div className="hm-more-filters" id="hm-more-filters" hidden={!more}>
          <fieldset className="hm-filter" data-testid="filter-reach">
            <legend>Still answerable by</legend>
            <span className="hm-row" data-testid="sum-reach">
              {REACH_MODES.map((m) => (
                <Chip key={m} value={m} on={filters.reach.includes(m)} onToggle={() => toggle("reach")(m)} title={REACH_TEXT[m]}>
                  {REACH_NAME[m]}
                  {codes ? <code className="hm-code"> {m}</code> : null} <b className="hm-chip-n">{s ? (s.reach_counts[m] ?? 0) : "–"}</b>
                </Chip>
              ))}
            </span>
          </fieldset>
          <p className="hm-muted hm-small">
            The number on each way of reading counts the listed chains it gets through{s ? ` (${(REACH_BASIS_TEXT[s.reach_basis]?.short || s.reach_basis).toLowerCase()})` : ""}. Inside one group a chain matches any selected
            value; across groups it must match every group.
          </p>
        </div>
      </section>

      {updating ? (
        <p className="hm-muted hm-small" role="status" data-testid="updating">
          Updating to the latest server state…
        </p>
      ) : null}
      {error ? <ErrorBox error={error} onRetry={reload} /> : null}
      {!data && !error ? <Loading what="chains" /> : null}
      {data && data.chains.length === 0 ? (
        <Empty>
          <p data-testid="empty">No chain matches these filters.</p>
          {active ? (
            <button type="button" className="hm-btn" onClick={clear}>
              Clear the filters
            </button>
          ) : (
            <p className="hm-muted">The sample has no chains.</p>
          )}
        </Empty>
      ) : null}
      {data ? (
        <ul className={`hm-cards${loading ? " hm-stale" : ""}`} data-testid="chain-list" aria-busy={loading}>
          {data.chains.map((c, i) => {
            const st = chainState(c);
            return (
              <li key={c.qid} style={{ "--i": i }}>
                <Link
                  go={go}
                  to={`/hopmend/chains/${encodeURIComponent(c.qid)}`}
                  className={`hm-chain-card hm-chain-${st}`}
                  data-kbitem=""
                  data-qid={c.qid}
                  data-testid={`chain-card-${c.qid}`}
                  aria-label={`${c.qid}: ${c.question} ${st}${c.need.length ? `, causes ${c.need.map(causeLabel).join(", ")}` : ""}`}
                >
                  <span className="hm-card-top">
                    <StatePill state={st} />
                    <span className="hm-card-causes">
                      {c.need.map((x, k) => (
                        <React.Fragment key={x}>
                          {k ? ", " : ""}
                          <Term kind="cause" code={x} />
                        </React.Fragment>
                      ))}
                    </span>
                    <span className="hm-card-meta">
                      {c.hops.length} hops <code>{c.qid}</code>
                    </span>
                  </span>
                  <span className="hm-card-q">{c.question}</span>
                  <HopPath chain={c} compact />
                  <ReachTable reach={c.reach} basis={c.reach_basis} compact connected={st !== "broken"} />
                </Link>
              </li>
            );
          })}
        </ul>
      ) : null}
      {data && data.chains.length ? (
        <p className="hm-muted hm-small hm-keys">
          <kbd>j</kbd> / <kbd>k</kbd> move, <kbd>Enter</kbd> opens, <kbd>/</kbd> searches, <kbd>Esc</kbd> clears.
        </p>
      ) : null}
    </div>
  );
}
