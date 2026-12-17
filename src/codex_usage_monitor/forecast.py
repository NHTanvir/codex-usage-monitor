"""Burn rate (EWMA over the last 30 minutes) and time to 100 %, aware of the reset."""

from __future__ import annotations

from dataclasses import dataclass

LOOKBACK_S = 1800.0
ALPHA = 0.5


@dataclass
class Forecast:
    pct_per_hour: float
    eta_s: float | None  # seconds until 100 %, None when not burning
    safe_before_reset: bool | None


def burn_rate(points: list[tuple[float, float]], now: float) -> float:
    pts = [p for p in points if now - p[0] <= LOOKBACK_S]
    if len(pts) < 2:
        return 0.0
    rate: float | None = None
    for (t0, p0), (t1, p1) in zip(pts, pts[1:], strict=False):
        if t1 <= t0:
            continue
        r = max(0.0, (p1 - p0) / (t1 - t0) * 3600.0)
        rate = r if rate is None else ALPHA * r + (1 - ALPHA) * rate
    return rate or 0.0


def forecast(points: list[tuple[float, float]], used_pct: float, resets_at: float | None, now: float) -> Forecast:
    rate = burn_rate(points, now)
    if rate <= 0:
        return Forecast(0.0, None, None)
    eta = max(0.0, (100.0 - used_pct) / rate * 3600.0)
    safe = None if resets_at is None else eta > (resets_at - now)
    return Forecast(rate, eta, safe)
