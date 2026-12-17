"""The current 5-hour and weekly window from the newest official snapshot; stale or past-reset -> labelled estimate."""

from __future__ import annotations

from dataclasses import dataclass

from .parse import TokenEvent

STALE_AFTER_S = 900.0


@dataclass
class State:
    label: str
    used_pct: float
    resets_at: float | None
    window_minutes: int | None
    source: str  # official | estimate
    age_s: float


def current(events: list[TokenEvent], label: str, now: float, stale_after: float = STALE_AFTER_S) -> State | None:
    latest: tuple[float, TokenEvent, int] | None = None
    for e in events:
        for i, w in enumerate(e.limits):
            if w.label == label and (latest is None or e.ts >= latest[0]):
                latest = (e.ts, e, i)
    if latest is None:
        return None
    ts, e, i = latest
    w = e.limits[i]
    age = max(0.0, now - ts)
    if w.resets_at is not None and w.resets_at <= now:
        return State(label, 0.0, None, w.window_minutes, "estimate", max(0.0, now - w.resets_at))
    return State(label, w.used_pct, w.resets_at, w.window_minutes, "estimate" if age > stale_after else "official", age)


def history(events: list[TokenEvent], label: str, resets_at: float | None) -> list[tuple[float, float]]:
    """(time, used %) points of the current window, oldest first."""
    pts = []
    for e in events:
        for w in e.limits:
            if w.label == label and w.resets_at == resets_at:
                pts.append((e.ts, w.used_pct))
    return pts
