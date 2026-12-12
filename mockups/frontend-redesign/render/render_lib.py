"""Markdown-to-HTML for real DeepTutor tutor messages, tuned for this design.

The stored messages are ordinary markdown from the model: fenced code with a
language tag, tables with an alignment row, headings, ordered and unordered
lists, bold-only lead-in lines, and the occasional blockquote. This renders all
of those, and drops the tool-iteration chatter the stream glued onto the front
of the answer.
"""
import html
import re


def strip_preamble(text: str) -> str:
    """Drop the pre-tool chatter that the stream glued to the answer.

    The stored message is the model's pre-tool prose plus its final answer,
    concatenated with no separator (`... before teaching it.Great — with ...`).
    A period directly followed by a capital letter is that seam, and it does
    not occur in normal prose. Only look near the start, so a code fence deep
    in the message can never be mistaken for it.
    """
    m = re.search(r"[.!?](?=[A-Z])", text[:700])
    if m:
        text = text[m.end():]
    return text.lstrip()


def inline(t: str) -> str:
    """Escape and apply inline markdown, leaving code spans verbatim."""
    codes = []

    def stash(m):
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    t = re.sub(r"`([^`]+)`", stash, t)
    t = html.escape(t, quote=False)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\*\w])\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r'<a href="\2" rel="noreferrer">\1</a>', t)
    for i, c in enumerate(codes):
        t = t.replace(f"\x00{i}\x00", f"<code>{html.escape(c, quote=False)}</code>")
    return t


def _code(lang: str, body: str) -> str:
    label = (lang or "").strip()
    bar = ""
    if label and label not in ("text", "plain", "plaintext"):
        bar = f'<div class="codebar"><span class="lang">{html.escape(label)}</span></div>'
    return (f'<div class="codeblock">{bar}'
            f'<pre><code>{html.escape(body, quote=False)}</code></pre></div>')


def _table(head, rows) -> str:
    def cell(tag, text, idx):
        cls = ' class="num"' if idx == len(head) - 1 and re.fullmatch(r"[\d.,%\s]+", text or "") else ""
        return f"<{tag}{cls}>{inline(text)}</{tag}>"
    th = "".join(cell("th", c, i) for i, c in enumerate(head))
    body = "".join(
        "<tr>" + "".join(cell("td", c, i) for i, c in enumerate(row[:len(head)])) + "</tr>"
        for row in rows)
    return f'<div class="tablewrap"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def _list(items, ordered: bool) -> str:
    """Render one list, keeping two-space indents as nested children."""
    out, stack = [], []

    def close_to(depth):
        while stack and stack[-1] > depth:
            out.append(f"</li></{'ol' if ordered else 'ul'}>")
            stack.pop()

    for raw in items:
        depth = len(raw) - len(raw.lstrip())
        text = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", raw)
        while stack and stack[-1] > depth:
            out.append(f"</li></{'ol' if ordered else 'ul'}>")
            stack.pop()
        if not stack or stack[-1] < depth:
            out.append(f"<{'ol' if ordered else 'ul'}>")
            stack.append(depth)
            out.append(f"<li>{inline(text)}")
        else:
            out.append(f"</li><li>{inline(text)}")
    while stack:
        out.append(f"</li></{'ol' if ordered else 'ul'}>")
        stack.pop()
    return "".join(out)


def render(md: str) -> str:
    md = strip_preamble((md or "").strip())
    lines = md.split("\n")
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()

        if s.startswith("```"):
            lang = s[3:].strip()
            body, i = [], i + 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            i += 1
            while body and not body[-1].strip():
                body.pop()
            out.append(_code(lang, "\n".join(body)))
            continue

        if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
            head = [c.strip() for c in s.strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append(_table(head, rows))
            continue

        if re.match(r"^#{2,6}\s", s):
            out.append(f"<h4>{inline(s.lstrip('#').strip())}</h4>")
            i += 1
            continue

        if re.fullmatch(r"\*\*[^*]+\*\*", s):
            out.append(f"<h5>{inline(s)}</h5>")
            i += 1
            continue

        if re.match(r"^(?:[-*]|\d+\.)\s", s):
            ordered = bool(re.match(r"^\d+\.\s", s))
            items = []
            while i < len(lines) and (re.match(r"^\s*(?:[-*]|\d+\.)\s", lines[i]) or
                                      (lines[i].startswith("  ") and lines[i].strip() and items)):
                if re.match(r"^\s*(?:[-*]|\d+\.)\s", lines[i]):
                    items.append(lines[i])
                elif items:
                    items[-1] += " " + lines[i].strip()
                i += 1
            out.append(_list(items, ordered))
            continue

        if s.startswith(">"):
            quote, i = [], i
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append(f"<blockquote>{inline(' '.join(quote))}</blockquote>")
            continue

        if s in ("---", "***"):
            out.append("<hr>")
            i += 1
            continue

        if not s:
            i += 1
            continue

        para = []
        while i < len(lines) and lines[i].strip() and not lines[i].strip().startswith(("```", "|", "#", ">")) \
                and not re.match(r"^\s*(?:[-*]|\d+\.)\s", lines[i]):
            para.append(lines[i].strip())
            i += 1
        out.append("<p>" + inline(" ".join(para)) + "</p>")
    return "\n".join(out)
