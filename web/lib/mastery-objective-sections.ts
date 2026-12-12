import type { StreamEvent } from "@/features/chat/model/protocol";
import { collectMasteryQuestions } from "@/lib/mastery-question";
import { toolResultPayload } from "@/lib/tool-event";

/**
 * Which knowledge point each message in a mastery thread belongs to.
 *
 * The thread is one long conversation that walks the map point by point. The
 * session screen needs those boundaries to place a gate card where each point
 * starts, the way the redesign mockup does. The boundary is read off the
 * events the tutor's own tools left behind, in stream order:
 *
 * - a tool call naming its point (`mastery_prepare_lesson`, `mastery_quiz`,
 *   `mastery_assess` and friends carry `knowledge_point_id` in their args);
 * - a posed question card (its objective id, or its objective name resolved
 *   through the caller's name-to-id map for older envelopes);
 * - a grade (resolved back through the question it graded);
 * - an explained note (`mastery_note_explained` reports its point).
 *
 * Everything else inherits the point of the message before it: an answer, a
 * follow-up explanation and a recap are all still that point's work. Messages
 * before the first marker belong to no point yet and key to `null`.
 *
 * A switch needs confirmation. Tutor turns routinely touch the *next* point
 * early — preparing its lesson while wrapping up the current one — so a lone
 * marker for another point is treated as a mention, not a move. The move is
 * confirmed when the very next marker names the same point again, or
 * immediately when a strong marker (a posed question, a grade, an explained
 * note) names it. Confirmed switches are placed at the first marker, which is
 * where the work on that point actually starts.
 */

export interface ObjectiveMessageLike {
  events?: StreamEvent[];
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

export function masteryObjectiveKeys(
  messages: ObjectiveMessageLike[],
  nameToId: ReadonlyMap<string, string>
): Array<string | null> {
  // Pass one: every posed question's point, by question id. Grades land on
  // later messages than the cards they grade, so this map has to exist
  // before any message is keyed.
  const byQuestion = new Map<string, string>();
  for (const message of messages) {
    for (const event of message.events ?? []) {
      const payload = asRecord(toolResultPayload(event.metadata, "mastery_question"));
      if (payload) {
        const register = (raw: unknown) => {
          const record = asRecord(raw);
          const questionId = text(record?.question_id);
          const objective = asRecord(record?.objective);
          const kpId = text(objective?.id) || nameToId.get(text(objective?.name)) || "";
          if (questionId && kpId) byQuestion.set(questionId, kpId);
        };
        register(payload);
        if (Array.isArray(payload.questions)) payload.questions.forEach(register);
      }
    }
    // Older history poses cards in the ask_user envelope, where only the
    // objective name survives parsing.
    for (const question of collectMasteryQuestions(message.events).values()) {
      const kpId = nameToId.get(question.objectiveName);
      if (!kpId) continue;
      byQuestion.set(question.questionId, kpId);
      for (const child of question.questions ?? []) {
        const childKp = nameToId.get(child.objectiveName) || kpId;
        byQuestion.set(child.questionId, childKp);
      }
    }
  }

  // Pass two: the first marker inside each message wins, then switches
  // between points are confirmed by lookahead before any key changes.
  type Explicit = { kpId: string; strong: boolean } | null;
  const explicits: Explicit[] = messages.map((message) => {
    for (const event of message.events ?? []) {
      if (event.type === "tool_call") {
        const kpId = text(asRecord(event.metadata?.args)?.knowledge_point_id);
        if (kpId) return { kpId, strong: false };
      }
      if (event.type !== "tool_result") continue;

      const posed = asRecord(
        toolResultPayload(event.metadata, "mastery_question"),
      );
      if (posed) {
        const objective = asRecord(posed.objective);
        const kpId =
          text(objective?.id) || nameToId.get(text(objective?.name)) || "";
        if (kpId) return { kpId, strong: true };
      }

      const note = asRecord(
        toolResultPayload(event.metadata, "mastery_note_explained"),
      );
      const noteKp =
        text(asRecord(note?.result)?.knowledge_point_id) ||
        text(note?.knowledge_point_id);
      if (noteKp) return { kpId: noteKp, strong: true };

      const grade = asRecord(toolResultPayload(event.metadata, "mastery_grade"));
      const result = asRecord(grade?.result);
      const gradedIds = [
        text(result?.question_id),
        ...(Array.isArray(result?.results)
          ? result.results.map((leaf) => text(asRecord(leaf)?.question_id))
          : []),
      ];
      const gradedKp = gradedIds
        .map((id) => byQuestion.get(id))
        .find((kpId) => kpId);
      if (gradedKp) return { kpId: gradedKp, strong: true };
    }
    return null;
  });

  const confirmed = (at: number, kpId: string): boolean => {
    if (explicits[at]?.strong) return true;
    // Weak mentions confirm only back-to-back: the very next marker must
    // name the same point. A mention of the next point while the current
    // one is still being worked fails this and stays a mention.
    for (let i = at + 1; i < explicits.length; i += 1) {
      const next = explicits[i];
      if (!next) continue;
      return next.kpId === kpId;
    }
    return false;
  };

  const keys: Array<string | null> = [];
  let current: string | null = null;
  messages.forEach((_, index) => {
    const explicit = explicits[index];
    if (explicit && explicit.kpId !== current && confirmed(index, explicit.kpId)) {
      current = explicit.kpId;
    }
    keys.push(current);
  });
  return keys;
}
