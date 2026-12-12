import type { RunDetail } from "../types";

const GRAPH = [
  { id: "explore", label: "Explore" },
  { id: "plan", label: "Plan" },
  { id: "reproduce", label: "Reproduce" },
  { id: "edit", label: "Edit" },
  { id: "test", label: "Test" },
  { id: "review", label: "Review" },
  { id: "human_approval", label: "Approval" },
  { id: "open_pr", label: "Draft PR" },
];

type State = "done" | "active" | "pending" | "failed" | "waiting";

export function Pipeline({ run }: { run: RunDetail }) {
  if (run.mode === "single") return null;
  const done = new Set(run.nodes_done);
  const attempts = run.nodes_done.filter((n) => n === "edit").length;
  const failed = run.status === "failed" || run.status === "error";
  const stateOf = (id: string): State => {
    if (run.stopped_at === id) return "failed";
    if (id === "human_approval" && run.status === "awaiting_approval") return "waiting";
    if (run.current_node === id && !done.has(id)) return failed ? "failed" : "active";
    if (done.has(id)) {
      if (id === "human_approval" && run.status === "rejected") return "failed";
      return "done";
    }
    if (run.current_node === id) return failed ? "failed" : "active";
    return "pending";
  };
  return (
    <ol className="pipeline" aria-label="Agent pipeline">
      {GRAPH.map((step, i) => {
        const s = stateOf(step.id);
        return (
          <li key={step.id} className={`step step-${s}`}>
            <span className="step-marker">{s === "done" ? "✓" : s === "failed" ? "✕" : i + 1}</span>
            <span className="step-label">
              {step.label}
              {step.id === "edit" && attempts > 1 ? <small> ×{attempts}</small> : null}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
