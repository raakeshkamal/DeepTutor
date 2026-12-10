"""py-fsrs adapter: learning steps, lapses, retention (LEAR-93)."""

from __future__ import annotations

import math

import pytest

from deeptutor.learning.models import (
    KnowledgeType,
    LearningEvidence,
    LearningProgress,
    ReviewStrategyBinding,
)
from deeptutor.learning.review_strategy import scheduler_for_progress
from deeptutor.learning.scheduler import (
    FsrsRetentionScheduler,
    SpacedRepetitionScheduler,
)


def _evidence(result: str, at: float) -> LearningEvidence:
    return LearningEvidence(
        knowledge_point_id="kp1",
        assessment_type="review",
        result=result,
        timestamp=at,
    )


def test_two_misses_one_minute_apart_are_not_two_lapses():
    scheduler = FsrsRetentionScheduler()
    t0 = 1_700_000_000.0
    state = scheduler.get_initial_state(KnowledgeType.MEMORY, now=t0)

    scheduler.schedule_review(state, KnowledgeType.MEMORY, _evidence("incorrect", t0), now=t0)
    scheduler.schedule_review(
        state, KnowledgeType.MEMORY, _evidence("incorrect", t0 + 60), now=t0 + 60
    )

    assert state.lapse_count == 0
    # Still inside learning steps: due again about a minute later, not days.
    assert t0 + 60 < state.next_review_at <= t0 + 180
    assert state.scheduled_after_failure is True


def test_again_after_graduation_counts_one_lapse():
    scheduler = FsrsRetentionScheduler()
    t0 = 1_700_000_000.0
    state = scheduler.get_initial_state(KnowledgeType.MEMORY, now=t0)

    scheduler.schedule_review(state, KnowledgeType.MEMORY, _evidence("correct", t0), now=t0)
    scheduler.schedule_review(
        state, KnowledgeType.MEMORY, _evidence("correct", t0 + 600), now=t0 + 600
    )
    assert state.scheduled_after_failure is False
    assert state.next_review_at > t0 + 600 + 3600

    later = state.next_review_at + 60
    scheduler.schedule_review(state, KnowledgeType.MEMORY, _evidence("incorrect", later), now=later)
    assert state.lapse_count == 1


def test_higher_retention_schedules_shorter_interval():
    t0 = 1_700_000_000.0

    def graduated_interval(retention: float) -> float:
        scheduler = FsrsRetentionScheduler()
        state = scheduler.get_initial_state(
            KnowledgeType.MEMORY, now=t0, desired_retention=retention
        )
        scheduler.schedule_review(state, KnowledgeType.MEMORY, _evidence("correct", t0), now=t0)
        scheduler.schedule_review(
            state, KnowledgeType.MEMORY, _evidence("correct", t0 + 600), now=t0 + 600
        )
        return state.next_review_at - (t0 + 600)

    assert graduated_interval(0.99) < graduated_interval(0.70)


def test_replay_is_deterministic():
    scheduler = FsrsRetentionScheduler()
    t0 = 1_700_000_000.0
    evidence = [
        _evidence("correct", t0),
        _evidence("correct", t0 + 600),
        _evidence("partial", t0 + 3 * 86400),
        _evidence("incorrect", t0 + 4 * 86400),
        _evidence("correct", t0 + 4 * 86400 + 600),
    ]
    first = scheduler.replay(KnowledgeType.MEMORY, evidence, now=t0 + 5 * 86400)
    second = scheduler.replay(KnowledgeType.MEMORY, evidence, now=t0 + 5 * 86400)
    assert first.next_review_at == second.next_review_at
    assert first.stability == second.stability
    assert first.lapse_count == second.lapse_count


def test_factory_uses_fsrs_for_default_and_daily_bindings():
    progress = LearningProgress(book_id="book")
    assert isinstance(scheduler_for_progress(progress), FsrsRetentionScheduler)

    from deeptutor.learning.scheduler import INTERVAL_SEQUENCES

    daily = ReviewStrategyBinding(
        template_id="daily",
        name="Daily",
        intervals={
            kt: [int(round(float(days))) for days in rounds]
            for kt, rounds in INTERVAL_SEQUENCES.items()
        },
    )
    progress.review_strategy = daily
    assert isinstance(scheduler_for_progress(progress), FsrsRetentionScheduler)


def test_factory_keeps_hand_scheduler_for_custom_intervals():
    from deeptutor.learning.scheduler import INTERVAL_SEQUENCES

    custom = {
        kt: [int(round(float(days))) + 3 for days in rounds]
        for kt, rounds in INTERVAL_SEQUENCES.items()
    }
    progress = LearningProgress(book_id="book")
    progress.review_strategy = ReviewStrategyBinding(
        template_id="custom", name="Custom", intervals=custom
    )
    scheduler = scheduler_for_progress(progress)
    assert isinstance(scheduler, SpacedRepetitionScheduler)
    assert not isinstance(scheduler, FsrsRetentionScheduler)
    assert math.isfinite(scheduler._rounds(KnowledgeType.MEMORY)[0])
