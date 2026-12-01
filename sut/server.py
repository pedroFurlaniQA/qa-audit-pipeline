"""The demo system under test: static pages plus a small JSON API backed by SQLite.

It stands in for a team's test environment. Creating a customer writes to two tables
(`customers` and `email_outbox`), which is what makes test data cleanup a real problem:
a test that only removes what it knows it created leaves the second table behind.
"""
import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, phone TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS email_outbox (
    id INTEGER PRIMARY KEY, recipient TEXT NOT NULL, subject TEXT NOT NULL);
"""
# Data that was in the environment before any test ran. Cleanup must never touch it.
SEED = [("Helena Prado", "helena.prado@tessera.example", "+55 11 4000-0001"),
        ("Otavio Lins", "otavio.lins@tessera.example", "+55 11 4000-0002")]


def init_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executescript(SCHEMA)
        if db.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0:
            db.executemany("INSERT INTO customers (name, email, phone) VALUES (?, ?, ?)", SEED)


class _Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, db_path: Path, **kwargs):
        self.db_path = db_path
        super().__init__(*args, **kwargs)

    def log_message(self, *args) -> None:
        pass

    def _reply(self, status: int, body: dict) -> None:
        payload = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self) -> None:
        if self.path != "/api/customers":
            return self._reply(404, {"error": "Not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            name, email, phone = (str(body[key]).strip() for key in ("name", "email", "phone"))
        except (ValueError, KeyError, TypeError):
            return self._reply(400, {"error": "Name, email and phone are required"})
        if not name or "@" not in email or not phone:
            return self._reply(400, {"error": "Name, a valid email and phone are required"})
        try:
            with closing(sqlite3.connect(self.db_path)) as db, db:
                db.execute("INSERT INTO customers (name, email, phone) VALUES (?, ?, ?)", (name, email, phone))
                db.execute("INSERT INTO email_outbox (recipient, subject) VALUES (?, ?)",
                           (email, f"Welcome to Tessera Store, {name}"))
        except sqlite3.IntegrityError:
            return self._reply(409, {"error": "Email already registered"})
        return self._reply(201, {"name": name})


@contextmanager
def serve(directory: Path, db_path: Path) -> Iterator[str]:
    """Serve the site and the API on a free local port and yield the base URL."""
    init_db(db_path)
    handler = partial(_Handler, directory=str(directory), db_path=db_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
