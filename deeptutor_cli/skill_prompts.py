"""
Interactive taxonomy pickers for ``skill publish`` / ``skill update``.

Terminal prompts that mirror EduHub's web upload form: a required single-select
``track`` plus the optional multi-select facets (language is single-select with
a default). Selections can be pre-filled — from SKILL.md frontmatter on publish,
or from the current skill's labels on update — so the common path is just
pressing Enter through the prompts.

Kept presentation-only and dependency-light (rich console + ``typer.prompt``)
so the publish/update commands stay readable and these are easy to unit-test.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import typer

from deeptutor.services.skill.taxonomy import (
    AUDIENCE_OPTIONS,
    DOMAIN_TREE,
    FORM_OPTIONS,
    LANGUAGE_OPTIONS,
    STAGE_OPTIONS,
    TRACK_OPTIONS,
    Option,
    is_valid_track,
)

from .common import console


def _render_options(options: Sequence[Option], selected: set[str]) -> None:
    for i, opt in enumerate(options, 1):
        mark = "[green]●[/]" if opt.value in selected else "[dim]○[/]"
        console.print(f"  {mark} [bold]{i}[/]. {opt.label()}  [dim]{opt.value}[/]")


def _parse_indices(raw: str, count: int) -> list[int] | None:
    """Parse ``"1, 3 4"`` into 0-based indices; None if any token is invalid."""
    out: list[int] = []
    for tok in raw.replace(",", " ").split():
        if not tok.isdigit():
            return None
        n = int(tok)
        if not (1 <= n <= count):
            return None
        if n - 1 not in out:
            out.append(n - 1)
    return out


def select_one(
    options: Sequence[Option],
    title: str,
    *,
    hint: str = "",
    default: str | None = None,
) -> str:
    """Prompt for exactly one value. Enter accepts ``default`` when given."""
    console.print(f"\n[bold]{title}[/]" + (f"  [dim]{hint}[/]" if hint else ""))
    _render_options(options, {default} if default else set())
    default_idx = next((i + 1 for i, o in enumerate(options) if o.value == default), None)
    suffix = f" (Enter = default {default_idx})" if default_idx else ""
    while True:
        raw = typer.prompt(f"  Number{suffix}", default="", show_default=False).strip()
        if not raw and default_idx:
            return options[default_idx - 1].value
        idx = _parse_indices(raw, len(options))
        if idx and len(idx) == 1:
            return options[idx[0]].value
        console.print("  [red]Enter one valid number.[/]")


def select_many(
    options: Sequence[Option],
    title: str,
    *,
    hint: str = "Multi-select, comma separated; Enter keeps the current set; - clears",
    preselected: Sequence[str] = (),
) -> list[str]:
    """Prompt for zero or more values. Enter keeps ``preselected``; ``-`` clears."""
    current = [v for v in preselected if any(o.value == v for o in options)]
    console.print(f"\n[bold]{title}[/]  [dim]{hint}[/]")
    _render_options(options, set(current))
    while True:
        raw = typer.prompt("  Number", default="", show_default=False).strip()
        if not raw:
            return list(current)
        if raw == "-":
            return []
        idx = _parse_indices(raw, len(options))
        if idx is not None:
            return [options[i].value for i in idx]
        console.print("  [red]Enter valid numbers (comma separated), or Enter / -.[/]")


def select_domains(
    *,
    preselected: Sequence[str] = (),
) -> list[str]:
    """Two-level domain picker: pick top-level groups, then optional children.

    A group with chosen children contributes those children; a group with none
    contributes the group itself — matching the web form's ``resolveDomains``.
    """
    pre_roots = {v.split(".")[0] for v in preselected}
    root_options = [Option(n.value, n.en) for n in DOMAIN_TREE]
    roots = select_many(
        root_options,
        "Domains (domains) — multi-select; a group can then be narrowed to children",
        preselected=[r for r in pre_roots if any(o.value == r for o in root_options)],
    )

    result: list[str] = []
    for root in roots:
        node = next((n for n in DOMAIN_TREE if n.value == root), None)
        if node is None or not node.children:
            result.append(root)
            continue
        pre_children = [v for v in preselected if v.startswith(f"{root}.")]
        children = select_many(
            list(node.children),
            f"  Children of {node.label()} — multi-select; Enter uses the whole group",
            hint="Multi-select, comma separated; Enter keeps the current set or the whole group; - clears",
            preselected=pre_children,
        )
        result.extend(children if children else [root])
    return result


def _as_list(defaults: dict[str, Any], key: str) -> list[str]:
    value = defaults.get(key)
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str) and value.strip():
        return [s.strip() for s in value.split(",") if s.strip()]
    return []


def collect_classification(defaults: dict[str, Any]) -> dict[str, str]:
    """Walk the full tagging flow (track + facets), pre-filled from ``defaults``.

    Shared by ``skill publish`` (defaults = SKILL.md frontmatter) and
    ``skill update`` (defaults = the current skill's labels). Returns the
    comma-joined ``overrides`` dict ``publish_to_hub`` expects.
    """
    track_default = str(defaults.get("track") or "")
    track = select_one(
        TRACK_OPTIONS,
        "Track track — required",
        hint="Which situation does this skill serve?",
        default=track_default if is_valid_track(track_default) else None,
    )
    lang_default = str(defaults.get("language") or "en")
    language = select_one(
        LANGUAGE_OPTIONS,
        "Language language — required",
        hint="The language the skill talks to its user in",
        default=lang_default if any(o.value == lang_default for o in LANGUAGE_OPTIONS) else "en",
    )
    domains = select_domains(preselected=_as_list(defaults, "domains"))
    stages = select_many(
        STAGE_OPTIONS,
        "Stages stages — optional; empty means every stage",
        preselected=_as_list(defaults, "stages"),
    )
    forms = select_many(
        FORM_OPTIONS,
        "Forms forms — optional; how the skill interacts",
        preselected=_as_list(defaults, "forms"),
    )
    audiences = select_many(
        AUDIENCE_OPTIONS,
        "Audiences audiences — optional; empty means learners",
        preselected=_as_list(defaults, "audiences"),
    )
    tags_default = ",".join(_as_list(defaults, "tags"))
    tags = typer.prompt(
        "\nTags tags — finer than a domain, comma separated, may be empty",
        default=tags_default,
        show_default=bool(tags_default),
    ).strip()

    return {
        "track": track,
        "language": language,
        "domains": ",".join(domains),
        "stages": ",".join(stages),
        "forms": ",".join(forms),
        "audiences": ",".join(audiences),
        "tags": tags,
    }


__all__ = ["collect_classification", "select_domains", "select_many", "select_one"]
