"""Mastery scoring policy — intentionally simple and swappable.

``compute_mastery`` maps a knowledge point's attempt history to a 0..1 mastery
score. The current policy is a Bayesian Knowledge Tracing (BKT) posterior: it
starts from a prior chance that the learner already knows the point, updates
that chance after each attempt, and lets some learning happen between attempts.
A low-confidence cap stops one or two answers from declaring mastery.

The posterior is the gate score. One miss after mastery lowers the score but
does not erase it, because a mastered learner still slips sometimes. Repeated
misses do bring the score down. A partial answer carries little information,
so it barely moves the gate. Lapses over time stay with the review scheduler;
the gate only reads attempt outcomes.

This is the one place the pedagogy math lives. To plug in a richer model
(e.g. an IRT estimate or a tuned spec), replace ``compute_mastery`` alone;
callers (`LearningService.calculate_mastery`) need not change.
"""

from __future__ import annotations

# Chance the learner already knows a fresh point before any attempt.
_PRIOR_KNOWN = 0.3
# Chance of learning between two attempts, after a decisive attempt.
_LEARN = 0.2
# Chance a learner who does not know still answers correctly (a guess).
_GUESS = 0.2
# Chance a learner who knows still answers incorrectly (a slip).
_SLIP = 0.08

# Mastery cannot exceed this until enough attempts accumulate, so one or two
# correct answers cannot declare a point "mastered".
_CONFIDENCE_CAP: dict[int, float] = {1: 0.5, 2: 0.8}


def compute_mastery(correctness: list[bool | float]) -> float:
    """Return a 0..1 mastery score from a knowledge point's attempt outcomes.

    Args:
        correctness: per-attempt correctness or bounded partial credit, chronologically.
    """
    if not correctness:
        return 0.0
    known = _PRIOR_KNOWN
    last = len(correctness) - 1
    for index, outcome in enumerate(correctness):
        score = max(0.0, min(1.0, float(outcome)))
        if_guessed = score * _GUESS + (1.0 - score) * (1.0 - _GUESS)
        if_known = score * (1.0 - _SLIP) + (1.0 - score) * _SLIP
        known = known * if_known / (known * if_known + (1.0 - known) * if_guessed)
        if index < last:
            # A partial answer teaches little, so it earns little transition.
            weight = abs(score - 0.5) * 2.0
            known += (1.0 - known) * _LEARN * weight
    return min(known, _CONFIDENCE_CAP.get(len(correctness), 1.0))


__all__ = ["compute_mastery"]
