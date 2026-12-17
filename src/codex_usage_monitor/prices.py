"""Optional cost: your own TOML, or a cached dated copy of LiteLLM's public price JSON (fetched only when asked)."""

from __future__ import annotations

import json
import os
import tomllib
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

URL = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"


@dataclass
class Rate:
    input: float  # USD per token
    cached: float
    output: float


def cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "codex-usage-monitor"


def load_toml(path: Path) -> dict[str, Rate]:
    """[models.<name>] input / cached_input / output in USD per million tokens."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out: dict[str, Rate] = {}
    for name, m in (data.get("models") or {}).items():
        inp = float(m["input"]) / 1e6
        out[name] = Rate(inp, float(m.get("cached_input", m["input"])) / 1e6, float(m["output"]) / 1e6)
    return out


def fetch_litellm() -> Path:
    cache_dir().mkdir(parents=True, exist_ok=True)
    dest = cache_dir() / f"litellm-{date.today().isoformat()}.json"
    with urllib.request.urlopen(URL, timeout=30) as resp:  # noqa: S310
        raw: dict[str, Any] = json.load(resp)
    keep = {
        k: {f: v[f] for f in ("input_cost_per_token", "output_cost_per_token", "cache_read_input_token_cost") if f in v}
        for k, v in raw.items()
        if isinstance(v, dict) and "input_cost_per_token" in v
    }
    dest.write_text(json.dumps({"snapshot": date.today().isoformat(), "models": keep}), encoding="utf-8")
    return dest


def load_litellm(path: Path | None = None) -> tuple[dict[str, Rate], str]:
    files = sorted(cache_dir().glob("litellm-*.json")) if path is None else [path]
    if not files:
        return {}, ""
    data = json.loads(files[-1].read_text(encoding="utf-8"))
    out = {
        k: Rate(
            float(v["input_cost_per_token"]),
            float(v.get("cache_read_input_token_cost", v["input_cost_per_token"])),
            float(v.get("output_cost_per_token", 0)),
        )
        for k, v in data["models"].items()
        if "output_cost_per_token" in v
    }
    return out, str(data.get("snapshot", ""))


def cost(tokens: dict[str, int], model: str, rates: dict[str, Rate], fx: float = 1.0) -> float | None:
    r = rates.get(model) or rates.get(model.split("/")[-1])
    if r is None:
        return None
    fresh = max(0, tokens.get("input_tokens", 0) - tokens.get("cached_input_tokens", 0))
    return (
        fresh * r.input + tokens.get("cached_input_tokens", 0) * r.cached + tokens.get("output_tokens", 0) * r.output
    ) * fx
