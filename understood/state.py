"""Everything Understood remembers on this computer, in one JSON file plus a lessons folder."""
from __future__ import annotations

import json
import os
import platform
import secrets
import sys
import threading
import time
from pathlib import Path


def data_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Understood"
    return Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "understood"


class State:
    def __init__(self, base: Path | None = None):
        self.base = Path(base or data_dir())
        self.lessons_dir = self.base / "lessons"
        self.lessons_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_dir = self.base / "jobs"      # requests prepared for the phone to take to Gemini
        self.jobs_dir.mkdir(exist_ok=True)
        self.file = self.base / "understood.json"
        self.lock = threading.RLock()
        try:
            self.d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.d = {}
        d = self.d
        d.setdefault("id", secrets.token_hex(6))
        d.setdefault("name", platform.node() or "My computer")
        d.setdefault("folders", [])
        d.setdefault("agent_notes", False)   # use my coding agents' chats to explain why code is the way it is
        d.setdefault("about", "")       # what the reader does, so lessons use examples from their world
        d.setdefault("taught", {})      # absolute path -> {"hash", "source"}
        d.setdefault("devices", {})     # token -> {"name", "last_sync"}
        d.setdefault("concepts", [])    # titles already taught, newest last
        d.setdefault("feedback", [])    # {"lesson", "step", "kind"} from the phone, newest last
        self.save()

    def save(self):
        with self.lock:
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.file)

    # ---- lessons ---------------------------------------------------------
    def lessons(self):
        out = []
        for p in sorted(self.lessons_dir.glob("*.json")):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return sorted(out, key=lambda l: l.get("created", ""))

    def remove_lesson(self, lesson_id: str) -> bool:
        """Moved aside rather than deleted, so a lesson removed by mistake can be put back by hand."""
        lesson_id = "".join(c for c in str(lesson_id) if c.isalnum() or c in "_-")[:40]
        src = self.lessons_dir / f"{lesson_id}.json"
        if not lesson_id or not src.is_file():
            return False
        with self.lock:
            dest = self.base / "removed"
            dest.mkdir(exist_ok=True)
            src.replace(dest / src.name)
        return True

    def picked_up(self, lesson: dict) -> bool:
        """Whether a phone has fetched this lesson yet: made on a phone, or made before a phone's last sync."""
        if lesson.get("made_on") == "phone":
            return True
        try:
            made = time.mktime(time.strptime(lesson.get("created", "")[:19], "%Y-%m-%dT%H:%M:%S"))
        except (ValueError, OverflowError):
            return True   # no usable time: don't claim it's still waiting
        return any((d.get("last_sync") or 0) >= made for d in self.d["devices"].values())

    def add_lesson(self, lesson: dict):
        with self.lock:
            (self.lessons_dir / f"{lesson['id']}.json").write_text(
                json.dumps(lesson, ensure_ascii=False), encoding="utf-8")
            self.d["concepts"] = (self.d["concepts"] + [lesson["title"]])[-40:]
            self.save()
