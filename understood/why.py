"""Why my coding agent wrote it that way: what was said around its edits to a file.

Claude Code and Codex keep their chats on this computer. For a file that changed, this finds the moments an agent
edited it and keeps two things from each: what I asked for, and how the agent explained what it did. Nothing else from
those chats is used, private-looking parts are removed, and it only runs when it's switched on.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from .scan import EMAIL, LONG_ID, SECRET_LINE, redact

_CHAT = re.compile(r'"role": ?"(?:user|assistant)"|"type": ?"(?:response_item|session_meta|turn_context)"')
# Sentences that give a reason. Only a preference: in other languages it falls back to how the explanation begins.
_REASON = re.compile(r"(?i)\b(?:because|since|so that|so it|instead of|rather than|otherwise|to avoid|the reason|that's why|which means|"
                     r"çünkü|yerine|böylece|aksi halde|bu yüzden|weil|damit|statt|porque|en vez de|parce que|au lieu de)\b")
MAX_SECONDS = 3.0        # the phone is waiting for an answer while this runs
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
_PRIVATE = re.compile(r"https?://\S+|\b(?:\d{1,3}\.){3}\d{1,3}\b|\+?\d[\d ()-]{8,}\d|"
                      r"\b(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{20,}\b")
_PATH = re.compile(r"""(?<![A-Za-z])[A-Za-z]:[\\/](?:[^\\/:*?"'`<>|\n]+[\\/])*[^\\/:*?"'`<>|\s]*|(?<![\w:/.])(?:~|/(?:home|Users|mnt|[a-z]))/[^\s"'`<>|]*""")
# A shell command that changes a file, as opposed to one that only looks at it.
_WRITES = re.compile(r"write_text|write_bytes|open\([^)]*['\"][wa]|sed -i|>>?\s*[\"']?[\w./~$-]|Set-Content|Out-File|\brep\(|git apply|apply_patch")


def notes(cands, home: Path | None = None, limit: int = 2_400) -> str:
    """For the changed files: "net.py\\nI asked: ...\\nThe agent said: ..." or "" when there's nothing."""
    home = Path(home or Path.home())
    stop = time.monotonic() + MAX_SECONDS
    wanted = {_norm(c.path): c for c in cands}
    if not wanted:
        return ""
    oldest = min(c.file.mtime for c in cands) - 86_400
    found: dict[str, list] = {}
    for log, reader in _logs(home, oldest):
        if time.monotonic() > stop:
            break
        try:
            with open(log, encoding="utf-8", errors="replace") as f:
                for path, at, asked, said in reader(f, wanted, stop):
                    found.setdefault(path, []).append((at, asked, said))
        except OSError:
            continue
    out, size = [], 0
    for path, c in wanted.items():
        seen, rows = set(), []
        turns = sorted(found.get(path, []), key=lambda x: x[0], reverse=True)
        # Turns that explain something come first; newest first among equals.
        for _, asked, said in sorted(turns, key=lambda x: not _REASON.search(x[2])):
            asked, said = clean(asked, 300), reasons(said, 450)
            if len(asked) < 25:   # "yes", "go on"
                asked = ""
            if not said or (asked, said) in seen:
                continue
            seen.add((asked, said))
            rows.append("\n".join(x for x in (asked and "I asked: " + asked, said and "The agent said: " + said) if x))
            if len(rows) == 3:
                break
        if rows:
            part = f"[{c.label.split('/')[-1]}]\n" + "\n".join(reversed(rows))
            if size + len(part) > limit:
                break
            out.append(part)
            size += len(part)
    return "\n".join(out)


def reasons(text: str, limit: int) -> str:
    """The sentences that say why, each with the one before it; the opening if there are none."""
    s = re.split(r"(?<=[.!?])\s+", clean(text, 20_000))
    keep = sorted({k for i, x in enumerate(s) if _REASON.search(x) for k in (i - 1, i) if k >= 0})
    out = ""
    for k in keep or range(len(s)):
        if len(out) + len(s[k]) + 1 > limit:
            break
        out += (" " if out else "") + s[k]
    return out


def clean(text: str, limit: int) -> str:
    """Plain sentences only: no code, addresses, names of folders, keys, numbers that identify someone."""
    text = re.sub(r"```.*?(?:```|\Z)", " ", text or "", flags=re.S)
    text = re.sub(r"<[^<>\n]{1,200}>", " ", text)
    text = _PATH.sub(lambda m: re.split(r"[\\/]", m.group().rstrip("\\/.,;:)"))[-1], text)
    me = _my_names()
    keep = []
    for s in re.split(r"(?<=[.!?])\s+|\n+", text):
        if SECRET_LINE.search(s) or EMAIL.search(s) or LONG_ID.search(s) or _PRIVATE.search(s) or redact(s) != s:
            continue
        if me and re.search(rf"\b(?:{me})\b", s, re.I):
            continue
        s = re.sub(r"\s+", " ", re.sub(r"[*`#>|]+", "", s)).strip(" -")
        if s:
            keep.append(s)
    out = ""
    for s in keep:
        if len(out) + len(s) + 1 > limit:
            break
        out += (" " if out else "") + s
    return out


def _my_names() -> str:
    """My account name and the name git signs with, as a pattern."""
    words = [Path.home().name]
    try:
        m = re.search(r"^\s*name\s*=\s*(.+)$", (Path.home() / ".gitconfig").read_text(encoding="utf-8", errors="replace"), re.M)
        words += m.group(1).split() if m else []
    except OSError:
        pass
    return "|".join(re.escape(w.strip('"')) for w in words if len(w) > 2)


def _norm(p) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def _logs(home: Path, oldest: float):
    found = [(p, _claude) for p in (home / ".claude" / "projects").glob("*/*.jsonl")]
    found += [(p, _codex) for p in (home / ".codex" / "sessions").rglob("*.jsonl")]
    dated = []
    for p, r in found:
        try:
            m = p.stat().st_mtime
        except OSError:
            continue
        if m >= oldest:
            dated.append((m, p, r))
    return [(p, r) for _, p, r in sorted(dated, key=lambda x: x[0], reverse=True)]


def _texts(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict)
                     and b.get("type") in ("text", "input_text", "output_text") and isinstance(b.get("text"), str))


def _typed(text: str) -> str:
    """What I typed; context the tools add around it starts with a tag."""
    text = re.sub(r"<([a-zA-Z_-]+)[^>]*>.*?</\1>", " ", text, flags=re.S).strip()
    return "" if text.startswith(("<", "# AGENTS.md", "Caveat:", "[Request interrupted", "This session is being continued")) else text


def _rows(f, stop):
    for line in f:
        if time.monotonic() > stop:
            return
        # Only the chat itself; skips the bulky records in between without reading them.
        if len(line) > 1_000_000 or line.startswith('{"type":"api-') or not _CHAT.search(line, 0, 4000):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict):
            yield d


class _Turn:
    """One request of mine and everything the agent said and changed until the next one."""
    def __init__(self, asked=""):
        self.asked, self.said, self.before, self.at, self.files = asked, "", {}, "", []

    def edit(self, path, at):
        if path not in self.files:
            self.files.append(path)
            self.before[path] = self.said
        self.at = at

    def rows(self):
        for p in self.files:
            # The closing message explains best; what was said right before the edit is the fallback.
            yield p, self.at, self.asked, self.said if len(self.said) > 80 else self.before[p]


def _touched(command: str, wanted) -> list[str]:
    """Files a shell command writes to. By name only, so a name two changed files share is left out."""
    if not _WRITES.search(command):
        return []
    names = [os.path.basename(p) for p in wanted]
    low = os.path.normcase(command)
    return [p for p in wanted if names.count(os.path.basename(p)) == 1
            and re.search(r"(?<![\w.-])" + re.escape(os.path.basename(p)) + r"(?![\w-])", low)]


def _claude(f, wanted, stop):
    turn = _Turn()
    for d in _rows(f, stop):
        m = d.get("message")
        if not isinstance(m, dict) or d.get("isSidechain") or d.get("isMeta") or d.get("isCompactSummary"):
            continue
        content, at = m.get("content"), str(d.get("timestamp") or "")
        if d.get("type") == "user":
            t = _typed(_texts(content))
            if t:
                yield from turn.rows()
                turn = _Turn(t)
        elif d.get("type") == "assistant":
            turn.said = _texts(content) or turn.said
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict) or b.get("type") != "tool_use":
                    continue
                i = b.get("input") if isinstance(b.get("input"), dict) else {}
                if b.get("name") in EDIT_TOOLS:
                    p = _norm(i.get("file_path") or i.get("notebook_path") or "")
                    if p in wanted:
                        turn.edit(p, at)
                elif b.get("name") in ("Bash", "PowerShell"):
                    for p in _touched(str(i.get("command") or ""), wanted):
                        turn.edit(p, at)
    yield from turn.rows()


