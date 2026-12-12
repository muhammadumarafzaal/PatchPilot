import { useCallback, useEffect, useRef, useState } from "react";
import { api, followEvents } from "../api";
import { compact, duration, isActive } from "../format";
import type { RunDetail, RunEvent } from "../types";
import { ActivityLog } from "./ActivityLog";
import { ApprovalPanel } from "./ApprovalPanel";
import { DiffView } from "./DiffView";
import { Pipeline } from "./Pipeline";
import { StatusPill } from "./StatusPill";

const REFRESH_ON = new Set(["node_finished", "verify", "reproduce", "review", "awaiting_approval", "approval", "run_finished", "pr_opened", "run_resumed", "sandbox_ready"]);

export function RunView({ runId, onChanged }: { runId: string; onChanged: () => void }) {
  const [run, setRun] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<"diff" | "report">("diff");
  const pending = useRef<number | undefined>(undefined);

  const load = useCallback(async () => {
    try {
      setRun(await api.run(runId));
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [runId]);

  useEffect(() => {
    setRun(null);
    setEvents([]);
    load();
    const seen = new Set<number>();
    const stop = followEvents(runId, (batch) => {
      const fresh = batch.filter((e) => !seen.has(e.seq));
      fresh.forEach((e) => seen.add(e.seq));
      if (!fresh.length) return;
      setEvents((prev) => [...prev, ...fresh]);
      if (fresh.some((e) => REFRESH_ON.has(e.type) || e.type === "llm_call")) {
        window.clearTimeout(pending.current);
        pending.current = window.setTimeout(() => {
          load();
          onChanged();
        }, 400);
      }
    });
    return () => {
      stop();
      window.clearTimeout(pending.current);
    };
  }, [runId, load, onChanged]);

  useEffect(() => {
    if (!run || !(isActive(run.status) || run.status === "awaiting_approval")) return;
    const t = window.setInterval(load, 5000); // status changes that emit no event (e.g. worker exit)
    return () => window.clearInterval(t);
  }, [run, load]);

  if (error && !run) return <div className="card"><p className="error">{error}</p></div>;
  if (!run) return <div className="card skeleton" aria-busy />;

  const b = run.budget;
  const v = run.verification;
  return (
    <div className="run">
      <header className="run-head">
        <div className="run-title">
          <h1>{run.title ?? run.run_id}</h1>
          <StatusPill status={run.status} />
        </div>
        <div className="run-meta">
          <span>{run.mode === "single" ? "Single agent" : "Planner + reviewer"}</span>
          {run.model && <span title="model">{run.model}</span>}
          {run.repo && <span className="mono" title="repository">{run.repo}</span>}
          <span className="mono">{run.run_id}</span>
        </div>
        <div className="stats">
          <Stat label="LLM steps" value={b ? String(b.steps) : "–"} />
          <Stat label="Tokens" value={compact(b?.tokens)} />
          <Stat label="Cost" value={b ? `$${b.cost_usd.toFixed(4)}` : "–"} />
          <Stat label="Elapsed" value={duration(b?.elapsed_s)} />
          <Stat label="Attempts" value={String(run.nodes_done.filter((n) => n === "edit").length || (run.result?.attempts as number | undefined) || "–")} />
        </div>
        <Pipeline run={run} />
      </header>

      {run.status === "awaiting_approval" && <ApprovalPanel run={run} onDone={() => { load(); onChanged(); }} />}
      {run.status === "interrupted" && run.mode === "planner_reviewer" && (
        <section className="notice warn">
          <span>This run stopped before finishing (the process exited). It can continue from its last checkpoint.</span>
          <button className="btn" onClick={async () => { await api.resume(run.run_id); load(); onChanged(); }}>Resume</button>
        </section>
      )}
      {run.pr_url && (
        <section className="notice good">
          <span>Draft pull request opened.</span>
          <a className="btn" href={run.pr_url} target="_blank" rel="noreferrer">Open PR ↗</a>
        </section>
      )}
      {run.error && <section className="notice bad"><span>{run.error}</span></section>}

      <div className="grid">
        <div className="col">
          <section className="card">
            <header className="card-head"><h2>Plan</h2></header>
            {run.plan ? <pre className="prose">{run.plan}</pre> : <p className="empty">{run.mode === "single" ? "Single-agent mode has no separate plan." : "The planner has not run yet."}</p>}
            {run.relevant_files?.length ? (
              <div className="files">
                {run.relevant_files.map((f) => <code key={f}>{f}</code>)}
              </div>
            ) : null}
          </section>
          <section className="card">
            <header className="card-head"><h2>Verification</h2></header>
            <dl className="facts">
              <dt>Reproduced on base</dt>
              <dd>{run.reproduce ? <Bool v={run.reproduce.reproduced} /> : v ? <Bool v={(run.result?.reproduced as boolean | null) ?? null} /> : "–"}</dd>
              <dt>Repro test now</dt>
              <dd>{v ? <Bool v={v.repro_passed} yes="passes" no="fails" /> : "–"}</dd>
              <dt>Test suite</dt>
              <dd>{v?.suite_summary ?? "–"}</dd>
              <dt>Result</dt>
              <dd>{v ? (v.passed ? <span className="ok">passed</span> : <span className="bad-text">{v.reason}</span>) : "–"}</dd>
              <dt>Review</dt>
              <dd>{run.review ? <span className={run.review.verdict === "pass" ? "ok" : "bad-text"}>{run.review.verdict}</span> : "–"}</dd>
            </dl>
            {(v?.findings?.length || run.review?.findings?.length) ? (
              <ul className="findings">
                {[...(v?.findings ?? []), ...(run.review?.findings ?? [])].map((f, i) => <li key={i}>{f}</li>)}
              </ul>
            ) : null}
            {run.reproduce?.note && <p className="muted small">{run.reproduce.note}</p>}
          </section>
        </div>
        <section className="card col-wide">
          <header className="card-head">
            <div className="seg" role="tablist">
              <button className={tab === "diff" ? "on" : ""} onClick={() => setTab("diff")}>Diff</button>
              <button className={tab === "report" ? "on" : ""} onClick={() => setTab("report")} disabled={!run.report}>Report</button>
            </div>
          </header>
          {tab === "diff" ? <DiffView diff={run.diff} /> : <pre className="prose report">{run.report}</pre>}
        </section>
      </div>

      <section className="card">
        <header className="card-head">
          <h2>Activity</h2>
          {isActive(run.status) && <span className="live-dot">live</span>}
        </header>
        <ActivityLog events={events} />
      </section>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="stat">
      <span className="stat-value">{value}</span>
      <span className="stat-label">{label}</span>
    </div>
  );
}

function Bool({ v, yes = "yes", no = "no" }: { v: boolean | null | undefined; yes?: string; no?: string }) {
  if (v == null) return <span className="muted">unknown</span>;
  return v ? <span className="ok">{yes}</span> : <span className="bad-text">{no}</span>;
}
