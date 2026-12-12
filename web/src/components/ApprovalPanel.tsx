import { useState } from "react";
import { api } from "../api";
import type { RunDetail } from "../types";

export function ApprovalPanel({ run, onDone }: { run: RunDetail; onDone: () => void }) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState("");
  const decide = async (approved: boolean) => {
    setBusy(approved ? "approve" : "reject");
    setError("");
    try {
      await api.decide(run.run_id, approved, comment);
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };
  const v = run.verification;
  return (
    <section className="approval" aria-label="Approval">
      <div className="approval-text">
        <h3>Fix ready for your review</h3>
        <p>
          Tests pass{v ? ` (${v.suite_summary})` : ""}, the reproduction test {run.reproduce?.reproduced ? "failed before the fix and passes now" : "could not confirm the bug"}, and the reviewer
          approved the diff. Approving {run.pr_url === null ? "opens a draft PR if a GitHub target is configured" : "continues the run"}; nothing is pushed before you decide.
        </p>
        <textarea rows={2} placeholder="Comment (optional, recorded with your decision)" value={comment} onChange={(e) => setComment(e.target.value)} />
        {error && <p className="error">{error}</p>}
      </div>
      <div className="approval-actions">
        <button className="btn primary" disabled={!!busy} onClick={() => decide(true)}>
          {busy === "approve" ? "Approving…" : "Approve"}
        </button>
        <button className="btn danger" disabled={!!busy} onClick={() => decide(false)}>
          {busy === "reject" ? "Rejecting…" : "Reject"}
        </button>
      </div>
    </section>
  );
}
