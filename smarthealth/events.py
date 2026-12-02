"""Bus durable local. Chaque abonné acquitte sa propre livraison."""

import time
from .store import connection, stamp, require_role, audit
from .records import rows
from . import telemetry


def tick(db, now=None):
    now = time.time() if now is None else now
    with connection(db, write=True) as c:
        for event in c.execute(
            "SELECT id FROM events WHERE sent=0 LIMIT 40"
        ).fetchall():
            c.executemany(
                "INSERT OR IGNORE INTO deliveries(event,subscriber) VALUES(?,?)",
                [(event["id"], "history"), (event["id"], "sms")],
            )
            c.execute("UPDATE events SET sent=1 WHERE id=?", (event["id"],))
        queue = c.execute(
            """SELECT event,subscriber FROM deliveries WHERE status='waiting' AND retry_at<=?
                           ORDER BY retry_at,event,subscriber LIMIT 100""",
            (now,),
        ).fetchall()
    for event, subscriber in queue:
        deliver(db, event, subscriber, now)


def deliver(db, event, subscriber, now):
    with connection(db, write=True) as c:
        item = c.execute(
            "SELECT tries FROM deliveries WHERE event=? AND subscriber=? AND status='waiting' AND retry_at<=?",
            (event, subscriber, now),
        ).fetchone()
        if not item:
            return
        tries = item[0]
        sms_online = c.execute(
            "SELECT value FROM flags WHERE key='sms_online'"
        ).fetchone()[0]
        trace = c.execute(
            "SELECT traceparent FROM event_traces WHERE event=?", (event,)
        ).fetchone()
        with telemetry.span("event.consume." + subscriber, trace[0] if trace else ""):
            if subscriber == "sms" and not sms_online:
                tries += 1
                c.execute(
                    "UPDATE deliveries SET tries=?,retry_at=?,status=? WHERE event=? AND subscriber=?",
                    (
                        tries,
                        now + min(60, 2**tries),
                        "failed" if tries >= 6 else "waiting",
                        event,
                        subscriber,
                    ),
                )
                return
            if subscriber == "history":
                c.execute(
                    """INSERT OR IGNORE INTO history
                             SELECT a.id,a.patient,a.title,a.scheduled,a.doctor,a.version,a.note
                             FROM consults a JOIN events e ON e.consult=a.id WHERE e.id=?""",
                    (event,),
                )
            else:
                c.execute(
                    """INSERT OR IGNORE INTO notifications
                             SELECT e.id,a.patient,? FROM consults a JOIN events e ON e.consult=a.id WHERE e.id=?""",
                    (stamp(), event),
                )
            c.execute(
                "UPDATE deliveries SET status='done',tries=tries+1 WHERE event=? AND subscriber=?",
                (event, subscriber),
            )


def set_channel(db, user, online):
    require_role(user, "ops")
    with connection(db, write=True) as c:
        c.execute("UPDATE flags SET value=? WHERE key='sms_online'", (int(online),))
        if online:
            c.execute(
                "UPDATE deliveries SET status='waiting',tries=0,retry_at=0 WHERE subscriber='sms' AND status!='done'"
            )
        audit(c, user["id"], "channel.resume" if online else "channel.pause")


def operations(db, user):
    require_role(user, "ops")
    with connection(db) as c:
        latencies = [
            r[0]
            for r in c.execute(
                "SELECT ms FROM (SELECT ms FROM requests ORDER BY id DESC LIMIT 200) ORDER BY ms"
            )
        ]
        return {
            "online": bool(
                c.execute("SELECT value FROM flags WHERE key='sms_online'").fetchone()[
                    0
                ]
            ),
            "deliveries": rows(
                c,
                "SELECT subscriber,status,COUNT(*) AS n FROM deliveries GROUP BY subscriber,status",
            ),
            "events": c.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "latency": round(latencies[(len(latencies) * 95 - 1) // 100], 1)
            if latencies
            else 0,
            "traces": rows(
                c,
                "SELECT trace,route,status,ms,created FROM requests ORDER BY id DESC LIMIT 12",
            ),
            "audits": rows(
                c, "SELECT action,outcome,created FROM audits ORDER BY id DESC LIMIT 8"
            ),
        }
