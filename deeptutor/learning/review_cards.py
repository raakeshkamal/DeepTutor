"""Durable review cards, separate from the study transcript and its cursor."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
import json
import sqlite3
import time
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from deeptutor.learning.lesson_evidence import objective_fingerprint
from deeptutor.learning.models import LearningProgress
from deeptutor.learning.policy import find_knowledge_point, reviewable_tasks

if TYPE_CHECKING:
    from deeptutor.learning.storage import LearningStore


class CardDraft(BaseModel):
    """The card writer proposes content, never a due date or grade."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question_kind: Literal["exact", "open"]
    question_text: str = Field(min_length=1, max_length=2000)
    expected_answer: str = Field(min_length=1, max_length=4000)
    options: list[str] = Field(default_factory=list, max_length=6)
    explanation: str = Field(min_length=1, max_length=4000)
    difficulty: Literal["easy", "medium", "hard"]
    equivalent_terms: list[str] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def check_options(self) -> CardDraft:
        if self.options and (
            self.question_kind != "exact"
            or len(self.options) < 2
            or len(set(self.options)) != len(self.options)
            or any(not option.strip() for option in self.options)
            or self.expected_answer not in self.options
        ):
            raise ValueError("Choice cards need unique options and one matching answer.")
        return self


@dataclass(frozen=True, slots=True)
class ReviewCardJob:
    path_id: str
    objective_id: str
    fingerprint: str
    objective: str


_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS review_cards (
        card_id TEXT PRIMARY KEY,
        path_id TEXT NOT NULL REFERENCES mastery_paths(path_id) ON DELETE CASCADE,
        knowledge_point_id TEXT NOT NULL,
        objective_text TEXT NOT NULL,
        question_text TEXT NOT NULL,
        expected_answer TEXT NOT NULL,
        options_json TEXT,
        explanation TEXT NOT NULL,
        difficulty TEXT NOT NULL,
        equivalent_terms TEXT NOT NULL,
        question_kind TEXT NOT NULL CHECK (question_kind IN ('exact', 'open')),
        source_refs_json TEXT,
        state TEXT NOT NULL CHECK (state IN ('waiting', 'available', 'popped', 'closed')),
        due_at REAL NOT NULL,
        created_at REAL NOT NULL,
        graded_at REAL,
        verdict_json TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS review_cards_due ON review_cards(path_id, state, due_at)",
    """CREATE TABLE IF NOT EXISTS review_card_jobs (
        path_id TEXT NOT NULL REFERENCES mastery_paths(path_id) ON DELETE CASCADE,
        knowledge_point_id TEXT NOT NULL,
        objective_fingerprint TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('queued', 'writing', 'done', 'failed')),
        updated_at REAL NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_at REAL NOT NULL DEFAULT 0,
        PRIMARY KEY (path_id, knowledge_point_id, objective_fingerprint)
    )""",
    """CREATE TABLE IF NOT EXISTS worker_state (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        last_run_at REAL,
        leader_id TEXT,
        last_error TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS popped_card (
        session_id TEXT PRIMARY KEY,
        card_id TEXT NOT NULL UNIQUE REFERENCES review_cards(card_id) ON DELETE CASCADE,
        popped_at REAL NOT NULL
    )""",
)


def migrate_review_cards(conn: sqlite3.Connection) -> None:
    if not conn.execute("SELECT 1 FROM mastery_schema_migrations WHERE name = ?", ("review_cards_v1",)).fetchone():
        for statement in _SCHEMA:
            conn.execute(statement)
        conn.execute(
            "INSERT OR IGNORE INTO mastery_schema_migrations(name, applied_at) VALUES (?, ?)",
            ("review_cards_v1", time.time()),
        )
    # Retry bookkeeping (LEAR-128): existing databases gain the columns.
    if not conn.execute("SELECT 1 FROM mastery_schema_migrations WHERE name = ?", ("review_cards_v2_retry",)).fetchone():
        columns = {
            row[1] for row in conn.execute("PRAGMA table_info(review_card_jobs)")
        }
        if "attempts" not in columns:
            conn.execute(
                "ALTER TABLE review_card_jobs ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0"
            )
        if "next_attempt_at" not in columns:
            conn.execute(
                "ALTER TABLE review_card_jobs ADD COLUMN next_attempt_at REAL NOT NULL DEFAULT 0"
            )
        conn.execute(
            "INSERT OR IGNORE INTO mastery_schema_migrations(name, applied_at) VALUES (?, ?)",
            ("review_cards_v2_retry", time.time()),
        )


