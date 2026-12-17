"""codex-usage-monitor: live (default) | --once | report | state"""

from __future__ import annotations

import argparse
import os
import sys
import time
import tomllib
from collections import defaultdict
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import __version__
from .cache import Cache
from .dedupe import dedupe
from .forecast import forecast
from .locate import rollouts
from .parse import TOKEN_KEYS, TokenEvent
from .prices import Rate, cost, fetch_litellm, load_litellm, load_toml
from .render import line, snapshot, tokens_line
from .windows import State, current, history


def config_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "codex-usage-monitor" / "config.toml"


def read_config() -> dict[str, Any]:
    p = config_path()
    if not p.exists():
        return {}
    return tomllib.loads(p.read_text(encoding="utf-8"))


def get_tz(name: str | None) -> tzinfo | None:
    if not name:
        return datetime.now().astimezone().tzinfo
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        raise ValueError(f"unknown timezone '{name}'") from None


def load_events(cache: Cache, roots: list[Path] | None) -> list[TokenEvent]:
    return dedupe([cache.read(p) for p in rollouts(roots)])


def window_tokens(events: list[TokenEvent], s: State | None, now: float) -> dict[str, dict[str, int]]:
    start = 0.0 if s is None or s.resets_at is None or not s.window_minutes else s.resets_at - s.window_minutes * 60
    by_model: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(TOKEN_KEYS, 0))
    for e in events:
        if start <= e.ts <= now:
            for k in TOKEN_KEYS:
                by_model[e.model][k] += e.delta.get(k, 0)
    return dict(by_model)


def build(events: list[TokenEvent], now: float, rates: dict[str, Rate], fx: float, currency: str) -> dict[str, Any]:
    wins = {"5h": current(events, "5h", now), "week": current(events, "week", now)}
    fcs = {
        k: forecast(history(events, k, s.resets_at), s.used_pct, s.resets_at, now) if s and s.resets_at else None
        for k, s in wins.items()
    }
    tokens = window_tokens(events, wins["5h"] or wins["week"], now)
    total_cost = None
    if rates:
        parts = {m: cost(t, m, rates, fx) for m, t in tokens.items()}
        total_cost = {
            "currency": currency,
            "total": round(sum(v for v in parts.values() if v is not None), 4),
            "unpriced": sorted(m for m, v in parts.items() if v is None),
        }
    five = fcs["5h"]
    return {
        "wins": wins,
        "fcs": fcs,
        "tokens": tokens,
        "burn": five.pct_per_hour if five else 0.0,
        "eta": five.eta_s if five else None,
        "cost": total_cost,
    }


def exit_code(wins: dict[str, State | None], warn: float, critical: float) -> int:
    present = [s for s in wins.values() if s is not None]
    if not present:
        return 5
    worst = max(s.used_pct for s in present)
    return 4 if worst >= critical else 3 if worst >= warn else 0


def render_text(b: dict[str, Any], now: float, tz: tzinfo | None, color: bool) -> str:
    out = [
        line(b["wins"]["5h"], "5h", b["fcs"]["5h"], now, tz, color),
        line(b["wins"]["week"], "week", b["fcs"]["week"], now, tz, color),
    ]
    rows = tokens_line(b["tokens"])
    if rows:
        out += ["tokens this window:", *rows]
    if b["cost"]:
        out.append(
            f"cost ({b['cost']['currency']}): {b['cost']['total']:.2f}"
            + (f"  (no price for: {', '.join(b['cost']['unpriced'])})" if b["cost"]["unpriced"] else "")
        )
    return "\n".join(out)


