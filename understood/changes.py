"""Decide what to teach next: the file whose untaught changes matter most."""
from __future__ import annotations

import difflib
import time
from dataclasses import dataclass
from pathlib import Path

from .scan import SourceFile, excerpt, scan

MAX_AGE_DAYS = 45


@dataclass
class Candidate:
    path: str          # absolute
    label: str         # folder/file for display
    file: SourceFile
    changed_lines: int
    first_change: int  # 0-based line index in the current text
    is_new: bool


def _diff(old: str, new: str):
    a, b = old.splitlines(), new.splitlines()
    changed, first = 0, None
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            changed += max(i2 - i1, j2 - j1)
            if first is None:
                first = j1
    return changed, first or 0


def candidates(folders, taught: dict, now: float | None = None):
    """Files changed since they were last taught, most worthwhile first."""
    now = now or time.time()
    out = []
    for folder in folders:
        for rel, f in scan(folder).items():
            path = str(Path(folder) / rel)
            prev = taught.get(path)
            if prev and prev.get("hash") == f.digest:
                continue
            if not prev and now - f.mtime > MAX_AGE_DAYS * 86400:
                continue
            if prev:
                n, first = _diff(prev.get("source", ""), f.text)
            else:
                n, first = f.text.count("\n") + 1, 0
            if n < 3:   # cosmetic edits aren't worth a lesson
                continue
            label = f"{Path(folder).name}/{rel}"
            out.append(Candidate(path, label, f, n, first, prev is None))
    # Recent work first; among equally recent files prefer larger changes.
    out.sort(key=lambda c: (-round(c.file.mtime / 3600), -min(c.changed_lines, 200)))
    return out


def mark_taught(state, cand: Candidate):
    state.d["taught"][cand.path] = {"hash": cand.file.digest, "source": cand.file.text[:200_000]}
    state.save()


def bundle(cands, budget: int = 36_000, max_files: int = 6):
    """Excerpts of the most recent changed files for one request: [(cand, note, excerpt)]."""
    picked = cands[:max_files]
    out, left = [], budget
    for i, c in enumerate(picked):
        share = min(14_500, max(2_500, left // (len(picked) - i)))
        try:
            src = excerpt(c.file.name, c.file.text, c.first_change, share)
        except ValueError:
            continue
        left -= len(src)
        note = "new file" if c.is_new else f"changed around line {c.first_change + 1}"
        out.append((c, note, src))
    return out
