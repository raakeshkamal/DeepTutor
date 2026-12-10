/**
 * Repair a model-written fenced code block that was never closed.
 *
 * A tutor turn can open a ```yaml block, write the payload, and then simply
 * continue with prose and `\[ … \]` math, without ever emitting the closing
 * fence. CommonMark then treats the whole rest of the answer as code: the
 * lesson arrives as one giant dark rectangle, headings, bullets and formulas
 * shown verbatim. To the learner it looks like the answer was cut off.
 *
 * (Observed in session unified_1795684215964_50159fe8, message 983: fifteen
 * fence lines — an odd count — with `\]` sitting inside the open yaml block.)
 *
 * Two repairs, both conservative:
 *
 * 1. Inside a fence whose language cannot legitimately carry a display-math
 *    delimiter (`yaml`, `json`, `python`, …), a line that is exactly `\[` or
 *    `\]` ends the block. Prose languages (`tex`, `latex`, `markdown`) are
 *    left alone — a LaTeX tutorial legitimately shows those lines as code.
 * 2. Anything still open at the end of the document is closed, so a trailing
 *    open fence cannot swallow the reader's next cue.
 *
 * A lone `\]` with no matching `\[` is dropped: it is stray text from the same
 * malformed block and renders as a literal backslash-bracket otherwise.
 */

const FENCE_RE = /^(\s*)(`{3,}|~{3,})(.*)$/;

/** Languages whose body is data or imperative code, never display math. */
const MATHLESS_LANGUAGES = new Set([
  "",
  "text",
  "txt",
  "plain",
  "yaml",
  "yml",
  "json",
  "jsonc",
  "toml",
  "ini",
  "conf",
  "bash",
  "sh",
  "shell",
  "zsh",
  "console",
  "terminal",
  "python",
  "py",
  "js",
  "jsx",
  "ts",
  "tsx",
  "javascript",
  "typescript",
  "sql",
  "xml",
  "html",
  "css",
  "scss",
  "c",
  "h",
  "cpp",
  "hpp",
  "rust",
  "rs",
  "go",
  "java",
  "kotlin",
  "swift",
  "csharp",
  "cs",
  "ruby",
  "rb",
  "php",
  "dockerfile",
  "makefile",
  "diff",
  "yaml-cpp",
]);

function fenceLanguage(info: string): string {
  // ```yaml title="x" → yaml
  return info.trim().split(/[\s{]/)[0].toLowerCase();
}

function isMathDelimiterLine(line: string): boolean {
  const t = line.trim();
  return t === "\\[" || t === "\\]";
}

export function repairUnbalancedCodeFences(content: string): string {
  if (!content.includes("```") && !content.includes("~~~")) return content;

  const lines = content.split("\n");
  const out: string[] = [];
  let open: { char: string; len: number; language: string } | null = null;
  let inMath = false;
  let changed = false;

  for (const line of lines) {
    if (open) {
      const match = FENCE_RE.exec(line);
      const marker = match?.[2];
      const closes =
        Boolean(marker) &&
        marker![0] === open.char &&
        marker!.length >= open.len &&
        (match?.[3] ?? "").trim() === "";
      if (closes) {
        out.push(line);
        open = null;
        continue;
      }
      if (
        isMathDelimiterLine(line) &&
        MATHLESS_LANGUAGES.has(open.language)
      ) {
        // The block was meant to end here; the fence was forgotten.
        out.push(open.char.repeat(open.len));
        open = null;
        changed = true;
        // Fall through: this line is prose or math, not code.
      } else {
        out.push(line);
        continue;
      }
    }

    const match = FENCE_RE.exec(line);
    const marker = match?.[2];
    if (marker) {
      open = {
        char: marker[0],
        len: marker.length,
        language: fenceLanguage(match?.[3] ?? ""),
      };
      out.push(line);
      continue;
    }

    if (line.trim() === "\\]") {
      if (inMath) {
        inMath = false;
        out.push(line);
      } else {
        // Stray closer from the malformed block above; it has no opener.
        changed = true;
      }
      continue;
    }
    if (line.trim() === "\\[") {
      inMath = true;
      out.push(line);
      continue;
    }

    out.push(line);
  }

  if (open) {
    out.push((open as { char: string; len: number }).char.repeat((open as { len: number }).len));
    changed = true;
  }

  return changed ? out.join("\n") : content;
}
