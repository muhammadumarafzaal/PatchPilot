"""A planner_reviewer run survives a hard process kill and resumes in a new process."""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

SCRIPT = textwrap.dedent(
    """
    import json, os, sys
    from pathlib import Path
    sys.path.insert(0, {tests!r})
    from test_graph import NodeFake, happy_scripts, local, REPO, ISSUE
    from patchpilot.agent.graph import resume_graph_run
    from patchpilot.agent.runner import run_issue
    from patchpilot.config import LimitsConfig, Settings

    phase, tmp = sys.argv[1], Path(sys.argv[2])
    settings = Settings(runs_dir=tmp / "runs", checkpoint_url=f"sqlite:///{{tmp / 'cp.sqlite'}}",
                        limits=LimitsConfig(test_timeout_seconds=120))
    scripts = happy_scripts()
    if phase == "first":
        scripts["edit"] = [lambda msgs: os._exit(9)]  # hard kill in the middle of the edit node
        run_issue(settings, REPO, ISSUE, "planner_reviewer", model=NodeFake(scripts),
                  sandbox_factory=local, setup=[])
    else:
        run_id = next(p.name for p in (tmp / "runs").iterdir() if p.is_dir())
        model = NodeFake(scripts)
        result = resume_graph_run(settings, run_id, model, local, None, auto_approve=True)
        print(json.dumps({{"status": result["status"], "calls": dict(model.node_calls)}}))
    """
)


def test_resume_after_process_kill(tmp_path: Path) -> None:
    script = SCRIPT.format(tests=str(Path(__file__).parent))
    first = subprocess.run(
        [sys.executable, "-c", script, "first", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert first.returncode == 9, first.stderr[-2000:]
    second = subprocess.run(
        [sys.executable, "-c", script, "second", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert second.returncode == 0, second.stderr[-2000:]
    out = json.loads(second.stdout.strip().splitlines()[-1])
    assert out["status"] == "approved"
    assert set(out["calls"]) == {"edit", "review"}  # explore, plan and reproduce were not redone
