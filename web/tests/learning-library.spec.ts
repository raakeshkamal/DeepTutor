import { afterEach, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(),
  apiUrl: (path: string) => `/mock${path}`,
}));

import { apiFetch } from "@/lib/api";
import { learningLibrary } from "@/lib/learning-library";

const fetchMock = vi.mocked(apiFetch);

afterEach(() => {
  vi.clearAllMocks();
});

it("loads mastery paths from the mastery topics endpoint", async () => {
  const topics = [{ path_id: "topic_rust", name: "Learn Rust" }];
  fetchMock.mockResolvedValueOnce(Response.json({ topics }));

  await expect(learningLibrary("mastery")).resolves.toEqual({
    items: topics,
    unavailable_workspaces: [],
    can_create: true,
  });
  expect(fetchMock).toHaveBeenCalledWith("/mock/api/mastery-paths/topics", {
    cache: "no-store",
  });
});

it("keeps the old endpoint for other library kinds", async () => {
  fetchMock.mockResolvedValueOnce(
    Response.json({ items: [], unavailable_workspaces: [], can_create: false }),
  );

  await learningLibrary("books");
  expect(fetchMock).toHaveBeenCalledWith(
    "/mock/api/dashboard/learning-library/books",
    { cache: "no-store" },
  );
});
