# Design decisions

Short records of choices that shape the code. Newest last.

## D1. One OpenAI-compatible client for every provider
Groq and Gemini both expose OpenAI-compatible chat completions with tool calling, so the
LLM layer is a single `httpx` client plus a fallback wrapper, not one SDK per vendor.
Adding a provider is a config entry (`base_url`, `model`, `api_key_env`, prices).
Config only names the environment variable holding a key, so config can be printed and
logged without leaking secrets.

## D2. Config precedence
Defaults < `patchpilot.yaml` < `PATCHPILOT_*` environment variables < explicit overrides.
`.env` is read at startup without overriding variables already set.

## D3. Files on the host, commands in the container
The repo is cloned into a disposable host directory and bind-mounted at `/workspace`.
File tools (read, search, edit) run on the host under `PathPolicy`, which resolves symlinks
and rejects anything outside the workspace or protected. Commands and tests only run in
the container. This keeps file tools fast and lets the policy be tested without Docker.
The `Sandbox` interface (`start`, `exec`, `stop`) is all a remote backend such as E2B needs;
for a remote backend the file tools would read and write through the sandbox instead.

## D4. Two-stage container: setup with network, run without
Dependencies install in a setup container with network, which is then committed to a
per-run image. The runtime container uses `--network none`, `--cap-drop ALL`,
`no-new-privileges`, a read-only root filesystem, a tmpfs `/tmp`, and CPU, memory, swap
and PID limits. No credentials, Docker socket or home directory are passed in.

## D5. Process hygiene in the container
`--init` (tini) reaps zombies, which otherwise count against the PID limit. The keeper
process runs as `nobody` and commands run as a different UID, so each command ends with
`kill -9 -1`, removing everything it left behind without killing the keeper.

## D6. Git runs on the host with hooks disabled
Host git always runs with `core.hooksPath=/dev/null` and `core.fsmonitor=false` so a
malicious repository config cannot run code on the host. Git I/O uses bytes, because text
mode on Windows rewrites line endings and corrupts patches.

## D7. Rate limits and provider fallback
Groq's free tier allows 8,000 tokens per minute, so a 429 with a short `retry-after` is
waited out (up to `max_retry_wait_seconds`) and anything longer falls back to the next
provider, which then stays first for the rest of the run. Provider-specific tool-call fields
(Gemini thought signatures) are sent back only to the provider that produced them; when
Gemini continues a conversation started by another model it gets Google's documented
dummy signature.

## D8. A fix must come with a reproduction test
Verification requires `test_patchpilot_repro.py` to exist and pass, the full suite to have no
failures beyond the baseline, and the diff to pass the blocking safety checks. Without the
repro requirement, any harmless edit that kept the suite green counted as a fix. The repro
test is kept out of the final diff. Whether it failed on the base commit is checked by
reverse-applying the source diff, and a repro that does not fail is flagged in the report.

## D9. Setup image cache
The setup image is cached under a hash of the base image, setup commands and dependency
files, so repeated runs on the same repo skip the install (35s to under 1s on the fixtures).

## D10. Eval code lives in the package
The plan's layout puts `harness.py`, `metrics.py` and `report.py` at the top of `evals/`. They live
in `src/patchpilot/evals/` instead so the installed `patchpilot evals ...` command can import
them. `evals/` holds data only: `tasks/` (task.yaml, hidden_tests/, reference.patch) and `repos/`
(planted-bug fixture repos).

## D11. Graph nodes get a fresh conversation each
In `planner_reviewer` mode each node starts from a short prompt built from the state (issue,
explorer summary, plan, repro test, diagnosis, review findings), not from the previous node's
message history. The state stays small and checkpointable, and every node sees only what it
needs. The `RunContext` (sandbox, model, logger) is not part of the state: it is rebuilt from
the state and the on-disk workspace when a run resumes.

## D12. The repro test is owned by the reproduce node
The reproduce node may write only `test_patchpilot_repro.py`. The edit node may not write it
(write guard), and the test node restores its saved content before every verification, so a
shell command cannot weaken it either. If no failing test can be written, the run continues
and the report flags it as not reproduced.

## D13. Synchronous checkpoints
Runs use `durability="sync"`, so a step's checkpoint is written before the next step starts. A
hard kill loses at most the node that was running. As a safety net, resume restarts from the
newest checkpoint that has a pending node. Development uses SQLite; set
`PATCHPILOT_CHECKPOINT_URL=postgresql://...` and install the `postgres` extra for deployment.
Evals use an in-memory checkpointer.

## D14. Tracing
Local JSONL event logs are always written. When `LANGSMITH_TRACING=true`, LangGraph traces the
graph and nodes and PatchPilot's model wrapper adds redacted `llm` runs under them.

## D15. GitHub access stays on the host
Issue fetch, push and PR creation run on the host. The token reaches git as an HTTP header
through `GIT_CONFIG_*` environment variables, never in argv or a remote URL, and never enters
the sandbox. The PR branch is `patchpilot/<run_id>` and holds only the source fix (the repro
test is shown in the PR body, not committed). `open_pr` is idempotent: it does nothing if the
run already recorded a PR, and the opener returns an existing open PR for the branch instead of
creating a second one. Nothing is pushed before human approval.

## D16. MCP server reuses the tool registry
`patchpilot mcp` serves the nine tools through `call_tool`, so MCP clients get the same path
policy, protected files, truncation and sandbox as the agent. It works on a disposable copy
unless `--in-place` is given, and Docker starts only when a command first runs.

## D17. API and UI
The run directory (`events.jsonl`, `result.json`, `final.diff`, `report.md`) is the source of
truth for the API, so it shows runs started from the CLI or the eval harness and survives
restarts. A run with no result and no event for 15 minutes is shown as interrupted and can be
resumed. Events stream over SSE; the UI falls back to polling when an API token is set
(EventSource cannot send headers) or when `?poll` is in the URL. The API binds to 127.0.0.1 by
default; set `PATCHPILOT_API_TOKEN` before exposing it.

In Docker Compose the API container needs the host's Docker socket to start sandbox containers.
That gives the API container control over the host's Docker, so it is published on 127.0.0.1
only. Sandbox containers never get the socket. Workspaces are bind-mounted by their host path
(`PATCHPILOT_SANDBOX__HOST_PATH_MAP`), because the daemon resolves mount sources on the host.

## D18. Classifying provider outages
A run that ends without a patch because the LLM provider failed (5xx, exhausted quota) is an
infrastructure error, not an agent failure: it is reported separately and can be re-run with
`evals run --retry-infra`. A run that produced a patch is always graded, however it ended.
