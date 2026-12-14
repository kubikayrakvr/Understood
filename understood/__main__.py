"""python -m understood [--background]"""
from __future__ import annotations

import argparse
import sys
import urllib.request


def already_running() -> bool:
    """If Understood is already running, bring its window up instead of starting twice."""
    from .net import PORT
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/show", data=b"{}", method="POST")
        urllib.request.urlopen(req, timeout=1.5)
        return True
    except OSError:
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(prog="understood")
    ap.add_argument("--background", action="store_true", help="start hidden (used at login)")
    ap.add_argument("--data", help="use a different data folder")
    args = ap.parse_args(argv)
    if already_running():
        return
    if sys.platform == "win32":
        try:  # draw sharply on scaled displays instead of letting Windows blur the window
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    import tkinter as tk
    from .app import App
    from .state import State
    root = tk.Tk()
    App(root, State(args.data), background=args.background)
    root.mainloop()


if __name__ == "__main__":
    sys.exit(main())
