"""Rollout files: CODEX_HOME, repeatable --data-path, newest first."""

from __future__ import annotations

import os
from pathlib import Path


def default_roots() -> list[Path]:
    return [Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"]


def rollouts(roots: list[Path] | None = None) -> list[Path]:
    found: list[Path] = []
    for root in roots or default_roots():
        if root.is_file():
            found.append(root)
        elif root.exists():
            found.extend(root.rglob("rollout-*.jsonl"))
    return sorted(set(found), key=lambda p: p.stat().st_mtime, reverse=True)
