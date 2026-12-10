import { describe, expect, it } from "vitest";
import { repairUnbalancedCodeFences } from "@/lib/code-fences";

/** The exact shape that broke session unified_1795684215964_50159fe8, msg 983. */
const BROKEN_ANSWER = [
  "After two seconds, it has travelled:",
  "",
  "\\[",
  "d=v\\Delta t=0.25\\times2=0.5\\text{ m}",
  "\\]",
  "",
  "Now suppose instead it stays at the same location and only spins left at **0.5 rad/s** for **2 seconds**:",
  "",
  "```yaml",
  "linear:",
  "  x: 0.0",
  "  y: 0.0",
  "  z: 0.0",
  "",
  "angular:",
  "  x: 0.0",
  "  y: 0.0",
  "  z: 0.5",
  "\\]",
  "",
  "Its heading changes by:",
  "",
  "\\[",
  "\\Delta\\theta=\\omega\\Delta t=0.5\\times2=1.0\\text{ rad}",
  "\\]",
  "",
  "## 5. The frame still matters",
  "",
  "```yaml",
  "# Correct: body-frame twist in base_link",
  "linear:",
  "  x: 0.2",
  "```",
].join("\n");

const fences = (text: string) =>
  text.split("\n").filter(line => /^\s*(```|~~~)/.test(line)).length;

describe("repairUnbalancedCodeFences", () => {
  it("closes a data fence left open before display math, and keeps the prose out of it", () => {
    const repaired = repairUnbalancedCodeFences(BROKEN_ANSWER);
    const lines = repaired.split("\n");
    const yamlAt = lines.indexOf("```yaml");
    const closer = lines.indexOf("```", yamlAt + 1);

    expect(yamlAt).toBeGreaterThan(-1);
    expect(closer).toBeGreaterThan(yamlAt);
    // The block ends at the yaml payload, not after the prose.
    const heading = lines.indexOf("## 5. The frame still matters");
    expect(closer).toBeLessThan(lines.indexOf("Its heading changes by:"));
    expect(closer).toBeLessThan(heading);
    // No stray math closer survives between the payload and the prose.
    const between = lines.slice(closer, lines.indexOf("Its heading changes by:"));
    expect(between.some(line => line.trim() === "\\]")).toBe(false);
    // A balanced document can no longer swallow the rest.
    expect(fences(repaired) % 2).toBe(0);
    // The sentence the learner was missing is outside the block.
    expect(repaired.indexOf("Its heading changes by:")).toBeGreaterThan(closer);
  });

  it("drops the stray closing delimiter that has no opener", () => {
    const repaired = repairUnbalancedCodeFences(BROKEN_ANSWER);
    const stray = repaired.split("\n").filter(line => line.trim() === "\\]").length;
    // Only the two legitimate closers of the earlier openers remain.
    expect(stray).toBe(2);
    expect(repaired).not.toContain("z: 0.5\n\\]\n");
  });

  it("leaves a LaTeX tutorial alone: tex fences may contain display delimiters", () => {
    const tex = ["```tex", "\\[", "x^2", "\\]", "```"].join("\n");
    expect(repairUnbalancedCodeFences(tex)).toBe(tex);
  });

  it("closes a fence that is still open at the very end", () => {
    const repaired = repairUnbalancedCodeFences("intro\n\n```python\nprint(1)");
    expect(repaired.endsWith("```")).toBe(true);
    expect(fences(repaired) % 2).toBe(0);
  });

  it("returns clean content unchanged", () => {
    const clean = "hello\n\n```yaml\na: 1\n```\n\nworld\n";
    expect(repairUnbalancedCodeFences(clean)).toBe(clean);
  });

  it("does no work when there is no fence at all", () => {
    const plain = "just words with a \\] inside math-free prose";
    expect(repairUnbalancedCodeFences(plain)).toBe(plain);
  });
});
