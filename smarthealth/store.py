"""Persistance SQLite, données synthétiques et sessions de démonstration."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
import sqlite3
import time
from pathlib import Path


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def stamp(moment=None):
    return (
        (moment or datetime.now(timezone.utc))
        .astimezone(timezone.utc)
        .isoformat(timespec="seconds")
    )


@contextmanager
def connection(db, *, write=False):
    con = sqlite3.connect(db, timeout=8, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS patients(id TEXT PRIMARY KEY, name TEXT NOT NULL, birth TEXT, doctor TEXT REFERENCES users(id), brief TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(digest TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id), expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, patient TEXT REFERENCES patients(id), secret_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS measures(device TEXT REFERENCES devices(id), seq TEXT NOT NULL, kind TEXT NOT NULL, value REAL NOT NULL, measured TEXT NOT NULL, PRIMARY KEY(device,seq));
CREATE INDEX IF NOT EXISTS measure_dates ON measures(device,measured DESC);
CREATE TABLE IF NOT EXISTS consults(id TEXT PRIMARY KEY, patient TEXT REFERENCES patients(id), doctor TEXT REFERENCES users(id), title TEXT NOT NULL, scheduled TEXT NOT NULL, note TEXT NOT NULL, status TEXT NOT NULL, version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS history(consult TEXT PRIMARY KEY REFERENCES consults(id), patient TEXT NOT NULL, title TEXT NOT NULL, scheduled TEXT NOT NULL, doctor TEXT NOT NULL, version INTEGER NOT NULL, note TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS history_dates ON history(patient,scheduled DESC);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, consult TEXT UNIQUE REFERENCES consults(id), created TEXT NOT NULL, sent INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS event_traces(event TEXT PRIMARY KEY REFERENCES events(id), traceparent TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deliveries(event TEXT REFERENCES events(id), subscriber TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'waiting', tries INTEGER NOT NULL DEFAULT 0, retry_at REAL NOT NULL DEFAULT 0, PRIMARY KEY(event,subscriber));
CREATE TABLE IF NOT EXISTS notifications(event TEXT PRIMARY KEY REFERENCES events(id), patient TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS flags(key TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS images(id TEXT PRIMARY KEY, patient TEXT REFERENCES patients(id), status TEXT NOT NULL, pixels BLOB, result TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audits(id INTEGER PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, outcome TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY, trace TEXT NOT NULL, route TEXT NOT NULL, status INTEGER NOT NULL, ms REAL NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS public_keys(user_id TEXT PRIMARY KEY REFERENCES users(id), jwk TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS envelopes(id TEXT PRIMARY KEY, patient TEXT REFERENCES patients(id), sender TEXT REFERENCES users(id), created TEXT NOT NULL, iv TEXT NOT NULL, cipher TEXT NOT NULL, wrapped TEXT NOT NULL);
"""


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def init_db(db):
    db = Path(db)
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
    finally:
        con.close()
    with connection(db, write=True) as c:
        if c.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            c.execute(
                "INSERT OR IGNORE INTO users SELECT id,name,'patient' FROM patients"
            )
            return
        c.executemany(
            "INSERT INTO users VALUES(?,?,?)",
            [
                ("dr-lina", "Dr Lina Mansour", "doctor"),
                ("dr-idris", "Dr Idris Amri", "doctor"),
                ("p01", "Nour Ben Salem", "patient"),
                ("ops", "Équipe exploitation", "ops"),
            ],
        )
        people = [
            (
                "p01",
                "Nour Ben Salem",
                "1993-06-17",
                "dr-lina",
                "Suivi à distance des relevés transmis par le capteur associé.",
            ),
            (
                "p02",
                "Adam Trabelsi",
                "1987-02-21",
                "dr-lina",
                "Consultation de suivi après transmission du carnet de mesures.",
            ),
            (
                "p03",
                "Inès Haddad",
                "1979-10-05",
                "dr-lina",
                "Revue des mesures et préparation du prochain entretien.",
            ),
            (
                "p04",
                "Sami Gharbi",
                "1998-12-09",
                "dr-idris",
                "Suivi attribué au second praticien du cabinet.",
            ),
        ]
        c.executemany("INSERT INTO patients VALUES(?,?,?,?,?)", people)
        c.execute("INSERT OR IGNORE INTO users SELECT id,name,'patient' FROM patients")
        now = datetime.now().astimezone()
        for i, (pid, name, birth, doctor, brief) in enumerate(people):
            dev = "sensor-" + pid
            c.execute(
                "INSERT INTO devices VALUES(?,?,?)", (dev, pid, digest("demo-" + dev))
            )
            for j, value in enumerate((72, 75, 73, 78, 77, 81, 75, 73, 76, 74, 77, 72)):
                when = stamp(now - timedelta(hours=11 - j))
                c.execute(
                    "INSERT INTO measures VALUES(?,?,?,?,?)",
                    (dev, f"pulse-{j}", "pulse", value + i, when),
                )
                if j % 3 == 2:
                    c.execute(
                        "INSERT INTO measures VALUES(?,?,?,?,?)",
                        (
                            dev,
                            f"glucose-{j}",
                            "glucose",
                            round(0.91 + 0.02 * i + 0.01 * j, 2),
                            when,
                        ),
                    )
            appointment = stamp(now.replace(hour=9 + i, minute=30, second=0))
            c.execute(
                "INSERT INTO consults VALUES(?,?,?,?,?,?,?,?)",
                (
                    "c-" + pid,
                    pid,
                    doctor,
                    "Consultation de suivi",
                    appointment,
                    "",
                    "open",
                    1,
                ),
            )
            previous = stamp(now - timedelta(days=7 + i))
            c.execute(
                "INSERT INTO consults VALUES(?,?,?,?,?,?,?,?)",
                (
                    "old-" + pid,
                    pid,
                    doctor,
                    "Bilan initial",
                    previous,
                    "Relevés présentés lors du bilan.",
                    "validated",
                    2,
                ),
            )
            c.execute(
                "INSERT INTO history VALUES(?,?,?,?,?,?,?)",
                (
                    "old-" + pid,
                    pid,
                    "Bilan initial",
                    previous,
                    doctor,
                    2,
                    "Relevés présentés lors du bilan.",
                ),
            )
        c.execute("INSERT INTO flags VALUES('sms_online',1)")


def session_user(db, token):
    with connection(db) as c:
        row = c.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.digest=? AND s.expires>?",
            (digest(token), time.time()),
        ).fetchone()
    if not row:
        raise Problem(401, "Ouvrez une session de démonstration.")
    return dict(row)


def login(db, identity):
    with connection(db, write=True) as c:
        if not c.execute("SELECT 1 FROM users WHERE id=?", (identity,)).fetchone():
            raise Problem(400, "Profil inconnu.")
        token = secrets.token_urlsafe(32)
        c.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
        c.execute(
            "INSERT INTO sessions VALUES(?,?,?)",
            (digest(token), identity, time.time() + 8 * 3600),
        )
        audit(c, identity, "session.open")
    return token


def audit(c, actor, action, outcome="ok"):
    c.execute(
        "INSERT INTO audits(actor,action,outcome,created) VALUES(?,?,?,?)",
        (actor, action, outcome, stamp()),
    )


def require_role(user, role):
    if user["role"] != role:
        raise Problem(403, "Votre profil ne permet pas cette action.")


def patient_access(c, user, pid):
    patient = c.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
    if not patient or not (
        (user["role"] == "doctor" and patient["doctor"] == user["id"])
        or (user["role"] == "patient" and pid == user["id"])
    ):
        raise Problem(403, "Ce dossier est hors de votre périmètre.")
    return dict(patient)
