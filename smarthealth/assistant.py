"""Recherche dans le dossier autorisé, puis synthèse locale avec ses sources."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata
from urllib import request
from urllib.error import URLError
from .mcp_records import VERSION
from .store import Problem, connection, patient_access, require_role

RULES = [
    {
        "id": "R1",
        "title": "Traçabilité des relevés · v1",
        "text": "Conserver le type de mesure, son unité et son horodatage pour la relecture.",
    },
    {
        "id": "R2",
        "title": "Relecture de la synthèse · v1",
        "text": "Le praticien vérifie les passages cités avant de valider la consultation.",
    },
]
STOP = {
    "pour",
    "des",
    "les",
    "une",
    "sur",
    "dans",
    "avec",
    "est",
    "son",
    "mon",
    "plus",
    "derniers",
    "derniere",
    "dernier",
    "quels",
    "quelles",
    "sont",
}


def terms(text):
    ascii_text = (
        unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    )
    words = set(re.findall(r"[a-z]{3,}", ascii_text)) - STOP
    if words & {"pouls", "cardiaque", "frequence", "coeur"}:
        words.add("cardiaque")
    if words & {"glucose", "glycemie", "sucre"}:
        words.add("glycemie")
    return words


def authorized_sources(db, token, pid):
    calls = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": VERSION,
                "capabilities": {},
                "clientInfo": {"name": "smarthealth", "version": "1"},
            },
        },
        {"method": "notifications/initialized"},
        {
            "id": 2,
            "method": "tools/call",
            "params": {"name": "lire_dossier", "arguments": {}},
        },
    ]
    wire = "".join(json.dumps({"jsonrpc": "2.0", **call}) + "\n" for call in calls)
    env = {
        **os.environ,
        "SMARTHEALTH_DB": str(Path(db).resolve()),
        "SMARTHEALTH_TOKEN": token,
        "SMARTHEALTH_PATIENT": pid,
    }
    try:
        reply = subprocess.run(
            [sys.executable, "-m", "smarthealth.mcp_records"],
            input=wire,
            text=True,
            capture_output=True,
            timeout=8,
            env=env,
            cwd=Path(__file__).resolve().parents[1],
            check=True,
        )
        messages = [json.loads(line) for line in reply.stdout.splitlines()]
        result = messages[-1]["result"]
        if result.get("isError"):
            raise Problem(403, "La délégation de lecture du dossier a été refusée.")
        return json.loads(result["content"][0]["text"])
    except (subprocess.SubprocessError, KeyError, ValueError, IndexError):
        raise Problem(
            503, "Le service de lecture des dossiers est indisponible."
        ) from None


def summarize(db, user, token, pid, question):
    require_role(user, "doctor")
    if not isinstance(question, str) or not 3 <= len(question.strip()) <= 400:
        raise Problem(400, "Saisissez une question de 3 à 400 caractères.")
    with connection(db) as c:
        patient_access(c, user, pid)
    docs = authorized_sources(db, token, pid)
    query = terms(question)

    def relevance(item):
        return len(query & terms(item["title"] + " " + item["text"]))

    matches = sorted(
        [item for item in docs if relevance(item)], key=relevance, reverse=True
    )
    broad = bool(
        query
        & {
            "synthese",
            "synthesez",
            "resume",
            "dossier",
            "resumer",
            "suivi",
            "bilan",
            "mesures",
            "releves",
        }
    )
    selected = (
        (matches + [d for d in docs if d not in matches])[:4] if broad else matches[:3]
    )
    if not selected:
        return {
            "mode": "Extraits locaux",
            "answer": "Aucun passage du dossier ne répond à cette question. Précisez la mesure ou la consultation recherchée.",
            "sources": [],
        }
    rule = max(RULES, key=relevance)
    selected.append(rule)
    model = os.environ.get("SMARTHEALTH_OLLAMA_MODEL", "").strip()
    if not model:
        return {
            "mode": "Extraits locaux",
            "answer": "\n".join(f"{s['text']} [{s['id']}]" for s in selected),
            "sources": selected,
        }
    prompt = json.dumps({"question": question, "sources": selected}, ensure_ascii=False)
    payload = {
        "model": model,
        "stream": False,
        "prompt": prompt,
        "system": "Résume en français uniquement les faits du contexte. Cite les identifiants entre crochets. Aucune recommandation ou interprétation diagnostique.",
    }
    req = request.Request(
        "http://127.0.0.1:11434/api/generate",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with request.urlopen(req, timeout=45) as response:
            answer = json.load(response)["response"]
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError
    except (URLError, OSError, ValueError, KeyError):
        raise Problem(
            503, "Ollama est indisponible. Vérifiez le modèle local configuré."
        ) from None
    return {"mode": "Ollama local", "answer": answer, "sources": selected}
