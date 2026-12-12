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
