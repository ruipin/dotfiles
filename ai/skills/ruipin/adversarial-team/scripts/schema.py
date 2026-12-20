"""Version the SQLite schema and stored JSON together. Keep connections private to ReviewStore."""

import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Dict, List, Optional, get_args, get_origin


# Give every stored record a fixed model below. Increment by one for any SQL schema
# change, new or changed persisted JSON format (records or events), or incompatible
# change to the meaning of stored workflow state.
SCHEMA_VERSION = 2


def _decode_text(data: bytes) -> str:
    """Keep private row contents out of SQLite decoding errors before visibility filtering."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("invalid UTF-8 text, check the session database") from None


class ReviewStore:
    """Keep the connection and transaction private to storage. The workflow receives ordinary dictionaries."""

    LOCK_TIMEOUT_SECONDS = 2
    Error = sqlite3.Error

    def __init__(self, db: sqlite3.Connection, command: str):
        """Check storage under the transaction lock before exposing the store."""
        self._db = db
        self.created_schema = self._ensure_schema(command)

    def _create_schema(self):
        """Stamp the empty database and create both tables before the first session write."""
        self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self._db.execute("CREATE TABLE records(id TEXT PRIMARY KEY, data TEXT NOT NULL)")
        self._db.execute("CREATE TABLE events(id TEXT PRIMARY KEY, data TEXT NOT NULL)")

    def _ensure_schema(self, command: str) -> bool:
        """Reject incompatible storage. Return True only when init stamps a blank database."""
        version, = self._db.execute("PRAGMA user_version").fetchone()
        if version == SCHEMA_VERSION:
            return False

        # Legacy databases also report zero. Never stamp one, even on a repeated init.
        if command == "init" and version == 0 and not self._db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            self._create_schema()
            return True

        raise ValueError(f"database schema version {version}, expected {SCHEMA_VERSION}. Start a new session in a fresh directory.")

    @classmethod
    @contextmanager
    def open(cls, directory: Path, command: str, *, writing: bool):
        """Open one checked transaction. Commit only on success and always close the connection."""
        mode = "rw"
        if command == "init":
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            mode = "rwc"

        # Resolving first can collapse a missing or non-directory component followed by ..
        # and silently select the parent session.
        if not directory.is_dir():
            raise ValueError("invalid session directory")
        uri = (directory.resolve() / "review.sqlite3").as_uri() + "?mode=" + mode
        with closing(sqlite3.connect(uri, uri=True, timeout=cls.LOCK_TIMEOUT_SECONDS, isolation_level=None)) as db:
            db.text_factory = _decode_text
            with db:
                # Reserve the writer slot before reading versions or loading records.
                db.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
                yield cls(db, command)

    def load_records(self) -> dict:
        """Load current records in last-save order, checking their row IDs."""
        # INSERT OR REPLACE puts each new version last. Current views use this
        # order to retain only the latest report after repeated corrections.
        records = {}
        for record_id, data in self._db.execute("SELECT id, data FROM records ORDER BY rowid"):
            record = Record.from_json(data)
            if record.id != record_id:
                raise ValueError("stored record ID disagrees with database row")
            records[record_id] = record.to_dict()
        return records

    @staticmethod
    def _decode_event(event_id, data):
        """Check both streamed and individually requested events against the same format."""
        event = Event.from_json(data)
        if event.event_id != event_id:
            raise ValueError("stored event ID disagrees with database row")
        return event.to_dict()

    def iter_events(self):
        """Yield history across actors in insertion order, decoding only the rows consumed."""
        for event_id, data in self._db.execute("SELECT id, data FROM events ORDER BY rowid"):
            yield self._decode_event(event_id, data)

    def load_event(self, event_id: str) -> Optional[dict]:
        """Return one event or None. The caller must enforce actor visibility."""
        row = self._db.execute("SELECT data FROM events WHERE id=?", (event_id,)).fetchone()
        return self._decode_event(event_id, row[0]) if row else None

    def save_record(self, record: dict, *, actor: str, command: str, event_id: str, **details):
        """Validate both payloads before replacing the current record and appending its snapshot."""
        event = Event.from_dict(dict(actor=actor, command=command, record=record, event_id=event_id, **details))
        snapshot = event.record.to_json()
        history = event.to_json()
        self._db.execute("INSERT OR REPLACE INTO records VALUES (?,?)", (event.record.id, snapshot))
        self._db.execute("INSERT INTO events VALUES (?,?)", (event_id, history))


# Missing keys must stay absent on round trips. None always means an explicit JSON null.
ABSENT: Any = object()


def _unique_fields(pairs):
    """Reject duplicate keys before a JSON decoder can silently discard one."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


