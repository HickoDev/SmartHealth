"""Accès aux dossiers, aux vues de lecture et à l'adaptateur de télémesure."""

from datetime import datetime
from math import isfinite
from secrets import compare_digest
from uuid import uuid4
from .store import (
    Problem,
    audit,
    connection,
    digest,
    patient_access,
    require_role,
    stamp,
)


def rows(c, query, params=()):
    return [dict(row) for row in c.execute(query, params)]


def workspace(db, user):
    with connection(db) as c:
        if user["role"] == "ops":
            return {"user": user, "patients": [], "agenda": []}
        condition = "p.doctor=?" if user["role"] == "doctor" else "p.id=?"
        patients = rows(
            c,
            f"SELECT p.id,p.name,p.birth FROM patients p WHERE {condition} ORDER BY p.id",
            (user["id"],),
        )
        agenda = rows(
            c,
            f"""SELECT a.id,a.patient,p.name,a.title,a.status,a.version,a.scheduled
                    FROM consults a JOIN patients p ON p.id=a.patient WHERE {condition}
                    ORDER BY a.scheduled DESC,a.id""",
            (user["id"],),
        )
        return {"user": user, "patients": patients, "agenda": agenda}


def record(db, user, pid):
    with connection(db) as c:
        patient = patient_access(c, user, pid)
        history = rows(
            c,
            "SELECT h.*,u.name AS practitioner FROM history h JOIN users u ON u.id=h.doctor WHERE patient=? ORDER BY scheduled DESC,consult DESC LIMIT 20",
            (pid,),
        )
        readings = rows(
            c,
            """SELECT m.kind,m.value,m.measured,m.device,m.seq FROM measures m JOIN devices d ON d.id=m.device
                        WHERE d.patient=? ORDER BY m.measured DESC,m.seq DESC LIMIT 160""",
            (pid,),
        )
        images = rows(
            c,
            "SELECT id,status,result,created FROM images WHERE patient=? ORDER BY created DESC,id DESC LIMIT 12",
            (pid,),
        )
        notice = rows(
            c,
            "SELECT created FROM notifications WHERE patient=? ORDER BY created DESC LIMIT 5",
            (pid,),
        )
        return {
            "patient": patient,
            "history": history,
            "measures": readings,
            "images": images,
            "notifications": notice,
        }


def create_visit(db, user, pid, title, scheduled):
    require_role(user, "doctor")
    if not isinstance(title, str) or not 2 <= len(title.strip()) <= 120:
        raise Problem(400, "Indiquez un motif de 2 à 120 caractères.")
    when = timestamp(scheduled)
    with connection(db, write=True) as c:
        patient_access(c, user, pid)
        cid = uuid4().hex
        c.execute(
            "INSERT INTO consults VALUES(?,?,?,?,?,?,?,?)",
            (cid, pid, user["id"], title.strip(), when, "", "open", 1),
        )
        audit(c, user["id"], "consultation.create")
        return {"id": cid}


def visit_details(db, user, cid):
    with connection(db) as c:
        visit = c.execute(
            "SELECT a.*,p.name FROM consults a JOIN patients p ON p.id=a.patient WHERE a.id=?",
            (cid,),
        ).fetchone()
        if not visit:
            raise Problem(404, "Consultation introuvable.")
        patient_access(c, user, visit["patient"])
        return dict(visit)


def history_page(db, user, pid, after):
    with connection(db) as c:
        patient_access(c, user, pid)
        cursor = c.execute(
            "SELECT scheduled,consult FROM history WHERE patient=? AND consult=?",
            (pid, after),
        ).fetchone()
        if not cursor:
            raise Problem(400, "Position de lecture inconnue.")
        return rows(
            c,
            """SELECT h.*,u.name AS practitioner FROM history h JOIN users u ON h.doctor=u.id
                     WHERE h.patient=? AND (h.scheduled,h.consult)<(?,?)
                     ORDER BY h.scheduled DESC,h.consult DESC LIMIT 20""",
            (pid, *cursor),
        )


def timestamp(raw):
    try:
        when = datetime.fromisoformat(raw)
        if when.tzinfo is None:
            raise ValueError
        return stamp(when)
    except (ValueError, TypeError, OverflowError):
        raise Problem(400, "Horodatage ISO avec fuseau horaire requis.") from None


def ingest(db, device, key, payload):
    kind, value, sequence = (
        payload.get("kind"),
        payload.get("value"),
        payload.get("seq"),
    )
    if (
        kind not in ("pulse", "glucose")
        or type(value) not in (float, int)
        or not -1e9 < value < 1e9
        or not isfinite(value)
    ):
        raise Problem(400, "Type ou valeur de mesure invalide.")
    if not isinstance(sequence, str) or not 1 <= len(sequence) <= 100:
        raise Problem(400, "Identifiant de mesure requis.")
    when = timestamp(payload.get("measured"))
    with connection(db, write=True) as c:
        sensor = c.execute("SELECT * FROM devices WHERE id=?", (device,)).fetchone()
        if not sensor or not compare_digest(sensor["secret_hash"], digest(key)):
            raise Problem(403, "Capteur non autorisé.")
        inserted = c.execute(
            "INSERT OR IGNORE INTO measures VALUES(?,?,?,?,?)",
            (device, sequence, kind, value, when),
        ).rowcount
        if not inserted:
            original = c.execute(
                "SELECT kind,value,measured FROM measures WHERE device=? AND seq=?",
                (device, sequence),
            ).fetchone()
            if tuple(original) != (kind, value, when):
                raise Problem(409, "Cet identifiant correspond déjà à un autre relevé.")
        return {"created": bool(inserted), "patient": sensor["patient"]}
