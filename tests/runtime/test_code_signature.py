"""Code signatures compare reformatted snippets across languages (LEAR-92)."""

from __future__ import annotations

import pytest

from deeptutor.capabilities.mastery.code_question import (
    _signature,
    validate_code_question,
)


def _options(*bodies: str) -> list[dict[str, str]]:
    return [
        {"label": chr(ord("A") + index), "body": body} for index, body in enumerate(bodies)
    ]


def test_reformatted_rust_signatures_are_equal():
    compact = "fn main(){let x=1;println!(\"{x}\");}"
    spaced = "fn main() {\n    // print it\n    let x = 1;\n    println!(\"{x}\");\n}\n"
    assert _signature(compact, "rust") == _signature(spaced, "rust")


def test_reformatted_go_signatures_are_equal():
    compact = "package main\nfunc main(){x:=1;println(x)}"
    spaced = "package main\n\nfunc main() {\n    // value\n    x := 1\n    println(x)\n}\n"
    assert _signature(compact, "go") == _signature(spaced, "go")


def test_unknown_language_falls_back_to_none():
    assert _signature("anything", "not-a-real-language") is None
    assert _signature("anything", "") is None


def test_python_indent_structure_still_matters():
    nested = "def f():\n    x = 1\n    return x\n"
    flat = "def f():\n        x = 1\n        return x\n"
    assert _signature(nested, "python") == _signature(flat, "python")
    dedented = "def f():\n    x = 1\nreturn x\n"
    assert _signature(nested, "python") != _signature(dedented, "python")


def test_reformatted_go_candidate_in_stem_is_rejected_as_duplicate():
    stem = (
        "What does this print?\n"
        "```go\npackage main\nfunc main() { x := 1; println(x) }\n```"
    )
    body = "```go\npackage main\n\n// candidate\nfunc main() {\n    x := 1\n    println(x)\n}\n```"

    with pytest.raises(ValueError, match="repeats an entire candidate program"):
        validate_code_question(stem, _options(body), "select_program")