class JsonModel:
    """Use the declared dataclass fields as the complete wire format in both directions."""

    @classmethod
    def from_json(cls, data: str):
        """Decode stored JSON without including private keys or values in diagnostics."""
        try:
            payload = json.loads(data, object_pairs_hook=_unique_fields)
        except (ValueError, TypeError, RecursionError):
            raise ValueError(f"invalid {cls.__name__} JSON, check the session database") from None
        return cls.from_dict(payload)

    @classmethod
    def from_dict(cls, data):
        """Check field names and types before constructing a model, including nested snapshots."""
        if type(data) is not dict:
            raise ValueError(f"expected a {cls.__name__} object")
        values = {}
        for field in fields(cls):
            key = "pass" if field.name == "pass_id" else field.name
            if key not in data:
                if field.default is ABSENT:
                    continue
                raise ValueError(f"missing {cls.__name__}.{key}")
            values[field.name] = _decode(data[key], field.type, f"{cls.__name__}.{key}")
        if len(values) != len(data):
            raise ValueError(f"unexpected field in {cls.__name__}, check the storage schema")
        model = cls(**values)
        # The CLI presents keys in their original order, including optional command details.
        object.__setattr__(model, "_order", tuple(data))
        return model

    def to_dict(self):
        """Restore wire keys and ordinary dictionaries for the workflow."""
        result = {}
        for field in fields(self):
            value = getattr(self, field.name)
            if value is ABSENT:
                continue
            if isinstance(value, JsonModel):
                value = value.to_dict()
            elif type(value) is list:
                value = [item.to_dict() if isinstance(item, JsonModel) else item for item in value]
            key = "pass" if field.name == "pass_id" else field.name
            result[key] = value
        return {key: result[key] for key in getattr(self, "_order", result)}

    def to_json(self) -> str:
        """Recheck direct constructors and mutable collections before writing."""
        data = self.to_dict()
        type(self).from_dict(data)
        return json.dumps(data)


def _decode(value, expected, location):
    """Check only the types used below. Never coerce bool to int or accept arbitrary objects."""
    if expected == Optional[str]:
        if value is None:
            return None
        expected = str
    if get_origin(expected) is list:
        if type(value) is list:
            return [_decode(item, get_args(expected)[0], location) for item in value]
    elif expected == Dict[str, Optional[str]]:
        # Check names are the only user-defined keys in stored objects.
        if type(value) is dict and all(type(key) is str for key in value):
            return {key: _decode(item, Optional[str], location) for key, item in value.items()}
    elif issubclass(expected, JsonModel):
        return expected.from_dict(value)
    elif type(value) is expected:
        return value
    raise ValueError(f"invalid type or value for {location}")


@dataclass(frozen=True)
class Record(JsonModel):
    """Shared record identity. Dispatch both current rows and historical snapshots by kind."""

    kind: str
    id: str
    version: int

    @classmethod
    def from_dict(cls, data):
        """A concrete decoder must agree with the stored discriminator."""
        kind = data.get("kind") if type(data) is dict else None
        model = RECORD_TYPES.get(kind) if type(kind) is str else None
        if not model or cls not in (Record, model):
            raise ValueError("invalid stored record kind")
        if cls is Record:
            return model.from_dict(data)
        return super().from_dict(data)


@dataclass(frozen=True)
class Assignment(Record):
    """Current authorization and inputs for one participant."""

    actor: str
    active: bool
    owner: str
    phase: str
    parent: str
    role: str
    scope: str
    checkpoint: str
    constraints: str
    pass_id: str


@dataclass(frozen=True)
class WorkPass(Record):
    """Immutable assignment inputs for a single pass."""

    actor: str
    role: str
    phase: str
    owner: str
    assignment: str
    epoch: Optional[str]
    checkpoint: str
    constraints: str


