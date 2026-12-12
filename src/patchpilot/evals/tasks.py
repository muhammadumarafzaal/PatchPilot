"""Task format (``task.yaml``) and loading."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class Task(BaseModel):
    id: str
    repo: str  # git URL, or a path relative to the task directory
    base_commit: str | None = None
    split: str = "dev"  # dev | heldout | external
    issue: str
    setup: list[str] = Field(default_factory=list)
    test_command: str = "python -m pytest -q -p no:cacheprovider"
    hidden_tests_dir: str = "tests"  # where hidden tests are copied when grading
    fail_to_pass: list[str]
    pass_to_pass: list[str] = Field(default_factory=list)
    timeout_seconds: int = 300

    dir: Path = Field(default=Path("."), exclude=True)

    @property
    def repo_source(self) -> str:
        if "://" in self.repo or self.repo.startswith("git@"):
            return self.repo
        return str((self.dir / self.repo).resolve())

    @property
    def hidden_tests(self) -> Path:
        return self.dir / "hidden_tests"

    @property
    def reference_patch(self) -> str:
        p = self.dir / "reference.patch"
        return p.read_text(encoding="utf-8") if p.is_file() else ""


def load_task(task_dir: Path) -> Task:
    data = yaml.safe_load((task_dir / "task.yaml").read_text(encoding="utf-8"))
    task = Task.model_validate(data)
    task.dir = task_dir.resolve()
    return task


def load_tasks(root: Path, split: str | None = None, ids: list[str] | None = None) -> list[Task]:
    tasks = [load_task(d) for d in sorted(root.iterdir()) if (d / "task.yaml").is_file()]
    if split and split != "all":
        tasks = [t for t in tasks if t.split == split]
    if ids:
        wanted = set(ids)
        tasks = [t for t in tasks if t.id in wanted]
        missing = wanted - {t.id for t in tasks}
        if missing:
            raise ValueError(f"unknown task ids: {sorted(missing)}")
    return tasks
