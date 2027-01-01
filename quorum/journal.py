"""Append-only journal (JSONL) of everything the simulator did and why."""
from __future__ import annotations

import json
from pathlib import Path


class Journal:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.entries: list[dict] = []
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    self.entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    def add(self, session: str | None, kind: str, text: str, **data) -> dict:
        e = {"session": session, "kind": kind, "text": text, **data}
        self.entries.append(e)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as fh:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")
        return e

    def clear(self) -> None:
        self.entries = []
        if self.path.exists():
            self.path.unlink()

    def since(self, session: str | None) -> list[dict]:
        if session is None:
            return list(self.entries)
        out, seen = [], False
        for e in self.entries:
            if e.get("session") == session:
                seen = True
            if seen:
                out.append(e)
        return out