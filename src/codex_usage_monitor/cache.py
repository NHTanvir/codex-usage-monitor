"""Per-file offset cache: a refresh reads only the bytes appended since last time."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .parse import TOKEN_KEYS, TokenEvent, parse_text, with_deltas


@dataclass
class FileState:
    offset: int = 0
    events: list[TokenEvent] = field(default_factory=list)
    model: str = ""


class Cache:
    def __init__(self) -> None:
        self.files: dict[Path, FileState] = {}
        self.bytes_read = 0

    def read(self, path: Path) -> list[TokenEvent]:
        size = path.stat().st_size
        state = self.files.get(path)
        if state is None or size < state.offset:
            state = FileState()
            self.files[path] = state
        if size > state.offset:
            with path.open("rb") as fh:
                fh.seek(state.offset)
                chunk = fh.read()
            self.bytes_read += len(chunk)
            events, consumed = parse_text(chunk.decode("utf-8", errors="replace"), str(path), state.model)
            prev = state.events[-1].total if state.events else dict.fromkeys(TOKEN_KEYS, 0)
            with_deltas(events, prev)
            state.events.extend(events)
            if events and events[-1].model:
                state.model = events[-1].model
            state.offset += len(chunk.decode("utf-8", errors="replace")[:consumed].encode("utf-8")) if consumed else 0
        return state.events
