"""
Skill classification taxonomy
=============================

The single Python source of truth for EduHub's skill classification — the
required ``track`` (one-of) plus the optional faceting dimensions
(``language``, ``domains``, ``stages``, ``forms``, ``audiences``). It mirrors
the eduhub web's ``src/data/taxonomy.ts`` (now maintained in zzhtx258/eduhub,
``packages/eduhub-web``) value-by-value so the interactive
``skill publish`` / ``skill update`` flows can prompt with the same labels the
web upload form and ``/api/v1`` validation use.

Values are the lowercase tokens the API expects; the labels are display-only. ``domains`` is a two-level tree: a top-level slug (``arts``) or a
dotted child (``arts.instruments``). Anything finer than a child belongs in
free-form ``tags``, not here.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Option:
    """One taxonomy choice: the API token plus its display label."""

    value: str
    en: str

    def label(self, locale: str | None = None) -> str:
        del locale
        return self.en


@dataclass(frozen=True, slots=True)
class DomainNode:
    """A top-level domain and its dotted children."""

    value: str
    en: str
    children: tuple[Option, ...] = ()

    def label(self, locale: str | None = None) -> str:
        del locale
        return self.en


# ── required: track (single-select) ───────────────────────────────────────

TRACK_OPTIONS: tuple[Option, ...] = (
    Option("academics", "Academics"),
    Option("companions", "Companions"),
    Option("skills-interests", "Skills & Interests"),
    Option("educators", "For Educators"),
)

# ── required: language (single-select) ─────────────────────────────────────

LANGUAGE_OPTIONS: tuple[Option, ...] = (
    Option("zh", "Chinese"),
    Option("en", "English"),
    Option("ja", "Japanese"),
    Option("other", "Other"),
)

# ── optional: stage (multi-select) ─────────────────────────────────────────

STAGE_OPTIONS: tuple[Option, ...] = (
    Option("preschool", "Preschool"),
    Option("primary", "Primary"),
    Option("junior-high", "Junior High"),
    Option("senior-high", "Senior High"),
    Option("university", "University"),
    Option("adult", "Adult"),
)

# ── optional: form (multi-select) ──────────────────────────────────────────

FORM_OPTIONS: tuple[Option, ...] = (
    Option("tutor", "Tutoring"),
    Option("practice", "Practice"),
    Option("feedback", "Feedback"),
    Option("assessment", "Assessment"),
    Option("planning", "Planning"),
    Option("companion", "Companion"),
    Option("tool", "Tool"),
    Option("reference", "Reference"),
)

# ── optional: audience (multi-select, empty means learners) ────────────────

AUDIENCE_OPTIONS: tuple[Option, ...] = (
    Option("learner", "Learners"),
    Option("teacher", "Teachers"),
    Option("parent", "Parents"),
)

# ── optional: domains (multi-select, two-level tree) ───────────────────────


def _domain(value: str, en: str, children: list[tuple[str, str]]) -> DomainNode:
    return DomainNode(
        value=value,
        en=en,
        children=tuple(Option(f"{value}.{c}", cen) for c, cen in children),
    )


DOMAIN_TREE: tuple[DomainNode, ...] = (
    _domain(
        "lang-lit",
        "Languages & Literature",
        [
            ("chinese", "Chinese"),
            ("english", "English"),
            ("japanese", "Japanese"),
            ("korean", "Korean"),
            ("french", "French"),
            ("german", "German"),
            ("spanish", "Spanish"),
            ("other-lang", "Other Languages"),
            ("reading", "Literature & Reading"),
        ],
    ),
    _domain(
        "math",
        "Math & Logic",
        [
            ("arithmetic", "Early Math"),
            ("algebra", "Algebra"),
            ("geometry", "Geometry"),
            ("calculus", "Calculus"),
            ("statistics", "Statistics"),
            ("competition", "Competition Math"),
            ("logic", "Logic"),
        ],
    ),
    _domain(
        "science",
        "Natural Sciences",
        [
            ("physics", "Physics"),
            ("chemistry", "Chemistry"),
            ("biology", "Biology"),
            ("earth-astro", "Earth & Astronomy"),
        ],
    ),
    _domain(
        "computing",
        "Computing & Data",
        [
            ("programming", "Programming Basics"),
            ("software", "Software Development"),
            ("data-science", "Data Science"),
            ("ai", "AI"),
            ("security", "Security"),
            ("oi", "Competitive Programming"),
        ],
    ),
    _domain(
        "humanities",
        "Humanities & Social Sciences",
        [
            ("history", "History"),
            ("geography", "Geography"),
            ("civics", "Civics"),
            ("philosophy", "Philosophy"),
            ("psychology", "Psychology"),
            ("economics", "Economics"),
            ("law", "Law"),
        ],
    ),
    _domain(
        "arts",
        "Arts & Creativity",
        [
            ("music-theory", "Music Theory"),
            ("instruments", "Instruments"),
            ("vocal", "Vocal"),
            ("painting", "Painting"),
            ("calligraphy", "Calligraphy"),
            ("design", "Design"),
            ("photography", "Photography"),
            ("creative-writing", "Creative Writing"),
        ],
    ),
    _domain(
        "general",
        "General Skills",
        [
            ("speaking", "Public Speaking"),
            ("debate", "Debate"),
            ("writing", "Writing"),
            ("info-literacy", "Information Literacy"),
            ("memory", "Memory & Speed Reading"),
        ],
    ),
    _domain(
        "business",
        "Business & Careers",
        [
            ("office", "Office Skills"),
            ("data-analysis", "Data Analysis"),
            ("media", "Digital Media"),
            ("management", "Management"),
            ("finance", "Finance & Accounting"),
            ("career", "Career & Interviews"),
        ],
    ),
    _domain(
        "life",
        "Life & Hobbies",
        [
            ("cooking", "Cooking"),
            ("fitness", "Fitness"),
            ("crafts", "Crafts & Gardening"),
            ("games", "Board Games"),
            ("personal-finance", "Personal Finance"),
            ("life-skills", "Life Skills"),
        ],
    ),
    _domain(
        "wellbeing",
        "Mind & Wellbeing",
        [
            ("mind", "Mental & Emotional"),
            ("mindfulness", "Mindfulness"),
            ("parenting", "Parenting"),
            ("communication", "Communication"),
        ],
    ),
    _domain(
        "engineering",
        "Engineering & Making",
        [
            ("robotics", "Robotics"),
            ("electronics", "Electronics"),
            ("printing-3d", "3D Printing & Modeling"),
            ("drones", "Drones & Models"),
        ],
    ),
)


# ── lookup / validation helpers ────────────────────────────────────────────

TRACK_VALUES: frozenset[str] = frozenset(o.value for o in TRACK_OPTIONS)
LANGUAGE_VALUES: frozenset[str] = frozenset(o.value for o in LANGUAGE_OPTIONS)
STAGE_VALUES: frozenset[str] = frozenset(o.value for o in STAGE_OPTIONS)
FORM_VALUES: frozenset[str] = frozenset(o.value for o in FORM_OPTIONS)
AUDIENCE_VALUES: frozenset[str] = frozenset(o.value for o in AUDIENCE_OPTIONS)

DOMAIN_VALUES: frozenset[str] = frozenset(
    [node.value for node in DOMAIN_TREE]
    + [child.value for node in DOMAIN_TREE for child in node.children]
)


def is_valid_track(value: str) -> bool:
    return value in TRACK_VALUES


def track_label(value: str, locale: str | None = None) -> str:
    del locale
    for o in TRACK_OPTIONS:
        if o.value == value:
            return o.label()
    return value


def domain_label(value: str, locale: str | None = None) -> str:
    """Leaf label: ``arts.instruments`` -> Strings, ``arts`` -> Arts."""
    del locale
    root = value.split(".")[0]
    for node in DOMAIN_TREE:
        if node.value == root:
            if node.value == value:
                return node.label()
            for child in node.children:
                if child.value == value:
                    return child.label()
    return value


__all__ = [
    "AUDIENCE_OPTIONS",
    "AUDIENCE_VALUES",
    "DOMAIN_TREE",
    "DOMAIN_VALUES",
    "DomainNode",
    "FORM_OPTIONS",
    "FORM_VALUES",
    "LANGUAGE_OPTIONS",
    "LANGUAGE_VALUES",
    "Option",
    "STAGE_OPTIONS",
    "STAGE_VALUES",
    "TRACK_OPTIONS",
    "TRACK_VALUES",
    "domain_label",
    "is_valid_track",
    "track_label",
]
