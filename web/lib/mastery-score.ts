/**
 * How a knowledge point's mastery reads in the outline.
 *
 * The score is the number the tutor's assessments produced, 0 to 1. The ring
 * and the number beside it must agree, so the colour is chosen from the same
 * value the learner reads: the score rounded to one decimal. A point shown as
 * `1.0` is therefore always green, and one shown as `0.5` is always red.
 */

export type MasteryTone = "low" | "high" | "middle";

/** The score as the learner sees it: one decimal, 0 to 1. */
export function masteryTenth(value: number | null | undefined): number {
  const safe = Number.isFinite(value) ? Number(value) : 0;
  const clamped = Math.min(1, Math.max(0, safe));
  return Math.round(clamped * 10) / 10;
}

/** The colour band: red at or below a half, green above nine tenths, blue between. */
export function masteryTone(tenth: number): MasteryTone {
  if (tenth <= 0.5) return "low";
  if (tenth > 0.9) return "high";
  return "middle";
}

/** `0.675` reads as `0.7`; the caller renders the string as-is. */
export function masteryLabel(value: number | null | undefined): string {
  return masteryTenth(value).toFixed(1);
}

/** One hue per band, with a lighter step where the surface is dark. */
export const MASTERY_TONE_CLASS: Record<MasteryTone, string> = {
  low: "text-red-500 dark:text-red-400",
  high: "text-green-600 dark:text-green-400",
  middle: "text-blue-500 dark:text-blue-400",
};
