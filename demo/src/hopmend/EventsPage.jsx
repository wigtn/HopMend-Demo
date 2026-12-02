import React, { useEffect, useRef, useState } from "react";
import { api, newIdempotencyKey, useInStep, useLoad } from "./api.js";
import { Details, Empty, ErrorBox, Hash, HmLink as Link, Loading, UncertainBox, focusSoon } from "./bits.jsx";
import { PathChange } from "./HopPath.jsx";
import { KIND_DONE_TEXT, writeBlock } from "./labels.js";
import { revertedEdits } from "./model.js";

function when(at) {
  const d = new Date(at);
  return Number.isNaN(d.getTime()) ? String(at) : d.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

// The applied repairs as one JSON file. The workbench keeps repairs in its own operator directory and never writes to
// the graph files a sample was made from, so this file is what a user takes back to their own pipeline.
function ExportRepairs() {
  const [done, setDone] = useState(null); // the count block of the last export
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const doc = await api.exportRepairs();
      const url = URL.createObjectURL(new Blob([`${JSON.stringify(doc, null, 1)}\n`], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = "hopmend-applied-repairs.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setDone(doc.count || {});
    } catch (e) {
      setDone(null);
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="hm-card" aria-label="Export applied repairs" data-testid="export-panel">
      <p className="hm-small">
        The workbench never writes to your graph files. An approved repair is kept only here. To use the repairs in your own pipeline, export them: the file
        lists every applied repair with its relation or merge, its evidence passage and the node ids of your graph, and flags the ones that were reverted.
      </p>
      <div className="hm-actions">
        <button type="button" className="hm-btn" onClick={run} disabled={busy} data-testid="export-repairs">
          {busy ? "Exporting…" : "Export applied repairs"}
        </button>
      </div>
      {done ? (
        <p className="hm-small hm-muted" role="status" data-testid="export-result" data-applied={done.applied} data-in-effect={done.in_effect} data-reverted={done.reverted}>
          Saved hopmend-applied-repairs.json: {done.applied} applied, {done.in_effect} in effect, {done.reverted} reverted
          {done.partly_reverted ? `, ${done.partly_reverted} partly reverted` : ""}.
        </p>
      ) : null}
      <ErrorBox error={error} testid="export-error" />
    </section>
  );
}

const STATE_NAME = { applied: "Applied", "partly reverted": "Partly reverted", reverted: "Reverted", revert: "Revert" };

function Paths({ ev }) {
  const qids = Object.keys(ev.paths_after || ev.paths_before || {});
  if (!qids.length) return <p className="hm-muted hm-small">No chain of the sample was affected.</p>;
  return qids.map((q) => <PathChange key={q} qid={q} before={(ev.paths_before || {})[q]} after={(ev.paths_after || {})[q]} />);
}

// What a repair did, in words, from the fields its proposal carries. Without the proposal only the kind of event is said.
function What({ proposal }) {
  if (!proposal) return <>Applied a repair</>;
  const done = KIND_DONE_TEXT[proposal.kind] || "Applied a repair";
  if (proposal.kind === "R2_ADD" && proposal.fact) {
    return (
      <>
        {done}: {proposal.fact.s_mention} <span className="hm-rel">{proposal.fact.rel}</span> {proposal.fact.o_mention}
      </>
    );
  }
  if (proposal.kind === "R1_MERGE" && proposal.merge) {
    const n = proposal.merge.mention_ids.length;
    return (
      <>
        {done}: {n} mention{n > 1 ? "s" : ""} moved to one node
      </>
    );
  }
  return <>{done}</>;
}

// One line per affected chain: its state before and after the event.
function ChainLines({ ev }) {
  const st = (p) => (p ? (p.connected ? "connected" : "broken") : "unknown");
  const qids = Object.keys(ev.paths_after || ev.paths_before || {});
  if (!qids.length) return <span>no chain of the sample affected</span>;
  return qids.map((q, i) => (
    <span key={q}>
      {i ? "; " : ""}chain <code>{q}</code>: {st((ev.paths_before || {})[q])}
      <span aria-hidden="true"> → </span>
      <span className="hm-sr"> becomes </span>
      {st((ev.paths_after || {})[q])}
    </span>
  ));
}

function RevertPanel({ ev, done, block, go, onChanged, onReloadState }) {
  const remaining = ev.edit_ids.filter((id) => !done.has(id));
  const [pick, setPick] = useState("all"); // "all" or one edit id
  const [preview, setPreview] = useState(null); // { data, key, editIds }
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  // { eventId, event, confirmed }: event is the server's record of the revert once the events were read again
  const [result, setResult] = useState(null);
  const ref = useRef(null);
  useEffect(() => {
    if (ref.current) ref.current.focus();
  }, [ev.event_id]);
  const uncertain = error && error.code === "RESULT_UNCERTAIN";

  // null = the whole event. Once part of it is reverted, the remaining edits are named one by one.
  const editIds = () => (pick === "all" ? (remaining.length === ev.edit_ids.length ? null : remaining) : [pick]);
  const choose = (v) => {
    setPick(v);
    setPreview(null);
    setError(null);
  };
  const doPreview = async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    const ids = editIds();
    try {
      setPreview({ data: await api.revertPreview(ev.event_id, ids), key: newIdempotencyKey(), editIds: ids });
    } catch (e) {
      setPreview(null);
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const confirm = async (eventId) => {
    const read = await onChanged();
    const made = read.ok ? (read.data.events || []).find((e) => e.event_id === eventId) : null;
    setResult({ eventId, event: made || null, confirmed: read.ok });
  };
  const doCommit = async () => {
    if (!preview || block) return;
    setBusy(true);
    setError(null);
    let res;
    try {
      res = await api.revertCommit(ev.event_id, preview.editIds, preview.data.preview_hash, preview.key);
    } catch (e) {
      setError(e);
      setBusy(false);
      onReloadState(); // the server state decides what is possible next (writes may now be disabled)
      return;
    }
    setResult({ eventId: res.event_id, event: null, confirmed: null });
    setPreview(null);
    await confirm(res.event_id);
    setBusy(false);
  };

  return (
    <section className="hm-revert" data-testid="revert-panel" aria-label="Revert this repair" tabIndex={-1} ref={ref}>
      {result ? (
        <div className="hm-result" role="status" data-testid="revert-result" data-confirmed={result.confirmed === null ? "pending" : result.confirmed ? "yes" : "no"}>
          <p>
            <b>Reverted.</b>
          </p>
          {result.confirmed === null ? <p className="hm-muted">Reading the events again…</p> : null}
          {result.confirmed === false ? (
            <p data-testid="unconfirmed">
              <b>Could not confirm the current state.</b> The follow-up read failed, so the list on this page may be older than the revert.{" "}
              <button type="button" className="hm-btn hm-btn-small" onClick={() => confirm(result.eventId)} data-testid="confirm-reload">
                Reload
              </button>
            </p>
          ) : null}
          {result.event ? (
            <>
              <p className="hm-small">Recorded by the server for this revert:</p>
              <Paths ev={result.event} />
              <p className="hm-actions">
                {Object.entries(result.event.paths_after || {}).map(([q, p]) => (
                  <Link key={q} className="hm-btn hm-btn-small" go={go} to={`/hopmend/chains/${encodeURIComponent(q)}`} data-testid={`open-chain-${q}`}>
                    Open {q} ({p.connected ? "connected" : "broken"})
                  </Link>
                ))}
              </p>
            </>
          ) : null}
        </div>
      ) : null}

      {remaining.length === 0 ? (
        <p className="hm-note" data-testid="fully-reverted">
          Every edit of this event is reverted. Applying the proposal again is not supported.
        </p>
      ) : (
        <>
          {/* an event with one edit has nothing to choose: the whole event stays selected and the step is not shown */}
          <fieldset className="hm-edits" hidden={ev.edit_ids.length === 1}>
            <legend>What to revert</legend>
            <label>
              <input type="radio" name="hm-pick" checked={pick === "all"} onChange={() => choose("all")} data-testid="pick-all" />{" "}
              {remaining.length === ev.edit_ids.length ? `The whole event (${ev.edit_ids.length} edit${ev.edit_ids.length > 1 ? "s" : ""})` : `All remaining edits (${remaining.length})`}
            </label>
            {ev.edit_ids.length > 1
              ? ev.edit_ids.map((id, i) => (
                  <label key={id} className={done.has(id) ? "hm-muted" : ""}>
                    <input type="radio" name="hm-pick" checked={pick === id} disabled={done.has(id)} onChange={() => choose(id)} data-testid={`pick-edit-${i}`} /> Only edit {i + 1}
                    {done.has(id) ? " (already reverted)" : ""}
                  </label>
                ))
              : null}
            {ev.edit_ids.length > 1 ? <p className="hm-muted hm-small">A single edit can be reverted only when it does not share changed rows with the other edits; the server decides and explains a refusal.</p> : null}
          </fieldset>

          {preview ? (
            <div data-testid="revert-preview">
              <h3>What the revert will change</h3>
              <p data-testid="revert-words">
                Undoes {preview.data.edit_ids.length} of the {ev.edit_ids.length} edit(s) that proposal <code>{ev.proposal_id}</code> applied
                {preview.data.changed_edge_ids.length ? `, changing ${preview.data.changed_edge_ids.length} edge(s)` : ", changing mention ownership only"}.
              </p>
              <Details summary="Technical details">
                <dl className="hm-kv">
                  <dt>Edits to undo</dt>
                  <dd>
                    {preview.data.edit_ids.length}{" "}
                    {preview.data.edit_ids.map((e) => (
                      <Hash key={e} value={e} n={8} />
                    ))}
                  </dd>
                  <dt>Changed edges</dt>
                  <dd>
                    {preview.data.changed_edge_ids.length === 0 ? "none (mention reassignment only)" : null}
                    {preview.data.changed_edge_ids.map((e) => (
                      <Hash key={e} value={e} />
                    ))}
                  </dd>
                  <dt>Graph state</dt>
                  <dd>
                    <Hash value={preview.data.state_hash_before} /> → <Hash value={preview.data.state_hash_after} />
                  </dd>
                  <dt>preview_hash</dt>
                  <dd>
                    <code className="hm-hash-full" data-testid="revert-preview-hash">
                      {preview.data.preview_hash}
                    </code>
                  </dd>
                </dl>
              </Details>
            </div>
          ) : null}

          {uncertain ? (
            <UncertainBox error={error} what="revert" go={go} onReload={onReloadState} />
          ) : (
            <ErrorBox
              error={error}
              testid="revert-error"
              onRetry={error && !["READ_ONLY", "WRITE_DISABLED", "RECOVERY_FAILED"].includes(error.code) ? () => onChanged().then(() => setError(null)) : null}
              retryLabel="Reload the events"
            />
          )}
          {block ? (
            <p className="hm-note" data-testid="write-block" data-code={block.code}>
              {block.text}
            </p>
          ) : null}
          {preview ? <p className="hm-small hm-muted hm-before-approve">Nothing is reverted until you press Revert.</p> : null}
          <div className="hm-actions">
            {preview ? (
              <>
                <button type="button" className="hm-btn hm-btn-danger" onClick={doCommit} disabled={busy || Boolean(block) || Boolean(uncertain)} data-testid="revert-commit">
                  {busy ? "Reverting…" : "Revert"}
                </button>
                <button
                  type="button"
                  className="hm-btn hm-btn-ghost"
                  onClick={() => {
                    setPreview(null);
                    setError(null);
                    focusSoon("[data-testid='revert-preview-btn']");
                  }}
                  disabled={busy}
                >
                  {uncertain ? "Close" : "Cancel"}
                </button>
              </>
            ) : (
              <button type="button" className="hm-btn hm-btn-primary" onClick={doPreview} disabled={busy || Boolean(uncertain)} data-testid="revert-preview-btn">
                {busy ? "Preparing…" : "Preview the revert"}
              </button>
            )}
          </div>
        </>
      )}
    </section>
  );
}

export default function EventsPage({ go, selected, appState, onChanged, registerEsc }) {
  const load = useLoad(() => api.events(), []);
  const { data, error, reload } = load;
  // what each proposal does (relation, merge), for the sentence of its event; the list still works without it
  const props = useLoad(() => api.proposals({}), []);
  const events = data?.events || [];
  const done = revertedEdits(events);
  const updating = useInStep([load], appState, onChanged, false);
  const picked = events.find((e) => e.event_id === selected && e.kind === "COMMIT") || null;
  const proposalOf = (id) => (props.data?.proposals || []).find((p) => p.proposal_id === id) || null;
  const commitOf = (id) => events.find((e) => e.event_id === id) || null;

  useEffect(
    () =>
      registerEsc(() => {
        if (selected) {
          const from = `[data-kbitem][data-event='${selected}']`;
          go("/hopmend/events");
          focusSoon(from);
          return true;
        }
        return false;
      }),
    [registerEsc, selected, go],
  );

  const refresh = async () => {
    const fresh = await reload();
    onChanged();
    return fresh;
  };
  const reloadState = () => {
    onChanged();
    reload();
  };

  return (
    <div className="hm-page hm-page-narrow" data-testid="events-page" data-revision={data ? data.revision : ""}>
      <h1>History</h1>
      <p className="hm-muted hm-lead">Every applied repair is recorded here and can be reverted on its own.</p>
      {updating ? (
        <p className="hm-muted hm-small" role="status" data-testid="updating">
          Updating to the latest server state…
        </p>
      ) : null}
      {error ? <ErrorBox error={error} onRetry={reload} /> : null}
      {!data && !error ? <Loading what="events" /> : null}
      {data ? <ExportRepairs /> : null}
      {data && events.length === 0 ? (
        <Empty>
          <p data-testid="events-empty">No repair has been applied yet.</p>
          <Link className="hm-btn" go={go} to="/hopmend">
            Go to the chains
          </Link>
        </Empty>
      ) : null}
      {selected && data && !picked ? (
        <p className="hm-note" data-testid="event-missing">
          That event is not an application on this server.
        </p>
      ) : null}
      <ol className="hm-events" data-testid="event-list">
        {events
          .slice()
          .reverse()
          .map((e) => {
            const rev = done[e.event_id] || new Set();
            const isCommit = e.kind === "COMMIT";
            const state = !isCommit ? "revert" : rev.size === 0 ? "applied" : rev.size >= e.edit_ids.length ? "reverted" : "partly reverted";
            const open = isCommit && selected === e.event_id;
            const undone = !isCommit && e.reverts_event_id ? commitOf(e.reverts_event_id) : null;
            const proposal = proposalOf(e.proposal_id);
            return (
              <li key={e.event_id}>
                <article className={`hm-card hm-event${open ? " on" : ""}${isCommit ? "" : " hm-event-static"}`} data-testid={isCommit ? undefined : `revert-event-${e.proposal_id}`}>
                  <div className="hm-event-head">
                    <h2>
                      {isCommit ? null : "Reverted: "}
                      <What proposal={proposal} />
                      {undone && e.edit_ids.length < undone.edit_ids.length ? ` (${e.edit_ids.length} of its ${undone.edit_ids.length} edits)` : ""}
                    </h2>
                    <span className={`hm-pill hm-ev-${state.replace(" ", "-")}`}>{STATE_NAME[state]}</span>
                  </div>
                  <p className="hm-muted hm-small hm-event-sub">
                    {when(e.at)} · <ChainLines ev={e} />
                  </p>
                  <div className="hm-event-foot">
                    <Details summary="Details">
                      <dl className="hm-kv">
                        <dt>Event</dt>
                        <dd>
                          <Hash value={e.event_id} label="event" />
                        </dd>
                        <dt>Proposal</dt>
                        <dd>
                          <code>{e.proposal_id}</code>
                        </dd>
                        <dt>Edits</dt>
                        <dd>
                          {e.edit_ids.length}{" "}
                          {e.edit_ids.map((id) => (
                            <Hash key={id} value={id} n={8} />
                          ))}
                        </dd>
                        {e.reverts_event_id ? (
                          <>
                            <dt>Undoes event</dt>
                            <dd>
                              <Hash value={e.reverts_event_id} label="undone event" />
                            </dd>
                          </>
                        ) : null}
                        {e.state_hash_before || e.state_hash_after ? (
                          <>
                            <dt>Graph state</dt>
                            <dd>
                              <Hash value={e.state_hash_before} /> → <Hash value={e.state_hash_after} />
                            </dd>
                          </>
                        ) : null}
                        {proposal && proposal.merge ? (
                          <>
                            <dt>Nodes</dt>
                            <dd>
                              <code>{proposal.merge.drop_node_id}</code> → <code>{proposal.merge.keep_node_id}</code>
                            </dd>
                          </>
                        ) : null}
                      </dl>
                      <Paths ev={e} />
                    </Details>
                    {isCommit ? (
                      <Link
                        go={go}
                        to={`/hopmend/events?event=${e.event_id}`}
                        className="hm-btn hm-btn-small"
                        data-kbitem=""
                        data-event={e.event_id}
                        data-testid={`event-${e.proposal_id}`}
                        data-state={state}
                        aria-expanded={open}
                        aria-current={open ? "true" : undefined}
                      >
                        {state === "reverted" ? "Show" : state === "applied" ? "Revert…" : "Revert the rest…"}
                      </Link>
                    ) : null}
                  </div>
                  {open ? <RevertPanel key={picked.event_id} ev={picked} done={done[picked.event_id] || new Set()} block={writeBlock(appState)} go={go} onChanged={refresh} onReloadState={reloadState} /> : null}
                </article>
              </li>
            );
          })}
      </ol>
    </div>
  );
}
