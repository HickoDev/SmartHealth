"""Serveur MCP stdio de lecture, délégué à une session et à un dossier précis."""

import json
import os
import sys
from .records import record
from .store import Problem, require_role, session_user

VERSION = "2025-06-18"
TOOL = {
    "name": "lire_dossier",
    "description": "Lit des extraits du seul dossier délégué.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def excerpts(db, token, pid):
    user = session_user(db, token)
    require_role(user, "doctor")
    data = record(db, user, pid)
    sources = [
        {"id": "D1", "title": "Motif du suivi", "text": data["patient"]["brief"]}
    ]
    for key, label, unit, ref in [
        ("pulse", "Fréquence cardiaque", "bpm", "D2"),
        ("glucose", "Glycémie", "g/L", "D3"),
    ]:
        latest = next((m for m in data["measures"] if m["kind"] == key), None)
        if latest:
            sources.append(
                {
                    "id": ref,
                    "title": label,
                    "text": f"{label} : {latest['value']:g} {unit}, relevé le {latest['measured']}.",
                }
            )
    if data["history"]:
        last = data["history"][0]
        sources.append(
            {
                "id": "D4",
                "title": "Dernière consultation validée",
                "text": f"{last['title']}, le {last['scheduled'][:10]}, avec {last['practitioner']}.",
            }
        )
    return sources


def serve(instream, outstream, db, token, pid):
    initialized = ready = False
    for line in instream:
        request_id = None
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise Problem(-32600, "Requête JSON-RPC invalide.")
            request_id = msg.get("id")
            method = msg.get("method")
            params = msg.get("params", {})
            if method == "notifications/initialized" and initialized:
                ready = True
                continue
            if request_id is None:
                continue
            if method == "initialize":
                initialized = True
                result = {
                    "protocolVersion": VERSION,
                    "serverInfo": {"name": "smarthealth-dossiers", "version": "1.0"},
                    "capabilities": {"tools": {}},
                }
            elif method == "ping":
                result = {}
            elif not ready:
                raise Problem(-32002, "Initialisation requise.")
            elif method == "tools/list":
                result = {"tools": [TOOL]}
            elif method == "tools/call":
                if (
                    not isinstance(params, dict)
                    or params.get("name") != TOOL["name"]
                    or params.get("arguments", {}) != {}
                ):
                    raise Problem(-32602, "Outil ou paramètres inconnus.")
                try:
                    data = excerpts(db, token, pid)
                    result = {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(data, ensure_ascii=False),
                            }
                        ],
                        "isError": False,
                    }
                except Problem as problem:
                    result = {
                        "content": [{"type": "text", "text": str(problem)}],
                        "isError": True,
                    }
            else:
                raise Problem(-32601, "Méthode inconnue.")
            reply = {"jsonrpc": "2.0", "id": request_id, "result": result}
        except (Problem, ValueError) as exc:
            reply = {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {
                    "code": exc.status if isinstance(exc, Problem) else -32700,
                    "message": str(exc),
                },
            }
        outstream.write(json.dumps(reply, ensure_ascii=True) + "\n")
        outstream.flush()


if __name__ == "__main__":
    serve(
        sys.stdin,
        sys.stdout,
        os.environ["SMARTHEALTH_DB"],
        os.environ["SMARTHEALTH_TOKEN"],
        os.environ["SMARTHEALTH_PATIENT"],
    )
