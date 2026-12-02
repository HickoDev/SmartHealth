"""Lancer avec python app.py puis ouvrir http://127.0.0.1:8765."""

import argparse
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import sys
from threading import Event, Thread
import time
from urllib.parse import urlsplit, parse_qs

from smarthealth import (
    assistant,
    consultations,
    events,
    imaging,
    records,
    store,
    vault,
    telemetry,
)
from smarthealth.store import Problem, connection, session_user, stamp

ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/actions.js": ("actions.js", "text/javascript"),
    "/vault.js": ("vault.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
COOKIE = "sh_session"


class Api(BaseHTTPRequestHandler):
    server_version = "SmartHealth"

    def log_message(self, *args):
        pass

    def send(self, status, data, mime="application/json", headers=None):
        if mime == "application/json":
            data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )
        self.send_header("X-Request-Id", self.trace)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def token(self):
        cookies = SimpleCookie()
        cookies.load(self.headers.get("Cookie", ""))
        return cookies[COOKIE].value if COOKIE in cookies else ""

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise Problem(415, "Utilisez un corps JSON.")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 32768:
                raise Problem(413, "Taille du message invalide.")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (ValueError, UnicodeError):
            raise Problem(400, "Objet JSON invalide.") from None

    def dispatch(self):
        db = self.server.db
        path = urlsplit(self.path).path
        self.label = "http.unknown"
        authority = self.headers.get("Host", "")
        allowed = {
            f"localhost:{self.server.server_port}",
            f"127.0.0.1:{self.server.server_port}",
        }
        if authority not in allowed:
            raise Problem(403, "Hôte local requis.")
        if self.command == "GET" and path in ASSETS:
            self.label = "static"
            filename, mime = ASSETS[path]
            return 200, (ROOT / "web" / filename).read_bytes(), mime, None
        if path == "/favicon.ico":
            self.label = "static"
            return 204, b"", "image/x-icon", None
        if path == "/api/health" and self.command == "GET":
            self.label = "health"
            return {"status": "ok"}
        post = self.command == "POST"
        if post:
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + authority:
                raise Problem(403, "Origine de requête refusée.")
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                raise Problem(403, "Origine de requête refusée.")
        data = self.body() if post else {}
        if path == "/api/session" and post:
            self.label = "session.open"
            identity = data.get("identity")
            if not isinstance(identity, str):
                raise Problem(400, "Sélectionnez un profil.")
            token = store.login(db, identity)
            return (
                200,
                {"ok": True},
                "application/json",
                {
                    "Set-Cookie": f"{COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800"
                },
            )
        if path == "/api/device/measure" and post:
            self.label = "sensor.ingest"
            return records.ingest(
                db,
                self.headers.get("X-Device", ""),
                self.headers.get("X-Device-Key", ""),
                data,
            )
        token = self.token()
        user = session_user(db, token)
        self.actor = user["id"]
        if path == "/api/keys" and post:
            self.label = "keys.register"
            return vault.publish_key(db, user, data.get("key"))
        if path == "/api/logout" and post:
            self.label = "session.close"
            with connection(db, write=True) as c:
                c.execute("DELETE FROM sessions WHERE digest=?", (store.digest(token),))
            return (
                200,
                {"ok": True},
                "application/json",
                {
                    "Set-Cookie": f"{COOKIE}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"
                },
            )
        if path == "/api/workspace" and not post:
            self.label = "workspace.read"
            return records.workspace(db, user)
        if path == "/api/ops" and not post:
            self.label = "operations.read"
            return events.operations(db, user)
        if path == "/api/ops/channel" and post:
            self.label = "channel.update"
            if type(data.get("online")) is not bool:
                raise Problem(400, "État booléen requis.")
            events.set_channel(db, user, data["online"])
            return {"ok": True}
        visit = re.fullmatch(r"/api/consultations/([a-zA-Z0-9-]+)/validate", path)
        if post and visit:
            self.label = "consultation.validate"
            return consultations.validate_request(
                db, user, visit[1], data.get("version"), data.get("note", "")
            )
        single = re.fullmatch(r"/api/consultations/([a-zA-Z0-9-]+)", path)
        if single and not post:
            self.label = "consultation.read"
            return records.visit_details(db, user, single[1])
        route = re.fullmatch(
            r"/api/patients/([a-zA-Z0-9-]+)(?:/(visits|assistant|images|simulate|documents|history))?",
            path,
        )
        if route:
            pid, action = route.groups()
            if action == "history" and not post:
                self.label = "history.read"
                after = parse_qs(urlsplit(self.path).query).get("after", [""])[0]
                return records.history_page(db, user, pid, after)
            if action == "documents":
                self.label = "document.deposit" if post else "document.list"
                return (
                    vault.post(db, user, pid, data)
                    if post
                    else vault.listing(db, user, pid)
                )
            if not post and not action:
                self.label = "record.read"
                return records.record(db, user, pid)
            if post and action == "visits":
                self.label = "consultation.create"
                return records.create_visit(
                    db, user, pid, data.get("title"), data.get("scheduled")
                )
            if post and action == "assistant":
                self.label = "assistant.read"
                return assistant.summarize(db, user, token, pid, data.get("question"))
            if post and action == "images":
                self.label = "image.enqueue"
                return imaging.enqueue(db, user, pid, data.get("pixels"))
            if post and action == "simulate":
                self.label = "sensor.simulate"
                store.require_role(user, "doctor")
                with connection(db) as c:
                    store.patient_access(c, user, pid)
                device = "sensor-" + pid
                payload = {
                    "seq": secrets.token_hex(8),
                    "kind": data.get("kind"),
                    "value": data.get("value"),
                    "measured": stamp(),
                }
                return records.ingest(db, device, "demo-" + device, payload)
        raise Problem(404, "Ressource introuvable.")

    def handle_request(self):
        with telemetry.span("http.request") as span:
            self.trace = telemetry.context.get().split("-")[1]
            self.process_request(span)

    def process_request(self, span):
        self.label = "request"
        self.actor = "anonymous"
        start = time.perf_counter()
        status = 500
        try:
            result = self.dispatch()
            status, data, mime, headers = (
                result
                if isinstance(result, tuple)
                else (200, result, "application/json", None)
            )
            self.send(status, data, mime, headers)
        except Problem as problem:
            status = problem.status
            self.send(status, {"error": str(problem)})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            status = 499
        except Exception:
            logging.exception("Échec de traitement %s", self.trace)
            self.send(500, {"error": "Erreur de traitement.", "trace": self.trace})
        finally:
            if span:
                span.update_name(self.label)
                span.set_attribute("http.response.status_code", status)
            if self.label not in ("static", "health"):
                elapsed = round((time.perf_counter() - start) * 1000, 2)
                with connection(self.server.db, write=True) as c:
                    c.execute(
                        "INSERT INTO requests(trace,route,status,ms,created) VALUES(?,?,?,?,?)",
                        (self.trace, self.label, status, elapsed, stamp()),
                    )
                    c.execute(
                        "DELETE FROM requests WHERE id <= (SELECT MAX(id)-2000 FROM requests)"
                    )
                    if status == 403:
                        store.audit(c, self.actor, self.label, "refus")

    do_GET = handle_request
    do_POST = handle_request


def background(db, stop):
    proc = None
    try:
        while not stop.is_set():
            try:
                events.tick(db)
                if proc is None or proc.poll() is not None:
                    proc = subprocess.Popen(
                        [sys.executable, "-m", "smarthealth.imaging", str(db)],
                        cwd=ROOT,
                        stdin=subprocess.PIPE,
                        text=True,
                    )
                proc.stdin.write("run\n")
                proc.stdin.flush()
            except (OSError, sqlite3.Error):
                logging.exception("Cycle du travailleur interrompu")
            stop.wait(0.55)
    finally:
        if proc:
            try:
                proc.stdin.close()
            except OSError:
                pass
            proc.wait(timeout=8)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--db", type=Path, default=ROOT / ".local" / "smarthealth.sqlite3"
    )
    args = parser.parse_args()
    db = args.db.resolve()
    telemetry.configure()
    store.init_db(db)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Api)
    server.db = db
    stop = Event()
    worker = Thread(target=background, args=(db, stop), daemon=True)
    worker.start()
    print(f"SmartHealth : http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        worker.join(timeout=10)
        server.server_close()


if __name__ == "__main__":
    main()