def _codex(f, wanted, stop):
    turn, cwd = _Turn(), ""
    for d in _rows(f, stop):
        p, at = d.get("payload"), str(d.get("timestamp") or "")
        if not isinstance(p, dict):
            continue
        cwd = p["cwd"] if isinstance(p.get("cwd"), str) else cwd
        if p.get("type") == "message":
            t = _texts(p.get("content"))
            if p.get("role") == "user" and _typed(t):
                yield from turn.rows()
                turn = _Turn(_typed(t))
            elif p.get("role") == "assistant":
                turn.said = t or turn.said
        elif p.get("type") in ("custom_tool_call", "function_call"):
            body = str(p.get("input") or p.get("arguments") or "")
            names = re.findall(r"\*\*\* (?:Update|Add) File: (.+?)(?:\\n|\\r|\n|\"|$)", body)
            for name in names:
                path = _norm(Path(cwd) / name.replace("\\\\", "\\").strip())
                if path in wanted:
                    turn.edit(path, at)
            if not names and _norm(cwd or "?") and any(w.startswith(_norm(cwd)) for w in wanted):
                for path in _touched(body, wanted):
                    turn.edit(path, at)
    yield from turn.rows()


def available(home: Path | None = None) -> bool:
    home = Path(home or Path.home())
    return (home / ".claude" / "projects").is_dir() or (home / ".codex" / "sessions").is_dir()
