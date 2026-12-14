"""Workspace scanning and source redaction.

Only text source files are read, nothing is ever written to the workspace, and
lines that look like secrets or personal identifiers are dropped before any
excerpt leaves the machine.
"""
from __future__ import annotations

import difflib
import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

EXTENSIONS = set(
    "asm s inc py cpp cc c h hpp rs js mjs ts jsx tsx java kt go ino m vhd v sv cs "
    "swift rb php lua sh jl r scala dart zig".split())
IGNORED_DIRS = set(
    "node_modules build target dist vendor venv .venv env __pycache__ obj bin debug "
    "release out site-packages".split())
MAX_BYTES = 400_000

SECRET_LINE = re.compile(
    r"(?i)api[_-]?key|password|passwd|access_token|secret|bearer\s|private key|"
    r"(?:student|employee|öğrenci|ogrenci)[ _-]*(?:id|no|num)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
LONG_ID = re.compile(r"\b\d{8,12}\b")


@dataclass
class SourceFile:
    name: str        # path relative to the workspace, with forward slashes
    mtime: float
    digest: str
    text: str


def scan(root) -> dict[str, SourceFile]:
    out: dict[str, SourceFile] = {}
    if not root or not Path(root).is_dir():
        return out
    root = Path(root)
    for here, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in IGNORED_DIRS
                   and not (Path(here) / d).is_symlink()]
        for fname in files:
            p = Path(here) / fname
            if p.suffix.lower()[1:] not in EXTENSIONS or fname.startswith("."):
                continue
            if re.search(r"secret|credential|password|\.min\.", fname, re.I):
                continue
            try:
                if p.is_symlink():
                    continue
                st = p.stat()
                if not 0 < st.st_size < MAX_BYTES:
                    continue
                raw = p.read_bytes()
            except OSError:
                continue
            if b"\0" in raw:
                continue
            text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
            rel = p.relative_to(root).as_posix()
            out[rel] = SourceFile(rel, st.st_mtime, hashlib.sha256(raw).hexdigest(), text)
    return out


def first_change(new: str, old: str) -> int:
    """Zero-based index of the first changed line (0 when nothing to compare)."""
    if not old:
        return 0
    a, b = old.splitlines(), new.splitlines()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            return j1
    return 0


def diff_lines(new: str, old: str):
    """Line numbers (1-based) in ``new`` that were added or changed since ``old``."""
    a, b = old.splitlines(), new.splitlines()
    changed = set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag in ("replace", "insert"):
            changed.update(range(j1 + 1, j2 + 1))
    return sorted(changed)


def clean_lines(text: str, asm: bool = False):
    """Yield (line_no, line) pairs that are safe to share.

    Drops blank/decorative lines, private keys, and lines with credentials,
    e-mail addresses or long numeric identifiers. In assembly, a trailing
    ``; comment`` holding such data is cut instead of dropping the instruction.
    """
    lines = text.split("\n")
    # Some exports wrap every line with a trailing backslash; undo that.
    wrapped = sum(l.rstrip().endswith("\\") for l in lines) >= max(3, len(lines) * 0.7)
    in_key = False
    for i, line in enumerate(lines, 1):
        if wrapped:
            line = re.sub(r"\\\s*$", "", line)
        line = line.rstrip()
        if re.search(r"BEGIN .*PRIVATE KEY", line):
            in_key = True
        if in_key:
            if "END " in line and "PRIVATE KEY" in line:
                in_key = False
            continue
        if not line.strip() or re.fullmatch(r"\s*(;|//|#|--)[=_*~ -]*", line):
            continue
        if SECRET_LINE.search(line) or EMAIL.search(line) or LONG_ID.search(line):
            if asm and ";" in line:
                line = line.split(";")[0].rstrip()
                if not line.strip() or SECRET_LINE.search(line) or EMAIL.search(line) or LONG_ID.search(line):
                    continue
            else:
                continue
        yield i, line.expandtabs(4)


def excerpt(name: str, text: str, focus_line: int = 0, budget: int = 14_500) -> str:
    """Numbered, redacted excerpt that fits ``budget`` characters.

    Keeps the file header, then the region around ``focus_line`` (0-based),
    then fills remaining space outward.
    """
    asm = Path(name).suffix.lower() in (".asm", ".inc", ".s")
    rows = list(clean_lines(text, asm))
    if not rows:
        raise ValueError("Nothing shareable remains after filtering. Choose a different file.")
    pivot = min(range(len(rows)), key=lambda j: abs(rows[j][0] - focus_line - 1))
    chosen: dict[int, str] = {}
    left = budget

    def add(k):
        nonlocal left
        n, line = rows[k]
        if n in chosen:
            return
        if len(line) > 600:
            line = line[:600] + " … [line shortened]"
        row = f"L{n}  {line}"
        if len(row) + 1 <= left:
            chosen[n] = row
            left -= len(row) + 1

    for k in range(min(12, len(rows))):
        add(k)
    for k in range(max(0, pivot - 25), len(rows)):
        add(k)
        if left < 1200:
            break
    for k in range(pivot - 1, -1, -1):
        if left < 20:
            break
        add(k)
    for k in range(len(rows)):
        if left < 20:
            break
        add(k)
    body = "\n".join(chosen[n] for n in sorted(chosen))
    if len(chosen) < len(rows):
        body += f"\n[{len(rows) - len(chosen)} more lines omitted]"
    return body
