import type { Status } from "./types";

export const STATUS_LABEL: Record<Status, string> = {
  starting: "Starting",
  running: "Running",
  resuming: "Resuming",
  awaiting_approval: "Needs approval",
  approved: "Approved",
  pr_opened: "PR opened",
  rejected: "Rejected",
  succeeded: "Fixed",
  failed: "Failed",
  error: "Error",
  infra_error: "Infra error",
  interrupted: "Interrupted",
  unknown: "Unknown",
};

export function tone(status: Status): "live" | "warn" | "good" | "bad" | "muted" {
  switch (status) {
    case "starting":
    case "running":
    case "resuming":
      return "live";
    case "awaiting_approval":
    case "interrupted":
      return "warn";
    case "approved":
    case "pr_opened":
    case "succeeded":
      return "good";
    case "failed":
    case "error":
    case "infra_error":
      return "bad";
    default:
      return "muted";
  }
}

export const isActive = (s: Status) => s === "starting" || s === "running" || s === "resuming";

export function ago(ts?: number | null): string {
  if (!ts) return "";
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(ts * 1000).toLocaleDateString();
}

export function duration(s?: number | null): string {
  if (s == null) return "–";
  if (s < 60) return `${s.toFixed(0)}s`;
  return `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
}

export const compact = (n?: number | null) =>
  n == null ? "–" : n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n);

export const time = (ts: number) => new Date(ts * 1000).toLocaleTimeString([], { hour12: false });
