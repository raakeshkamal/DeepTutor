import { describe, expect, it } from "vitest";

import { buildVisiblePath } from "../lib/message-branches";

describe("buildVisiblePath with a paginated window", () => {
  it("starts at the orphan branch that continues deepest", () => {
    // The newest page starts mid-tree: 954 is a stale one-message branch whose
    // parent (953) is before the window; 955..957 is the active branch whose
    // parent (948) is also before the window.
    const messages = [
      { id: 954, parentMessageId: 953 },
      { id: 955, parentMessageId: 948 },
      { id: 956, parentMessageId: 955 },
      { id: 957, parentMessageId: 956 },
    ];
    expect(buildVisiblePath(messages, undefined).messages.map((m) => m.id)).toEqual([
      955, 956, 957,
    ]);
  });

  it("still renders a single orphan chain", () => {
    const messages = [
      { id: 10, parentMessageId: 9 },
      { id: 11, parentMessageId: 10 },
    ];
    expect(buildVisiblePath(messages, undefined).messages.map((m) => m.id)).toEqual([10, 11]);
  });

  it("prefers the root path when the root is present", () => {
    const messages = [
      { id: 1, parentMessageId: null },
      { id: 2, parentMessageId: 1 },
      { id: 3, parentMessageId: 2 },
      { id: 4, parentMessageId: 2 },
    ];
    expect(buildVisiblePath(messages, undefined).messages.map((m) => m.id)).toEqual([1, 2, 4]);
  });
});
