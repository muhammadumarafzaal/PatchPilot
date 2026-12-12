import type { RunDetail, RunEvent, RunSummary } from "./types";

const TOKEN_KEY = "patchpilot.token";

export const token = {
  get: () => localStorage.getItem(TOKEN_KEY) ?? "",
  set: (value: string) => (value ? localStorage.setItem(TOKEN_KEY, value) : localStorage.removeItem(TOKEN_KEY)),
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  if (token.get()) headers.set("Authorization", `Bearer ${token.get()}`);
  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* not JSON */
    }
    throw new ApiError(resp.status, detail);
  }
  return resp.json() as Promise<T>;
}

export interface NewRun {
  repo?: string;
  issue_title?: string;
  issue_body?: string;
  issue_url?: string;
  pr_repo?: string;
  mode: "planner_reviewer" | "single";
}

export const api = {
  health: () => request<{ ok: boolean; version: string; auth: boolean }>("/api/health"),
  runs: () => request<RunSummary[]>("/api/runs"),
  run: (id: string) => request<RunDetail>(`/api/runs/${encodeURIComponent(id)}`),
  events: (id: string, after = 0) => request<RunEvent[]>(`/api/runs/${encodeURIComponent(id)}/events?after=${after}`),
  start: (body: NewRun) => request<{ run_id: string }>("/api/runs", { method: "POST", body: JSON.stringify(body) }),
  decide: (id: string, approved: boolean, comment: string) =>
    request<{ status: string }>(`/api/runs/${encodeURIComponent(id)}/approval`, {
      method: "POST",
      body: JSON.stringify({ approved, comment }),
    }),
  resume: (id: string) => request<{ status: string }>(`/api/runs/${encodeURIComponent(id)}/resume`, { method: "POST" }),
};

/** Poll-based event follower: works with token auth, where EventSource cannot set headers. */
export function followEvents(id: string, onEvents: (events: RunEvent[]) => void, intervalMs = 1000): () => void {
  let after = 0;
  let stopped = false;
  let timer: number | undefined;
  // `?poll` forces polling (for proxies that buffer SSE, and headless screenshots).
  const useSse = !token.get() && typeof EventSource !== "undefined" && !new URLSearchParams(location.search).has("poll");
  if (useSse) {
    const source = new EventSource(`/api/runs/${encodeURIComponent(id)}/stream`);
    const handler = (msg: MessageEvent) => onEvents([JSON.parse(msg.data) as RunEvent]);
    source.onmessage = handler;
    const types = [
      "run_started", "sandbox_ready", "baseline", "attempt_started", "llm_call", "llm_fallback", "llm_error",
      "tool_result", "verify", "node_started", "node_finished", "reproduce", "review", "awaiting_approval",
      "approval", "run_resumed", "pr_opened", "open_pr_skipped", "run_finished", "infra_error",
    ];
    types.forEach((t) => source.addEventListener(t, handler as EventListener));
    return () => source.close();
  }
  const tick = async () => {
    try {
      const events = await api.events(id, after);
      if (events.length) {
        after = events[events.length - 1].seq;
        onEvents(events);
      }
    } catch {
      /* transient */
    }
    if (!stopped) timer = window.setTimeout(tick, intervalMs);
  };
  tick();
  return () => {
    stopped = true;
    window.clearTimeout(timer);
  };
}
