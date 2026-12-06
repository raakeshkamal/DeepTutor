import test from "node:test";
import assert from "node:assert/strict";

import { LIVE_MAP_POLL_MS, mapSignature, mergeLiveMap } from "../lib/mastery-live-map";
import type { MapKnowledgePoint, MasteryMap } from "../lib/learning-api";

function point(overrides: Partial<MapKnowledgePoint> = {}): MapKnowledgePoint {
  return {
    id: "kp1",
    name: "Explain the build",
    type: "concept",
    prerequisite_ids: [],
    topic_source_ids: [],
    status: "learning",
    mastery: 0.4,
    mastery_source: "system",
    override_note: "",
    ...overrides,
  };
}

function map(mastery: number, overrides: Partial<MasteryMap> = {}): MasteryMap {
  return {
    name: "A path",
    counts: { mastered: 0, learning: 1, new: 0, total: 1 },
    due_reviews: 0,
    complete: false,
    modules: [
      {
        id: "m1",
        name: "Module 1",
        objective: "",
        order: 0,
        mastered: 0,
        total: 1,
        knowledge_points: [point({ mastery })],
      },
    ],
    ...overrides,
  };
}

test("an unchanged map keeps the object identity, so nothing re-renders", () => {
  const a = map(0.4);
  const b = map(0.4);
  assert.notEqual(a, b);
  assert.equal(mergeLiveMap(a, b), a);
});

test("a moved score lands as a new map", () => {
  const a = map(0.4);
  const b = map(0.7);
  const merged = mergeLiveMap(a, b);
  assert.equal(merged, b);
  assert.equal(merged?.modules[0].knowledge_points[0].mastery, 0.7);
});

test("a changed status or module count also lands", () => {
  const a = map(0.4);
  const moved = map(0.4, {
    modules: [
      {
        id: "m1",
        name: "Module 1",
        objective: "",
        order: 0,
        mastered: 1,
        total: 1,
        knowledge_points: [point({ mastery: 0.4, status: "mastered" })],
      },
    ],
  });
  assert.equal(mergeLiveMap(a, moved), moved);
});

test("a failed poll never blanks the outline", () => {
  const a = map(0.4);
  assert.equal(mergeLiveMap(a, null), a);
  assert.equal(mergeLiveMap(a, undefined), a);
  assert.equal(mergeLiveMap(null, undefined), undefined);
  assert.deepEqual(mergeLiveMap(null, a), a);
});

test("the signature follows the points, not the timestamps", () => {
  const a = mapSignature(map(0.4));
  const b = mapSignature(map(0.4));
  assert.equal(a, b);
  assert.notEqual(a, mapSignature(map(0.5)));
});

test("the poll interval is slow enough to be invisible and fast enough to feel live", () => {
  assert.ok(LIVE_MAP_POLL_MS >= 5_000 && LIVE_MAP_POLL_MS <= 30_000);
});
