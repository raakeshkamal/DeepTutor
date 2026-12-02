import { apiFetch } from "@/lib/api";

export type ReviewCardKind = "exact" | "open";

export type ReviewCardRow = {
  card_id: string;
  objective_text: string;
  question_kind: ReviewCardKind;
  difficulty: string;
  due_at: number;
};

export type PinnedReviewCard = ReviewCardRow & {
  path_id: string;
  question_text: string;
  options: string[];
  source_refs: Array<Record<string, unknown>>;
  state: "popped";
};

export type ReviewCardPile = {
  count: number;
  oldest_due_at: number | null;
  last_run_at: number | null;
  cards: ReviewCardRow[];
  preparing: number;
  pinned: PinnedReviewCard | null;
};

export type ReviewCardAnswerResult = {
  status: "graded" | "not_graded" | "missing";
  message?: string;
  receipt?: {
    result: string;
    final: boolean;
    feedback?: string;
    reference_answer?: string;
    is_correct?: boolean | null;
  };
  expected_answer?: string;
  explanation?: string;
  source_refs?: Array<Record<string, unknown>>;
};

function base(pathId: string): string {
  return `/api/mastery-paths/topics/${encodeURIComponent(pathId)}/review-cards`;
}

async function jsonRequest<T>(path: string, init: RequestInit = {}, label: string): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await apiFetch(path, { credentials: "include", ...init, headers });
  if (!response.ok) {
    let detail = "";
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) detail = `: ${payload.detail}`;
    } catch {
      // A proxy may return HTML. The status code still names the failure.
    }
    throw new Error(`${label} (${response.status})${detail}`);
  }
  return (await response.json()) as T;
}

function body(value: unknown, keepalive = false): RequestInit {
  return { method: "POST", body: JSON.stringify(value), keepalive };
}

export function fetchReviewCardPile(
  pathId: string,
  sessionId: string | null,
  releasePopped = false,
): Promise<ReviewCardPile> {
  const query = new URLSearchParams();
  if (sessionId) query.set("session_id", sessionId);
  if (releasePopped) query.set("release_popped", "true");
  const queryText = query.toString();
  const suffix = queryText ? `?${queryText}` : "";
  return jsonRequest(`${base(pathId)}${suffix}`, {}, "Could not load review cards");
}

export function popReviewCard(
  pathId: string,
  cardId: string,
  sessionId: string,
): Promise<PinnedReviewCard> {
  return jsonRequest(
    `${base(pathId)}/${encodeURIComponent(cardId)}/pop`,
    body({ session_id: sessionId }),
    "The card could not be pinned",
  );
}

export function putBackReviewCard(
  pathId: string,
  cardId: string,
  sessionId: string,
): Promise<{ status: string }> {
  return jsonRequest(
    `${base(pathId)}/${encodeURIComponent(cardId)}/put-back`,
    body({ session_id: sessionId }),
    "The card could not be put back",
  );
}

export function releasePoppedReviewCard(
  pathId: string,
  sessionId: string,
  keepalive = false,
): Promise<{ status: string }> {
  return jsonRequest(
    `${base(pathId)}/session-end`,
    body({ session_id: sessionId }, keepalive),
    "The card could not be put back",
  );
}

export function answerReviewCard(
  pathId: string,
  sessionId: string,
  answer: string,
): Promise<ReviewCardAnswerResult> {
  return jsonRequest(
    `${base(pathId)}/answer`,
    body({ session_id: sessionId, answer }),
    "The answer could not be graded",
  );
}

export function clearReviewCard(
  pathId: string,
  cardId: string,
): Promise<{ status: string }> {
  return jsonRequest(
    `${base(pathId)}/${encodeURIComponent(cardId)}`,
    { method: "DELETE" },
    "The card could not be cleared",
  );
}

export function cancelReviewPreparation(pathId: string): Promise<{ status: string }> {
  return jsonRequest(
    `${base(pathId)}/cancel-preparation`,
    body({}),
    "Card preparation could not be stopped",
  );
}

export function checkReviewDatesNow(pathId: string): Promise<{ status: string }> {
  return jsonRequest(
    `${base(pathId)}/check-now`,
    body({}),
    "The date check could not run",
  );
}
