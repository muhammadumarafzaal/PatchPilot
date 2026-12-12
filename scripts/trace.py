"""Print a compact timeline of a run: uv run python scripts/trace.py runs/<run_id>"""

import json
import sys
from pathlib import Path

with (Path(sys.argv[1]) / "events.jsonl").open(encoding="utf-8") as fh:
    for line in fh:
        e = json.loads(line)
        t = e["type"]
        if t == "llm_call":
            calls = [c["name"] + ":" + c["arguments"][:70] for c in e["tool_calls"]]
            text = (e["content"] or "")[:80].replace("\n", " ")
            print(e["seq"], "LLM", e["node"], e["provider"], e["model"], e["tokens"], calls, text)
        elif t == "tool_result":
            print(e["seq"], "  TOOL", e["tool"], e["ok"], e["output"][:110].replace("\n", " | "))
        else:
            rest = {k: v for k, v in e.items() if k not in ("seq", "ts", "run_id", "type")}
            print(e["seq"], t, str(rest)[:300])
