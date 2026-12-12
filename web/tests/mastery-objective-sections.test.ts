import assert from "node:assert/strict";
import test from "node:test";

import type { StreamEvent } from "@/features/chat/model/protocol";
import { masteryObjectiveKeys } from "@/lib/mastery-objective-sections";

function event(partial: Partial<StreamEvent>): StreamEvent {
  return {
    type: "tool_call",
    timestamp: 0,
    content: "",
    metadata: {},
    ...partial,
  } as StreamEvent;
}

const names = new Map([
  ["Run west init", "kp-west"],
  ["Explain threads", "kp-threads"],
]);

test("repeated tool-call arguments key a message to its point, placed at the first mention", () => {
  const weak = (kpId: string) =>
    event({
      type: "tool_call",
      content: "mastery_prepare_lesson",
      metadata: { args: { knowledge_point_id: kpId } },
    });
  const keys = masteryObjectiveKeys(
    [
      { events: [] },
      { events: [weak("kp-west")] },
      { events: [] },
      { events: [weak("kp-threads")] },
      { events: [weak("kp-threads")] },
      { events: [] },
    ],
    names
  );

  // west is mentioned once and never again, so it never confirms; threads
  // is mentioned twice in a row and confirms at its first mention.
  assert.deepEqual(keys, [null, null, null, "kp-threads", "kp-threads", "kp-threads"]);
});

test("a lone mention of the next point inside the current one does not switch", () => {
  const weak = (kpId: string) =>
    event({
      type: "tool_call",
      content: "mastery_prepare_lesson",
      metadata: { args: { knowledge_point_id: kpId } },
    });
  const strong = (kpId: string, questionId: string) =>
    event({
      type: "tool_result",
      metadata: {
        tool_metadata: {
          mastery_question: { question_id: questionId, objective: { id: kpId } },
        },
      },
    });
  const keys = masteryObjectiveKeys(
    [
      { events: [strong("kp-west", "q1")] },
      { events: [weak("kp-threads")] },
      { events: [strong("kp-west", "q2")] },
      { events: [weak("kp-threads")] },
      { events: [weak("kp-threads")] },
    ],
    names
  );

  assert.deepEqual(keys, ["kp-west", "kp-west", "kp-west", "kp-threads", "kp-threads"]);
});

test("a grade keys to the point of the question it graded, across messages", () => {
  const keys = masteryObjectiveKeys(
    [
      {
        events: [
          event({
            type: "tool_result",
            metadata: {
              tool_metadata: {
                mastery_question: {
                  question_id: "q1",
                  objective: { id: "kp-west", name: "Run west init" },
                },
              },
            },
          }),
        ],
      },
      { events: [] },
      {
        events: [
          event({
            type: "tool_result",
            metadata: {
              tool_metadata: {
                mastery_grade: {
                  result: { question_id: "q1", is_correct: true },
                },
              },
            },
          }),
        ],
      },
    ],
    names
  );

  assert.deepEqual(keys, ["kp-west", "kp-west", "kp-west"]);
});

test("an explained note keys by its reported point, and names resolve older cards", () => {
  const keys = masteryObjectiveKeys(
    [
      {
        events: [
          event({
            type: "tool_result",
            metadata: {
              tool_metadata: {
                mastery_question: {
                  question_id: "q9",
                  objective: { name: "Explain threads" },
                },
              },
            },
          }),
        ],
      },
      {
        events: [
          event({
            type: "tool_result",
            metadata: {
              tool_metadata: {
                mastery_note_explained: {
                  result: { knowledge_point_id: "kp-west" },
                },
              },
            },
          }),
        ],
      },
    ],
    names
  );

  assert.deepEqual(keys, ["kp-threads", "kp-west"]);
});
