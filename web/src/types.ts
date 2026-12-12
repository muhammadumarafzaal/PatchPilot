export type Status =
  | "starting"
  | "running"
  | "resuming"
  | "awaiting_approval"
  | "approved"
  | "pr_opened"
  | "rejected"
  | "succeeded"
  | "failed"
  | "error"
  | "infra_error"
  | "interrupted"
  | "unknown";

export interface Budget {
  steps: number;
  tokens: number;
  cost_usd: number;
  elapsed_s: number;
}

export interface RunSummary {
  run_id: string;
  status: Status;
  mode?: "planner_reviewer" | "single";
  title?: string;
  repo?: string;
  model?: string;
  started_at?: number;
  updated_at?: number;
  budget?: Budget | null;
  error?: string | null;
}

export interface Verification {
  attempt: number;
  passed: boolean;
  reason: string;
  repro_exists: boolean;
  repro_passed: boolean | null;
  suite_summary: string;
  new_failures: string[];
  findings: string[];
  log_path: string;
}

export interface RunDetail extends RunSummary {
  current_node: string | null;
  stopped_at: string | null;
  nodes_done: string[];
  plan: string | null;
  relevant_files: string[] | null;
  reproduce: { reproduced: boolean | null; note: string } | null;
  verification: Verification | null;
  review: { verdict: string; findings: string[] } | null;
  diff: string;
  report: string | null;
  pr_url: string | null;
  result: Record<string, unknown> | null;
}

export interface RunEvent {
  seq: number;
  ts: number;
  type: string;
  node?: string;
  [key: string]: unknown;
}
