// pushState routing shared by the apps mounted from routes.js (moved out of loop/LoopApp.jsx unchanged, plus the
// cross-app case: each app is mounted once at page load, so a link into another app needs a full navigation).
import { createElement, useCallback, useEffect, useState } from "react";
import { appForPath } from "./routes.js";

export function useRoute() {
  const [path, setPath] = useState(window.location.pathname + window.location.search);
  useEffect(() => {
    const on = () => setPath(window.location.pathname + window.location.search);
    window.addEventListener("popstate", on);
    return () => window.removeEventListener("popstate", on);
  }, []);
  const go = useCallback((to) => {
    if (appForPath(to) !== appForPath(window.location.pathname)) {
      window.location.assign(to);
      return;
    }
    window.history.pushState({}, "", to);
    setPath(to);
    window.scrollTo(0, 0);
  }, []);
  return [path, go];
}

export function Link({ to, go, children, className }) {
  return createElement(
    "a",
    {
      href: to,
      className,
      onClick: (e) => {
        if (e.metaKey || e.ctrlKey) return;
        e.preventDefault();
        go(to);
      },
    },
    children,
  );
}
