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