def report(events: list[TokenEvent], tz: tzinfo | None) -> str:
    days: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: dict.fromkeys(TOKEN_KEYS, 0))
    for e in events:
        day = datetime.fromtimestamp(e.ts, tz or UTC).strftime("%Y-%m-%d")
        for k in TOKEN_KEYS:
            days[(day, e.model)][k] += e.delta.get(k, 0)
    rows = ["day         model                      input      cached      output"]
    for (day, model), t in sorted(days.items()):
        fresh = max(0, t["input_tokens"] - t["cached_input_tokens"])
        rows.append(f"{day}  {model[:24]:<24} {fresh:>10,} {t['cached_input_tokens']:>11,} {t['output_tokens']:>11,}")
    return "\n".join(rows)


def atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="codex-usage-monitor",
        description="Codex CLI 5-hour and weekly rate limits, live, from local session files.",
    )
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("command", nargs="?", choices=["live", "report", "state", "fetch-prices"], default="live")
    p.add_argument("--once", action="store_true", help="print once and exit (exit code reflects --warn/--critical)")
    p.add_argument("--json", action="store_true", help="with --once: JSON snapshot")
    p.add_argument("--data-path", action="append", type=Path, default=None, help="rollout folder or file (repeatable)")
    p.add_argument("--warn", type=float)
    p.add_argument("--critical", type=float)
    p.add_argument("--tz")
    p.add_argument("--interval", type=float, default=2.0)
    p.add_argument("--write", type=Path, help="state: JSON file rewritten atomically on every refresh")
    p.add_argument(
        "--prices", type=Path, help="TOML with [models.<name>] input / cached_input / output USD per million tokens"
    )
    p.add_argument("--litellm", action="store_true", help="use the cached LiteLLM price copy (see fetch-prices)")
    p.add_argument("--currency", default="USD")
    p.add_argument("--fx", type=float, default=1.0, help="multiply USD by this to get --currency")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        cfg = read_config()
        warn = args.warn if args.warn is not None else float(cfg.get("warn", 80))
        critical = args.critical if args.critical is not None else float(cfg.get("critical", 95))
        tz = get_tz(args.tz or cfg.get("tz"))
        roots = args.data_path or ([Path(p) for p in cfg["data_path"]] if cfg.get("data_path") else None)
        if args.command == "fetch-prices":
            print(fetch_litellm())
            return 0
        rates: dict[str, Rate] = {}
        note = ""
        if args.prices:
            rates = load_toml(args.prices)
        elif args.litellm:
            rates, snap = load_litellm()
            note = (
                f"prices: LiteLLM snapshot {snap}"
                if snap
                else "no cached prices; run: codex-usage-monitor fetch-prices"
            )
    except (ValueError, OSError, KeyError, tomllib.TOMLDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    cache = Cache()
    color = sys.stdout.isatty() and not os.environ.get("NO_COLOR")

    def once() -> tuple[dict[str, Any], float, list[TokenEvent]]:
        now = time.time()
        events = load_events(cache, roots)
        return build(events, now, rates, args.fx, args.currency), now, events

    if args.command == "report":
        _, _, events = once()
        print(report(events, tz))
        return 0 if events else 5
    if args.command == "state" or args.once:
        b, now, _ = once()
        text = (
            snapshot(now, b["wins"], b["fcs"], b["burn"], b["eta"], b["tokens"], b["cost"])
            if (args.json or args.command == "state")
            else render_text(b, now, tz, color)
        )
        if args.command == "state" and args.write:
            atomic_write(args.write, text + "\n")
            if args.once:
                return exit_code(b["wins"], warn, critical)
        elif args.once or args.command == "state":
            print(text)
            if args.once or not args.write:
                return exit_code(b["wins"], warn, critical)
    if note:
        print(note, file=sys.stderr)
    try:
        while True:
            b, now, _ = once()
            if args.command == "state" and args.write:
                atomic_write(
                    args.write, snapshot(now, b["wins"], b["fcs"], b["burn"], b["eta"], b["tokens"], b["cost"]) + "\n"
                )
            else:
                sys.stdout.write("\x1b[2J\x1b[H" if sys.stdout.isatty() else "")
                print(render_text(b, now, tz, color))
                sys.stdout.flush()
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
