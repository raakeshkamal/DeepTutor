"use client";

import Link from "next/link";
import { useTranslation } from "react-i18next";
import { CircleCheck, Route } from "lucide-react";

import type { MasteryTopic } from "@/lib/learning-api";
import { masteryActiveSessionRoute } from "@/lib/mastery-mode";
import { formatRelativeTime } from "@/lib/relative-time";

import { topicDisplayName } from "./format";
import { ProgressRing } from "./ProgressRing";

/**
 * One path in the atlas grid, laid out as the redesign mockup's `.path-card`.
 *
 * The footer is the whole point of the card. The old version printed three
 * counts and left the two facts a learner actually acts on — how many reviews
 * are due, and whether a question is waiting — to a banner somewhere else on
 * the page. Each fact now appears once and appears here: a due count on the
 * card that has one, and a waiting question marked on the card that has one.
 *
 * Titles clamp at two lines instead of one. A one-line clamp cut "Zephyr RTOS —
 * From First App to Ship-Ready Firm..." mid-word on most cards, and the word it
 * cut was usually the one that told the paths apart.
 */
export function TopicMapCard({ topic }: { topic: MasteryTopic }) {
  const { t, i18n } = useTranslation();
  const { map, metadata } = topic;
  const total = map.counts.total;
  const mastered = map.counts.mastered;
  const progress = total ? mastered / total : 0;
  const displayName = topicDisplayName(topic, t);
  const dueCount = topic.reviews.filter((review) => review.due).length;
  const hasPendingQuestion = Boolean(topic.next?.action === "answer_pending");

  return (
    <Link
      href={masteryActiveSessionRoute(topic)}
      aria-label={t("Open {{name}}, {{mastered}} of {{total}} knowledge points complete", {
        name: displayName,
        mastered,
        total,
      })}
      className="path-card"
    >
      <div className="path-main">
        <span className="path-icon" aria-hidden>
          {map.complete ? <CircleCheck size={19} /> : <Route size={19} />}
        </span>
        <div className="path-text">
          <h3>{displayName}</h3>
          {(metadata.description || metadata.goal) && (
            <p className="path-desc">{metadata.description || metadata.goal}</p>
          )}
        </div>
        <div className="path-side">
          {Number.isFinite(topic.updated_at) && (
            <time dateTime={new Date(topic.updated_at * 1000).toISOString()}>
              {formatRelativeTime(topic.updated_at, i18n.language)}
            </time>
          )}
          <ProgressRing value={progress} />
        </div>
      </div>
      <div className="path-foot">
        <span>
          {map.modules.length === 1
            ? t("1 module")
            : t("{{count}} modules", { count: map.modules.length })}
        </span>
        <span>
          {mastered}/{total} {t("knowledge points")}
        </span>
        {/* "1 sessions" is the kind of slip that makes a whole card look
            generated. Each count names its own singular. */}
        <span>
          {topic.session_count === 1
            ? t("1 session")
            : t("{{count}} sessions", { count: topic.session_count })}
        </span>
        {dueCount > 0 && (
          <span className="chip-due">{t("{{count}} due", { count: dueCount })}</span>
        )}
        {hasPendingQuestion && <span className="chip-wait">{t("Question waiting")}</span>}
      </div>
    </Link>
  );
}
