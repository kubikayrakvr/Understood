"""The desktop window: one button that turns your latest work into a phone lesson."""
from __future__ import annotations

import json
import os
import queue
import secrets
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox

from . import changes, jobs, lesson, qr, why
from .net import PORT, PhoneLink, lan_address
from .scan import excerpt, source
from .state import State

PAPER, INK, MUTE, TEAL, LINE, TINT = "#FAF9F5", "#1F282B", "#56625F", "#185F56", "#DCE2DF", "#E3EEEA"
GEMINI = "https://gemini.google.com/app"
SERIF, SANS = ("Georgia",), ("Segoe UI",) if sys.platform == "win32" else ("DejaVu Sans",)


SCALE = 1.0  # screen pixels per 1/96 inch; set once the window exists


def px(n):
    return int(n * SCALE)


def font(size, weight="normal", family=SANS):
    return (family[0], size, weight)


def ago(t):
    if not t:
        return "never"
    s = time.time() - t
    if s < 90:
        return "just now"
    if s < 5400:
        return f"{int(s // 60)} min ago"
    if s < 86400 * 2:
        return f"{int(s // 3600)} h ago"
    return f"{int(s // 86400)} days ago"


class App:
    def __init__(self, root: tk.Tk, state: State, background=False):
        self.r, self.s = root, state
        self.events: queue.Queue = queue.Queue()
        self.token = None
        self.waiting_since = 0
        self.fix_rounds = 0
        self.fallback = None
        self.request_text = self.source_text = ""
        self.cands = []
        self.done_lesson = None
        self.where = None

        global SCALE
        SCALE = max(1.0, root.winfo_fpixels("1i") / 96)
        root.title("Understood")
        root.geometry(f"{px(470)}x{px(600)}")
        root.minsize(px(420), px(500))
        root.configure(bg=PAPER)
        root.protocol("WM_DELETE_WINDOW", self.hide)
        tk.Label(root, text="Understood.", font=font(22, "bold", SERIF), bg=PAPER, fg=INK
                 ).pack(anchor="w", padx=28, pady=(22, 0))
        self.body = tk.Frame(root, bg=PAPER)
        self.body.pack(fill="both", expand=True, padx=28, pady=(10, 0))
        tk.Frame(root, bg=LINE, height=1).pack(fill="x", padx=28)
        self.foot = tk.Frame(root, bg=PAPER)
        self.foot.pack(fill="x", padx=28, pady=10)

        self.link = PhoneLink(state, self._ask_to_pair_threadsafe,
                              on_sync=lambda name, n: self.events.put(("synced", name)),
                              on_made=lambda ids: self.events.put(("made", ids)))
        self.link.on_show = lambda: self.events.put(("show", None))
        try:
            self.link.start()
        except OSError:
            messagebox.showwarning("Understood", f"Port {PORT} is busy, so the phone can't connect right now.")
        self._migrate_old_lessons()
        if background:
            root.withdraw()
        self.home()
        self._pump()

    # ------------------------------------------------------------ plumbing
    def _pump(self):
        while not self.events.empty():
            kind, arg = self.events.get()
            if kind == "pair":
                name, box = arg
                self.show()
                box["ok"] = messagebox.askyesno(
                    "Connect a phone", f"“{name}” wants to receive your lessons.\n\nAllow it?", parent=self.r)
                box["done"].set()
                if box["ok"] and not autostart_enabled() and not self.s.d.get("asked_autostart"):
                    self.s.d["asked_autostart"] = True
                    self.s.save()
                    when = "with Windows" if sys.platform == "win32" else "when you log in"
                    if messagebox.askyesno("Understood", f"Start Understood quietly {when}?\n\nThen your phone can always "
                                           "pick up lessons and new code when it's on this Wi-Fi. You can change this "
                                           "under Folders.", parent=self.r):
                        set_autostart(True)
            elif kind == "show":
                self.show()
            elif kind == "synced":   # on the home screen, lessons may have moved from waiting to on the phone
                self.home() if self.where == "home" and not self.token else self.footer()
            elif kind == "made" and not self.token:
                self.home()   # the phone brought lessons back: refresh what's left to learn
        if self.token:
            self._watch_clipboard()
        self.r.after(700, self._pump)

    def _ask_to_pair_threadsafe(self, name):
        box = {"ok": False, "done": threading.Event()}
        self.events.put(("pair", (name, box)))
        box["done"].wait(120)
        return box["ok"]

    def show(self):
        self.r.deiconify()
        self.r.lift()
        self.r.attributes("-topmost", True)
        self.r.after(300, lambda: self.r.attributes("-topmost", False))

    def hide(self):
        if not self.s.d.get("told_about_hiding"):
            messagebox.showinfo("Understood", "Understood keeps running quietly so your phone can pick up "
                                "lessons. Open it again any time from the shortcut.\n\nTo stop it completely, "
                                "use “Quit” at the bottom of the window.", parent=self.r)
            self.s.d["told_about_hiding"] = True
            self.s.save()
        self.r.withdraw()

    def quit(self):
        self.link.stop()
        self.r.destroy()

    # ------------------------------------------------------------ widgets
    def clear(self):
        self.where = None
        for w in self.body.winfo_children():
            w.destroy()

    def kicker(self, t):
        tk.Label(self.body, text=t.upper(), font=font(9, "bold"), bg=PAPER, fg=TEAL).pack(anchor="w", pady=(14, 2))

    def big(self, t):
        tk.Label(self.body, text=t, font=font(17, family=SERIF), bg=PAPER, fg=INK, wraplength=px(400),
                 justify="left").pack(anchor="w", pady=(0, 6))

    def text(self, t, color=MUTE, size=10):
        tk.Label(self.body, text=t, font=font(size), bg=PAPER, fg=color, wraplength=px(405),
                 justify="left").pack(anchor="w", pady=2)

    def button(self, t, fn, primary=True, parent=None):
        b = tk.Button(parent or self.body, text=t, command=fn, font=font(11, "bold"), relief="flat", bd=0,
                      cursor="hand2", padx=18, pady=10,
                      bg=TEAL if primary else "#E8ECE7", fg="white" if primary else INK,
                      activebackground="#134D46" if primary else TINT,
                      activeforeground="white" if primary else INK)
        b.pack(anchor="w", pady=(12, 0)) if parent is None else b.pack(side="left", padx=(0, 8))
        return b

    def linkbtn(self, parent, t, fn):
        b = tk.Label(parent, text=t, font=font(9, "underline"), bg=PAPER, fg=TEAL, cursor="hand2")
        b.bind("<Button-1>", lambda e: fn())
        return b

    def footer(self):
        for w in self.foot.winfo_children():
            w.destroy()
        devs = list(self.s.d["devices"].values())
        if devs:
            d = max(devs, key=lambda x: x.get("last_sync") or 0)
            name = d["name"] if len(d["name"]) <= 22 else d["name"][:21] + "…"
            status = f"📱  {name} · last picked up lessons {ago(d.get('last_sync'))}"
        else:
            status = "📱  No phone connected yet"
        tk.Label(self.foot, text=status, font=font(9), bg=PAPER, fg=MUTE).pack(side="left")
        self.linkbtn(self.foot, "Quit", self.quit).pack(side="right")
        self.linkbtn(self.foot, "Folders", self.folders).pack(side="right", padx=10)
        self.linkbtn(self.foot, "Phone", self.phone).pack(side="right")

    # ------------------------------------------------------------ screens
    def home(self):
        self.token = None
        self.clear()
        self.footer()
        if not self.s.d["folders"]:
            return self.folders(first=True)
        if not self.s.d["devices"]:
            self.kicker("First, your phone")
            self.text("Install Understood on your phone once, so lessons can reach it.", INK)
            self.linkbtn(self.body, "Set up the phone →", self.phone).pack(anchor="w", pady=(2, 6))
        cands = changes.candidates(self.s.d["folders"], self.s.d["taught"])
        self.kicker("Since your last lesson")
        if cands:
            shown = cands[:6]
            self.big(f"{len(cands)} changed file{'s' if len(cands) != 1 else ''}" if len(cands) > 1
                     else Path(cands[0].label).name)
            names = ",  ".join(Path(c.label).name for c in shown[:4]) + ("  …" if len(shown) > 4 else "")
            self.text(f"{names}\nlast edit {ago(max(c.file.mtime for c in cands))}")
            self.button("Make lessons" if len(cands) > 1 else "Make a lesson", lambda: self.make(shown))
            note = ("" if len(cands) == 1 else
                    f"Gemini gets all {len(cands)} and picks the ideas worth learning." if len(cands) == len(shown) else
                    f"Gemini gets the {len(shown)} most recent and picks the ideas worth learning.")
            if self.s.d["devices"]:
                note = (note + "\n" if note else "") + "Or make them on your phone, on the go: it gets this too."
            row = tk.Frame(self.body, bg=PAPER)
            row.pack(anchor="w", pady=(10, 0))
            if note:
                tk.Label(row, text=note, font=font(9), bg=PAPER, fg=MUTE, justify="left",
                         wraplength=px(405)).pack(anchor="w")
            self.linkbtn(row, "Or pick one file", self.pick_file).pack(anchor="w", pady=(4, 0))
        else:
            self.big("Nothing new since your last lesson.")
            self.text("When you or your agents change code in your folders, it will show up here.")
            self.button("Pick a file anyway", self.pick_file, primary=False)
        recent = self.s.lessons()[-3:][::-1]
        waiting = [l for l in recent if not self.s.picked_up(l)]
        there = [l for l in recent if l not in waiting]
        if waiting:
            self.kicker("Waiting for your phone")
            for l in waiting:
                self.text("•  " + l["title"], INK)
            self.text("It picks them up the next time it's on the same Wi-Fi as this computer.", MUTE, 9)
        if there:
            self.kicker("On your phone")
            for l in there:
                self.text("•  " + l["title"], INK)
        self.where = "home"

    def pick_file(self):
        p = filedialog.askopenfilename(title="Which file should the lesson be about?", parent=self.r)
        if not p:
            return
        try:
            raw = Path(p).read_bytes()
        except OSError:
            return
        f = source(Path(p).name, Path(p).stat().st_mtime, raw)
        if not f:
            return messagebox.showinfo("Understood", "That notebook can't be read. Choose a different file.", parent=self.r)
        prev = self.s.d["taught"].get(p)
        self.make([changes.Candidate(p, f"{Path(p).parent.name}/{Path(p).name}", f,
                                     f.text.count("\n") + 1, 0, prev is None)])

    def make(self, cands):
        parts = changes.bundle(cands)
        if not parts:
            return messagebox.showinfo("Understood", "Nothing shareable remains after removing private lines. "
                                       "Choose a different file.", parent=self.r)
        self.cands = [c for c, _, _ in parts]
        self.token = "U" + secrets.token_hex(4).upper()
        self.request_text = lesson.request(self.token, [(c.label, n, src) for c, n, src in parts],
                                           self.s.d["concepts"], self.s.d["feedback"], about=self.s.d["about"],
                                           notes=jobs.agent_notes(self.s, self.cands))
        self.source_text = self.request_text   # kept to check Gemini's snippets against, also after a fix round
        self.fix_rounds = 0
        self.fallback = None
        self._copy(self.request_text)
        webbrowser.open(GEMINI)
        self.waiting_since = time.time()
        self.waiting()

    def waiting(self, fixing=None):
        self.clear()
        self.kicker("Over to Gemini")
        if fixing and self.fallback:
            self.big("Good, but it could teach better.")
            self.text("I've copied a short request to improve it. Paste it into the same Gemini chat and send it, "
                      "then copy the new reply. Or keep these lessons as they are.", INK)
            for p in fixing[:4]:
                self.text("·  " + p, MUTE, 9)
        elif fixing:
            self.big("Almost. Gemini needs to fix a few things.")
            self.text("I've copied a short fix request. Paste it into the same Gemini chat and send it, "
                      "then copy the new reply.", INK)
            for p in fixing[:4]:
                self.text("·  " + p, MUTE, 9)
        else:
            self.big("The request is on your clipboard.")
            self.text("1.  In Gemini, click Temporary chat (beside New chat) to keep this out of your chat history. "
                      "Then paste (Ctrl+V) and send.\n\n"
                      "2.  When Gemini has finished, click the copy button under its reply.\n\n"
                      "That's it. I'll pick it up from the clipboard.", INK, 11)
        tk.Label(self.body, text="Waiting for Gemini's reply…", font=font(9, "italic"), bg=PAPER, fg=TEAL
                 ).pack(anchor="w", pady=(16, 0))
        row = tk.Frame(self.body, bg=PAPER)
        row.pack(anchor="w", pady=(8, 0))
        self.button("Copy the request again", lambda: self._copy(self.request_text), False, row)
        if fixing and self.fallback:
            self.button("Use them as they are", lambda: self._keep(*self.fallback), False, row)
        self.button("Cancel", self.home, False, row)

    def done(self, made, dropped=0):
        self.token = None
        self.clear()
        self.footer()
        self.kicker("Ready for your phone")
        if len(made) == 1:
            l = made[0]
            self.big(l["title"])
            if l.get("summary"):
                self.text(l["summary"], INK)
            n = sum("ask" in s for s in l["steps"])
            self.text(f"{len(l['steps'])} steps · {n} questions · about {max(3, len(l['steps']))} minutes")
        else:
            self.big(f"{len(made)} new lessons")
            for l in made:
                self.text(f"•  {l['title']}  ({len(l['steps'])} steps)", INK)
        if dropped:
            self.text(f"Gemini also wrote {dropped} lesson{'s' if dropped > 1 else ''} that didn't pass the "
                      "checks, so I left it out.", MUTE, 9)
        self.text("Your phone picks them up the next time it's on the same Wi-Fi as this computer, "
                  "even if the app is closed.", MUTE)
        self.button("Back", self.home, False)

    def folders(self, first=False):
        self.token = None
        self.clear()
        self.footer()
        self.kicker("Your code folders")
        self.big("Where do you write code?" if first else "Folders I keep an eye on")
        self.text("I only read these, never change them. Add the folders your projects live in; "
                  "subfolders are included.")
        for f in self.s.d["folders"]:
            row = tk.Frame(self.body, bg=PAPER)
            row.pack(fill="x", pady=2)
            self.linkbtn(row, "remove", lambda f=f: (self.s.d["folders"].remove(f), self.s.save(),
                                                    self.folders(first))).pack(side="right")
            shown = f if len(f) <= 48 else f[:18] + " … " + f[-27:]
            tk.Label(row, text="📁  " + shown, font=font(9), bg=PAPER, fg=INK, anchor="w").pack(side="left")

        def add():
            p = filedialog.askdirectory(title="Add a code folder", parent=self.r)
            if p and p not in self.s.d["folders"]:
                self.s.d["folders"].append(str(Path(p)))
                self.s.save()
            self.folders(first)
        row = tk.Frame(self.body, bg=PAPER)
        row.pack(anchor="w", pady=(10, 0))
        self.button("Add a folder", add, not self.s.d["folders"], row)
        if self.s.d["folders"]:
            self.button("Done", self.home, True, row)
        self.text("What do you do? (optional, so lessons use examples from your world)", size=9)
        about = tk.StringVar(value=self.s.d["about"])

        def keep_about(*_):
            self.s.d["about"] = about.get().strip()[:200]
            self.s.save()
        box = tk.Entry(self.body, textvariable=about, font=font(10), bg="white", fg=INK, relief="solid", bd=1)
        box.pack(fill="x", ipady=px(4))
        box.bind("<FocusOut>", keep_about)
        box.bind("<Return>", keep_about)
        box.bind("<Destroy>", keep_about)
        var = tk.BooleanVar(value=autostart_enabled())
        tk.Checkbutton(self.body, text="Start quietly when I log in (so the phone can always pick up lessons)",
                       variable=var, command=lambda: set_autostart(var.get()), bg=PAPER, fg=INK,
                       activebackground=PAPER, font=font(9), wraplength=px(400), justify="left", anchor="w"
                       ).pack(anchor="w", pady=(18, 0))
        if why.available():
            notes = tk.BooleanVar(value=self.s.d["agent_notes"])

            def keep_notes():
                self.s.d["agent_notes"] = notes.get()
                self.s.save()
            tk.Checkbutton(self.body, text="Explain why my coding agent wrote it that way. Uses what was said around its "
                           "edits in Claude Code and Codex, without private parts; it goes to Gemini with the code.",
                           variable=notes, command=keep_notes, bg=PAPER, fg=INK, activebackground=PAPER, font=font(9),
                           wraplength=px(400), justify="left", anchor="w").pack(anchor="w", pady=(8, 0))

    def phone(self):
        self.token = None
        self.clear()
        self.footer()
        ip = lan_address()
        self.kicker("Your phone")
        self.big("Get lessons on your phone")
        self.text("1.  Connect your Android phone to the same Wi-Fi as this computer.", INK)
        self.text("2.  Scan this with the phone's camera, or type the address into Chrome. Then install the app.",
                  INK)
        url = f"http://{ip}:{PORT}/app"
        box = tk.Frame(self.body, bg=PAPER)
        box.pack(fill="x", pady=6)
        code = qr.make(url)
        if code:
            qr_canvas(box, code).pack(side="left", padx=(0, 14))
        side = tk.Frame(box, bg=PAPER)
        side.pack(side="left", fill="x", expand=True, anchor="n" if code else "w")
        e = tk.Entry(side, font=font(11, "bold"), fg=TEAL, bg="white", relief="flat", readonlybackground="white")
        e.insert(0, url)
        e.config(state="readonly")
        e.pack(fill="x", ipady=6)
        copied = tk.Label(side, text="", font=font(9), bg=PAPER, fg=TEAL)

        def copy():
            self._copy(url)
            copied.config(text="Copied")
        self.button("Copy the address", copy, False, side)
        copied.pack(side="left")
        self.text("3.  Open Understood on the phone and tap Connect. Click Allow here when asked.", INK)
        devs = self.s.d["devices"]
        if not devs:
            self.text("Windows may ask whether Python can use private networks the first time: allow it, "
                      "otherwise the phone can't reach this computer.", MUTE, 9)
        if devs:
            self.kicker("Connected")
            for tok, d in list(devs.items()):
                row = tk.Frame(self.body, bg=PAPER)
                row.pack(fill="x", pady=2)
                tk.Label(row, text=f"📱  {d['name']} · {ago(d.get('last_sync'))}", font=font(9), bg=PAPER,
                         fg=INK).pack(side="left")
                self.linkbtn(row, "disconnect", lambda t=tok: (devs.pop(t), self.s.save(), self.phone())
                             ).pack(side="right")
        self.button("Back", self.home, False)

    # ------------------------------------------------------------ clipboard round trip
    def _copy(self, t):
        self.r.clipboard_clear()
        self.r.clipboard_append(t)
        self.r.update()

    def _watch_clipboard(self):
        if time.time() - self.waiting_since > 45 * 60:
            self.token = None
            return self.home()
        try:
            clip = self.r.clipboard_get()
        except tk.TclError:
            return
        if not clip or clip == self.request_text or clip == getattr(self, "_last_clip", None):
            return
        self._last_clip = clip
        body = lesson.extract(clip, self.token)
        if body is None:
            if not lesson.looks_like_reply(clip):
                return
            body = clip
        try:   # kept so a reply that fails can be looked at later
            (self.s.base / "last_reply.txt").write_text(clip, encoding="utf-8")
        except OSError:
            pass
        made, problems = lesson.parse(body)
        if not made and self.fallback:   # the improved reply broke: keep the first one
            return self._keep(*self.fallback)
        if not made:
            self.fix_rounds += 1
            if self.fix_rounds > 2:
                self.token = None
                messagebox.showinfo("Understood", "Gemini couldn't produce a usable lesson this time:\n\n· "
                                    + "\n· ".join(problems[:5]) + "\n\nTry again, maybe in a new chat.", parent=self.r)
                return self.home()
            return self._ask_fix(problems, body)
        issues = lesson.quality_issues(made)
        if issues and not self.fallback and self.fix_rounds == 0:   # usable, but worth one try to improve
            self.fallback = (made, problems)
            return self._ask_fix(issues, body)
        self._keep(made, problems)

    def _ask_fix(self, problems, body):
        self.request_text = lesson.fix_request(self.token, problems, body)
        self._copy(self.request_text)
        self._last_clip = self.request_text
        self.show()
        self.waiting(fixing=problems)

    def _keep(self, made, problems):
        self.fallback = None
        lesson.mark_code(made, self.source_text)
        source = ", ".join(sorted({c.label for c in self.cands}))[:200]
        made = [lesson.finish(l, source, i) for i, l in enumerate(made)]
        for l in made:
            self.s.add_lesson(l)
        for c in self.cands:
            changes.mark_taught(self.s, c)
        self.show()
        dropped = len({p.split('":')[0] for p in problems if p.startswith('"')}) if problems else 0
        self.done(made, dropped)

    # ------------------------------------------------------------ first run
    def _migrate_old_lessons(self):
        if self.s.d.get("migrated"):
            return
        old = self.s.base / "library.json"
        try:
            db = json.loads(old.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            db = {}
        for b in db.get("books", []):
            l = lesson.from_old_deck(b)
            if l and not (self.s.lessons_dir / f"{l['id']}.json").exists():
                self.s.add_lesson(l)
        if db.get("path") and Path(db["path"]).is_dir() and not self.s.d["folders"]:
            self.s.d["folders"].append(db["path"])
        self.s.d["migrated"] = True
        self.s.save()


def qr_canvas(parent, code, module=None):
    """Draws a QR code: dark squares on white, with the four-module light border scanners need."""
    module = module or max(3, px(150) // (len(code) + 8))
    size = (len(code) + 8) * module
    c = tk.Canvas(parent, width=size, height=size, bg="white", highlightthickness=0, bd=0)
    for r, row in enumerate(code):
        for col, dark in enumerate(row):
            if dark:
                x, y = (col + 4) * module, (r + 4) * module
                c.create_rectangle(x, y, x + module, y + module, fill=INK, width=0)
    return c


# ------------------------------------------------------------ start at login
def _launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe") if sys.platform == "win32" else exe
    if not pyw.exists():
        pyw = exe
    script = Path(__file__).resolve().parent.parent / "Understood.pyw"
    return f'"{pyw}" "{script}" --background'


def autostart_enabled():
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                winreg.QueryValueEx(k, "Understood")
                return True
        except OSError:
            return False
    return (Path.home() / ".config/autostart/understood.desktop").exists()


def set_autostart(on: bool):
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                            winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, "Understood", 0, winreg.REG_SZ, _launch_command())
            else:
                try:
                    winreg.DeleteValue(k, "Understood")
                except OSError:
                    pass
        return
    f = Path.home() / ".config/autostart/understood.desktop"
    if on:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"[Desktop Entry]\nType=Application\nName=Understood\nExec={_launch_command()}\n"
                     "X-GNOME-Autostart-enabled=true\n")
    else:
        f.unlink(missing_ok=True)
