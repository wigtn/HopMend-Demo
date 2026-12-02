import React, { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { CAUSE_TEXT, RESULT_CLASS_TEXT, writeBlock } from "./labels.js";
import { resultClass } from "./model.js";

// Guided tour for recording (?demo=1). The tour navigates, narrates and may open a preview. It never writes:
// at each approval it stops and waits until a person presses the real button on the screen. Opening the URL is
// not an approval. Which proposal it walks through, and what it says about the outcome, come from the server's
// preview (paths_before / paths_after), not from an assumption. On a sample that is not synthetic it picks no
// repair at all and only shows the reading screens.
const DWELL = 4600;
const ORDER = { full: 0, partial: 1, none: 2, unknown: 3 };

class Cancelled extends Error {}
// The write happened but its follow-up read failed: the tour stops and makes no claim about the present state.
class Unconfirmed extends Error {}

const PREVIEW_TEXT = {
  full: "the server expects this chain to go from broken to connected",
  partial: "the server expects one break fewer on the path; the chain stays broken",
  none: "the server expects no change in the connection of this chain",
  unknown: "the server does not report a path change for this chain",
};
// What the tour says about an application comes from the sealed preview that was approved (data-event-class on the result) and,
// for the present state of the chain, only from a read that succeeded after the commit (data-confirmed="yes", data-connected).
function appliedCaption(eventClass, connected) {
  const sealed = `Result of the approved preview: ${RESULT_CLASS_TEXT[eventClass] || RESULT_CLASS_TEXT.unknown}.`;
  const now = connected === "true" ? " The state read back from the server after the commit shows the chain connected."
    : connected === "false" ? " The state read back from the server after the commit shows the chain still broken."
    : "";
  return `Applied by the operator. ${sealed}${now}`;
}

function buildSteps(plan) {
  const steps = [
    {
      id: "list",
      caption: "S1 · Each card is a multi-hop question. A red gap marks where its chain is broken in the graph.",
      run: async (c) => {
        c.go("/hopmend");
        await c.wait("[data-testid='chain-list'] [data-kbitem]");
        const clear = document.querySelector("[data-testid='clear-filters']");
        if (clear) clear.click();
      },
      spot: "[data-testid='summary']",
    },
  ];
  if (plan.cause) {
    steps.push({
      id: "filter",
      caption: `Filter by cause. This chain is broken by "${CAUSE_TEXT[plan.cause] ? CAUSE_TEXT[plan.cause].short : plan.cause}"; the card names the cause next to its state.`,
      run: async (c) => {
        const chip = await c.wait(`[data-testid='filter-cause'] [data-value='${plan.cause}']`);
        if (chip.getAttribute("aria-pressed") !== "true") chip.click();
        await c.wait(`[data-testid='chain-card-${plan.qid}']`);
      },
      spot: `[data-testid='chain-card-${plan.qid}']`,
    });
  }
  steps.push({
    id: "open",
    caption: "S2 · The chain as a path, under a sentence that says where it is broken. The four ways of reading are recomputed by the server; readers it does not compute are named as such.",
    run: async (c) => {
      (await c.wait(`[data-testid='chain-card-${plan.qid}']`)).click();
      await c.wait(`[data-testid='chain-detail'][data-qid='${plan.qid}'] [data-testid='hop-path']`);
    },
    spot: "[data-testid='hop-path']",
  });
  if (plan.hopId) {
    steps.push({
      id: "hop",
      caption: "One hop of the chain: the state of its two ends, why it is broken, and the passage it was read from.",
      run: async (c) => {
        (await c.wait(`[data-testid='hop-${plan.hopId}']`)).click();
        await c.wait(`[data-testid='hop-panel'][data-hop='${plan.hopId}']`);
      },
      spot: "[data-testid='hop-panel']",
    });
  }
  if (plan.pid) {
    steps.push({
      id: "proposal",
      caption: "S3 · A proposed repair with its evidence sentence marked. It needs a person's approval: nothing is applied automatically.",
      run: async (c) => {
        await c.wait(`[data-testid='proposal-${plan.pid}'] [data-testid='evidence-mark']`);
      },
      spot: `[data-testid='proposal-${plan.pid}']`,
    });
  }
  if (!plan.write) return steps;
  steps.push({
    id: "preview",
    caption: `S4 · Preview: ${PREVIEW_TEXT[plan.cls]}. Nothing is applied yet.`,
    run: async (c) => {
      (await c.wait(`[data-testid='proposal-${plan.pid}'] [data-testid='preview-repair']`)).click();
      await c.wait("[data-testid='apply-panel']");
    },
    spot: "[data-testid='apply-panel']",
  });
  if (plan.blocked) return steps;
  steps.push(
    {
      id: "approve",
      human: "Approve and apply",
      caption: "The tour stops here. Applying a repair is the operator's decision.",
      spotFirst: "[data-testid='approve']",
      run: async (c) => {
        await c.waitForever("[data-testid='apply-result']"); // appears only after a person pressed the button
      },
      spot: "[data-testid='apply-result']",
    },
    {
      id: "applied",
      caption: "Applied by the operator. Reading the state back from the server…",
      run: async (c) => {
        const el = await c.wait("[data-testid='apply-result']:not([data-confirmed='pending'])");
        if (el.dataset.confirmed !== "yes") {
          throw new Unconfirmed("The repair was applied, but the chain state could not be read back from the server. The tour stops here and does not say what the chain looks like now. Reload the state on the screen, or leave the tour.");
        }
        await c.wait("[data-testid='chain-graph'][data-view='current']");
        c.say(appliedCaption(el.dataset.eventClass, el.dataset.connected));
      },
      spot: "[data-testid='chain-graph']",
    },
    {
      id: "events",
      caption: "S5 · Every applied repair is recorded in History, with the state of the chain before and after.",
      run: async (c) => {
        (await c.wait("[data-testid='apply-result'] a")).click();
        await c.wait("[data-testid='revert-panel']");
      },
      spot: "[data-testid='revert-panel']",
    },
    {
      id: "revert-preview",
      caption: "A revert is previewed first, like an application. Nothing is reverted yet.",
      run: async (c) => {
        (await c.wait("[data-testid='revert-preview-btn']")).click();
        await c.wait("[data-testid='revert-preview']");
      },
      spot: "[data-testid='revert-preview']",
    },
    {
      id: "revert",
      human: "Revert",
      caption: "The tour stops here again. Reverting is the operator's decision too.",
      spotFirst: "[data-testid='revert-commit']",
      run: async (c) => {
        await c.waitForever("[data-testid='revert-result']");
        const el = await c.wait("[data-testid='revert-result']:not([data-confirmed='pending'])");
        if (el.dataset.confirmed !== "yes") {
          throw new Unconfirmed("The revert was recorded, but the events could not be read back from the server. The tour stops here and does not say what the chain looks like now. Reload the state on the screen, or leave the tour.");
        }
      },
      spot: "[data-testid='revert-result']",
    },
    {
      id: "back",
      caption: "Reverted by the operator. The chain below was read from the server after the revert.",
      run: async (c) => {
        (await c.wait(`[data-testid='open-chain-${plan.qid}']`)).click();
        await c.wait(`[data-testid='chain-detail'][data-qid='${plan.qid}'] [data-testid='chain-graph'][data-view='current']`);
      },
      spot: "[data-testid='chain-graph']",
    },
  );
  return steps;
}

// Reads what the tour will show. Previews are requested only on a synthetic sample.
async function makePlan(appState) {
  const chains = (await api.chains({})).chains.filter((c) => c.status === "ok");
  const byId = Object.fromEntries(chains.map((c) => [c.qid, c]));
  const firstBroken = (c) => c.hops.find((h) => !h.fact)?.hop_id || c.hops[0]?.hop_id || null;
  if (!appState.synthetic) {
    const c = chains.find((x) => !x.connected) || chains[0];
    if (!c) return { empty: true };
    return { qid: c.qid, hopId: firstBroken(c), cause: c.primary, pid: null, write: false, viewOnly: true };
  }
  const open = (await api.proposals({})).proposals.filter((p) => p.status === "PROPOSED" && p.targets.length && byId[p.targets[0].qid]);
  if (!open.length) return { none: true };
  const rated = [];
  for (const p of open) {
    const qid = p.targets[0].qid;
    let cls = "unknown";
    try {
      const pv = await api.preview(p.proposal_id);
      cls = resultClass(pv.paths_before[qid], pv.paths_after[qid]);
    } catch {
      continue; // a proposal the server will not preview is not offered by the tour
    }
    rated.push({ p, qid, cls });
  }
  if (!rated.length) return { none: true };
  rated.sort((a, b) => ORDER[a.cls] - ORDER[b.cls] || (a.p.kind === "R2_ADD" ? 0 : 1) - (b.p.kind === "R2_ADD" ? 0 : 1));
  const best = rated[0];
  return { qid: best.qid, hopId: best.p.targets[0].hop_id, cause: byId[best.qid].primary, pid: best.p.proposal_id, cls: best.cls, write: true, blocked: Boolean(writeBlock(appState)) };
}

export default function DemoMode({ go, appState, reducedMotion, onExit }) {
  const [plan, setPlan] = useState(null);
  const [steps, setSteps] = useState([]);
  const [index, setIndex] = useState(0);
  const [phase, setPhase] = useState("loading"); // loading | running | waiting | shown | failed | done
  const [paused, setPaused] = useState(false);
  const [failure, setFailure] = useState("");
  const [unconfirmed, setUnconfirmed] = useState(false);
  const [said, setSaid] = useState({ index: -1, text: "" });
  const bar = useRef(null);
  const opener = useRef(null);
  const step = steps[index];

  useEffect(() => {
    opener.current = document.activeElement;
    if (bar.current) bar.current.focus();
    let alive = true;
    makePlan(appState).then(
      (p) => {
        if (!alive) return;
        if (p.none || p.empty) {
          setPhase("failed");
          setFailure(p.empty ? "This sample has no chain to show." : "No unapplied proposal is left on this server. Restart it with a new --operator-out directory to run the tour.");
          return;
        }
        setPlan(p);
        setSteps(buildSteps(p));
        setPhase("running");
      },
      (e) => {
        if (!alive) return;
        setPhase("failed");
        setFailure(`The tour could not start: ${e.message}`);
      },
    );
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const spot = (sel) => {
    document.querySelectorAll(".hm-spot").forEach((x) => x.classList.remove("hm-spot"));
    const el = sel ? document.querySelector(sel) : null;
    if (el) {
      el.classList.add("hm-spot");
      el.scrollIntoView({ block: "center", behavior: reducedMotion ? "auto" : "smooth" });
    }
  };

  // run the current step
  useEffect(() => {
    if (!plan || !step || (phase !== "running" && phase !== "waiting")) return undefined;
    let alive = true;
    const guard = () => {
      if (!alive) throw new Cancelled();
    };
    const poll = (sel, ms) =>
      new Promise((res, rej) => {
        const t0 = Date.now();
        const tick = () => {
          if (!alive) return rej(new Cancelled());
          const el = document.querySelector(sel);
          if (el) return res(el);
          if (ms && Date.now() - t0 > ms) return rej(new Error(`nothing matched ${sel}`));
          return setTimeout(tick, 80);
        };
        tick();
      });
    const ctx = { go, say: (text) => setSaid({ index, text }), wait: (sel, ms = 10000) => poll(sel, ms), waitForever: (sel) => poll(sel, 0) };
    (async () => {
      try {
        if (step.human) {
          // an approval: point at the real button and wait for a person. Nothing is clicked from here.
          await ctx.wait(step.spotFirst);
          guard();
          spot(step.spotFirst);
          setPhase("waiting");
        }
        await step.run(ctx);
        guard();
        spot(step.spot);
        setPhase(index >= steps.length - 1 ? "done" : "shown");
      } catch (e) {
        if (e instanceof Cancelled) return;
        if (e instanceof Unconfirmed) {
          setUnconfirmed(true);
          setFailure(e.message);
          setPhase("failed");
          return;
        }
        setFailure(`The tour stopped at this step: ${e.message}`);
        setPhase("failed");
      }
    })();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plan, index, phase === "running" || phase === "waiting"]);

  const next = () => {
    if (phase !== "shown") return; // a waiting step cannot be skipped past: only the real button ends it
    setIndex((i) => i + 1);
    setPhase("running");
  };
  const exit = () => {
    document.querySelectorAll(".hm-spot").forEach((x) => x.classList.remove("hm-spot"));
    const back = opener.current;
    onExit();
    requestAnimationFrame(() => {
      const el = back && document.contains(back) && back !== document.body ? back : document.querySelector("#hm-main");
      if (el && typeof el.focus === "function") el.focus();
    });
  };

  useEffect(() => {
    if (phase !== "shown" || paused) return undefined;
    const id = setTimeout(next, DWELL);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, paused, index]);

  useEffect(() => {
    const on = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = (e.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea") return;
      if (e.key === "Escape") {
        e.preventDefault();
        exit();
      } else if (e.key === "p") {
        e.preventDefault();
        setPaused((v) => !v);
      } else if (e.key === "n" || e.key === "ArrowRight") {
        e.preventDefault();
        next();
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase]);

  useEffect(() => () => document.querySelectorAll(".hm-spot").forEach((x) => x.classList.remove("hm-spot")), []);

  let caption = step ? (said.index === index && said.text ? said.text : step.caption) : "";
  if (phase === "loading") caption = "Preparing the tour…";
  if (phase === "failed") caption = failure;
  const last = phase === "done";
  let ending = "";
  if (last && plan) {
    if (plan.viewOnly) ending = " This is not a synthetic sample, so the tour does not pick a repair to apply. Choose a proposal yourself if you want to apply one.";
    else if (plan.blocked) ending = " The server cannot write right now, so the tour ends at the preview.";
    else ending = " End of the tour.";
  }
  const banner = appState.synthetic ? "Synthetic sample: the chains, graph and candidates here are invented and are not paper results." : appState.source === "user-sample" ? "Your own data: the cause scorer was not checked on it, and nothing here is a paper result." : appState.sample ? "MuSiQue development sample: real data, development questions only" : null;
  return (
    <section
      className="hm-tour"
      ref={bar}
      tabIndex={-1}
      role="dialog"
      aria-modal="false"
      aria-label="Guided tour"
      data-hm-modal=""
      data-testid="tour"
      data-step={step ? step.id : ""}
      data-phase={phase}
      data-paused={String(paused)}
      data-proposal={plan && plan.pid ? plan.pid : ""}
      data-class={plan && plan.cls ? plan.cls : ""}
    >
      <p className="hm-tour-meta">
        <span>
          Guided tour{steps.length ? ` · step ${Math.min(index + 1, steps.length)} of ${steps.length}` : ""}
        </span>
        {banner ? (
          <span className="hm-tour-banner" data-testid="tour-banner">
            {banner}
          </span>
        ) : null}
      </p>
      <p className="hm-tour-caption" aria-live="polite" data-testid="tour-caption">
        {caption}
        {ending}
      </p>
      {phase === "waiting" && step ? (
        <p className="hm-tour-wait" role="status" data-testid="tour-wait">
          Waiting for a person to press “{step.human}” on the screen. The tour does not press it and does not continue without it.
        </p>
      ) : null}
      {plan && plan.cls && !last && phase !== "failed" ? (
        <p className="hm-tour-note" data-testid="tour-class">
          Proposal <code>{plan.pid}</code>, chosen from the server's previews: {RESULT_CLASS_TEXT[plan.cls]}.
        </p>
      ) : null}
      <ol className="hm-tour-dots" aria-hidden="true">
        {steps.map((s, i) => (
          <li key={s.id} className={i < index ? "done" : i === index ? "on" : ""} />
        ))}
      </ol>
      <div className="hm-tour-actions">
        <button type="button" className="hm-btn hm-btn-small" onClick={() => setPaused((v) => !v)} disabled={last || phase === "failed" || phase === "waiting"} aria-pressed={paused} data-testid="tour-pause">
          {paused ? "Play" : "Pause"} <kbd>p</kbd>
        </button>
        <button type="button" className="hm-btn hm-btn-small" onClick={next} disabled={phase !== "shown"} data-testid="tour-next">
          Next <kbd>n</kbd>
        </button>
        {phase === "failed" && unconfirmed ? (
          <button type="button" className="hm-btn hm-btn-small" onClick={() => document.querySelector("[data-testid='confirm-reload']")?.click()} data-testid="tour-reload">
            Reload the state
          </button>
        ) : null}
        <button type="button" className="hm-btn hm-btn-small hm-btn-ghost" onClick={exit} data-testid="tour-exit">
          {last || phase === "failed" ? "Close" : "Leave the tour"} <kbd>Esc</kbd>
        </button>
      </div>
      <p className="hm-tour-note">The tour only navigates and opens previews. It never applies or reverts anything by itself.</p>
    </section>
  );
}
