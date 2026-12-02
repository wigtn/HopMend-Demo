import React, { useCallback, useEffect, useRef, useState } from "react";
import { useRoute } from "../router.js";
import { api, useLoad } from "./api.js";
import { CodesContext, ErrorBox, HmLink as Link, Loading, useCodesSwitch, usePrefersReducedMotion } from "./bits.jsx";
import { scopeNotice } from "./labels.js";
import AboutPage from "./AboutPage.jsx";
import ChainDetail from "./ChainDetail.jsx";
import ChainsList, { NO_FILTERS } from "./ChainsList.jsx";
import DemoMode from "./DemoMode.jsx";
import DiagnosePage from "./DiagnosePage.jsx";
import EventsPage from "./EventsPage.jsx";
import { writeBlock } from "./labels.js";
import "./hopmend.css";

const THEMES = ["system", "light", "dark"];
const THEME_KEY = "hopmend-theme";

function useTheme() {
  const [choice, setChoice] = useState(() => {
    try {
      const v = window.localStorage.getItem(THEME_KEY);
      return THEMES.includes(v) ? v : "system";
    } catch {
      return "system";
    }
  });
  const [systemDark, setSystemDark] = useState(() => window.matchMedia("(prefers-color-scheme: dark)").matches);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const on = () => setSystemDark(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  const set = (v) => {
    setChoice(v);
    try {
      window.localStorage.setItem(THEME_KEY, v);
    } catch {
      // the choice then lasts for this page only
    }
  };
  return [choice, choice === "system" ? (systemDark ? "dark" : "light") : choice, set];
}

const THEME_ICON = {
  // half-filled disc: follow the system
  system: <path d="M8 1.5a6.5 6.5 0 1 0 0 13a6.5 6.5 0 0 0 0-13Zm0 1.6v9.8a4.9 4.9 0 0 0 0-9.8Z" fill="currentColor" fillRule="evenodd" />,
  light: (
    <>
      <circle cx="8" cy="8" r="3.1" fill="currentColor" />
      <path d="M8 1v2M8 13v2M1 8h2M13 8h2M3.05 3.05l1.4 1.4M11.55 11.55l1.4 1.4M3.05 12.95l1.4-1.4M11.55 4.45l1.4-1.4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </>
  ),
  dark: <path d="M13.4 10.2A6 6 0 0 1 5.8 2.6a.5.5 0 0 0-.66-.6a6.6 6.6 0 1 0 8.86 8.86a.5.5 0 0 0-.6-.66Z" fill="currentColor" />,
};

// /hopmend, /hopmend/chains/<qid>, /hopmend/diagnose, /hopmend/events?event=<id>, /hopmend/about
function parse(path) {
  const [pathname, query = ""] = String(path).split("?");
  const parts = pathname.split("/").filter(Boolean).slice(1);
  const params = new URLSearchParams(query);
  if (parts[0] === "chains" && parts[1]) return { page: "chain", qid: decodeURIComponent(parts[1]), params };
  if (parts[0] === "diagnose") return { page: "diagnose", params };
  if (parts[0] === "events") return { page: "events", event: params.get("event"), params };
  if (parts[0] === "about" && !parts[1]) return { page: "about", params };
  if (parts.length === 0 || (parts[0] === "chains" && !parts[1])) return { page: "list", params };
  return { page: "unknown", params };
}

function Banner({ state, error, lost, block }) {
  let text = null;
  if (error) text = "The data source could not be read: do not treat figures here as paper results.";
  else if (state && state.synthetic) text = "Synthetic sample: the chains, graph and candidates here are invented and are not paper results.";
  else if (state && state.source === "user-sample") text = "Your own data: the cause scorer was not checked on it, and nothing here is a paper result.";
  else if (state && state.sample) text = "MuSiQue development sample: real data, development questions only";
  const scope = scopeNotice(state);
  const failed = Boolean(state && state.health && state.health.last_write_recovery_failed);
  if (!text && !lost && !block && !failed && !scope) return null;
  return (
    <div className="hm-banner" role="note" data-testid="banner">
      {text ? (
        <p data-testid="sample-banner">
          <b aria-hidden="true">!</b> {text}
        </p>
      ) : null}
      {scope ? (
        <p className={scope.kind === "unknown" ? "hm-banner-alert" : ""} data-testid="scope-banner" data-kind={scope.kind}>
          {scope.text}
        </p>
      ) : null}
      {lost ? <p data-testid="lost-banner">The server is not answering: this screen shows the last data it received.</p> : null}
      {block && block.code !== "UNKNOWN" ? (
        <p className={block.code === "WRITE_DISABLED" ? "hm-banner-alert" : ""} data-testid="write-banner" data-code={block.code}>
          {block.text}
        </p>
      ) : null}
      {failed ? (
        <p className="hm-banner-alert" data-testid="recovery-banner">
          The last write could not be recovered cleanly. Check the events against the operator output directory before relying on this state.
        </p>
      ) : null}
    </div>
  );
}

export default function HopmendApp() {
  const [path, go] = useRoute();
  const route = parse(path);
  const [choice, theme, setTheme] = useTheme();
  const [codes, setCodes] = useCodesSwitch();
  const reducedMotion = usePrefersReducedMotion();
  const state = useLoad(() => api.state(), []);
  const [filters, setFilters] = useState(NO_FILTERS);
  const [lastOpened, setLastOpened] = useState(null);
  const [demo, setDemo] = useState(() => new URLSearchParams(window.location.search).get("demo") === "1");
  const snapshots = useRef({}); // per chain: the last two server snapshots seen, for the previous / current slider
  const esc = useRef(null);
  const registerEsc = useCallback((fn) => {
    esc.current = fn;
    return () => {
      if (esc.current === fn) esc.current = null;
    };
  }, []);

  useEffect(() => {
    document.title = "HopMend · operator screens";
  }, []);
  // Stale data: ask the server for its state every few seconds and when the tab comes back. Screens refetch when
  // (revision, state hash) is not the pair their data came from; a different run reloads the whole page.
  const reloadState = state.reload;
  useEffect(() => {
    const check = () => {
      if (document.visibilityState === "visible") reloadState();
    };
    const id = setInterval(check, 4000);
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      clearInterval(id);
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [reloadState]);
  const runId = state.data ? state.data.run_id : null;
  const firstRun = useRef(null);
  useEffect(() => {
    if (!runId) return;
    if (firstRun.current && firstRun.current !== runId) window.location.reload(); // another sample was loaded
    firstRun.current = runId;
  }, [runId]);
  useEffect(() => {
    if (route.page === "chain") setLastOpened(route.qid);
  }, [route.page, route.qid]);

  // j / k walk the items of the current page, Esc closes the innermost open thing or goes back to the list
  useEffect(() => {
    const on = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented) return;
      const tag = (e.target.tagName || "").toLowerCase();
      const typing = tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable;
      if (e.key === "Escape") {
        if (document.querySelector("[data-hm-modal]")) return; // an open overlay owns Esc
        const handled = esc.current ? esc.current() : false;
        if (!handled && route.page !== "list") go("/hopmend");
        e.preventDefault();
        return;
      }
      if (typing || (e.key !== "j" && e.key !== "k")) return;
      const items = Array.from(document.querySelectorAll("[data-kbitem]"));
      if (!items.length) return;
      const at = items.indexOf(document.activeElement);
      const next = at < 0 ? (e.key === "j" ? 0 : items.length - 1) : Math.min(items.length - 1, Math.max(0, at + (e.key === "j" ? 1 : -1)));
      items[next].focus();
      items[next].scrollIntoView({ block: "nearest" });
      e.preventDefault();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [go, route.page]);

  // the height of the sticky top (bar and banner lines), for what sticks below it
  const shell = useRef(null);
  const app = useRef(null);
  useEffect(() => {
    if (!shell.current || !app.current || typeof ResizeObserver === "undefined") return undefined;
    const set = () => app.current && shell.current && app.current.style.setProperty("--hm-shell-h", `${Math.round(shell.current.getBoundingClientRect().height)}px`);
    const ro = new ResizeObserver(set);
    ro.observe(shell.current);
    set();
    return () => ro.disconnect();
  }, []);

  const st = state.data;
  const nApplied = st ? st.applied_events.length : 0;
  let page;
  if (state.error && !st) page = <div className="hm-page"><ErrorBox error={state.error} onRetry={state.reload} testid="state-error" /></div>;
  else if (!st) page = <div className="hm-page"><Loading what="the sample" /></div>;
  else if (route.page === "list") page = <ChainsList go={go} filters={filters} setFilters={setFilters} lastOpened={lastOpened} registerEsc={registerEsc} appState={st} onChanged={state.reload} />;
  else if (route.page === "chain")
    page = <ChainDetail key={route.qid} qid={route.qid} go={go} appState={st} onChanged={state.reload} registerEsc={registerEsc} theme={theme} reducedMotion={reducedMotion} snapshots={snapshots} />;
  else if (route.page === "diagnose") page = <DiagnosePage />;
  else if (route.page === "about") page = <AboutPage appState={st} />;
  else if (route.page === "events") page = <EventsPage go={go} selected={route.event} appState={st} onChanged={state.reload} registerEsc={registerEsc} />;
  else
    page = (
      <div className="hm-page">
        <div className="hm-empty" role="status">
          <p>There is no HopMend screen at this address.</p>
          <Link className="hm-btn" go={go} to="/hopmend">
            Go to the chains
          </Link>
        </div>
      </div>
    );

  const nav = (to, label, on, current, testid) => (
    <Link go={go} to={to} className={on ? "on" : ""} aria-current={current ? "page" : undefined} data-testid={testid}>
      {label}
    </Link>
  );
  return (
    <CodesContext.Provider value={codes}>
      <div className={`hm-app${demo ? " hm-demo" : ""}`} data-theme={theme} data-motion={reducedMotion ? "reduced" : "full"} data-codes={codes ? "on" : "off"} data-testid="hopmend-app" ref={app}>
        <a className="hm-skip" href="#hm-main">
          Skip to content
        </a>
        <div className="hm-shell" ref={shell}>
          <header className="hm-top">
            <div className="hm-brand">
              <span className="hm-logo" aria-hidden="true" />
              HopMend
            </div>
            <nav aria-label="HopMend">
              {nav("/hopmend", "Chains", route.page === "list" || route.page === "chain", route.page === "list", "nav-chains")}
              {nav("/hopmend/diagnose", "Candidates", route.page === "diagnose", route.page === "diagnose", "nav-diagnose")}
              {nav("/hopmend/events", `History${nApplied ? ` (${nApplied})` : ""}`, route.page === "events", route.page === "events", "nav-events")}
              {nav("/hopmend/about", "About", route.page === "about", route.page === "about", "nav-about")}
            </nav>
            <div className="hm-top-right">
              {st && route.page !== "about" ? (
                <span className="hm-sr" data-testid="state-stamp" data-revision={st.revision}>
                  revision {st.revision}, graph state {String(st.current_state_hash).slice(0, 8)}
                </span>
              ) : null}
              <button type="button" className="hm-btn hm-btn-ghost hm-btn-small hm-toggle" aria-pressed={codes} onClick={() => setCodes(!codes)} data-testid="codes-toggle" title="Show the internal code next to each name">
                Codes
              </button>
              <button
                type="button"
                className="hm-btn hm-btn-ghost hm-btn-small hm-icon-btn"
                onClick={() => setTheme(THEMES[(THEMES.indexOf(choice) + 1) % THEMES.length])}
                data-testid="theme-toggle"
                data-choice={choice}
                aria-label={`Theme: ${choice}. Activate to change.`}
                title={`Theme: ${choice}`}
              >
                <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
                  {THEME_ICON[choice]}
                </svg>
              </button>
            </div>
          </header>
          <Banner state={st} error={st ? null : state.error} lost={Boolean(st && state.error)} block={st ? writeBlock(st) : null} />
        </div>
        <main id="hm-main" tabIndex={-1}>
          {page}
        </main>
        {demo && st ? <DemoMode go={go} appState={st} reducedMotion={reducedMotion} onExit={() => setDemo(false)} /> : null}
      </div>
    </CodesContext.Provider>
  );
}
