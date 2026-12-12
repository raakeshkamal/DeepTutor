"""Port the redesign mockup stylesheet into the web app.

The mockups in ``mockups/frontend-redesign/render`` are the design of record for
the mastery home page and the mastery session page. Their CSS is written for a
standalone document: it sets ``:root`` tokens, styles ``body`` and ``a``, and
relies on ``body[data-theme="dark"]`` for the warm dark palette.

The web app has one stylesheet for every route, so those bare selectors would
leak into every other page. This script rewrites them to live under a single
scope class, ``.mastery-ui``, which the mastery layout puts on its own wrapper.
Nothing else in the app can be reached by the result.

Three concrete rewrites:

* ``:root`` and ``body`` become ``.mastery-ui`` — the tokens are scoped.
* ``html`` rules are dropped; the app owns the document.
* ``body[data-theme="dark"] X`` becomes ``.dark .mastery-ui X`` — the app
  switches theme by putting ``dark`` on ``<html>``.

Declarations are copied through untouched, including inside ``@media``,
``@supports`` and ``@keyframes``.

Usage::

    uv run python scripts/build_mastery_ui_css.py
    uv run python scripts/build_mastery_ui_css.py --sources chat.css,chat-extra.css
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOCKUP = ROOT / "mockups" / "frontend-redesign" / "render"
TARGET = ROOT / "web" / "components" / "space" / "learning" / "mastery-ui.css"

SCOPE = ".mastery-ui"

# At-rules whose body is not a selector list.
VERBATIM_AT_RULES = (
    "@keyframes",
    "@-webkit-keyframes",
    "@-moz-keyframes",
    "@font-face",
    "@page",
    "@counter-style",
    "@property",
)
# At-rules whose body holds ordinary rules.
GROUPING_AT_RULES = ("@media", "@supports", "@layer", "@container", "@document")

# The mockup names its fonts directly. The app already loads Geist and Lora and
# exposes them as ``--font-sans`` / ``--font-serif``, so prefer those and keep
# the mockup stacks as fallbacks for anything the machine does not have.
DECLARATION_SUBSTITUTIONS = (
    ('--serif:"Iowan Old Style"', '--serif:var(--font-serif),"Iowan Old Style"'),
    ("--sans:-apple-system", "--sans:var(--font-sans),-apple-system"),
)

DARK_PREFIX = 'body[data-theme="dark"]'

COMMENT = re.compile(r"/\*.*?\*/", re.S)


def rewrite_selector_list(selector_list: str) -> str | None:
    """Scope every selector in a comma separated list. None means drop it."""
    parts: list[str] = []
    for one in selector_list.split(","):
        one = " ".join(one.split())
        if not one:
            continue
        if one in {":root", "body"}:
            parts.append(SCOPE)
        elif one.startswith(DARK_PREFIX):
            rest = one[len(DARK_PREFIX) :].strip()
            parts.append(f".dark {SCOPE} {rest}".strip())
        elif one == "html" or one.startswith("html "):
            # The app owns the document element, e.g. font smoothing.
            continue
        elif one == "*":
            continue
        else:
            parts.append(f"{SCOPE} {one}")
    return ",\n".join(parts) if parts else None


def read_block(text: str, open_index: int) -> tuple[str, int]:
    """Content between the brace at ``open_index`` and its partner."""
    depth = 0
    index = open_index
    while index < len(text):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[open_index + 1 : index], index + 1
        index += 1
    raise ValueError("unbalanced braces")


def split_comments(prelude: str) -> tuple[str, str]:
    """Separate comments from the selector they annotate.

    The mockups write a banner comment above each block. Leaving that comment
    inside the selector is valid CSS, because comments are ignored there, but it
    buries the real selector behind a line that starts with a comment opener,
    which makes the generated file impossible to audit with a plain search.
    """
    comments = "".join(match.group(0) for match in COMMENT.finditer(prelude))
    selector = " ".join(COMMENT.sub(" ", prelude).split())
    return comments, selector


def transform(text: str) -> str:
    """Rewrite a stylesheet body, recursing into grouping at-rules."""
    out: list[str] = []
    index = 0
    while index < len(text):
        open_index = text.find("{", index)
        if open_index == -1:
            out.append(text[index:])
            break
        comments, selector = split_comments(text[index:open_index])
        body, index = read_block(text, open_index)
        if comments:
            out.append(comments)
        if selector.startswith(VERBATIM_AT_RULES):
            out.append(f"{selector}{{{body}}}")
            continue
        if selector.startswith(GROUPING_AT_RULES):
            out.append(f"{selector}{{{transform(body)}}}")
            continue
        if selector.startswith("@"):
            # Anything else is not expected here; copy it through verbatim.
            out.append(f"{selector}{{{body}}}")
            continue
        rewritten = rewrite_selector_list(selector)
        if rewritten is None:
            continue
        out.append(f"{rewritten}{{{body}}}")
    return "".join(out)


def apply_substitutions(css: str) -> str:
    for old, new in DECLARATION_SUBSTITUTIONS:
        css = css.replace(old, new)
    return css


def build(sources: list[Path]) -> str:
    chunks: list[str] = [
        "/*",
        " * GENERATED by scripts/build_mastery_ui_css.py — do not edit by hand.",
        " *",
        " * Ported from mockups/frontend-redesign/render/ and scoped under",
        " * .mastery-ui, so no other route can be reached by these rules.",
        " * Edit the mockup stylesheets, then re-run the script.",
        " */",
    ]
    for source in sources:
        chunks.append(f"\n/* ===== {source.name} ===== */\n")
        chunks.append(transform(source.read_text()))
    return apply_substitutions("\n".join(chunks).rstrip() + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sources",
        default="chat.css,chat-extra.css,home-extra.css",
        help="Comma separated mockup stylesheets, in cascade order.",
    )
    parser.add_argument("--out", default=str(TARGET))
    args = parser.parse_args()

    names = [name.strip() for name in args.sources.split(",") if name.strip()]
    sources = [MOCKUP / name for name in names]
    for source in sources:
        if not source.exists():
            raise SystemExit(f"missing mockup stylesheet: {source}")

    css = build(sources)
    out = Path(args.out)
    out.write_text(css)
    print(f"wrote {out.relative_to(ROOT)} ({len(css):,} bytes) from {', '.join(names)}")


if __name__ == "__main__":
    main()
