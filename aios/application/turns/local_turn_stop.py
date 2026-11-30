"""Shared, short-lived cooperative Stop records for authenticated Local-only turns."""

import hashlib
import logging
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from time import time
from typing import Literal, NotRequired, TypedDict, cast, get_args

from aios import config
from aios.core.llm import local_ollama_stop_scope


Disposition = Literal[
    "running", "stopping", "stopped", "finished", "paused", "unconfirmed"
]
Terminal = Literal["stopped", "finished", "paused", "unconfirmed"]
_STATES = frozenset(get_args(Disposition))
logger = logging.getLogger(__name__)

WriteAction = Literal["create", "edit"]


class ApprovedFileWrite(TypedDict):
    filepath: str
    action: WriteAction


class StopReceipt(TypedDict):
    turn_id: str
    status: Disposition
    approved_file_writes: NotRequired[list[ApprovedFileWrite]]


class _StopAtBoundary(BaseException):
    """Leave the controlled iterator without converting a stop into an error frame."""


class _StopStateUnavailable(BaseException):
    """Stop advancing a controlled turn whose Stop state can no longer be read."""


@dataclass(frozen=True)
class LocalTurn:
    turn_id: str
    owner_key: str

    @classmethod
    def for_session(cls, session_id: str, turn_id: str) -> "LocalTurn":
        return cls(turn_id, hashlib.sha256(session_id.encode("utf-8")).hexdigest())


