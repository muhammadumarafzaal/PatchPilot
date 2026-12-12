import { useEffect, useMemo, useRef, useState } from "react";
import { time } from "../format";
import type { RunEvent } from "../types";

type Filter = "all" | "llm" | "tools" | "milestones";

const MILESTONES = new Set([
  "run_started", "sandbox_ready", "baseline", "attempt_started", "node_finished", "reproduce", "verify",
  "review", "awaiting_approval", "approval", "run_resumed", "pr_opened", "open_pr_skipped", "run_finished",
  "llm_error", "llm_fallback", "infra_error",
]);

function describe(e: RunEvent): { icon: string; title: string; body?: string; tone?: string } {
  const s = (k: string) => (e[k] == null ? "" : String(e[k]));
  switch (e.type) {
    case "run_started":
      return { icon: "▶", title: `Run started (${s("mode")})`, body: `${s("repo")} · ${s("model")}` };
    case "sandbox_ready":
      return { icon: "▣", title: `Sandbox ready in ${s("seconds")}s`, body: `base ${s("base_commit").slice(0, 10)}` };
    case "baseline":
      return { icon: "◎", title: "Baseline tests", body: s("summary") };
    case "node_started":
      return { icon: "→", title: `${s("node")}` };
    case "node_finished": {
      const extra = ["plan", "diagnosis", "stop_reason"].map((k) => s(k)).find(Boolean);
      return { icon: "✓", title: `${s("node")} finished`, body: extra || undefined };
    }
    case "llm_call": {
      const calls = (e.tool_calls as { name: string; arguments: string }[]) ?? [];
      const content = s("content").replace(/<thought>[\s\S]*?<\/thought>/g, "").trim();
      return {
        icon: "✦",
        title: calls.length ? calls.map((c) => c.name).join(", ") : "model reply",
        body: [content, ...calls.map((c) => `${c.name}(${c.arguments})`)].filter(Boolean).join("\n").slice(0, 1200),
        tone: "llm",
      };
    }
    case "tool_result":
      return { icon: e.ok ? "·" : "!", title: `${s("tool")} ${e.ok ? "ok" : "failed"}`, body: s("output").slice(0, 1200), tone: e.ok ? "tool" : "bad" };
    case "reproduce":
      return { icon: "⚑", title: e.reproduced ? "Bug reproduced" : "Bug not reproduced", body: s("note"), tone: e.reproduced ? "good" : "warn" };
    case "verify":
      return { icon: e.passed ? "✓" : "✕", title: `Verification ${e.passed ? "passed" : "failed"} (attempt ${s("attempt")})`, body: `${s("reason")}\n${s("suite_summary")}`, tone: e.passed ? "good" : "bad" };
    case "review":
      return { icon: "⚖", title: `Review: ${s("verdict")}`, body: ((e.findings as string[]) ?? []).join("\n"), tone: e.verdict === "pass" ? "good" : "bad" };
    case "awaiting_approval":
      return { icon: "⏸", title: "Waiting for human approval", tone: "warn" };
    case "approval":
      return { icon: e.approved ? "✓" : "✕", title: e.approved ? "Approved" : "Rejected", body: s("comment"), tone: e.approved ? "good" : "bad" };
    case "pr_opened":
      return { icon: "⇪", title: "Draft PR opened", body: s("url"), tone: "good" };
    case "run_finished":
      return { icon: "■", title: `Run finished: ${s("status")}`, body: s("message"), tone: s("status") === "failed" ? "bad" : "good" };
    case "llm_fallback":
      return { icon: "↯", title: "Provider fallback", body: s("error").slice(0, 400), tone: "warn" };
    case "llm_error":
    case "infra_error":
      return { icon: "!", title: e.type.replace("_", " "), body: s("error").slice(0, 600), tone: "bad" };
    default:
      return { icon: "·", title: e.type };
  }
}

export function ActivityLog({ events }: { events: RunEvent[] }) {
  const [filter, setFilter] = useState<Filter>("all");
  const [follow, setFollow] = useState(true);
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const end = useRef<HTMLDivElement>(null);
  const shown = useMemo(
    () =>
      events.filter((e) =>
        filter === "all" ? true : filter === "llm" ? e.type === "llm_call" : filter === "tools" ? e.type === "tool_result" : MILESTONES.has(e.type),
      ),
    [events, filter],
  );
  useEffect(() => {
    if (follow) end.current?.scrollIntoView({ block: "nearest" });
  }, [shown.length, follow]);
  return (
    <div className="log">
      <div className="log-toolbar">
        <div className="seg" role="tablist">
          {(["all", "milestones", "llm", "tools"] as Filter[]).map((f) => (
            <button key={f} role="tab" aria-selected={filter === f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>
              {f === "llm" ? "LLM" : f[0].toUpperCase() + f.slice(1)}
            </button>
          ))}
        </div>
        <label className="follow">
          <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow
        </label>
      </div>
      <div className="log-body">
        {shown.length === 0 && <p className="empty">No events yet.</p>}
        {shown.map((e) => {
          const d = describe(e);
          const expandable = !!d.body && d.body.length > 140;
          return (
            <div key={e.seq} className={`ev ev-${d.tone ?? "plain"}`}>
              <span className="ev-time">{time(e.ts)}</span>
              <span className="ev-icon">{d.icon}</span>
              <div className="ev-main">
                <div className="ev-title">
                  {e.node && e.type !== "node_started" && e.type !== "node_finished" ? <span className="ev-node">{String(e.node)}</span> : null}
                  {d.title}
                </div>
                {d.body && (
                  <pre
                    className={`ev-body ${expandable && !open[e.seq] ? "clamp" : ""}`}
                    onClick={() => expandable && setOpen((o) => ({ ...o, [e.seq]: !o[e.seq] }))}
                  >
                    {d.body}
                  </pre>
                )}
              </div>
            </div>
          );
        })}
        <div ref={end} />
      </div>
    </div>
  );
}
