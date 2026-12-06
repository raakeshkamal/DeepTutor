import test from "node:test";
import assert from "node:assert/strict";

import { topicDisplayName } from "../components/space/learning/format";

/** Stands in for i18next's `t`: resolves a key, does not pick a language. */
const t = (key: string) => key;

test("mastery topic display names preserve authored titles", () => {
  assert.equal(
    topicDisplayName(
      { name: "Agentic RAG architecture", path_id: "unified_1_abcd" },
      t,
    ),
    "Agentic RAG architecture",
  );
});

test("legacy generated topic ids become friendly traceable labels", () => {
  assert.equal(
    topicDisplayName(
      {
        name: "unified_1787837164040_28bb00dc",
        path_id: "unified_1787837164040_28bb00dc",
      },
      t,
    ),
    "Exploration trail · 00dc",
  );
});