# Failed card jobs retry with exponential backoff up to this many attempts
# in total, then stay failed (LEAR-128). One writer failure must not leave
# an objective without cards forever, and must not spin either.
REVIEW_CARD_MAX_ATTEMPTS = 5
_RETRY_BASE_SECONDS = 30.0
_RETRY_MAX_SECONDS = 900.0


def _retry_delay_seconds(attempts: int) -> float:
    return min(_RETRY_BASE_SECONDS * (2 ** max(0, attempts - 1)), _RETRY_MAX_SECONDS)


def queue_review_card_jobs(
    conn: sqlite3.Connection, progress: LearningProgress, objective_ids: set[str], now: float
) -> None:
    """Queue only objectives that have a passing grade and an engine due date."""
    for task in reviewable_tasks(progress):
        objective_id = task.knowledge_point_id
        if objective_id not in objective_ids:
            continue
        conn.execute(
            """INSERT OR IGNORE INTO review_card_jobs
                 (path_id, knowledge_point_id, objective_fingerprint, status, updated_at)
               VALUES (?, ?, ?, 'queued', ?)""",
            (progress.book_id, objective_id, objective_fingerprint(progress, objective_id), now),
        )


class ReviewCardStore:
    def __init__(self, learning: LearningStore) -> None:
        self.learning = learning

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self.learning._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.rollback()
                raise
            else:
                conn.commit()

    @staticmethod
    def _fail_job(
        conn: sqlite3.Connection,
        key: tuple[str, str, str],
        now: float,
        *,
        terminal: bool = False,
    ) -> None:
        """Mark one job failed; schedule its next attempt unless attempts ran out."""
        row = conn.execute(
            "SELECT attempts FROM review_card_jobs"
            " WHERE path_id = ? AND knowledge_point_id = ? AND objective_fingerprint = ?",
            key,
        ).fetchone()
        attempts = (int(row["attempts"]) if row is not None else 0) + 1
        if terminal:
            attempts = max(attempts, REVIEW_CARD_MAX_ATTEMPTS)
        exhausted = terminal or attempts >= REVIEW_CARD_MAX_ATTEMPTS
        next_attempt_at = now if exhausted else now + _retry_delay_seconds(attempts)
        conn.execute(
            """UPDATE review_card_jobs SET status = 'failed', attempts = ?,
                 next_attempt_at = ?, updated_at = ?
               WHERE path_id = ? AND knowledge_point_id = ? AND objective_fingerprint = ?""",
            (attempts, next_attempt_at, now, *key),
        )

    def claim(self) -> ReviewCardJob | None:
        now = time.time()
        with self._write() as conn:
            # An interrupted writer counts as a failed attempt with backoff,
            # not as a terminal failure (LEAR-128).
            stale = conn.execute(
                "SELECT path_id, knowledge_point_id, objective_fingerprint"
                " FROM review_card_jobs WHERE status = 'writing' AND updated_at < ?",
                (now - 240,),
            ).fetchall()
            for stale_row in stale:
                self._fail_job(
                    conn,
                    (
                        stale_row["path_id"],
                        stale_row["knowledge_point_id"],
                        stale_row["objective_fingerprint"],
                    ),
                    now,
                )
            # Promote due retries back to queued; exhausted rows stay failed.
            conn.execute(
                """UPDATE review_card_jobs SET status = 'queued', updated_at = ?
                   WHERE status = 'failed' AND attempts < ? AND next_attempt_at <= ?""",
                (now, REVIEW_CARD_MAX_ATTEMPTS, now),
            )
            row = conn.execute(
                """SELECT j.*, p.state_json
                   FROM review_card_jobs j JOIN mastery_paths p USING (path_id)
                   WHERE j.status = 'queued' AND j.next_attempt_at <= ?
                   ORDER BY j.updated_at LIMIT 1""",
                (now,),
            ).fetchone()
            if row is None:
                return None
            progress = LearningProgress.model_validate_json(row["state_json"])
            objective_id = row["knowledge_point_id"]
            fingerprint = row["objective_fingerprint"]
            point, _, _ = find_knowledge_point(progress, objective_id)
            valid = (
                point is not None
                and objective_fingerprint(progress, objective_id) == fingerprint
                and any(task.knowledge_point_id == objective_id for task in reviewable_tasks(progress))
            )
            if valid:
                conn.execute(
                    """UPDATE review_card_jobs SET status = 'writing', updated_at = ?
                       WHERE path_id = ? AND knowledge_point_id = ? AND objective_fingerprint = ?""",
                    (now, row["path_id"], objective_id, fingerprint),
                )
            else:
                self._fail_job(
                    conn, (row["path_id"], objective_id, fingerprint), now
                )
            return ReviewCardJob(row["path_id"], objective_id, fingerprint, point.name) if valid else None

    def settle(self, job: ReviewCardJob, drafts: Sequence[CardDraft]) -> None:
        now = time.time()
        key = (job.path_id, job.objective_id, job.fingerprint)
        with self._write() as conn:
            row = conn.execute(
                """SELECT p.state_json FROM review_card_jobs j JOIN mastery_paths p USING (path_id)
                   WHERE j.path_id = ? AND j.knowledge_point_id = ?
                     AND j.objective_fingerprint = ? AND j.status = 'writing'""",
                key,
            ).fetchone()
            if row is None:
                return
            progress = LearningProgress.model_validate_json(row["state_json"])
            due_at = next((
                task.due_at for task in reviewable_tasks(progress)
                if task.knowledge_point_id == job.objective_id
            ), None)
            valid = (
                2 <= len(drafts) <= 3
                and due_at is not None
                and objective_fingerprint(progress, job.objective_id) == job.fingerprint
            )
            if valid:
                conn.executemany(
                    """INSERT INTO review_cards(
                        card_id, path_id, knowledge_point_id, objective_text, question_text,
                        expected_answer, options_json, explanation, difficulty, equivalent_terms,
                        question_kind, state, due_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?)""",
                    [(
                        uuid4().hex, job.path_id, job.objective_id, job.objective, draft.question_text,
                        draft.expected_answer, json.dumps(draft.options) if draft.options else None,
                        draft.explanation, draft.difficulty, json.dumps(draft.equivalent_terms),
                        draft.question_kind, due_at, now,
                    ) for draft in drafts],
                )
            if valid:
                conn.execute(
                    """UPDATE review_card_jobs SET status = 'done', updated_at = ?
                       WHERE path_id = ? AND knowledge_point_id = ? AND objective_fingerprint = ?""",
                    (now, *key),
                )
            else:
                self._fail_job(conn, key, now)

    def make_due_available(self, leader_id: str) -> int:
        now = time.time()
        with self._write() as conn:
            changed = conn.execute(
                """UPDATE review_cards SET state = 'available'
                   WHERE state IN ('waiting', 'closed') AND due_at <= ?""",
                (now,),
            ).rowcount
            conn.execute(
                """INSERT INTO worker_state(singleton, last_run_at, leader_id)
                   VALUES (1, ?, ?) ON CONFLICT(singleton) DO UPDATE SET
                   last_run_at = excluded.last_run_at, leader_id = excluded.leader_id, last_error = NULL""",
                (now, leader_id),
            )
        return changed

    @staticmethod
    def _public_card(row: sqlite3.Row) -> dict:
        card = dict(row)
        raw_options = card.pop("options_json", None)
        raw_sources = card.pop("source_refs_json", None)
        raw_terms = card.pop("equivalent_terms", "[]")
        card["options"] = json.loads(raw_options) if raw_options else []
        card["source_refs"] = json.loads(raw_sources) if raw_sources else []
        card["equivalent_terms"] = json.loads(raw_terms) if raw_terms else []
        return card

    def pop(self, path_id: str, card_id: str, session_id: str, *, chat_busy: bool) -> dict:
        """Pin a card for one session, refusing every non-idle state."""
        now = time.time()
        with self._write() as conn:
            if chat_busy:
                return {"ok": False, "reason": "Wait for the current turn to finish."}
            if conn.execute(
                "SELECT 1 FROM mastery_path_leases WHERE path_id = ?", (path_id,)
            ).fetchone():
                return {"ok": False, "reason": "The lesson is still busy."}
            if conn.execute(
                """SELECT 1 FROM mastery_interactions WHERE path_id = ?
                   AND status IN ('registered', 'awaiting_input', 'answered') LIMIT 1""",
                (path_id,),
            ).fetchone():
                return {"ok": False, "reason": "Answer the open study question first."}
            # Only this path's writing job blocks its pops (LEAR-128): one
            # topic preparing cards must not freeze every other topic.
            if conn.execute(
                "SELECT 1 FROM review_card_jobs WHERE status = 'writing' AND path_id = ? LIMIT 1",
                (path_id,),
            ).fetchone():
                return {"ok": False, "reason": "A review card is being prepared."}
            if conn.execute(
                """SELECT 1 FROM popped_card p JOIN review_cards c USING (card_id)
                   WHERE c.path_id = ? AND c.state = 'popped' LIMIT 1""",
                (path_id,),
            ).fetchone():
                return {"ok": False, "reason": "A review card is already pinned."}
            row = conn.execute(
                """SELECT * FROM review_cards
                   WHERE path_id = ? AND card_id = ? AND state = 'available'""",
                (path_id, card_id),
            ).fetchone()
            if row is None:
                return {"ok": False, "reason": "That card is not in the waiting pile."}
            conn.execute(
                "UPDATE review_cards SET state = 'popped' WHERE card_id = ?", (card_id,)
            )
            conn.execute(
                "INSERT INTO popped_card(session_id, card_id, popped_at) VALUES (?, ?, ?)",
                (session_id, card_id, now),
            )
            card = self._public_card(row)
            for key in ("expected_answer", "equivalent_terms", "explanation", "verdict_json"):
                card.pop(key, None)
            card["state"] = "popped"
            return {"ok": True, "card": card}

    def put_back(self, session_id: str, card_id: str | None = None) -> bool:
        """Return a pinned card to the pile. This changes no learning state."""
        with self._write() as conn:
            row = conn.execute(
                "SELECT card_id FROM popped_card WHERE session_id = ?", (session_id,)
            ).fetchone()
            if row is None or (card_id is not None and row["card_id"] != card_id):
                return False
            conn.execute(
                """UPDATE review_cards SET state = 'available' WHERE card_id = ?
                   AND state = 'popped'""",
                (row["card_id"],),
            )
            conn.execute("DELETE FROM popped_card WHERE session_id = ?", (session_id,))
        return True

    def clear(self, path_id: str, card_id: str) -> bool:
        """Close an available card. Saved grades and learning state stay."""
        with self._write() as conn:
            cursor = conn.execute(
                """UPDATE review_cards SET state = 'closed', due_at = ?
                   WHERE path_id = ? AND card_id = ? AND state = 'available'""",
                (time.time() + 365 * 86400, path_id, card_id),
            )
        return cursor.rowcount == 1

    def cancel_preparation(self, path_id: str) -> int:
        """Stop pending card-writing jobs without asking the model to repeat.

        Terminal by request: cancelled jobs do not retry (LEAR-128).
        """
        now = time.time()
        with self._write() as conn:
            rows = conn.execute(
                """SELECT knowledge_point_id, objective_fingerprint FROM review_card_jobs
                   WHERE path_id = ? AND status IN ('queued', 'writing')""",
                (path_id,),
            ).fetchall()
            for row in rows:
                self._fail_job(
                    conn,
                    (path_id, row["knowledge_point_id"], row["objective_fingerprint"]),
                    now,
                    terminal=True,
                )
        return len(rows)

    def answer_contract(self, session_id: str, path_id: str) -> dict | None:
        """The private grading contract for exactly the pinned card."""
        with self.learning._connect() as conn:
            row = conn.execute(
                """SELECT c.* FROM popped_card p JOIN review_cards c USING (card_id)
                   WHERE p.session_id = ? AND c.path_id = ? AND c.state = 'popped'""",
                (session_id, path_id),
            ).fetchone()
        return self._public_card(row) if row is not None else None

    @staticmethod
    def _next_due_at(conn: sqlite3.Connection, path_id: str, kp_id: str, receipt: dict, now: float) -> float:
        """Use the existing forgetting calculation to choose the next date."""
        from deeptutor.learning.models import LearningEvidence
        from deeptutor.learning.review_strategy import scheduler_for_progress

        row = conn.execute("SELECT state_json FROM mastery_paths WHERE path_id = ?", (path_id,)).fetchone()
        if row is None:
            return now + 86400
        progress = LearningProgress.model_validate_json(row["state_json"])
        task = next((item for item in reviewable_tasks(progress) if item.knowledge_point_id == kp_id), None)
        if task is None:
            return now + 86400
        result = receipt.get("result")
        evidence = LearningEvidence(
            knowledge_point_id=kp_id,
            assessment_type="review",
            result=result if result in {"correct", "incorrect", "partial"} else "incorrect",
            quality={"correct": 1.0, "partial": 0.5}.get(result or "", 0.0),
            timestamp=now,
            learner_answer=str(receipt.get("learner_answer") or ""),
            feedback=str(receipt.get("feedback") or ""),
            reference_answer=str(receipt.get("reference_answer") or ""),
        )
        state = scheduler_for_progress(progress).schedule_review(
            task.state, task.knowledge_type, evidence
        )
        return float(state.next_review_at)

    def commit_grade(
        self, session_id: str, path_id: str, card_id: str, receipt: dict[str, Any], learner_answer: str
    ) -> bool:
        """Engine-owned grade commit. The agent never writes this row."""
        now = time.time()
        with self._write() as conn:
            row = conn.execute(
                """SELECT c.knowledge_point_id FROM popped_card p
                   JOIN review_cards c USING (card_id)
                   WHERE p.session_id = ? AND p.card_id = ?
                     AND c.path_id = ? AND c.state = 'popped'""",
                (session_id, card_id, path_id),
            ).fetchone()
            if row is None:
                return False
            due_at = self._next_due_at(conn, path_id, row["knowledge_point_id"], receipt, now)
            receipt = {**receipt, "learner_answer": learner_answer}
            conn.execute(
                """UPDATE review_cards SET state = 'closed', graded_at = ?,
                   verdict_json = ?, due_at = ? WHERE card_id = ?""",
                (now, json.dumps(receipt, ensure_ascii=False), due_at, card_id),
            )
            conn.execute("DELETE FROM popped_card WHERE session_id = ?", (session_id,))
        return True

    def available(
        self, path_id: str, *, session_id: str | None = None, release_popped: bool = False
    ) -> dict:
        """Public pile summary. The question and answer stay private until needed."""
        if release_popped and session_id:
            self.put_back(session_id)
        with self.learning._connect() as conn:
            conn.execute("BEGIN")
            path = conn.execute("SELECT 1 FROM mastery_paths WHERE path_id = ?", (path_id,)).fetchone()
            if path is None:
                raise KeyError(path_id)
            summary = conn.execute(
                """SELECT count(*) AS count, min(due_at) AS oldest_due_at
                   FROM review_cards WHERE path_id = ? AND state = 'available'""",
                (path_id,),
            ).fetchone()
            preparing = conn.execute(
                "SELECT count(*) AS count FROM review_card_jobs WHERE path_id = ? AND status = 'writing'",
                (path_id,),
            ).fetchone()
            cards = conn.execute(
                """SELECT card_id, objective_text, question_kind, difficulty, due_at
                   FROM review_cards WHERE path_id = ? AND state = 'available'
                   ORDER BY due_at, card_id LIMIT 50""",
                (path_id,),
            ).fetchall()
            pinned = conn.execute(
                """SELECT c.* FROM popped_card p JOIN review_cards c USING (card_id)
                   WHERE p.session_id = ? AND c.path_id = ? AND c.state = 'popped'""",
                (session_id or "", path_id),
            ).fetchone() if session_id and not release_popped else None
            worker = conn.execute(
                "SELECT last_run_at FROM worker_state WHERE singleton = 1"
            ).fetchone()
            conn.commit()
        payload = {
            **dict(summary),
            "cards": [dict(card) for card in cards],
            "preparing": int(preparing["count"]),
            "last_run_at": worker["last_run_at"] if worker else None,
            "pinned": self._public_card(pinned) if pinned is not None else None,
        }
        if payload["pinned"] is not None:
            for key in ("expected_answer", "equivalent_terms", "explanation", "verdict_json"):
                payload["pinned"].pop(key, None)
        return payload
