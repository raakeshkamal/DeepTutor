import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { initI18n } from "@/i18n/init";
import type { MasteryTopic } from "@/lib/learning-api";
import type { MasteryGradeResult } from "@/lib/mastery-question";
import type { PinnedReviewCard, ReviewCardPile } from "@/lib/review-cards-api";
import { ObjectiveGateCard } from "@/components/space/learning/ObjectiveGateCard";
import { SessionReviewView } from "@/components/space/learning/SessionReviewView";
import { confidenceBands, summariseGrades } from "@/components/space/learning/SessionSideStats";
import { SessionTabs } from "@/components/space/learning/SessionTabs";

initI18n("en");

const pinned: PinnedReviewCard = {
  card_id: "card-1",
  path_id: "topic_1",
  objective_text: "Explain what the west manifest declares",
  question_kind: "exact",
  difficulty: "easy",
  due_at: 1796509435,
  question_text: "Which values can a west project's `revision` key specify?",
  options: ["A branch, tag, or commit hash", "The directory where the project is cloned"],
  source_refs: [],
  state: "popped",
};

const pile: ReviewCardPile = {
  count: 1,
  oldest_due_at: pinned.due_at,
  last_run_at: null,
  cards: [],
  preparing: 0,
  pinned,
};

function renderReview(overrides: Partial<Parameters<typeof SessionReviewView>[0]> = {}) {
  const onAnswer = vi.fn();
  const utils = render(
    <SessionReviewView
      pile={pile}
      pinned={pinned}
      grade={null}
      error=""
      busy={false}
      disabled={false}
      retentionPercent={90}
      onPop={vi.fn()}
      onClear={vi.fn()}
      onCheckNow={vi.fn()}
      onClearPile={vi.fn()}
      onCancelPreparation={vi.fn()}
      onAnswer={onAnswer}
      onPutBack={vi.fn()}
      {...overrides}
    />
  );
  return { onAnswer, ...utils };
}

describe("SessionReviewView pinned card", () => {
  it("submits the picked option's own text, which is the answer key", () => {
    const { onAnswer } = renderReview();
    const submit = screen.getByRole("button", { name: "Submit" });
    expect(submit).toBeDisabled();

    fireEvent.click(
      screen.getByRole("button", { name: /The directory where the project is cloned/ })
    );
    expect(submit).not.toBeDisabled();

    fireEvent.click(submit);
    expect(onAnswer).toHaveBeenCalledWith("The directory where the project is cloned");
  });

  it("keeps the verdict and the expected answer until asked for the next card", () => {
    renderReview({
      grade: {
        status: "graded",
        receipt: {
          result: "correct",
          final: true,
          is_correct: true,
          feedback: "Exactly right.",
        },
        expected_answer: "A branch, tag, or commit hash",
        explanation: "The revision pins the project to a ref.",
      },
    });

    expect(screen.getByText(/Correct\./)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Next card" })).toBeTruthy();
    expect(screen.queryByText("The revision pins the project to a ref.")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Show answer" }));
    // The option button carries the same words; the answer block is the one
    // that also carries the explanation.
    const answer = document.querySelector(".ranswer");
    expect(answer?.textContent).toContain("A branch, tag, or commit hash");
    expect(answer?.textContent).toContain("The revision pins the project to a ref.");
  });
});

function grade(overrides: Partial<MasteryGradeResult> = {}): MasteryGradeResult {
  return {
    questionId: `q-${Math.random()}`,
    isCorrect: true,
    learnerAnswer: "x",
    correctLabel: "",
    correctBody: "",
    explanation: "",
    final: true,
    confidence: null,
    ...overrides,
  };
}

describe("session grade summary", () => {
  it("counts answers, the closing streak and recorded confidence", () => {
    const grades = [
      grade({ isCorrect: true, confidence: 0.9 }),
      grade({ isCorrect: false, confidence: 0.8 }),
      grade({ isCorrect: true, confidence: 0.95 }),
      grade({ isCorrect: true, confidence: null }),
    ];
    const summary = summariseGrades(grades);
    expect(summary.answered).toBe(4);
    expect(summary.right).toBe(3);
    expect(summary.streak).toBe(2);
    expect(summary.withConfidence).toBe(3);
    expect(summary.withoutConfidence).toBe(1);

    // The 0.8-and-wrong answer sits alone in its band; the band it misses is
    // exactly what the calibration card exists to show.
    expect(confidenceBands(grades)).toEqual([
      { lo: 0.7, hi: 0.85, total: 1, right: 0 },
      { lo: 0.85, hi: 1, total: 2, right: 2 },
    ]);
  });

  it("counts a grouped grade's children, never the parent as well", () => {
    const child = grade({ isCorrect: true });
    const grouped = grade({
      isCorrect: null,
      results: [child, grade({ isCorrect: false })],
    });
    expect(summariseGrades([grouped]).answered).toBe(2);
    expect(summariseGrades([grouped]).right).toBe(1);
  });
});

function topicWith(pointOverrides: Record<string, unknown>): MasteryTopic {
  return {
    next: {
      action: "teach",
      knowledge_point_id: "kp1",
      knowledge_point_name: "Run west init",
      knowledge_point_type: "procedure",
      status: "learning",
      gate: "quantitative",
      mastery: 0.5,
      threshold: 0.9,
      reason: "It is the next objective in this module.",
      forgetting_risk: 0,
      pending_prompt: "",
      session_id: "",
    },
    map: {
      name: "Zephyr",
      counts: { mastered: 0, learning: 1, new: 0, total: 1 },
      due_reviews: 0,
      complete: false,
      modules: [
        {
          id: "m1",
          name: "Toolchain",
          objective: "",
          order: 0,
          mastered: 0,
          total: 1,
          knowledge_points: [
            {
              id: "kp1",
              name: "Run west init",
              type: "procedure",
              prerequisite_ids: [],
              topic_source_ids: [],
              status: "learning",
              mastery: 0.5,
              mastery_source: "system",
              override_note: "",
              ...pointOverrides,
            },
          ],
        },
      ],
    },
  } as unknown as MasteryTopic;
}

describe("ObjectiveGateCard", () => {
  it("shows the score, the gate tick and why now for a practice gate", () => {
    render(<ObjectiveGateCard topic={topicWith({})} waypointId="kp1" />);
    expect(screen.getByText(/0\.50 of 0\.90/)).toBeTruthy();
    expect(screen.getByText(/Why this now:/)).toBeTruthy();
    expect(screen.getByText(/next objective in this module/)).toBeTruthy();
  });

  it("never draws quiz accuracy as progress toward an explanation gate", () => {
    render(
      <ObjectiveGateCard topic={topicWith({ type: "concept", mastery: 1 })} waypointId="kp1" />
    );
    expect(screen.queryByText(/1\.00 of/)).toBeNull();
    expect(screen.getByText(/Explanation gate\./)).toBeTruthy();
  });
});

describe("SessionTabs", () => {
  it("carries the review count on the Review tab itself", () => {
    const onSelect = vi.fn();
    render(<SessionTabs view="study" onSelect={onSelect} reviewCount={42} />);
    expect(screen.getByText("42")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: /Outline/ }));
    expect(onSelect).toHaveBeenCalledWith("outline");
  });
});
