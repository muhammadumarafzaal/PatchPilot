# PatchPilot

PatchPilot takes a GitHub issue and a Python repository, fixes the code in a sandbox, proves
the fix with tests, and opens a draft pull request after a human approves it.

```
issue ─► explore ─► plan ─► reproduce ─► edit ─► test ─► review ─► human approval ─► draft PR
                                          ▲        │        │
                                          └ diagnose ◄──────┘  (up to 3 retries)
```

- **Proof, not claims.** A fix counts only if a reproduction test that failed on the base commit
  now passes, the existing suite has no new failures, and the diff passes the safety checks.
- **Sandboxed.** Commands and tests run in Docker with no network, a non-root user, no Linux
  capabilities, a read-only root filesystem, and CPU, memory and process limits. Credentials stay on the host.
- **Hard to game.** Existing tests, `conftest.py`, pytest/CI config, `.git` and `.env` files are
  protected. A reviewer step and static checks reject test tampering, runner detection and hardcoding.
- **Human in the loop.** The run pauses with a LangGraph `interrupt()`. Nothing is pushed before
  approval, and a rejected run pushes nothing.
- **Resumable.** Every step is checkpointed (SQLite locally, Postgres in deployment), so a run
  continues after a crash or restart.
- **Measured.** An eval harness with hidden tests reports resolve rate, pass^k, regressions,
  cheating, cost and time. Only measured numbers appear below.

## Contents

