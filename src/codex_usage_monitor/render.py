"""Plain ANSI live view, a compact line, and the JSON snapshot. No TUI library."""

from __future__ import annotations

import json
from datetime import datetime, tzinfo
from typing import Any

from .forecast import Forecast
from .windows import State


def bar(pct: float, width: int = 10) -> str:
    n = round(max(0.0, min(100.0, pct)) / 100 * width)
    return "█" * n + "░" * (width - n)


def hm(seconds: float) -> str:
    s = max(0, int(seconds))
    h, m = divmod(s // 60, 60)
    return f"{h}h{m:02d}m" if h else f"{m}m"


def paint(on: bool, pct: float, text: str) -> str:
    if not on:
        return text
    code = "31" if pct >= 90 else "33" if pct >= 70 else "32"
    return f"\x1b[{code}m{text}\x1b[0m"


def line(s: State | None, label: str, f: Forecast | None, now: float, tz: tzinfo | None, color: bool) -> str:
    if s is None:
        return f"{label:<5} no rate-limit snapshot found"
    resets = (
        "reset passed"
        if s.resets_at is None
        else f"resets {hm(s.resets_at - now)} ({datetime.fromtimestamp(s.resets_at, tz).strftime('%a %H:%M')})"
    )
    tag = "" if s.source == "official" else f" estimate ({hm(s.age_s)} old)"
    out = f"{label:<5} {paint(color, s.used_pct, bar(s.used_pct))} {s.used_pct:.0f}% · {resets}{tag}"
    if f and f.pct_per_hour > 0:
        out += f" · +{f.pct_per_hour:.0f}%/h"
        if f.eta_s is not None:
            out += f" · limit in ~{hm(f.eta_s)}" + (" (after reset: safe)" if f.safe_before_reset else "")
    return out


def tokens_line(by_model: dict[str, dict[str, int]]) -> list[str]:
    rows = []
    for model, t in sorted(by_model.items(), key=lambda kv: -kv[1].get("total_tokens", 0)):
        fresh = max(0, t.get("input_tokens", 0) - t.get("cached_input_tokens", 0))
        rows.append(
            f"  {model or '?'}: input {fresh:,} · cached {t.get('cached_input_tokens', 0):,} · output {t.get('output_tokens', 0):,}"
        )
    return rows


def snapshot(
    now: float,
    wins: dict[str, State | None],
    forecasts: dict[str, Forecast | None],
    burn: float,
    eta_limit: float | None,
    tokens: dict[str, dict[str, int]],
    cost: dict[str, Any] | None,
) -> str:
    def w(s: State | None) -> dict[str, Any] | None:
        if s is None:
            return None
        return {"used_pct": round(s.used_pct, 2), "resets_at": s.resets_at, "source": s.source, "age_s": round(s.age_s)}

    return json.dumps(
        {
            "version": 1,
            "at": datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds"),
            "windows": {k: w(v) for k, v in wins.items()},
            "burn_pct_per_h": round(burn, 2),
            "eta_limit": None if eta_limit is None else round(eta_limit),
            "tokens": tokens,
            "cost": cost,
        },
        indent=2,
    )
