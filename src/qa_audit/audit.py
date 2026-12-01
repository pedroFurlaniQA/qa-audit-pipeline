"""Append-only, hash-chained audit trail and the artifact store that feeds it.

Every event carries the hash of the previous one, so editing, removing or reordering a line
breaks the chain. Every artifact is written once, by an actor allowed to write it, and its
SHA-256 goes into the trail, so a later change to a report or a piece of evidence is detectable.
"""
import hashlib
import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

from .agents import AGENTS

GENESIS = "0" * 64
AUDIT_FILE = "audit.jsonl"


def _digest(body: dict) -> str:
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class AuditLog:
    """Thread-safe: scenarios are executed in parallel and all of them log here."""

    def __init__(self, path: Path, run_id: str = "", redact: Callable[[str], str] | None = None,
                 on_event: Callable[[dict], None] | None = None):
        self.path = Path(path)
        self.run_id = run_id
        self.head = GENESIS
        self._seq = 0
        self._redact = redact or (lambda text: text)
        self._on_event = on_event
        self._lock = threading.Lock()
        if self.path.exists():  # reopening an existing run, e.g. to record the human review
            events = read_events(self.path)
            if events:
                self.run_id, self._seq, self.head = events[0]["run_id"], events[-1]["seq"], events[-1]["hash"]

    def record(self, actor: str, event: str, **data) -> dict:
        if actor not in AGENTS:
            raise ValueError(f"unknown actor {actor!r}")
        with self._lock:
            body = {
                "seq": self._seq + 1,
                "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "run_id": self.run_id,
                "actor": actor,
                "event": event,
                "data": data,
                "prev": self.head,
            }
            body = json.loads(self._redact(json.dumps(body, ensure_ascii=False)))
            body["hash"] = _digest(body)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(body, ensure_ascii=False) + "\n")
            self._seq, self.head = body["seq"], body["hash"]
        if self._on_event:
            self._on_event(body)
        return body


class PermissionDenied(Exception):
    pass


class ArtifactStore:
    """The only way anything gets written into a run directory."""

    def __init__(self, root: Path, audit: AuditLog, redact: Callable[[str], str] | None = None):
        self.root = Path(root)
        self.audit = audit
        self._redact = redact or (lambda text: text)

    def path(self, relpath: str) -> Path:
        return self.root / relpath

    def read(self, relpath: str) -> str:
        return self.path(relpath).read_text(encoding="utf-8")

    def reserve(self, actor: str, relpath: str) -> Path:
        """Check that `actor` may create `relpath` and return where to write it."""
        parts = PurePosixPath(relpath).parts
        if not parts or PurePosixPath(relpath).is_absolute() or ".." in parts or "\\" in relpath or ":" in relpath:
            raise PermissionDenied(f"invalid artifact path {relpath!r}")
        if not any(fnmatch(relpath, pattern) for pattern in AGENTS[actor].writes):
            self.audit.record(actor, "guardrail.write_denied", path=relpath)
            raise PermissionDenied(f"{actor} may not write {relpath}")
        target = self.path(relpath)
        if target.exists():
            self.audit.record(actor, "guardrail.overwrite_denied", path=relpath)
            raise PermissionDenied(f"{relpath} already exists; artifacts are write-once")
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def write(self, actor: str, relpath: str, content: str) -> str:
        target = self.reserve(actor, relpath)
        target.write_text(self._redact(content), encoding="utf-8", newline="\n")
        return self.register(actor, relpath)

    def write_json(self, actor: str, relpath: str, data) -> str:
        return self.write(actor, relpath, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    def register(self, actor: str, relpath: str) -> str:
        """Record a file that a tool (browser, pytest) wrote to a path obtained from reserve()."""
        target = self.path(relpath)
        self.audit.record(actor, "artifact.written", path=relpath, sha256=sha256_file(target),
                          bytes=target.stat().st_size)
        return relpath


def verify_run(run_dir: Path) -> list[str]:
    """Every integrity problem in a run directory. An empty list means the run is intact."""
    run_dir = Path(run_dir)
    log = run_dir / AUDIT_FILE
    if not log.exists():
        return [f"{AUDIT_FILE} is missing"]
    problems: list[str] = []
    try:
        events = read_events(log)
    except json.JSONDecodeError as exc:
        return [f"{AUDIT_FILE} is not valid JSON lines: {exc}"]
    prev, recorded = GENESIS, {}
    for position, event in enumerate(events, 1):
        body = {key: value for key, value in event.items() if key != "hash"}
        if event.get("seq") != position:
            problems.append(f"event {position}: sequence number is {event.get('seq')}")
        if event.get("prev") != prev:
            problems.append(f"event {position}: does not link to the previous event")
        if event.get("hash") != _digest(body):
            problems.append(f"event {position}: content does not match its hash")
        prev = event.get("hash", "")
        if event.get("event") == "artifact.written":
            recorded[event["data"]["path"]] = event["data"]["sha256"]
    for relpath, digest in recorded.items():
        target = run_dir / relpath
        if not target.exists():
            problems.append(f"{relpath}: recorded in the audit trail but missing")
        elif sha256_file(target) != digest:
            problems.append(f"{relpath}: content changed after it was recorded")
    for target in run_dir.rglob("*"):
        relpath = target.relative_to(run_dir).as_posix()
        if target.is_file() and relpath != AUDIT_FILE and "__pycache__" not in relpath and relpath not in recorded:
            problems.append(f"{relpath}: not recorded in the audit trail")
    return problems
