"""Hands lessons to the phone over the local network.

- UDP discovery: the phone broadcasts "UNDERSTOOD?" and every computer running
  Understood answers with its id, name and port. No IP addresses to type.
- HTTP: /pair (approved with one click on the computer), /lessons (needs the
  token handed out at pairing; also carries a ready-made Gemini request for new
  code), /made (lessons the phone made from that request), /app (the installer).
"""
from __future__ import annotations

import json
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import jobs

PORT = 47820
DISCOVERY_PORT = 47821
APK = Path(__file__).resolve().parent / "Understood.apk"
APK_INFO = APK.with_suffix(".json")   # Gradle's output-metadata.json, copied by build_apk.bat


class _Server(ThreadingHTTPServer):
    # On Windows, address reuse lets a second copy bind the same port and both answer, each saving its own
    # idea of the paired phones over the other's. One copy only.
    allow_reuse_address = sys.platform != "win32"


def app_version() -> int:
    try:
        return int(json.loads(APK_INFO.read_text(encoding="utf-8"))["elements"][0]["versionCode"])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return 0


def lan_address() -> str:
    """Best guess at this computer's address on the Wi-Fi."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))   # no packet is sent; just picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class PhoneLink:
    def __init__(self, state, ask_to_pair, on_sync=lambda name, n: None, port=PORT, discovery_port=DISCOVERY_PORT,
                 on_made=lambda titles: None):
        """ask_to_pair(device_name) -> bool must block until the user decides."""
        self.state, self.ask_to_pair, self.on_sync, self.on_made = state, ask_to_pair, on_sync, on_made
        self.port, self.discovery_port = port, discovery_port
        self.httpd = None
        self.on_show = lambda: None

    def start(self):
        self.httpd = _Server(("0.0.0.0", self.port), self._handler())
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        threading.Thread(target=self._discovery, daemon=True).start()

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()

    def _hello(self):
        d = self.state.d
        return {"app": "understood", "id": d["id"], "name": d["name"], "port": self.port}

    def _discovery(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("", self.discovery_port))
        except OSError:
            return
        while True:
            try:
                data, addr = sock.recvfrom(256)
                if data.strip() == b"UNDERSTOOD?":
                    sock.sendto(json.dumps(self._hello()).encode(), addr)
            except OSError:
                time.sleep(1)

    def _handler(self):
        link = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None, body=None, ctype="application/json"):
                body = body if body is not None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _device(self):
                tok = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
                devices = link.state.d["devices"]
                return tok if tok and tok in devices else None

            def do_GET(self):
                path = self.path.split("?")[0]
                if path == "/hello":
                    return self._send(200, link._hello())
                if path in ("/app", "/Understood.apk"):
                    if not APK.is_file():
                        return self._send(404, body=b"The phone app hasn't been built yet.", ctype="text/plain")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.android.package-archive")
                    self.send_header("Content-Disposition", 'attachment; filename="Understood.apk"')
                    self.send_header("Content-Length", str(APK.stat().st_size))
                    self.end_headers()
                    self.wfile.write(APK.read_bytes())
                    return
                if path == "/lessons":
                    tok = self._device()
                    if not tok:
                        return self._send(401, {"error": "not paired"})
                    lessons = link.state.lessons()
                    dev = link.state.d["devices"][tok]
                    dev["last_sync"] = time.time()
                    dev["lessons"] = len(lessons)
                    link.state.save()
                    link.on_sync(dev["name"], len(lessons))
                    try:
                        job = jobs.current(link.state)
                    except Exception:   # a folder that can't be read must not stop lessons reaching the phone
                        job = None
                    try:
                        older = jobs.explore(link.state)
                    except Exception:
                        older = []
                    return self._send(200, {**link._hello(), "lessons": lessons, "job": job, "explore": older,
                                            "about": link.state.d["about"],
                                            "app_version": app_version() if APK.is_file() else 0})
                self._send(404, {"error": "unknown"})

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(min(n, 4_000_000)) or b"{}")
                except ValueError:
                    body = {}
                if self.path == "/show" and self.client_address[0] == "127.0.0.1":
                    link.on_show()
                    return self._send(200, {"ok": True})
                if self.path == "/made":
                    if not self._device():
                        return self._send(401, {"error": "not paired"})
                    saved = jobs.accept(link.state, body.get("token", ""), body.get("lessons"))
                    if saved:
                        link.on_made(saved)
                    return self._send(200, {"saved": saved})
                if self.path in ("/skip", "/feedback", "/remove"):
                    if not self._device():
                        return self._send(401, {"error": "not paired"})
                    if self.path == "/remove":
                        ids = [i for i in (body.get("ids") or [])[:100] if link.state.remove_lesson(i)]
                        if ids:
                            link.on_made([])   # refreshes the window
                        return self._send(200, {"removed": ids})
                    if self.path == "/skip":
                        return self._send(200, {"ok": jobs.skip(link.state, body.get("token", ""))})
                    return self._send(200, {"saved": jobs.add_feedback(link.state, body.get("items"))})
                if self.path == "/pair":
                    name = str(body.get("device") or "Phone")[:40]
                    if not link.ask_to_pair(name):
                        return self._send(403, {"error": "declined"})
                    tok = secrets.token_urlsafe(24)
                    link.state.d["devices"][tok] = {"name": name, "last_sync": None, "paired": time.time()}
                    link.state.save()
                    return self._send(200, {**link._hello(), "token": tok})
                self._send(404, {"error": "unknown"})

        return H
