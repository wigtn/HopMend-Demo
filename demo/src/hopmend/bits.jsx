import React, { createContext, useContext, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { GLOSS, REACH_MODES, REACH_NAME, REACH_PHRASE, REACH_TEXT, errorGuide, reachSentence, short, termText } from "./labels.js";

// Whether the internal codes are shown next to the display names (the Codes switch in the top bar).
export const CodesContext = createContext(false);
export const useCodes = () => useContext(CodesContext);

const CODES_KEY = "hopmend-codes";
// The Codes switch: off by default, remembered in this browser.
export function useCodesSwitch() {
  const [on, setOn] = useState(() => {
    try {
      return window.localStorage.getItem(CODES_KEY) === "1";
    } catch {
      return false;
    }
  });
  const set = (v) => {
    setOn(v);
    try {
      window.localStorage.setItem(CODES_KEY, v ? "1" : "0");
    } catch {
      // the choice then lasts for this page only
    }
  };
  return [on, set];
}

const INTRO_KEY = "hopmend-intro";
// Whether the introduction box on Chains is shown: on until it is dismissed, remembered in this browser.
export function useIntroSwitch() {
  const [shown, setShown] = useState(() => {
    try {
      return window.localStorage.getItem(INTRO_KEY) !== "dismissed";
    } catch {
      return true;
    }
  });
  const set = (v) => {
    setShown(v);
    try {
      if (v) window.localStorage.removeItem(INTRO_KEY);
      else window.localStorage.setItem(INTRO_KEY, "dismissed");
    } catch {
      // the choice then lasts for this page only
    }
  };
  return [shown, set];
}

// A working word with its plain-words meaning. The word gets a dotted underline; pointing at it or moving the keyboard
// focus to it opens the meaning in a small box. Esc closes the box and nothing else: the key does not reach the page.
// The box is drawn outside the word (under .hm-app), so the text of the element the word sits in stays the same.
export function Gloss({ term, children }) {
  const text = GLOSS[term];
  const id = useId();
  const word = useRef(null);
  const tip = useRef(null);
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(null);

  // while the box is open: Esc closes it before any other handler sees the key, and the box follows the word
  // (below it, kept inside the window; above it when there is no room below)
  useLayoutEffect(() => {
    if (!open) {
      setAt(null);
      return undefined;
    }
    const place = () => {
      if (!word.current || !tip.current) return;
      const w = word.current.getBoundingClientRect();
      const t = tip.current.getBoundingClientRect();
      const left = Math.max(8, Math.min(w.left, window.innerWidth - t.width - 8));
      const below = w.bottom + 6;
      setAt({ left, top: below + t.height > window.innerHeight - 8 ? Math.max(8, w.top - t.height - 6) : below });
    };
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopImmediatePropagation();
      setOpen(false);
    };
    place();
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open]);

  if (!text) return children || term;
  const host = open && word.current ? word.current.closest(".hm-app") : null;
  return (
    <>
      <span
        className="hm-gloss"
        tabIndex={0}
        ref={word}
        aria-describedby={open ? id : undefined}
        data-testid="gloss"
        data-term={term}
        data-open={String(open)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onClick={() => setOpen(true)}
      >
        {children || term}
      </span>
      {host
        ? createPortal(
            <span className="hm-gloss-tip" role="tooltip" id={id} ref={tip} data-testid="gloss-tip" style={at ? { left: at.left, top: at.top } : { left: 0, top: 0, visibility: "hidden" }}>
              {text}
            </span>,
            host,
          )
        : null}
    </>
  );
}

// One contract code drawn as its display name. The long text is the tooltip; with the Codes switch on, the code follows
// the name. A code that has no display name is shown as the code itself. quiet: no tooltip (the name sits inside a Gloss).
export function Term({ kind, code, lower, className, quiet }) {
  const codes = useCodes();
  const t = termText(kind, code);
  const name = lower && t.known ? t.name.charAt(0).toLowerCase() + t.name.slice(1) : t.name;
  const attrs = kind === "cause" ? { "data-cause": code } : {};
  return (
    <span className={`hm-term${className ? ` ${className}` : ""}`} title={quiet ? undefined : t.long || undefined} data-kind={kind} data-code={code} {...attrs}>
      {t.known ? name : <code className="hm-code">{name}</code>}
      {codes && t.known ? <code className="hm-code"> {code}</code> : null}
    </span>
  );
}

// A folded section. Its content stays in the document while it is closed.
export function Details({ summary, testid, id, open, className, children }) {
  return (
    <details className={`hm-details${className ? ` ${className}` : ""}`} data-testid={testid} id={id} open={open || undefined}>
      <summary>{summary}</summary>
      <div className="hm-details-body">{children}</div>
    </details>
  );
}

// The four rule-based ways of reading. compact: one sentence for a chain card (visually hidden on a connected chain,
// which needs no such line); otherwise a four-row table.
export function ReachTable({ reach, basis, compact, connected }) {
  const codes = useCodes();
  if (compact) {
    const on = REACH_MODES.filter((m) => reach && reach[m]);
    const text = connected ? `Answerable by: ${on.map((m) => REACH_PHRASE[m]).join(", ") || "none of the four ways of reading checked here"}` : reachSentence({ reach });
    return (
      <span className={connected ? "hm-sr" : "hm-reach-line"} data-testid="reach" data-basis={basis}>
        {text}
      </span>
    );
  }
  return (
    <table className="hm-reach-table" data-testid="reach" data-basis={basis}>
      <caption className="hm-sr">Ways of reading and whether each gets through this chain</caption>
      <tbody>
        {REACH_MODES.map((m) => {
          const on = Boolean(reach && reach[m]);
          return (
            <tr key={m} data-mode={m} data-on={String(on)}>
              <th scope="row">
                {REACH_NAME[m]}
                {codes ? <code className="hm-code"> {m}</code> : null}
              </th>
              <td className={on ? "hm-yes" : "hm-no"}>
                <span aria-hidden="true">{on ? "✓" : "✕"}</span> {on ? "Yes" : "No"}
              </td>
              <td className="hm-muted">{REACH_TEXT[m]}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function StatePill({ state }) {
  const text = { connected: "connected", broken: "broken", excluded: "excluded" }[state] || state;
  return (
    <span className={`hm-pill hm-state-${state}`} data-testid="chain-state" data-state={state}>
      {text}
    </span>
  );
}

export function Hash({ value, n = 12, label }) {
  if (!value) return <span className="hm-muted">none</span>;
  return (
    <code className="hm-hash" title={value} aria-label={label ? `${label} ${value}` : value}>
      {short(value, n)}
    </code>
  );
}

export function Loading({ what }) {
  return (
    <div className="hm-loading" role="status" aria-live="polite">
      <span className="hm-spinner" aria-hidden="true" />
      Loading {what}…
    </div>
  );
}

export function Empty({ children }) {
  return (
    <div className="hm-empty" role="status">
      {children}
    </div>
  );
}

// Server refusals and failures: the code, what the server said, and what to do next.
export function ErrorBox({ error, onRetry, retryLabel = "Retry", children, testid = "error" }) {
  if (!error) return null;
  return (
    <div className="hm-error" role="alert" data-testid={testid} data-code={error.code || ""}>
      <p className="hm-error-head">
        <b>{error.code || "ERROR"}</b>
        {error.status ? <span className="hm-muted"> (HTTP {error.status})</span> : null}
      </p>
      <p>{errorGuide(error)}</p>
      {error.message ? <p className="hm-muted hm-small">Server message: {error.message}</p> : null}
      <div className="hm-actions">
        {onRetry ? (
          <button type="button" className="hm-btn" onClick={onRetry}>
            {retryLabel}
          </button>
        ) : null}
        {children}
      </div>
    </div>
  );
}

export function usePrefersReducedMotion() {
  const query = "(prefers-reduced-motion: reduce)";
  const [reduced, setReduced] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setReduced(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return reduced;
}

// Animate a number toward a target. Under reduced motion the value jumps.
export function useTween(initial, reducedMotion) {
  const [value, setValue] = useState(initial);
  const raf = useRef(0);
  const cur = useRef(initial);
  cur.current = value;
  const stop = () => cancelAnimationFrame(raf.current);
  useEffect(() => stop, []);
  const to = (target, ms = 900) => {
    stop();
    if (reducedMotion || ms <= 0) {
      setValue(target);
      return;
    }
    const from = cur.current;
    const t0 = performance.now();
    const tick = (now) => {
      const p = Math.min(1, (now - t0) / ms);
      const eased = p < 0.5 ? 2 * p * p : 1 - (-2 * p + 2) ** 2 / 2;
      setValue(p >= 1 ? target : from + (target - from) * eased);
      if (p < 1) raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
  };
  const set = (v) => {
    stop();
    setValue(v);
  };
  return [value, to, set];
}

// In-app link (same click rule as router.js Link) that also passes data-* and aria-* attributes through.
export function HmLink({ to, go, children, ...rest }) {
  return (
    <a
      href={to}
      {...rest}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
        e.preventDefault();
        go(to);
      }}
    >
      {children}
    </a>
  );
}

// RESULT_UNCERTAIN is not an ordinary refusal: the write may be on disk. No retry and no new preview are offered.
export function UncertainBox({ error, what, go, onReload }) {
  if (!error) return null;
  return (
    <div className="hm-error hm-uncertain" role="alert" data-testid="uncertain" data-code={error.code}>
      <p className="hm-error-head">
        <b>{error.code}</b>
        {error.status ? <span className="hm-muted"> (HTTP {error.status})</span> : null}
      </p>
      <p>
        <b>The result of this {what} is not known.</b> The server could not confirm that the write finished, so the event may already be on disk. Do not repeat the action.
      </p>
      <p>Reload the state and check the events, then restart the service.</p>
      {error.message ? <p className="hm-muted hm-small">Server message: {error.message}</p> : null}
      <div className="hm-actions">
        <button type="button" className="hm-btn" onClick={onReload} data-testid="uncertain-reload">
          Reload the state
        </button>
        <HmLink className="hm-btn hm-btn-ghost" go={go} to="/hopmend/events" data-testid="uncertain-events">
          Check the events
        </HmLink>
      </div>
    </div>
  );
}

// Put the keyboard focus back on the control a panel was opened from, once the panel is gone.
export function focusSoon(selector) {
  requestAnimationFrame(() => {
    const el = document.querySelector(selector);
    if (el && typeof el.focus === "function") el.focus();
  });
}
