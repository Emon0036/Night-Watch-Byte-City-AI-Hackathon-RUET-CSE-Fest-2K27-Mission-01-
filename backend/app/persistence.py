"""Optional SQLite commit journal. Only committed deliveries survive a restart."""
import json
import sqlite3


class Journal:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=0.25)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS deliveries (
            session TEXT NOT NULL, seq INTEGER NOT NULL, event TEXT NOT NULL,
            status INTEGER NOT NULL, body TEXT NOT NULL, rules TEXT,
            PRIMARY KEY(session, seq))""")

    def append(self, event, status, body, night):
        compiled = None
        if event["type"] in ("SESSION_START","RULES_UPDATE"):
            compiled = json.dumps([night.rules,night.default,sorted(night.dependencies)])
        with self.db:
            self.db.execute("INSERT INTO deliveries VALUES (?,?,?,?,?,?)",
                            (event["session_id"],event["seq"],json.dumps(event),status,json.dumps(body),compiled))

    def read(self, session):
        for raw,status,response,compiled in self.db.execute(
                "SELECT event,status,body,rules FROM deliveries WHERE session=? ORDER BY seq", (session,)):
            yield json.loads(raw), status, json.loads(response), json.loads(compiled) if compiled else None

    def close(self):
        self.db.close()
