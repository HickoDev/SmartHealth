"""Travailleur d'imagerie local. Analyse descriptive de niveaux de gris synthétiques."""

import json
import sys
from uuid import uuid4
from .store import Problem, connection, patient_access, require_role, stamp


def enqueue(db, user, pid, pixels):
    require_role(user, "doctor")
    if (
        not isinstance(pixels, list)
        or len(pixels) != 32 * 32
        or any(type(v) is not int or not 0 <= v <= 255 for v in pixels)
    ):
        raise Problem(400, "Une image 32 × 32 en niveaux de gris est attendue.")
    job = uuid4().hex
    with connection(db, write=True) as c:
        patient_access(c, user, pid)
        c.execute(
            "INSERT INTO images VALUES(?,?,?, ?,NULL,?)",
            (job, pid, "queued", bytes(pixels), stamp()),
        )
    return {"id": job, "status": "queued"}


def run_one(db):
    # Une courte transaction protège le traitement de la petite image et son résultat.
    with connection(db, write=True) as c:
        row = c.execute(
            "SELECT id,pixels FROM images WHERE status='queued' ORDER BY created,id LIMIT 1"
        ).fetchone()
        if not row:
            return False
        pixels = row["pixels"]
        result = {
            "width": 32,
            "height": 32,
            "min": min(pixels),
            "max": max(pixels),
            "mean": round(sum(pixels) / len(pixels), 1),
        }
        c.execute(
            "UPDATE images SET status='done',result=?,pixels=NULL WHERE id=?",
            (json.dumps(result), row["id"]),
        )
        return True


if __name__ == "__main__":
    for line in sys.stdin:
        if line.strip() == "run":
            run_one(sys.argv[1])
