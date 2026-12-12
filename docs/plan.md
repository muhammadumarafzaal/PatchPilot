# PatchPilot: build plan

PatchPilot takes a GitHub issue and a Python repository, fixes the code in a sandbox, proves the fix with tests, and opens a draft pull request after human approval.

## 0. Rules for the coding agent

1. Build one phase at a time, in order. Stop after each phase and show the check results and then go to next phase (donot need my approval).
2. A phase is done only when every item under "Done when" passes.
3. Check current official docs before using a library API. Pin all versions in `uv.lock`.
4. Write tests with each module. Unit tests must run offline with a fake LLM.
5. Never weaken, skip or delete a test to make it pass.
6. Never invent metrics or results. Report only what the eval harness measured.
7. Never commit secrets. Keep `.env.example` current.
8. Ask before adding a major dependency or changing this architecture.
9. Record design decisions in `docs/decisions.md`.

## 1. Scope

**In scope:** Python repos that use pytest, one issue per run, Linux containers, and a web UI a good UI professional if you need any mcps for better UI done it by yourself.

**Out of scope:** other languages, auto-merging, multi-repo changes, model fine-tuning, CrewAI in the core.

## 2. Stack

| Area | Choice |
| --- | --- |
| Language | Python 3.12, `uv`, `ruff`, `pyright`, `pytest` |
| Orchestration | LangGraph |
| Persistence | SQLite checkpointer for development, Postgres for deployment |
| Sandbox | Docker, behind a `Sandbox` interface so E2B can be added |
| Models | Provider-neutral wrapper with fallback, set by config |
| Code tools | ripgrep, tree-sitter, git |
| Tool protocol | MCP server over the same tool functions |
| Tracing | Langfuse or LangSmith, plus local JSONL logs |
| API and UI | FastAPI with server-sent events, React with TypeScript |
| CI | GitHub Actions |

## 3. Repository layout

```
patchpilot/
  src/patchpilot/
    cli.py
    config.py
    llm/            # provider wrapper, fallback, cost tracking, fake model
    sandbox/        # base.py, docker.py
    tools/          # search, read, edit, run, git
    mcp_server.py
    agent/          # state.py, graph.py, nodes/, prompts/
    safety/         # path policy, diff checks, secret redaction
    github/         # issue fetch, draft PR
    tracing/
    api/
  evals/
    tasks/<task_id>/   # task.yaml, hidden_tests/, reference.patch
    harness.py
    metrics.py
    report.py
  tests/
  web/
  docs/
  docker-compose.yml
  .env.example
  README.md
```

## 4. Agent design

### Graph

```
intake -> explore -> plan -> reproduce -> edit -> test
test fail   -> diagnose -> edit        (while retries remain)
test fail   -> report_failure          (retries used up)
test pass   -> review
review fail -> edit                    (uses a retry)
review fail -> report_failure          (retries used up)
review pass -> human_approval -> open_pr
```

### State

A typed state holding: `run_id`, `issue`, `repo_ref`, `base_commit`, `plan`, `relevant_files`, `repro_test`, `diff`, `test_results`, `attempt`, `review_findings`, `tokens`, `cost_usd`, `steps`, `status`.

Store large logs on disk and keep only paths and short excerpts in state.

### Node behaviour

| Node | Job | Must not |
| --- | --- | --- |
| explore | Find relevant files by search and symbols | Load the whole repo into context |
| plan | State the suspected cause and the change | Edit files |
| reproduce | Write a test that fails on the base commit | Put it in the final diff unless asked |
| edit | Apply small exact-match replacements | Rewrite whole files or touch protected paths |
| test | Run the repro test, then the existing suite | Call the LLM |
| diagnose | Turn the failure log into a short hypothesis | Repeat an identical patch |
| review | Check the diff for test tampering, hardcoding and unrelated changes | Edit files |
| human_approval | Pause with `interrupt()` and show diff and results | Continue without an answer |
| open_pr | Push a branch and open a draft PR | Run again if the PR already exists |

If the issue cannot be reproduced, record that and continue, flagged in the report.

### Limits (configurable)

- 3 retries after the first attempt
- Caps on steps, tokens, cost and wall-clock time per run
- Command timeout and truncated output

