"""A code question needs a purpose only when a choice card shows a program.

A real turn refused "which command prints the west version?" with a demand for
``code_task``. The check treated every fence whose language was not in a short
prose list as source code, so ``bash``, ``console`` and ``cmake`` all counted.
"""

from __future__ import annotations

import pytest

from deeptutor.capabilities.mastery.code_question import validate_code_question

_STEM = "Which command prints the west version?"


def _options(*bodies: str) -> list[dict[str, str]]:
    return [
        {"label": chr(ord("A") + index), "body": body} for index, body in enumerate(bodies)
    ]


@pytest.mark.parametrize(
    "language",
    ["bash", "sh", "shell", "zsh", "console", "text", "cmake", "yaml", "json", "text"],
)
def test_a_command_or_config_choice_needs_no_code_task(language):
    body = f"```{language}\nwest --version\n```"

    # No exception: this is an ordinary choice card about a command.
    validate_code_question(_STEM, _options(body), None)


def test_an_unfenced_command_choice_needs_no_code_task():
    validate_code_question(_STEM, _options("west --version", "west list"), None)


def test_a_shell_block_inside_yaml_does_not_change_the_rule():
    body = "```yaml\nbuild:\n  cmake-args:\n    - -DBOARD=native_sim\n```"

    validate_code_question(_STEM, _options(body), None)


@pytest.mark.parametrize("language", ["rust", "python", "c", "go", "typescript"])
def test_a_program_choice_still_demands_a_purpose(language):
    body = f"```{language}\nfn main() {{\n    run();\n}}\n```"

    with pytest.raises(ValueError, match="code_task is required"):
        validate_code_question(_STEM, _options(body), None)


def test_a_program_is_detected_even_without_a_language_tag():
    body = "```\nfn main() {\n    run();\n}\n```"

    with pytest.raises(ValueError, match="code_task is required"):
        validate_code_question(_STEM, _options(body), None)


def test_a_fenced_source_snippet_still_demands_a_purpose():
    body = "```c\nk_sched_time_slice_set(20, 3);\n```"

    with pytest.raises(ValueError, match="code_task is required"):
        validate_code_question(_STEM, _options(body), None)


def test_a_program_choice_passes_once_the_purpose_is_declared():
    body = "```rust\nfn main() {\n    run();\n}\n```"

    validate_code_question(_STEM, _options(body), "select_program")


def test_an_unknown_purpose_is_still_refused():
    with pytest.raises(ValueError, match="must be select_program"):
        validate_code_question(_STEM, _options("```rust\nfn main() {}\n```"), "compare")
