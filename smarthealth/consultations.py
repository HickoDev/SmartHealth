"""Domaine et cas d'usage de validation. Le dépôt est le port sortant."""

from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4
from .store import Problem, audit, connection, patient_access, require_role, stamp
from . import telemetry


@dataclass(frozen=True)
class Consultation:
    id: str
    patient: str
    doctor: str
    status: str
    version: int


class ConsultationRepository(Protocol):
    def get(self, cid: str) -> Consultation: ...
    def record_validation(self, consult: Consultation, note: str) -> None: ...


def validate(repo: ConsultationRepository, cid, doctor, expected, note):
    consult = repo.get(cid)
    if consult.doctor != doctor:
        raise Problem(403, "Seul le praticien affecté peut valider.")
    if consult.status != "open" or consult.version != expected:
        raise Problem(409, "La consultation a changé. Rechargez le dossier.")
    repo.record_validation(consult, note)
    return {"id": cid, "status": "validated", "version": expected + 1}


class SqlConsultations:
    def __init__(self, con, user):
        self.con = con
        self.user = user

    def get(self, cid):
        row = self.con.execute(
            "SELECT id,patient,doctor,status,version FROM consults WHERE id=?", (cid,)
        ).fetchone()
        if not row:
            raise Problem(404, "Consultation introuvable.")
        patient_access(self.con, self.user, row["patient"])
        return Consultation(**dict(row))

    def record_validation(self, consult, note):
        changed = self.con.execute(
            "UPDATE consults SET status='validated',version=version+1,note=? WHERE id=? AND version=? AND status='open'",
            (note, consult.id, consult.version),
        ).rowcount
        if changed != 1:
            raise Problem(409, "Cette consultation a déjà changé.")
        event_id = uuid4().hex
        self.con.execute(
            "INSERT INTO events(id,consult,created) VALUES(?,?,?)",
            (event_id, consult.id, stamp()),
        )
        self.con.execute(
            "INSERT INTO event_traces VALUES(?,?)", (event_id, telemetry.context.get())
        )
        audit(self.con, self.user["id"], "consultation.validate")


def validate_request(db, user, cid, expected, note):
    require_role(user, "doctor")
    if type(expected) is not int or not isinstance(note, str) or len(note) > 4000:
        raise Problem(400, "Version ou compte rendu invalide.")
    with connection(db, write=True) as c:
        return validate(
            SqlConsultations(c, user), cid, user["id"], expected, note.strip()
        )
