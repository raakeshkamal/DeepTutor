import test from "node:test";
import assert from "node:assert/strict";

import {
  MASTERY_TONE_CLASS,
  masteryLabel,
  masteryTenth,
  masteryTone,
} from "../lib/mastery-score";

test("a mastery score reads as one decimal", () => {
  assert.equal(masteryLabel(0), "0.0");
  assert.equal(masteryLabel(0.675), "0.7");
  assert.equal(masteryLabel(0.912), "0.9");
  assert.equal(masteryLabel(1), "1.0");
  assert.equal(masteryLabel(0.05), "0.1");
  assert.equal(masteryLabel(0.04), "0.0");
});

test("the score is clamped to the 0 to 1 range", () => {
  assert.equal(masteryTenth(-3), 0);
  assert.equal(masteryTenth(4.2), 1);
  assert.equal(masteryTenth(Number.NaN), 0);
  assert.equal(masteryTenth(null), 0);
  assert.equal(masteryTenth(undefined), 0);
});

test("red at or below a half, green above nine tenths, blue between", () => {
  assert.equal(masteryTone(0.0), "low");
  assert.equal(masteryTone(0.3), "low");
  assert.equal(masteryTone(0.5), "low");
  assert.equal(masteryTone(0.6), "middle");
  assert.equal(masteryTone(0.9), "middle");
  assert.equal(masteryTone(1.0), "high");
});

test("the colour follows the number the learner reads", () => {
  // 0.912 displays as 0.9, so it must not be green.
  assert.equal(masteryTone(masteryTenth(0.912)), "middle");
  // 0.96 displays as 1.0, so it is green.
  assert.equal(masteryTone(masteryTenth(0.96)), "high");
  // 0.54 displays as 0.5, so it is red rather than blue.
  assert.equal(masteryTone(masteryTenth(0.54)), "low");
});

test("each band has its own colour class", () => {
  const classes = new Set(Object.values(MASTERY_TONE_CLASS));
  assert.equal(classes.size, 3);
  assert.match(MASTERY_TONE_CLASS.low, /^text-red-500/);
  assert.match(MASTERY_TONE_CLASS.high, /^text-green-600/);
  assert.match(MASTERY_TONE_CLASS.middle, /^text-blue-500/);
});
