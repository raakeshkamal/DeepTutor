"""Durable review cards, separate from the study transcript and its cursor."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
import json
import sqlite3
import time
from typing import TYPE_CHECKING, Literal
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
    name = "review_cards_v1"
    if conn.execute("SELECT 1 FROM mastery_schema_migrations WHERE name = ?", (name,)).fetchone():
        return
    for statement in _SCHEMA:
        conn.execute(statement)
    conn.execute(
        "INSERT OR IGNORE INTO mastery_schema_migrations(name, applied_at) VALUES (?, ?)",
        (name, time.time()),
    )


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

    def claim(self) -> ReviewCardJob | None:
        now = time.time()
        with self._write() as conn:
            # An interrupted writer is a failure, not a new model request.
            conn.execute(
                "UPDATE review_card_jobs SET status = 'failed' WHERE status = 'writing' AND updated_at < ?",
                (now - 240,),
            )
            row = conn.execute(
                """SELECT j.*, p.state_json
                   FROM review_card_jobs j JOIN mastery_paths p USING (path_id)
                   WHERE j.status = 'queued' ORDER BY j.updated_at LIMIT 1"""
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
            conn.execute(
                """UPDATE review_card_jobs SET status = ?, updated_at = ?
                   WHERE path_id = ? AND knowledge_point_id = ? AND objective_fingerprint = ?""",
                ("writing" if valid else "failed", now, row["path_id"], objective_id, fingerprint),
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
            conn.execute(
                """UPDATE review_card_jobs SET status = ?, updated_at = ?
                   WHERE path_id = ? AND knowledge_point_id = ? AND objective_fingerprint = ?""",
                ("done" if valid else "failed", now, *key),
            )

    def make_due_available(self, leader_id: str) -> int:
        now = time.time()
        with self._write() as conn:
            changed = conn.execute(
                "UPDATE review_cards SET state = 'available' WHERE state = 'waiting' AND due_at <= ?",
                (now,),
            ).rowcount
            conn.execute(
                """INSERT INTO worker_state(singleton, last_run_at, leader_id)
                   VALUES (1, ?, ?) ON CONFLICT(singleton) DO UPDATE SET
                   last_run_at = excluded.last_run_at, leader_id = excluded.leader_id, last_error = NULL""",
                (now, leader_id),
            )
        return changed

    def available(self, path_id: str) -> dict:
        """Public pile summary. The question and answer stay private until needed."""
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
            cards = conn.execute(
                """SELECT card_id, objective_text, question_kind, difficulty, due_at
                   FROM review_cards WHERE path_id = ? AND state = 'available'
                   ORDER BY due_at, card_id LIMIT 50""",
                (path_id,),
            ).fetchall()
            worker = conn.execute(
                "SELECT last_run_at FROM worker_state WHERE singleton = 1"
            ).fetchone()
            conn.commit()
        return {
            **dict(summary),
            "cards": [dict(card) for card in cards],
            "last_run_at": worker["last_run_at"] if worker else None,
        }
