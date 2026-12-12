"use client";

import { memo, useMemo } from "react";
import { useTranslation } from "react-i18next";

import type { MasteryTopic } from "@/lib/learning-api";
import type { MasteryGradeResult } from "@/lib/mastery-question";

/**
 * The mockup's right-hand column: what this session has done, and how the
 * learner's confidence compared with being right.
 *
 * Every figure is read off the grades already in this conversation. Nothing is
 * estimated: answers with no recorded confidence are counted in the footnote
 * and left out of the bands, because a band drawn from guessed values would
 * look exactly like one drawn from real ones.
 */

export interface GradeSummary {
  answered: number;
  right: number;
  /** Correct answers at the very end of the sequence, in a row. */
  streak: number;
  withConfidence: number;
  rightWithConfidence: number;
  withoutConfidence: number;
}

export interface ConfidenceBand {
  lo: number;
  hi: number;
  total: number;
  right: number;
}

const BAND_EDGES: Array<[number, number]> = [
  [0, 0.5],
  [0.5, 0.7],
  [0.7, 0.85],
  [0.85, 1.01],
];

/** Grouped grades carry their children; counting parent and children would
 *  count one answer twice, so a group contributes its children only. */
export function flattenGrades(grades: MasteryGradeResult[]): MasteryGradeResult[] {
  const flat: MasteryGradeResult[] = [];
  for (const grade of grades) {
    if (grade.results?.length) flat.push(...grade.results);
    else flat.push(grade);
  }
  return flat.filter((grade) => grade.final !== false);
}

export function summariseGrades(grades: MasteryGradeResult[]): GradeSummary {
  const flat = flattenGrades(grades);
  let streak = 0;
  for (let i = flat.length - 1; i >= 0; i -= 1) {
    if (flat[i].isCorrect === true) streak += 1;
    else break;
  }
  const withConfidence = flat.filter(
    (grade) => typeof grade.confidence === "number" && grade.isCorrect !== null
  );
  return {
    answered: flat.length,
    right: flat.filter((grade) => grade.isCorrect === true).length,
    streak,
    withConfidence: withConfidence.length,
    rightWithConfidence: withConfidence.filter((grade) => grade.isCorrect === true).length,
    withoutConfidence: flat.length - withConfidence.length,
  };
}

export function confidenceBands(grades: MasteryGradeResult[]): ConfidenceBand[] {
  const flat = flattenGrades(grades);
  return BAND_EDGES.map(([lo, hi]) => {
    const inBand = flat.filter(
      (grade) =>
        typeof grade.confidence === "number" &&
        grade.isCorrect !== null &&
        grade.confidence >= lo &&
        grade.confidence < hi
    );
    return {
      lo,
      hi: Math.min(hi, 1),
      total: inBand.length,
      right: inBand.filter((grade) => grade.isCorrect === true).length,
    };
  }).filter((band) => band.total > 0);
}

function SessionSideStatsView({
  topic,
  grades,
  messageCount,
  waypointId,
}: {
  topic: MasteryTopic;
  grades: MasteryGradeResult[];
  messageCount: number;
  waypointId: string;
}) {
  const { t } = useTranslation();
  const summary = useMemo(() => summariseGrades(grades), [grades]);
  const bands = useMemo(() => confidenceBands(grades), [grades]);
  const { mastered, total } = topic.map.counts;
  const percent = total ? Math.round((mastered / total) * 100) : 0;

  let moduleName = "";
  topic.map.modules.forEach((mod) => {
    if (!moduleName && mod.knowledge_points.some((kp) => kp.id === waypointId)) {
      moduleName = mod.name;
    }
  });

  const streakSub =
    summary.answered === 0
      ? t("No graded answers in this conversation yet.")
      : summary.right === 0
        ? t("None right yet. The next one can be the first.")
        : summary.streak > 1
          ? t("{{right}} right, including the last {{streak}} in a row", {
              right: summary.right,
              streak: summary.streak,
            })
          : t("{{right}} right", { right: summary.right });

  return (
    <aside className="sidecol" aria-label={t("This session")}>
      <section className="card sidecard">
        <div className="sidehead">
          <span className="kick">{t("This session")}</span>
          <span className="sidechip">{t("{{count}} messages", { count: messageCount })}</span>
        </div>
        <p className="sidesub">
          {moduleName
            ? t("{{messages}} in this conversation · {{module}}", {
                messages: t("{{count}} messages", { count: messageCount }),
                module: moduleName,
              })
            : t("{{messages}} in this conversation", {
                messages: t("{{count}} messages", { count: messageCount }),
              })}
        </p>
        <div className="sidestat">
          <div className="sl">{t("Questions answered")}</div>
          <div className="sv">{summary.answered}</div>
          <div className="ss">{streakSub}</div>
        </div>
        <div className="sidestat">
          <div className="sl">{t("Reviews due")}</div>
          <div className="sv">{topic.map.due_reviews}</div>
          <div className="ss">{t("Self-checked cards never move mastery.")}</div>
        </div>
        <div className="sidestat">
          <div className="sl">{t("Path progress")}</div>
          <div className="sv">
            {mastered}/{total}
          </div>
          <div className="ss">{t("{{percent}}% of objectives mastered", { percent })}</div>
        </div>
      </section>

      <section className="card sidecard">
        <div className="sidehead">
          <span className="kick">{t("How sure you were vs how often you were right")}</span>
        </div>
        <p className="sidesub">
          {t("Confidence is stored as a number from 0 to 1, so these are its real bands.")}
        </p>
        {bands.length ? (
          bands.map((band) => (
            <div className="calrow" key={`${band.lo}-${band.hi}`}>
              <span className="cl">
                {band.lo.toFixed(2)} {t("to")} {band.hi.toFixed(2)}
              </span>
              <span className="ct">
                <span
                  className="cf"
                  style={{
                    width: `${Math.round((band.right / band.total) * 100)}%`,
                  }}
                />
              </span>
              <span className="cv">
                {t("{{right}} of {{total}}", {
                  right: band.right,
                  total: band.total,
                })}
              </span>
            </div>
          ))
        ) : (
          <p className="sidesub">
            {t("No graded answers in this conversation recorded a confidence value yet.")}
          </p>
        )}
        {summary.withConfidence > 0 ? (
          <p className="sidefoot">
            {t(
              "Across all {{with}} graded answers in this conversation that recorded a confidence value. {{without}} {{answer}} no confidence recorded, so they are left out rather than guessed.",
              {
                with: summary.withConfidence,
                without: summary.withoutConfidence,
                answer: summary.withoutConfidence === 1 ? t("answer has") : t("answers have"),
              }
            )}
          </p>
        ) : null}
      </section>
    </aside>
  );
}

/** Memoised: the parent re-renders on every streamed token and
 *  review poll, and this view's props only change when its own data does. */
export const SessionSideStats = memo(SessionSideStatsView);
