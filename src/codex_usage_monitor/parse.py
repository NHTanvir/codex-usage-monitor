"""Stream rollout JSONL into token events with their rate-limit snapshots. Only complete lines are consumed."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

TOKEN_KEYS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens")


@dataclass
class Window:
    label: str  # "5h" | "week" | "other"
    used_pct: float
    window_minutes: int | None
    resets_at: float | None


@dataclass
class TokenEvent:
    ts: float
    model: str
    total: dict[str, int]
    delta: dict[str, int] = field(default_factory=dict)
    limits: list[Window] = field(default_factory=list)
    file: str = ""

    @property
    def key(self) -> tuple[float, int, int, int]:
        return (
            self.ts,
            self.total.get("total_tokens", 0),
            self.total.get("input_tokens", 0),
            self.total.get("output_tokens", 0),
        )


def to_ts(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def label_for(minutes: int | None, fallback: str) -> str:
    if minutes is None:
        return fallback
    if minutes <= 360:
        return "5h"
    if minutes >= 6 * 24 * 60:
        return "week"
    return "other"


def parse_limits(raw: Any, ts: float) -> list[Window]:
    out: list[Window] = []
    if not isinstance(raw, dict):
        return out
    for slot, fallback in (("primary", "5h"), ("secondary", "week")):
        w = raw.get(slot)
        if not isinstance(w, dict) or "used_percent" not in w:
            continue
        minutes = w.get("window_minutes")
        resets = w.get("resets_at")
        if resets is None and isinstance(w.get("resets_in_seconds"), (int, float)):
            resets = ts + float(w["resets_in_seconds"])
        out.append(
            Window(
                label_for(int(minutes) if isinstance(minutes, (int, float)) else None, fallback),
                float(w["used_percent"]),
                int(minutes) if isinstance(minutes, (int, float)) else None,
                float(resets) if resets is not None else None,
            )
        )
    return out


def parse_text(text: str, file: str = "", model: str = "") -> tuple[list[TokenEvent], int]:
    """(events, bytes consumed). The model comes from the latest turn_context line."""
    end = text.rfind("\n")
    complete = text[: end + 1] if end != -1 else ""
    events: list[TokenEvent] = []
    for line in complete.splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        payload: dict[str, Any] = row["payload"] if isinstance(row.get("payload"), dict) else {}
        if row.get("type") == "turn_context" and payload.get("model"):
            model = str(payload["model"])
        elif row.get("type") == "event_msg" and payload.get("type") == "token_count":
            ts = to_ts(row.get("timestamp"))
            info: dict[str, Any] = payload["info"] if isinstance(payload.get("info"), dict) else {}
            total: dict[str, Any] = info["total_token_usage"] if isinstance(info.get("total_token_usage"), dict) else {}
            events.append(
                TokenEvent(
                    ts,
                    model,
                    {k: int(total.get(k) or 0) for k in TOKEN_KEYS},
                    {},
                    parse_limits(payload.get("rate_limits"), ts),
                    file,
                )
            )
    return events, len(complete.encode("utf-8"))


def with_deltas(events: list[TokenEvent], prev: dict[str, int] | None = None) -> None:
    """Fill each event's delta from this file's own cumulative totals; a drop in the counter means a reset."""
    last = dict(prev or dict.fromkeys(TOKEN_KEYS, 0))
    for e in events:
        reset = e.total["total_tokens"] < last["total_tokens"]
        e.delta = {k: (e.total[k] if reset else max(0, e.total[k] - last[k])) for k in TOKEN_KEYS}
        last = e.total
