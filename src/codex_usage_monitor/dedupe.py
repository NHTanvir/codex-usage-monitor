"""A resumed rollout replays earlier events; each (time, totals) is counted once, oldest file first."""

from __future__ import annotations

from .parse import TokenEvent


def dedupe(per_file: list[list[TokenEvent]]) -> list[TokenEvent]:
    seen: set[tuple[float, int, int, int]] = set()
    out: list[TokenEvent] = []
    ordered = sorted((evs for evs in per_file if evs), key=lambda evs: evs[0].ts)
    for evs in ordered:
        for e in evs:
            if e.key in seen:
                continue
            seen.add(e.key)
            out.append(e)
    return sorted(out, key=lambda e: e.ts)
