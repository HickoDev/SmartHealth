"""Le serveur relaie des textes chiffrés pour le patient et le praticien affecté."""

import base64
import binascii
import json
import re
from uuid import uuid4
from .store import Problem, audit, connection, patient_access, stamp


def publish_key(db, user, jwk):
    if user["role"] not in ("doctor", "patient"):
        raise Problem(403, "Profil clinique requis.")
    if (
        not isinstance(jwk, dict)
        or jwk.get("kty") != "RSA"
        or jwk.get("e") != "AQAB"
        or not re.fullmatch(r"[A-Za-z0-9_-]{342}", str(jwk.get("n", "")))
    ):
        raise Problem(400, "Clé publique RSA 2048 attendue.")
    public = json.dumps(
        {"kty": "RSA", "e": "AQAB", "n": jwk["n"], "alg": "RSA-OAEP-256"},
        sort_keys=True,
    )
    with connection(db, write=True) as c:
        existing = c.execute(
            "SELECT jwk FROM public_keys WHERE user_id=?", (user["id"],)
        ).fetchone()
        if existing and existing[0] != public:
            raise Problem(
                409, "Ce profil utilise déjà une clé sur un autre navigateur."
            )
        c.execute("INSERT OR IGNORE INTO public_keys VALUES(?,?)", (user["id"], public))
    return {"ok": True}


def listing(db, user, pid):
    with connection(db) as c:
        patient = patient_access(c, user, pid)
        members = (pid, patient["doctor"])
        keys = {
            r[0]: json.loads(r[1])
            for r in c.execute(
                "SELECT user_id,jwk FROM public_keys WHERE user_id IN (?,?)", members
            )
        }
        items = []
        for row in c.execute(
            "SELECT * FROM envelopes WHERE patient=? ORDER BY created DESC,id DESC LIMIT 25",
            (pid,),
        ):
            wrap = json.loads(row["wrapped"]).get(user["id"])
            if wrap:
                items.append(
                    {
                        "id": row["id"],
                        "sender": row["sender"],
                        "created": row["created"],
                        "iv": row["iv"],
                        "cipher": row["cipher"],
                        "key": wrap,
                    }
                )
        return {"members": members, "keys": keys, "items": items}


def decoded_size(value):
    try:
        if not isinstance(value, str):
            return -1
        return len(base64.b64decode(value, validate=True))
    except (ValueError, binascii.Error):
        return -1


def post(db, user, pid, data):
    if (
        decoded_size(data.get("iv")) != 12
        or not 17 <= decoded_size(data.get("cipher")) <= 8192
    ):
        raise Problem(400, "Enveloppe AES-GCM invalide.")
    wraps = data.get("keys")
    with connection(db, write=True) as c:
        patient = patient_access(c, user, pid)
        members = {pid, patient["doctor"]}
        if (
            not isinstance(wraps, dict)
            or set(wraps) != members
            or any(decoded_size(v) != 256 for v in wraps.values())
        ):
            raise Problem(
                400, "Une clé enveloppée est requise pour chaque destinataire."
            )
        for member in members:
            if not c.execute(
                "SELECT 1 FROM public_keys WHERE user_id=?", (member,)
            ).fetchone():
                raise Problem(
                    409, "Les deux profils doivent ouvrir leur espace Documents."
                )
        doc = uuid4().hex
        c.execute(
            "INSERT INTO envelopes VALUES(?,?,?,?,?,?,?)",
            (
                doc,
                pid,
                user["id"],
                stamp(),
                data["iv"],
                data["cipher"],
                json.dumps(wraps),
            ),
        )
        audit(c, user["id"], "document.deposit")
    return {"id": doc}
