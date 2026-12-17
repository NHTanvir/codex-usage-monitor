# codex-usage-monitor: real-time Codex CLI usage monitor for the 5-hour and weekly rate limits

```
uvx codex-usage-monitor                 # live view, refreshed every 2 s
codex-usage-monitor --once --json       # one JSON snapshot; exit 3 at >= 80 %, 4 at >= 95 %, 5 when no data
codex-usage-monitor state --write ~/.cache/cxmon.json     # rewrites the JSON atomically each refresh (tmux, status bars)
codex-usage-monitor report              # tokens per day and model
```

```
5h    ███████░░░ 68% · resets 1h12m (Mon 18:30) · +14%/h · limit in ~2h15m (after reset: safe)
week  ██░░░░░░░░ 21% · resets 4d02h (Fri 09:10)
tokens this window:
  gpt-5-codex: input 1,203,400 · cached 4,810,000 · output 88,100
```

- **Official percentages.** `% used` and the reset time come from the newest `rate_limits` snapshot Codex writes into `<CODEX_HOME|~/.codex>/sessions/**/rollout-*.jsonl` (`primary`/`secondary` windows, classified by `window_minutes`: up to 6 h is the 5-hour window, about a week is weekly). A snapshot older than 15 minutes is shown as `estimate (age)`; after the reset time passes the window reads 0 % as an estimate until Codex writes a new snapshot. No plan-limit guessing.
- **Resumed sessions counted once.** Token deltas come from each rollout's own cumulative totals; events replayed into a resumed rollout are removed by (timestamp, totals).
- **Cheap refresh.** A per-file offset cache reads only appended bytes; a half-written last line is retried.
- **Stdlib only**, plain ANSI, no Rich or curses. No network except the opt-in price fetch.
- **Cost is optional.** `--prices my.toml` (`[models.<name>]` with `input`, `cached_input`, `output` in USD per million tokens) or `fetch-prices` then `--litellm` (a dated cached copy of LiteLLM's public JSON); `--currency EUR --fx 0.92` converts. Models without a price are listed, never counted as free.
- Config (optional) `~/.config/codex-usage-monitor/config.toml`: `warn`, `critical`, `tz`, `data_path = [...]`.

Exit codes: 0 ok, 2 usage, 3 >= warn, 4 >= critical, 5 no data found.

## Limits

- The Codex rollouts available while building this contained no `rate_limits` data, so the parser follows the documented protocol (`used_percent`, `window_minutes`, `resets_at`; `resets_in_seconds` also accepted) and fixtures only.
- The burn rate is an exponentially weighted slope of the last 30 minutes of snapshots; with fewer than two snapshots it shows nothing.

MIT licensed.
