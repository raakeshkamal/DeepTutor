"""Purpose-specific checks for code questions, without solving or rewriting them."""

from __future__ import annotations

from io import StringIO
import tokenize

from markdown_it import MarkdownIt
from pygments.lexers import (ClassNotFound, get_lexer_by_name)
from pygments.token import Token

from .choice_format import _PROGRAM

CODE_TASKS = ("select_program", "predict_output", "debug_code")
_NON_SOURCE = {"text", "txt", "plaintext", "plain", "mermaid", "math", "latex", "csv", "tsv"}

# Languages whose fenced block is a program to choose, evaluate or debug. A
# denylist of prose languages was inverted here by mistake: every shell, config
# and markup tag counted as source, so a plain "which command prints the west
# version?" card demanded a purpose it does not have. Shells, build config and
# data formats are deliberately absent, because a command is a choice, not a
# candidate program.
_PROGRAM_LANGUAGES = frozenset(
    {
        "rust", "rs", "python", "py", "python3", "c", "h", "cpp", "c++", "cc",
        "cxx", "hpp", "hxx", "java", "kotlin", "kt", "kts", "go", "golang",
        "javascript", "js", "mjs", "cjs", "jsx", "typescript", "ts", "tsx",
        "csharp", "cs", "ruby", "rb", "php", "swift", "scala", "haskell", "hs",
        "lua", "perl", "pl", "dart", "elixir", "ex", "erlang", "clojure", "clj",
        "ocaml", "ml", "fsharp", "fs", "zig", "nim", "asm", "s", "glsl",
        "hlsl", "wgsl", "solidity", "sol", "objc", "objective-c", "vb",
    }
)

def _signature(code: str, language: str) -> tuple | None:
    """Ignore layout only where token boundaries are understood safely.

    Python keeps the stdlib tokenizer: it preserves indent and dedent
    structure as empty-valued markers, which Pygments flattens into
    whitespace text. Every other language goes through Pygments with
    whitespace and comment tokens dropped, so reformatted Rust, Go, or
    C snippets compare equal (LEAR-92). An unknown language name
    returns None and the caller falls back to exact comparison.
    """
    if language in {"python", "py", "python3"}:
        result = []
        try:
            for token in tokenize.generate_tokens(StringIO(code).readline):
                if token.type == tokenize.ERRORTOKEN:
                    return None
                if token.type not in {tokenize.NL, tokenize.ENDMARKER}:
                    value = (
                        ""
                        if token.type in {tokenize.INDENT, tokenize.DEDENT, tokenize.NEWLINE}
                        else token.string
                    )
                    result.append((token.type, value))
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return None
        return tuple(result)
    try:
        lexer = get_lexer_by_name(language)
    except ClassNotFound:
        return None
    result = []
    try:
        for token_type, value in lexer.get_tokens(code):
            # Pygments whitespace tokens do not satisfy the usual `in`
            # containment check across lexer instances, so membership is
            # tested on the token type name plus whitespace-only values.
            if token_type in Token.Comment or (
                str(token_type).startswith("Token.Text") and not value.strip()
            ):
                continue
            # Go inserts semicolons at newlines, so an explicit `;` is
            # layout there, not structure (LEAR-92).
            if language in {"go", "golang"} and value == ";" and str(token_type) == "Token.Punctuation":
                continue
            result.append((str(token_type), value))
    except Exception:
        return None
    return tuple(result)


def _code_blocks(markdown: str) -> list[tuple[str, str]]:
    blocks = []
    for token in MarkdownIt("commonmark", {"html": False}).parse(markdown):
        if token.type in {"fence", "code_block"}:
            language = token.info.strip().split(maxsplit=1)[0].lower() if token.info.strip() else ""
            language = {"rs": "rust", "py": "python", "python3": "python"}.get(language, language)
            blocks.append((language, token.content.strip("\r\n")))
        elif token.type == "inline":
            blocks.extend(
                ("", child.content.strip())
                for child in token.children or []
                if child.type == "code_inline" and _PROGRAM.search(child.content)
            )
    return blocks


def _is_program_block(language: str, code: str) -> bool:
    """True when a fenced block carries program source, not a command or config.

    A declaration marker wins regardless of the tag, so an unlabelled ``fn main``
    still counts. Otherwise any language that carries program source counts, even
    a short snippet or a single call; shell, console, YAML, CMake and Markdown
    blocks stay out of the rule.
    """
    if _PROGRAM.search(code):
        return True
    return language in _PROGRAM_LANGUAGES


def validate_code_question(
    question: str, options: list[dict[str, str]], code_task: str | None
) -> None:
    """Require an explicit purpose and reject copied whole candidate programs.

    The purpose is supplied by the model, not inferred from question wording.
    This catches duplication, not every semantic hint or an incorrect purpose.
    Unknown languages still receive exact-match protection. No code is executed.
    """
    purpose = code_task.strip() if isinstance(code_task, str) else code_task
    if purpose is not None and (not isinstance(purpose, str) or purpose not in CODE_TASKS):
        raise ValueError(
            "mastery_quiz.code_task must be select_program, predict_output or debug_code; "
            "omit it for a non-code question. Retry mastery_quiz with corrected arguments."
        )
    stem_blocks = _code_blocks(question)
    candidates = [(option["label"], _code_blocks(option["body"])) for option in options]
    if not purpose:
        if options and any(
            _is_program_block(language, code)
            for language, code in stem_blocks
            + [block for _, blocks in candidates for block in blocks]
        ):
            raise ValueError(
                "mastery_quiz.code_task is required when a choice card shows a "
                "program or fenced source code, even a short snippet or a single "
                "call. Use select_program to choose a candidate program, "
                "predict_output to evaluate a supplied program, or debug_code to "
                "inspect faulty code. Retry mastery_quiz with the matching purpose "
                "on that question; in a questions group put it on each code "
                "question leaf. Keep the choices unchanged."
            )
        return
    if purpose != "select_program":
        return
    for label, blocks in candidates:
        for language, candidate in blocks:
            if not _PROGRAM.search(candidate):
                continue  # Shared identifiers and small snippets are not whole programs.
            signature = _signature(candidate, language)
            for stem_language, supplied in stem_blocks:
                compatible = stem_language == language or stem_language in _NON_SOURCE | {""}
                if candidate == supplied or (
                    compatible
                    and signature is not None
                    and signature == _signature(supplied, language)
                ):
                    raise ValueError(
                        f"mastery_quiz.question repeats an entire candidate program from "
                        f"options[{label}].body. For code_task=select_program, put candidate "
                        "programs only in options. Retry mastery_quiz with the task and "
                        "constraints in question, preserving the choices and answer key. "
                        "Do not relabel the task as predict_output or debug_code to bypass this check."
                    )
