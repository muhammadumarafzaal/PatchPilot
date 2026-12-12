import { useState } from "react";
import { api, type NewRun } from "../api";

export function NewRunForm({ onStarted, onCancel }: { onStarted: (id: string) => void; onCancel: () => void }) {
  const [source, setSource] = useState<"text" | "github">("text");
  const [form, setForm] = useState<NewRun & { repo: string; issue_title: string; issue_body: string; issue_url: string; pr_repo: string }>({
    repo: "",
    issue_title: "",
    issue_body: "",
    issue_url: "",
    pr_repo: "",
    mode: "planner_reviewer",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    const body: NewRun = { mode: form.mode, repo: form.repo || undefined, pr_repo: form.pr_repo || undefined };
    if (source === "github") body.issue_url = form.issue_url;
    else Object.assign(body, { issue_title: form.issue_title, issue_body: form.issue_body });
    try {
      const { run_id } = await api.start(body);
      onStarted(run_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  return (
    <form className="card form" onSubmit={submit}>
      <header className="card-head">
        <h2>New run</h2>
        <p className="muted">PatchPilot clones the repo into a sandbox, reproduces the bug, fixes it and waits for your approval.</p>
      </header>
      <div className="seg seg-wide" role="tablist">
        <button type="button" className={source === "text" ? "on" : ""} onClick={() => setSource("text")}>Describe the issue</button>
        <button type="button" className={source === "github" ? "on" : ""} onClick={() => setSource("github")}>GitHub issue</button>
      </div>
      {source === "github" ? (
        <label>
          Issue URL
          <input required placeholder="https://github.com/owner/repo/issues/123" value={form.issue_url} onChange={set("issue_url")} />
        </label>
      ) : (
        <>
          <label>
            Title
            <input required placeholder="truncate() returns strings longer than width" value={form.issue_title} onChange={set("issue_title")} />
          </label>
          <label>
            Description
            <textarea rows={7} placeholder="What happens, what you expected, a small example…" value={form.issue_body} onChange={set("issue_body")} />
          </label>
        </>
      )}
      <label>
        Repository {source === "github" && <span className="muted">(optional: defaults to the issue's repo)</span>}
        <input required={source === "text"} placeholder="/path/to/repo or https://github.com/owner/repo.git" value={form.repo} onChange={set("repo")} />
      </label>
      <div className="row">
        <label>
          Mode
          <select value={form.mode} onChange={set("mode")}>
            <option value="planner_reviewer">Planner + reviewer (approval, draft PR)</option>
            <option value="single">Single agent (baseline)</option>
          </select>
        </label>
        <label>
          Draft PR target <span className="muted">(optional)</span>
          <input placeholder="owner/repo" value={form.pr_repo} onChange={set("pr_repo")} />
        </label>
      </div>
      {error && <p className="error">{error}</p>}
      <div className="actions">
        <button type="button" className="btn ghost" onClick={onCancel}>Cancel</button>
        <button className="btn primary" disabled={busy}>{busy ? "Starting…" : "Start run"}</button>
      </div>
    </form>
  );
}