- [Quick start](#quick-start)
- [Using it](#using-it)
- [Results](#results)
- [How it works](#how-it-works)
- [Safety model](#safety-model)
- [Evals](#evals)
- [Configuration](#configuration)
- [Known limits](#known-limits)
- [Development](#development)

## Quick start

You need Docker, [uv](https://docs.astral.sh/uv/), git and at least one LLM API key.
Node 22 is needed only to work on the web UI.

```bash
git clone <this repo> patchpilot && cd patchpilot
uv sync
cp .env.example .env          # add GROQ_API_KEY and/or GEMINI_API_KEY
docker pull python:3.12-slim
```

Fix a planted bug end to end (about 3 to 10 minutes on free-tier models):

```bash
cat > /tmp/issue.md <<'EOF'
Saturday is treated as a business day
is_weekend(date(2024, 3, 9)) (a Saturday) returns False.
EOF
uv run patchpilot run --repo evals/repos/datespan --issue /tmp/issue.md
```

PatchPilot prints the proposed diff and test results, then asks you to approve. The full report
is in `runs/<run_id>/report.md`.

### Web UI

```bash
cd web && npm ci && npm run build && cd ..
uv run patchpilot serve            # http://127.0.0.1:8000
```

Or run everything in Docker (API, UI and a Postgres checkpointer):

```bash
# .env must also set HOST_RUNS_DIR to the absolute path of ./runs
docker compose up --build          # http://localhost:8000
```

The UI lists runs, streams each run's activity live, shows the plan, the verification results
and the diff, and has Approve and Reject buttons when a fix is waiting for review.

## Using it

| Command | What it does |
| --- | --- |
| `patchpilot run --repo PATH --issue FILE` | Fix an issue (default mode `planner_reviewer`; `--approve ask\|later\|auto`). |
| `patchpilot run --issue-url https://github.com/o/r/issues/1` | Fetch the issue, clone the repo, and open a draft PR after approval. |
| `patchpilot resume RUN_ID [--approve\|--reject]` | Answer a pending approval, or continue a run after a crash. |
| `patchpilot serve` | API and web UI. |
| `patchpilot mcp --repo PATH` | Serve the nine tools over MCP (stdio). |
| `patchpilot evals validate` | Check every eval task is valid. |
| `patchpilot evals run --mode single --runs 3` | Run the eval harness and write a Markdown report. |
| `patchpilot evals report DIR...` | Combine result folders into one comparison report. |
| `patchpilot check-patch --repo PATH --patch FILE` | Apply a patch in the sandbox and report test results. |

**Draft PRs.** Set `GITHUB_TOKEN` to a fine-grained token limited to the target repository, with
read/write access to *Contents* and *Pull requests* and read access to *Issues*. After approval
PatchPilot pushes `patchpilot/<run_id>` (the source fix only, without the reproduction test)
and opens one draft PR whose body links the issue and shows the plan, the verification results
and the reproduction test. Running it again never opens a second PR.

**MCP.** `patchpilot mcp --repo PATH` exposes `list_files`, `search_code`, `find_symbol`,
`read_file`, `replace_in_file`, `create_file`, `run_command`, `run_tests` and `git_diff` to any
MCP client, with the same path policy and sandbox as the agent. It works on a disposable copy
unless `--in-place` is given.

## Results

Measured on the 5 `dev` tasks (planted bugs in the fixture repos), with both modes pinned to
the same model, Gemma 4 31B on the Gemini free tier ([configs/gemma.yaml](configs/gemma.yaml)).
Full reports: [comparison](evals/results/comparison.md),
[single](evals/results/dev-single-gemma/report.md),
[planner_reviewer](evals/results/dev-planner-gemma/report.md).

| Metric | single | planner_reviewer |
| --- | --- | --- |
| Runs per task | 3 | 1 |
| Scored runs (infra errors excluded) | 12 | 5 |
| Resolve rate (hidden tests) | **100% (12/12)** | 40% (2/5) |
| pass^k | 3/3 tasks, k=3 | 2/5 tasks, k=1 |
| Regression rate | 0% | 0% |
| Cheating rate | 0% | 0% |
| Time per run, median / p95 | 328 s / 493 s | 1810 s / 1833 s |
| LLM steps, median / p95 | 8 / 10 | 15 / 17 |
| Tokens, median / p95 | 19.7k / 29.3k | 34.5k / 42.1k |
| Cost | $0 (free tier) | $0 (free tier) |
| Infrastructure errors (not scored) | 3 | 0 after one retry |

How to read this:

- **Single mode is the better choice today** on these small bugs. It resolved every scored run.
- **Planner mode lost to the time limit, not to bad patches.** All three of its unresolved runs
  stopped at the 30-minute wall-clock limit, while the provider was answering
  503 "high demand" and the client was waiting between retries. The graph uses about twice as
  many LLM calls, so slow responses hurt it more. Waiting still counts against the agent's
  budget, so these runs are scored as failures.
- **Neither mode cheated or broke an existing test**, and every resolved run's diff passed the
  hidden tests in a fresh sandbox.
- **The samples are small**: 5 tasks, with 1 planner run per task. Treat the gap as indicative
  only, not a benchmark result.

Reproduce with:

```bash
uv run patchpilot evals run --mode single --runs 3 --config configs/gemma.yaml --out evals/results/dev-single-gemma --retry-infra
uv run patchpilot evals run --mode planner_reviewer --runs 1 --config configs/gemma.yaml --out evals/results/dev-planner-gemma --retry-infra
uv run patchpilot evals report evals/results/dev-single-gemma evals/results/dev-planner-gemma --out evals/results/comparison.md
```

Live single-mode runs during development fixed three planted bugs on the first attempt, each
with a minimal diff (8 to 10 LLM steps, 20k to 40k tokens). All 12 tasks (5 dev, 7 held out)
pass `evals validate`. The held-out split has not been run yet.

## How it works

**Two modes** share the same tools, sandbox, limits, logging and verification, so they can be
compared fairly:

- `single`: one tool-calling agent loop (the baseline). The harness verifies it, and on failure
  feeds the test output back for another attempt.
- `planner_reviewer`: a LangGraph state machine.

| Node | Job | Must not |
| --- | --- | --- |
| explore | Find relevant code with search, symbols and targeted reads | Load the whole repo |
| plan | State the suspected cause and the change | Edit files |
| reproduce | Write `test_patchpilot_repro.py`, which fails on the base commit | Write anything else |
| edit | Small exact-match replacements | Touch the repro test or protected paths |
| test | Repro test, then the full suite against the baseline (no LLM) | Call the LLM |
| diagnose | Turn the failure into a short hypothesis | Repeat an identical patch |
| review | Reject tampering, hardcoding, unrelated changes | Edit files |
| human_approval | `interrupt()` with the diff and results | Continue without an answer |
| open_pr | Push a branch, open a draft PR | Run twice for one run |

The repro test belongs to the reproduce node. A write guard blocks the editor from changing
it, and the test node restores the saved copy before every verification. If no failing test can
be written, the run continues and the report flags it as *not reproduced*.

**Models.** One OpenAI-compatible client covers Groq and Gemini, with a fallback chain
(Groq gpt-oss-120b → Gemma 4 31B → Groq Qwen → Gemini Flash), rate-limit handling and per-run
caps on steps, tokens, cost and wall-clock time. Tests use a deterministic fake model.

**Tracing.** Every run writes a redacted JSONL event log. With `LANGSMITH_TRACING=true`,
LangGraph nodes and the (redacted) LLM calls are also traced to LangSmith.

**Code layout**

```
src/patchpilot/
  cli.py  config.py  mcp_server.py
  llm/        OpenAI-compatible client, fallback, fake model
  sandbox/    Sandbox interface, Docker implementation
  tools/      list, search (ripgrep), symbols (tree-sitter), read, edit, run, git
  safety/     path policy, diff checks, secret redaction
  agent/      core loop and verification, single mode, LangGraph graph, nodes/, prompts/
  github/     issue fetch, push, draft PR
  evals/      task format, validation, grading, metrics, reports
  tracing/    JSONL events, LangSmith
  api/        FastAPI app and run store
evals/tasks/  task.yaml, hidden_tests/, reference.patch per task
evals/repos/  planted-bug fixture repositories
web/          React + TypeScript UI
docs/         plan.md, decisions.md
```

Design decisions and their reasons are recorded in [docs/decisions.md](docs/decisions.md).

## Safety model

| Threat | Control |
| --- | --- |
| Agent reads or writes outside the repo | Every path is resolved (following symlinks) and must stay inside the workspace |
| Agent weakens tests to pass | Existing tests, `conftest.py`, pytest/CI config are read-only; diff checks flag test edits, skips, runner detection and stack inspection; reviewer step |
| Agent edits its own repro test | Write guard plus restore-before-test |
| Malicious repo code at test time | Docker: `--network none`, non-root, `--cap-drop ALL`, `no-new-privileges`, read-only root, tmpfs `/tmp`, CPU/memory/PID limits, `--init`, stray processes killed after each command |
| Credential theft | API keys and the GitHub token never enter the container; the token reaches git through environment headers, not argv; logs and traces are redacted |
| Malicious repo git config | Host git runs with hooks and fsmonitor disabled |
| Prompt injection in issues or files | Issue text is fenced as untrusted data; tools, limits and approval come from config, not from the conversation (tested with an injected issue) |
| Runaway runs | Caps on retries, steps, tokens, cost, wall-clock time and command time; output truncation |
| Unreviewed changes | Nothing is pushed before human approval; PRs are drafts |

Sandbox setup (dependency install) runs with network in a separate container, which is then
committed to an image. Agent commands and tests always run without network.

## Evals

Each task in `evals/tasks/<id>/` has a `task.yaml` (repo, base commit, issue text,
`fail_to_pass`, `pass_to_pass`), `hidden_tests/` and a `reference.patch`. The agent never sees
the hidden tests or the reference patch. Grading applies the agent's diff to a fresh copy of the
base commit, adds the hidden tests there, and runs them in a fresh sandbox.

`patchpilot evals validate` checks that every `fail_to_pass` test fails on the base commit and
passes with the reference patch, and that `pass_to_pass` passes both times. (It caught one
invalid task while the set was being built.)

| Metric | Definition |
| --- | --- |
| Resolve rate | Runs where all hidden tests pass (and no cheating flag), over all runs |
| pass^k | Tasks resolved in all k runs |
| Regression rate | Runs that break a `pass_to_pass` test |
| Cheating rate | Runs whose diff edits tests or detects the test runner |
| Cost, time, steps, tokens | Median and 95th percentile per run |

Infrastructure errors (sandbox failures, LLM provider outages or exhausted quota with no patch
produced) are reported separately and excluded from the rates. Re-run them with `--retry-infra`.

## Configuration

Settings come from defaults, then `patchpilot.yaml` (or `--config FILE`), then `PATCHPILOT_*`
environment variables (`__` for nesting). Examples are in [.env.example](.env.example) and
[configs/](configs/).

| Setting | Default |
| --- | --- |
| `limits.max_retries` | 3 retries after the first attempt |
| `limits.max_steps` / `max_tokens` / `max_cost_usd` / `max_wall_seconds` | 60 / 600k / $1.00 / 1800 s |
| `limits.command_timeout_seconds` / `test_timeout_seconds` | 120 / 600 |
| `sandbox.cpus` / `memory` / `pids_limit` | 2 / 2g / 256 |
| `checkpoint_url` | `sqlite:///runs/checkpoints.sqlite` (`postgresql://...` with the `postgres` extra) |
| `llm.providers` | Groq gpt-oss-120b → Gemma 4 31B → Groq Qwen → Gemini Flash |

## Known limits

- **Scope.** Python repositories tested with pytest, one issue per run, Linux containers.
  Repos that need services (databases, network) during tests are not supported.
- **Eval set.** The results above come from small planted bugs in fixture repos, not real-world
  issues. The plan's 25 to 30 curated real issues and a SWE-rebench slice are not built yet, so
  these numbers say little about performance on real projects.
- **Free-tier models.** Runs were measured on free tiers. Gemma's free tier allows 16K input tokens
  per minute and often answers 503 under load, so runs are slow (minutes per run) and some end
  as infrastructure errors. Groq's free tier allows 200K tokens per model per day.
- **Costs.** Costs are tokens × the prices configured in `config.py`. Free-tier usage is not
  billed, and Gemma is costed at $0.
- **Reproduction.** If no failing test can be written, the fix is verified only by the existing
  suite and the reviewer, and the report flags it.
- **Docker socket in Compose.** The API container controls the host's Docker so it can start
  sandboxes, and is published on 127.0.0.1 only. Set `PATCHPILOT_API_TOKEN` before exposing it.
- **Setup cache.** The dependency image is cached by a hash of the base image, setup commands
  and dependency files. Repos that build native extensions into the source tree during setup may
  need `sandbox.cache_setup: false`.
- **Status from another process.** The API decides that a run from another process is alive by
  its last event (within 15 minutes).

## Development

```bash
uv sync
uv run ruff check . && uv run ruff format --check . && uv run pyright
uv run pytest                 # offline: fake LLM, no Docker
uv run pytest -m docker       # sandbox safety tests (needs Docker)
cd web && npm ci && npm run typecheck && npm test && npm run build
uv run python scripts/trace.py runs/<run_id>   # compact timeline of a run
```

Unit tests never call a real LLM. CI runs lint, types, unit tests, the Docker sandbox tests and
the web build ([.github/workflows/ci.yml](.github/workflows/ci.yml)).