class LocalTurnStops:
    """The API processes must share one local SQLite data directory."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = (
            db_path
            if db_path is not None
            else config.DATA_DIR / "local-turn-stops.sqlite3"
        )
        self._schema_lock = Lock()
        self._initialized = False

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._db_path, timeout=2)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            if not self._initialized:
                with self._schema_lock:
                    if not self._initialized:
                        with db:
                            db.execute("""
                                CREATE TABLE IF NOT EXISTS local_turn_stop (
                                    owner_key TEXT NOT NULL,
                                    turn_id TEXT NOT NULL,
                                    state TEXT NOT NULL CHECK (
                                        state IN ('running', 'stopping', 'stopped', 'finished', 'paused', 'unconfirmed')
                                    ),
                                    expires_at REAL NOT NULL,
                                    PRIMARY KEY (owner_key, turn_id)
                                )
                            """)
                            db.execute("""
                                CREATE TABLE IF NOT EXISTS local_turn_stop_write (
                                    owner_key TEXT NOT NULL,
                                    turn_id TEXT NOT NULL,
                                    filepath TEXT NOT NULL,
                                    action TEXT NOT NULL CHECK (action IN ('create', 'edit')),
                                    PRIMARY KEY (owner_key, turn_id, filepath, action),
                                    FOREIGN KEY (owner_key, turn_id)
                                        REFERENCES local_turn_stop (owner_key, turn_id) ON DELETE CASCADE
                                )
                            """)
                        self._initialized = True
            yield db

    @staticmethod
    def _state(db: sqlite3.Connection, turn: LocalTurn) -> Disposition | None:
        row = db.execute(
            "SELECT state FROM local_turn_stop WHERE owner_key = ? AND turn_id = ? AND expires_at > ?",
            (turn.owner_key, turn.turn_id, time()),
        ).fetchone()
        return (
            cast(Disposition, row[0]) if row is not None and row[0] in _STATES else None
        )

    def open(self, session_id: str, turn_id: str) -> LocalTurn | None:
        turn = LocalTurn.for_session(session_id, turn_id)
        try:
            with self._connection() as db, db:
                db.execute("BEGIN IMMEDIATE")
                now = time()
                db.execute("DELETE FROM local_turn_stop WHERE expires_at <= ?", (now,))
                if (
                    db.execute("SELECT COUNT(*) FROM local_turn_stop").fetchone()[0]
                    >= 256
                ):
                    return None
                db.execute(
                    "INSERT INTO local_turn_stop VALUES (?, ?, 'running', ?)",
                    (turn.owner_key, turn.turn_id, now + 3600),
                )
            return turn
        except sqlite3.Error:
            logger.warning("Local-only Stop store unavailable at admission")
            return None

    def request(self, session_id: str, turn_id: str) -> Disposition | None:
        receipt = self.request_receipt(session_id, turn_id)
        return receipt["status"] if receipt is not None else None

    def request_receipt(self, session_id: str, turn_id: str) -> StopReceipt | None:
        turn = LocalTurn.for_session(session_id, turn_id)
        try:
            with self._connection() as db, db:
                db.execute(
                    """
                    UPDATE local_turn_stop SET state = 'stopping'
                    WHERE owner_key = ? AND turn_id = ? AND state = 'running' AND expires_at > ?
                """,
                    (turn.owner_key, turn.turn_id, time()),
                )
                return self._receipt(db, turn)
        except sqlite3.Error:
            logger.warning("Local-only Stop request could not be recorded")
            return None

    def read(self, session_id: str, turn_id: str) -> Disposition | None:
        return self._read_turn(LocalTurn.for_session(session_id, turn_id))

    @staticmethod
    def _receipt(db: sqlite3.Connection, turn: LocalTurn) -> StopReceipt | None:
        rows = db.execute(
            """
            SELECT turns.state, writes.filepath, writes.action
            FROM local_turn_stop AS turns
            LEFT JOIN local_turn_stop_write AS writes USING (owner_key, turn_id)
            WHERE turns.owner_key = ? AND turns.turn_id = ? AND turns.expires_at > ?
            ORDER BY writes.filepath, writes.action
        """,
            (turn.owner_key, turn.turn_id, time()),
        ).fetchall()
        if not rows or rows[0][0] not in _STATES:
            return None
        receipt: StopReceipt = {
            "turn_id": turn.turn_id,
            "status": cast(Disposition, rows[0][0]),
        }
        writes: list[ApprovedFileWrite] = [
            {"filepath": filepath, "action": action}
            for _, filepath, action in rows
            if filepath is not None
        ]
        if writes:
            receipt["approved_file_writes"] = writes
        return receipt

    def read_receipt(self, session_id: str, turn_id: str) -> StopReceipt | None:
        return self._read_receipt(LocalTurn.for_session(session_id, turn_id))

    def _read_receipt(self, turn: LocalTurn) -> StopReceipt | None:
        try:
            with self._connection() as db:
                return self._receipt(db, turn)
        except sqlite3.Error:
            logger.warning("Local-only Stop receipt unavailable")
            return None

    def record_approved_write(
        self, turn: LocalTurn, filepath: str, action: WriteAction
    ) -> None:
        try:
            with self._connection() as db, db:
                db.execute(
                    """
                    INSERT OR IGNORE INTO local_turn_stop_write (owner_key, turn_id, filepath, action)
                    SELECT owner_key, turn_id, ?, ? FROM local_turn_stop
                    WHERE owner_key = ? AND turn_id = ? AND expires_at > ?
                """,
                    (filepath, action, turn.owner_key, turn.turn_id, time()),
                )
        except sqlite3.Error:
            logger.warning(
                "Local-only approved write could not be added to the Stop receipt"
            )

    def _read_turn(self, turn: LocalTurn) -> Disposition | None:
        try:
            with self._connection() as db:
                return self._state(db, turn)
        except sqlite3.Error:
            logger.warning("Local-only Stop receipt unavailable")
            return None

    def checkpoint(self, turn: LocalTurn) -> None:
        state = self._read_turn(turn)
        if state == "stopping":
            raise _StopAtBoundary
        if state is None or state == "unconfirmed":
            raise _StopStateUnavailable

    def finish(self, turn: LocalTurn, state: Terminal) -> Disposition | None:
        try:
            with self._connection() as db, db:
                now = time()
                db.execute(
                    """
                    UPDATE local_turn_stop SET state = ?, expires_at = ?
                    WHERE owner_key = ? AND turn_id = ?
                      AND state IN ('running', 'stopping') AND expires_at > ?
                      AND (? != 'stopped' OR state = 'stopping')
                """,
                    (state, now + 120, turn.owner_key, turn.turn_id, now, state),
                )
                return self._state(db, turn)
        except sqlite3.Error:
            logger.warning("Local-only Stop terminal receipt could not be recorded")
            return None


local_turn_stops = LocalTurnStops()
_current_turn: ContextVar[LocalTurn | None] = ContextVar(
    "local_turn_stop", default=None
)


def local_stop_checkpoint() -> None:
    turn = _current_turn.get()
    if turn is not None:
        local_turn_stops.checkpoint(turn)


def record_local_approved_write(filepath: str, action: WriteAction) -> None:
    """Record the successful effect before a Stop checkpoint can discard its frame."""
    turn = _current_turn.get()
    if turn is not None:
        local_turn_stops.record_approved_write(turn, filepath, action)


def stop_aware_stream(
    source: Iterator[str],
    turn: LocalTurn,
    format_sse: Callable[[str, dict], str],
) -> Iterator[str]:
    """Publish a stopped receipt only after closing the synchronous iterator."""
    stopped = False
    try:
        while True:
            reset = _current_turn.set(turn)
            try:
                local_stop_checkpoint()
                with local_ollama_stop_scope(local_stop_checkpoint):
                    frame = next(source)
                # A generated pause already issued a capability. A generated
                # terminal outcome already finished its pipeline. Publish both.
                event = frame.split("\n", 1)[0]
                if event == "event: human_required":
                    local_turn_stops.finish(turn, "paused")
                elif event in {"event: done", "event: error"}:
                    local_turn_stops.finish(turn, "finished")
                else:
                    local_stop_checkpoint()
            finally:
                _current_turn.reset(reset)
            yield frame
    except _StopAtBoundary:
        stopped = True
    except (StopIteration, _StopStateUnavailable):
        pass
    finally:
        close = getattr(source, "close", None)
        if callable(close):
            close()
        if not stopped:
            local_turn_stops.finish(turn, "unconfirmed")
    if stopped and local_turn_stops.finish(turn, "stopped") == "stopped":
        receipt = local_turn_stops._read_receipt(turn)
        if receipt is not None:
            yield format_sse("turn.stopped", dict(receipt))