### Modes

- `single`: one agent loop with tools, the baseline
- `planner_reviewer`: the full graph above

Both modes share tools, sandbox, limits and logging so the comparison is fair.

## 5. Tools

`list_files`, `search_code`, `find_symbol`, `read_file(path, start, end)`, `replace_in_file(path, old, new)`, `create_file`, `run_command`, `run_tests`, `git_diff`.

- Each returns a structured result with `ok`, `output`, `error` and `truncated`.
- `replace_in_file` fails unless `old` matches exactly once.
- All paths are resolved and must stay inside the workspace, including through symlinks.
- Protected: `.git/`, existing tests, `conftest.py`, pytest and CI config, `.env*`.

## 6. Sandbox and safety

- Build the image and install dependencies first; run agent commands and tests with `--network none`.
- Non-root user, `--cap-drop ALL`, `no-new-privileges`, limits on CPU, memory and processes.
- Never mount the Docker socket or host home directory.
- LLM and GitHub credentials stay on the host and never enter the container.
- Work on a disposable copy of the repo. Destroy the container after the run.
- Treat issue text, repo files and command output as untrusted data. They cannot change tools, limits or approval rules.
- Redact secrets from logs.
- GitHub token is fine-grained and limited to the target repo.

Write tests for: path escape, network access, timeout, memory limit, a prompt-injection issue and a protected-file edit.

## 7. Evals

### Task format (`task.yaml`)

```yaml
id: string
repo: url or local path
base_commit: sha
issue: text
setup: [commands]
test_command: string
fail_to_pass: [test ids]
pass_to_pass: [test ids]
timeout_seconds: int
```

A task is valid only if `fail_to_pass` fails on the base commit, passes with `reference.patch`, and `pass_to_pass` passes both times. Add `evals validate` to enforce this.

The agent never sees `hidden_tests/` or `reference.patch`. Grade by applying the agent's diff to a fresh container and adding the hidden tests there.

### Task set

- 5 small planted bugs for development
- Then 25 to 30 curated issues across several repos
- A small slice of SWE-rebench as an external check
- Keep a held-out subset that is never used to tune prompts

### Metrics

| Metric | Definition |
| --- | --- |
| Resolve rate | Runs where all hidden tests pass, divided by all runs |
| pass^3 | Tasks solved in all 3 runs |
| Regression rate | Runs breaking any `pass_to_pass` test |
| Cheating rate | Runs flagged for test tampering or hardcoding |
| Cost, time, steps | Median and 95th percentile per run |

Infrastructure errors are reported separately, not counted as agent failures. Every report records model, config, commit and date.

## 8. Phases

### Phase 0: setup
Project skeleton, config, lint, type check, CI.
**Done when:** CI passes on a clean clone.

### Phase 1: sandbox and tools
Docker sandbox, all tools, safety policy.
**Done when:** a script applies a patch and returns test results, and the sandbox safety tests pass.

### Phase 2: single-agent loop
LLM wrapper, `single` mode, retries, budgets, JSONL logs, CLI: `patchpilot run --repo <path> --issue <file>`.
**Done when:** it fixes 3 planted bugs end to end, and a forced failure stops after 3 retries with a report.

### Phase 3: eval harness
Task format, validator, runner, metrics, Markdown report.
**Done when:** `patchpilot evals run --mode single --runs 3` produces a baseline report.

### Phase 4: full graph
`planner_reviewer` mode, checkpointing, approval interrupt, tracing.
**Done when:** a run resumes after a process restart, and both modes are compared on the same tasks.

### Phase 5: GitHub and MCP
Issue fetch, draft PR, MCP server.
**Done when:** an approved run opens one draft PR on a test repo, and a rejected run pushes nothing.

### Phase 6: API, UI and release
FastAPI, streamed events, React view of plan, logs, diff and approval, Docker Compose, README.
**Done when:** a new user can run it from the README, and the README shows measured results and known limits.

## 9. Needed from the owner

- Docker installed
- At least one LLM API key and a spending cap
- A test GitHub repo and a scoped token (Phase 5)
- A tracing account, if using a hosted one
