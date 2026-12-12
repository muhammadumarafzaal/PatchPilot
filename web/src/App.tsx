import { useCallback, useEffect, useState } from "react";
import { ApiError, api, token } from "./api";
import { NewRunForm } from "./components/NewRunForm";
import { RunView } from "./components/RunView";
import { StatusPill } from "./components/StatusPill";
import { ago, isActive } from "./format";
import type { RunSummary } from "./types";

type Route = { page: "home" } | { page: "new" } | { page: "run"; id: string };

function parseHash(): Route {
  const h = window.location.hash.replace(/^#\/?/, "");
  if (h === "new") return { page: "new" };
  if (h.startsWith("runs/")) return { page: "run", id: decodeURIComponent(h.slice(5)) };
  return { page: "home" };
}

export function App() {
  const [route, setRoute] = useState<Route>(parseHash);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [version, setVersion] = useState("");
  const [needsToken, setNeedsToken] = useState(false);
  const [query, setQuery] = useState("");

  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const refresh = useCallback(async () => {
    try {
      setRuns(await api.runs());
      setNeedsToken(false);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setNeedsToken(true);
    }
  }, []);

  useEffect(() => {
    api.health().then((h) => setVersion(h.version)).catch(() => undefined);
    refresh();
    const t = window.setInterval(refresh, 5000);
    return () => window.clearInterval(t);
  }, [refresh]);

  const go = (hash: string) => (window.location.hash = hash);
  const filtered = runs.filter((r) => !query || `${r.title} ${r.repo} ${r.run_id}`.toLowerCase().includes(query.toLowerCase()));
  const waiting = runs.filter((r) => r.status === "awaiting_approval").length;
  const active = runs.filter((r) => isActive(r.status)).length;

  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="#/">
          <span className="logo" aria-hidden>
            <svg viewBox="0 0 32 32"><path d="M9 17l5 5 9-12" /></svg>
          </span>
          PatchPilot
          {version && <span className="version">v{version}</span>}
        </a>
        <div className="topbar-right">
          {active > 0 && <span className="chip live">{active} running</span>}
          {waiting > 0 && <span className="chip warn">{waiting} awaiting approval</span>}
          <button
            className="btn ghost small"
            onClick={() => {
              const t = window.prompt("API token (leave empty to clear)", token.get());
              if (t !== null) {
                token.set(t.trim());
                refresh();
              }
            }}
          >
            {token.get() ? "Token set" : "API token"}
          </button>
        </div>
      </header>
      <div className="layout">
        <aside className="sidebar">
          <button className="btn primary block" onClick={() => go("#/new")}>+ New run</button>
          <input className="search" placeholder="Filter runs" value={query} onChange={(e) => setQuery(e.target.value)} />
          {needsToken && <p className="error small">This server needs an API token.</p>}
          <nav className="runlist" aria-label="Runs">
            {filtered.length === 0 && <p className="empty">No runs yet.</p>}
            {filtered.map((r) => (
              <a key={r.run_id} href={`#/runs/${encodeURIComponent(r.run_id)}`} className={`runitem ${route.page === "run" && route.id === r.run_id ? "selected" : ""}`}>
                <div className="runitem-top">
                  <span className="runitem-title">{r.title ?? r.run_id}</span>
                </div>
                <div className="runitem-bottom">
                  <StatusPill status={r.status} />
                  <span className="muted small">{r.mode === "single" ? "single" : "planner"} · {ago(r.started_at)}</span>
                </div>
              </a>
            ))}
          </nav>
        </aside>
        <main className="main">
          {route.page === "new" && <NewRunForm onStarted={(id) => { refresh(); go(`#/runs/${encodeURIComponent(id)}`); }} onCancel={() => go("#/")} />}
          {route.page === "run" && <RunView key={route.id} runId={route.id} onChanged={refresh} />}
          {route.page === "home" && <Home runs={runs} onNew={() => go("#/new")} />}
        </main>
      </div>
    </div>
  );
}

function Home({ runs, onNew }: { runs: RunSummary[]; onNew: () => void }) {
  const finished = runs.filter((r) => ["approved", "pr_opened", "succeeded", "failed", "rejected", "error"].includes(r.status));
  const good = finished.filter((r) => ["approved", "pr_opened", "succeeded"].includes(r.status)).length;
  return (
    <div className="home">
      <section className="hero card">
        <h1>Fix issues with proof, not promises.</h1>
        <p>
          PatchPilot explores the code, writes a test that reproduces the bug, fixes it in an isolated sandbox with no network,
          runs your test suite, has a reviewer check the diff for test tampering and hardcoding, and only then asks you to approve a draft pull request.
        </p>
        <button className="btn primary" onClick={onNew}>Start a run</button>
      </section>
      <section className="tiles">
        <div className="tile"><span className="tile-value">{runs.length}</span><span className="tile-label">runs</span></div>
        <div className="tile"><span className="tile-value">{finished.length ? `${good}/${finished.length}` : "–"}</span><span className="tile-label">finished runs with a verified fix</span></div>
        <div className="tile"><span className="tile-value">{runs.filter((r) => r.status === "awaiting_approval").length}</span><span className="tile-label">awaiting approval</span></div>
      </section>
    </div>
  );
}
