"""Workspace scanning and source redaction.

Only text source files are read, nothing is ever written to the workspace, and
lines that look like secrets or personal identifiers are dropped before any
excerpt leaves the machine.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

EXTENSIONS = set(
    "asm s inc py cpp cc c h hpp rs js mjs ts jsx tsx java kt go ino m vhd v sv cs "
    "swift rb php lua sh jl r scala dart zig cu cuh ipynb "
    "launch urdf xacro msg srv action".split())
ALSO = (".launch.xml", ".launch.yaml", ".launch.yml")   # ROS 2; plain XML and YAML are mostly settings
INTERFACES = (".msg", ".srv", ".action")                # a few field names each: context, not a lesson on their own
IGNORED_DIRS = set(
    "node_modules build target dist vendor venv .venv env __pycache__ obj bin debug "
    "release out site-packages".split())
# Built copies of a ROS workspace's own files. Only when the build tools marked the folder, since "install" can be anyone's.
BUILT = {"install", "install_isolated", "devel", "devel_isolated", "log"}
BUILT_MARKS = {"COLCON_IGNORE", "CATKIN_IGNORE", ".catkin"}
MAX_BYTES = 400_000
MAX_NOTEBOOK = 30_000_000   # nearly all of a big notebook is pictures in its outputs, which aren't read

SECRET_LINE = re.compile(
    r"(?i)api[_-]?key|password|passwd|access_token|secret|bearer\s|private key|"
    r"(?:student|employee|öğrenci|ogrenci)[ _-]*(?:id|no|num)|"
    # The keys themselves, as in login("hf_..."): Hugging Face, OpenAI, GitHub, Google, AWS, Weights & Biases.
    r"\bhf_\w{20,}|\bsk-[\w-]{20,}|\bgh[a-z]_\w{20,}|\bgithub_pat_\w{20,}|\bAIza[\w-]{30,}|\bAKIA[0-9A-Z]{16}\b|"
    r"\b[0-9a-f]{40}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
LONG_ID = re.compile(r"(?<!\d\.)\b\d{8,12}\b")   # not the decimals of 0.00012345678


@dataclass
class SourceFile:
    name: str        # path relative to the workspace, with forward slashes
    mtime: float
    digest: str
    text: str


CELL, NOTES = "# %%", "# %% notes"   # how a notebook's cells start once it's plain text
_notebooks: dict = {}                # big files: only read again when they change


def is_notebook(name: str) -> bool:
    return name.lower().endswith(".ipynb")


def notebook(raw: bytes) -> str | None:
    """A notebook as plain code: its cells in order, my notes as comments, nothing of the outputs."""
    try:
        nb = json.loads(raw.decode("utf-8-sig", errors="replace"))
        cells = nb.get("cells") or [c for w in nb.get("worksheets") or [] for c in w.get("cells") or []]   # old format
        out = []
        for c in cells:
            src = c.get("source") or c.get("input") or ""
            src = (src if isinstance(src, str) else "".join(src)).replace("\r\n", "\n").rstrip("\n")
            if c.get("cell_type") == "code":
                out += [CELL, src]
            else:
                src = re.sub(r"data:[\w/+.-]+;base64,[A-Za-z0-9+/=\s]+", "", src)   # pasted pictures
                out += [NOTES] + [("# " + l).rstrip() for l in src.split("\n")]
        return "\n".join(out)
    except (ValueError, AttributeError, TypeError, RecursionError):
        return None


def source(name: str, mtime: float, raw: bytes) -> SourceFile | None:
    """None when there's nothing to read in it."""
    if is_notebook(name):
        text = notebook(raw)
        if text is None:
            return None
        raw = text.encode("utf-8", "replace")   # running a notebook again changes the file, but not the code
    else:
        text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    return SourceFile(name, mtime, hashlib.sha256(raw).hexdigest(), text)


def scan(root) -> dict[str, SourceFile]:
    out: dict[str, SourceFile] = {}
    if not root or not Path(root).is_dir():
        return out
    root = Path(root)
    for here, dirs, files in os.walk(root):
        if Path(here).name.lower() in BUILT and BUILT_MARKS & set(files):
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in IGNORED_DIRS
                   and not (Path(here) / d).is_symlink()]
        for fname in files:
            p = Path(here) / fname
            if fname.startswith(".") or (p.suffix.lower()[1:] not in EXTENSIONS and not fname.lower().endswith(ALSO)):
                continue
            if re.search(r"secret|credential|password|\.min\.", fname, re.I):
                continue
            try:
                if p.is_symlink():
                    continue
                st = p.stat()
                nb = is_notebook(fname)
                if not 0 < st.st_size < (MAX_NOTEBOOK if nb else MAX_BYTES):
                    continue
                rel, stamp = p.relative_to(root).as_posix(), (st.st_mtime, st.st_size)
                f = None
                if nb and _notebooks.get(p, (None,))[0] == stamp:
                    f = _notebooks[p][1] and replace(_notebooks[p][1], name=rel)
                else:
                    raw = p.read_bytes()
                    if b"\0" not in raw:
                        f = source(rel, st.st_mtime, raw)
                    if nb:
                        _notebooks[p] = (stamp, f)
            except OSError:
                continue
            if f and len(f.text) < MAX_BYTES:
                out[rel] = f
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


def cells(text: str) -> dict[int, int]:
    """Which cell of a notebook (from 1) each line of its plain text is in."""
    out, n = {}, 0
    for i, line in enumerate(text.split("\n"), 1):
        n += line in (CELL, NOTES)
        out[i] = n
    return out


def excerpt(name: str, text: str, focus_line: int = 0, budget: int = 14_500) -> str:
    """Numbered, redacted excerpt that fits ``budget`` characters.

    Keeps the file header, then the region around ``focus_line`` (0-based),
    then fills remaining space outward.
    """
    asm = Path(name).suffix.lower() in (".asm", ".inc", ".s")
    rows = list(clean_lines(text, asm))
    cell_of = cells(text) if is_notebook(name) else {}
    rows = [r for r in rows if r[0] not in cell_of or r[1] not in (CELL, NOTES)]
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
    body, cell = "", 0
    for n in sorted(chosen):
        if cell_of.get(n, cell) != cell:   # line numbers mean nothing in a notebook; cells do
            cell = cell_of[n]
            body += f"# %% cell {cell}\n"
        body += chosen[n] + "\n"
    body = body[:-1]
    if len(chosen) < len(rows):
        body += f"\n[{len(rows) - len(chosen)} more lines omitted]"
    return body