@dataclass(frozen=True)
class Submission(Record):
    """Writer prose, including the writer's own account of checks."""

    actor: str
    assignment: str
    checkpoint: str
    pass_id: str
    changes: str
    checks: str
    uncertainties: str


@dataclass(frozen=True)
class Report(Record):
    """Reviewer summary and citations. Only rejected reports include correction details."""

    actor: str
    assignment: str
    checkpoint: str
    pass_id: str
    status: str
    text: str
    critique: List[str]
    reason: str = ABSENT
    invalid_critique: List[str] = ABSENT


@dataclass(frozen=True)
class Notice(Record):
    """Missing information and any evidence of delivery."""

    status: str
    finding: str
    impact: str
    missing: str
    resume: str
    evidence: str = ABSENT


@dataclass(frozen=True)
class Decision(JsonModel):
    """Most recent disposition on a finding, retained across rechecks."""

    actor: str
    command: str
    checkpoint: str
    assignment: str = ABSENT
    pass_id: str = ABSENT
    evidence: str = ABSENT
    reason: str = ABSENT
    missing: str = ABSENT
    resume: str = ABSENT


@dataclass(frozen=True)
class Finding(Record):
    """Original critique and current disposition, including merged aliases."""

    actor: str
    checkpoint: str
    status: str
    owner: str
    severity: str
    location: str
    evidence: str
    impact: str
    action: str
    check: str
    assignment: str = ABSENT
    pass_id: str = ABSENT
    decision: Decision = ABSENT
    aliases: List[str] = ABSENT
    canonical: str = ABSENT


@dataclass(frozen=True)
class Session(Record):
    """Shared checkpoint inputs and recovery or stop snapshots."""

    brief: str
    mode: str
    low_effort: bool
    has_published: bool
    constraints: str
    checkpoint: str
    phase: str
    candidate: Optional[str]
    submission: Optional[str]
    checks: Dict[str, Optional[str]]
    epoch: Optional[str]
    status: str
    integration: Optional[str]
    recovery: Optional[str]
    provenance: Optional[str] = ABSENT
    reason: str = ABSENT
    outstanding: List[Finding] = ABSENT
    problems: List[str] = ABSENT


RECORD_TYPES = {
    "assignment": Assignment, "pass": WorkPass, "submission": Submission, "report": Report,
    "notice": Notice, "finding": Finding, "session": Session,
}


@dataclass(frozen=True)
class Event(JsonModel):
    """One historical snapshot, plus details specific to that command and record kind."""

    actor: str
    command: str
    record: Record
    event_id: str
    finding_id: str = ABSENT
    pass_id: str = ABSENT
    assignment: str = ABSENT
    checkpoint: str = ABSENT
    severity: str = ABSENT
    location: str = ABSENT
    evidence: str = ABSENT
    impact: str = ABSENT
    action: str = ABSENT
    check: str = ABSENT
    name: str = ABSENT
    reason: str = ABSENT

    @classmethod
    def from_dict(cls, data):
        """Validate critique details and check any finding reference against its snapshot."""
        event = super().from_dict(data)
        if event.command in {"find", "observe"}:
            event._check_critique()
        if event.finding_id is not ABSENT and event.finding_id != event.record.id:
            raise ValueError("event finding_id disagrees with snapshot")
        return event

    def _check_critique(self):
        """FIND stores critique in the finding. OBSERVE preserves that snapshot and adds its own critique."""
        if not isinstance(self.record, Finding):
            raise ValueError("expected a finding snapshot for critique")
        _require_critique_text(self, "actor", "event_id", "finding_id", "pass_id")

        # A later reviewer may observe a finding opened by someone else, including root.
        details = self
        if self.command == "find":
            details = self.record
            if details.pass_id != self.pass_id or details.actor != self.actor:
                raise ValueError("critique actor or pass disagrees with finding snapshot")
        _require_critique_text(details, "assignment", "checkpoint", "severity", "location", "evidence", "impact", "action", "check")


def _require_critique_text(details, *names):
    """Check required critique strings without printing private values."""
    for field in names:
        value = getattr(details, field)
        if value is ABSENT or not value.strip():
            raise ValueError(f"missing or blank critique {field}")
