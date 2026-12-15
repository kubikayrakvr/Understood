"""Requests prepared on the computer, so the phone can take them to Gemini by itself (on the bus, say)
and bring the lessons back the next time it's on the same Wi-Fi."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import secrets
import time
from pathlib import Path

from . import changes, lesson, why

KEEP_DAYS = 30
# Prepared requests are written again when the instructions to Gemini change, not only when the code does.
WORDING = hashlib.sha256((Path(lesson.__file__).read_bytes())).hexdigest()[:8]


def _wording(state) -> str:
    return ("N" if state.d["agent_notes"] else "") + WORDING + hashlib.sha256(state.d["about"].encode()).hexdigest()[:4]


def current(state) -> dict | None:
    """The request covering everything changed since the last lessons. Stays the same while nothing changes."""
    with state.lock:
        cands = changes.candidates(state.d["folders"], state.d["taught"])[:6]
        if not cands:
            if state.d.pop("job", None) is not None:
                state.save()
            return None
        key = hashlib.sha256("|".join([_wording(state)] + [f"{c.path}:{c.file.digest}" for c in cands]).encode()).hexdigest()[:16]
        job = state.d.get("job")
        if job and job.get("key") == key:
            rec = _load(state, job["token"])
            if rec:
                return public(rec)
        parts = changes.bundle(cands)
        if not parts:
            return None
        notes = agent_notes(state, [c for c, _, _ in parts])
        token = "U" + secrets.token_hex(4).upper()
        rec = {"token": token, "key": key, "created": time.time(),
               "files": [c.label for c, _, _ in parts],
               "request": lesson.request(token, [(c.label, n, s) for c, n, s in parts], state.d["concepts"],
                                          state.d["feedback"], about=state.d["about"], notes=notes),
               "snapshot": {c.path: {"hash": c.file.digest, "source": c.file.text[:200_000]} for c, _, _ in parts}}
        (state.jobs_dir / f"{token}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        state.d["job"] = {"token": token, "key": key}
        state.save()
        _tidy(state)
        return public(rec)


def agent_notes(state, cands) -> str:
    """What was said around my agents' edits to these files; "" when that's off or can't be read."""
    if not state.d["agent_notes"]:
        return ""
    try:
        return why.notes(cands)
    except Exception:   # logs in a shape we don't know must not stop lessons
        return ""


def explore(state) -> list[dict]:
    """Requests on older code I never studied, for when nothing has changed. One file each."""
    with state.lock:
        before, now, out = state.d.get("explore") or {}, {}, []
        for c in changes.older(state.d["folders"], state.d["taught"]):
            old = before.get(c.path) or {}
            rec = _load(state, old.get("token", "")) if old.get("digest") == c.file.digest and old.get("wording") == _wording(state) else None
            if not rec:
                parts = changes.bundle([c])
                if not parts:
                    continue
                token = "U" + secrets.token_hex(4).upper()
                rec = {"token": token, "created": time.time(), "files": [c.label],
                       "request": lesson.request(token, [(c.label, "", parts[0][2])], state.d["concepts"],
                                                  state.d["feedback"], older=True, about=state.d["about"]),
                       "snapshot": {c.path: {"hash": c.file.digest, "source": c.file.text[:200_000]}}}
                (state.jobs_dir / f"{token}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
            now[c.path] = {"token": rec["token"], "digest": c.file.digest, "wording": _wording(state)}
            out.append(public(rec))
        if now != before:
            state.d["explore"] = now
            state.save()
        return out


def public(rec: dict) -> dict:
    return {k: rec[k] for k in ("token", "files", "request", "created")}


def accept(state, token: str, items: list) -> list[str]:
    """Lessons the phone made from a request. Re-checked here; returns the ids that are now stored."""
    token = re.sub(r"[^A-Za-z0-9]", "", str(token))[:20]
    rec = _load(state, token) if token else None
    saved = []
    with state.lock:
        for item in (items or [])[:5]:
            if not isinstance(item, dict):
                continue
            checked, _ = lesson.check(copy.deepcopy(item), balance=False)   # keep the phone's choice order
            if not checked:
                continue
            lid = re.sub(r"[^A-Za-z0-9_-]", "", str(item.get("id", "")))[:40] or secrets.token_hex(6)
            if not (state.lessons_dir / f"{lid}.json").exists():
                created = item.get("created") if isinstance(item.get("created"), str) else ""
                checked.update(id=lid, created=created[:19] or time.strftime("%Y-%m-%dT%H:%M:%S"),
                               source=str(item.get("source") or ", ".join(rec["files"] if rec else []))[:200],
                               made_on="phone")
                if item.get("series"):   # the topic it was made for, so the phone can group it
                    checked["series"] = re.sub(r"\s+", " ", str(item["series"])).strip()[:80]
                if re.fullmatch(r"[a-z]{2,3}", str(item.get("lang") or "")):   # written in this language, not English
                    checked["lang"] = item["lang"]
                state.add_lesson(checked)
            saved.append(lid)
        if saved and rec:
            for path, snap in rec["snapshot"].items():
                state.d["taught"][path] = snap
            (state.jobs_dir / f"{token}.json").unlink(missing_ok=True)
            if (state.d.get("job") or {}).get("token") == token:
                state.d.pop("job")
            state.save()
    return saved


def skip(state, token: str) -> bool:
    """I don't want lessons on this code: count it as taught so it stops coming up."""
    token = re.sub(r"[^A-Za-z0-9]", "", str(token))[:20]
    rec = _load(state, token) if token else None
    if not rec:
        return False
    with state.lock:
        for path, snap in rec["snapshot"].items():
            state.d["taught"][path] = snap
        (state.jobs_dir / f"{token}.json").unlink(missing_ok=True)
        if (state.d.get("job") or {}).get("token") == token:
            state.d.pop("job")
        state.save()
    return True


def add_feedback(state, items) -> int:
    n = 0
    with state.lock:
        for f in (items or [])[:50]:
            if isinstance(f, dict) and f.get("kind") in ("easy", "confusing"):
                state.d["feedback"].append({"lesson": str(f.get("lesson", ""))[:80], "step": str(f.get("step", ""))[:120],
                                            "kind": f["kind"]})
                n += 1
        state.d["feedback"] = state.d["feedback"][-30:]
        if n:
            state.save()
    return n


def _load(state, token):
    try:
        return json.loads((state.jobs_dir / f"{token}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _tidy(state):
    cutoff = time.time() - KEEP_DAYS * 86400
    for p in state.jobs_dir.glob("*.json"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
        except OSError:
            pass
