"use client";

import Image from "next/image";
import Link from "next/link";
import { useTranslation } from "react-i18next";
import { ArrowRight, Compass, Plus, Sparkles } from "lucide-react";

import type { MasteryTopic } from "@/lib/learning-api";
import {
  MASTERY_OPENING_SCOPE,
  masteryOpeningMessage,
  masterySessionRoute,
} from "@/lib/mastery-mode";
import { setPendingPrompt } from "@/lib/pending-prompt";
import { libraryItemKey } from "@/lib/learning-library";

import { topicDisplayName } from "./format";
import { TopicMapCard } from "./TopicMapCard";

/**
 * The atlas: the home page of the mastery product.
 *
 * Laid out as the redesign mockup's `home.html`, so travelling from a card into
 * a session feels like moving inside one app rather than between two products:
 * the same page width, the same card radius, the same ring, the same header.
 *
 * Three structural departures from what this page used to be:
 *
 * *Its own header.* The old page borrowed `LearningShell`, which brought a back
 * link to a hub, a 27px page title and a mark above it. None of that exists on
 * this branch — there is one learning surface — so the header here is the
 * mockup's `thread-head`: brand, title, and the one action that creates work.
 *
 * *A banner that names the pile.* A count of due reviews is only useful next to
 * the thing that clears it, so the banner carries the button that opens the
 * review session, and it names the path that has the most due work.
 *
 * *Counts on the card, not above it.* See `TopicMapCard`: a due count and a
 * waiting question belong to the path they are about.
 */
export function TopicAtlas({
  topics,
  loading,
  error,
  onCreate,
  onRetry,
}: {
  topics: MasteryTopic[];
  loading: boolean;
  error: string | null;
  onCreate: (trigger: HTMLButtonElement) => void;
  onRetry: () => void;
}) {
  const { t } = useTranslation();
  const activeTopics = topics.filter((topic) => topic.metadata.status === "active");
  const dueTopics = activeTopics.filter((topic) => topic.reviews.some((review) => review.due));
  const dueCount = activeTopics.reduce(
    (count, topic) => count + topic.reviews.filter((review) => review.due).length,
    0
  );
  // The riskiest path first: the scheduler already sorts each queue by
  // forgetting risk, so the pile with the most due work is the one to open.
  const firstDueTopic = dueTopics
    .slice()
    .sort(
      (a, b) =>
        b.reviews.filter((review) => review.due).length -
        a.reviews.filter((review) => review.due).length
    )[0];

  return (
    <div className="h-full min-h-0 overflow-y-auto bg-[var(--bg)]">
      <header className="thread-head">
        <div className="head-row">
          <Link href="/learning/mastery" className="brand">
            <Image
              src="/brand/color-logo.png"
              alt=""
              width={27}
              height={27}
              className="h-[27px] w-[27px] rounded-[7px]"
            />
            <span className="thread-title">
              {t("Mastery Path")}
              <span className="mod">
                {" / "}
                {t("{{count}} topics", { count: activeTopics.length })}
              </span>
            </span>
          </Link>
          <nav className="head-actions">
            <button
              type="button"
              onClick={(event) => onCreate(event.currentTarget)}
              className="btn-primary"
            >
              <Plus size={14} />
              {t("New topic")}
            </button>
          </nav>
        </div>
      </header>

      <main className="atlas">
        <p className="atlas-sub">
          {t(
            "Work through each topic's knowledge points, then pick up any session where you left off."
          )}
        </p>

        {dueCount > 0 && (
          <section className="review-banner" aria-label={t("Reviews due")}>
            <span className="banner-icon" aria-hidden>
              <Sparkles size={16} />
            </span>
            <div className="banner-text">
              <div className="banner-title">
                {t("{{count}} reviews are due across {{topics}} topics", {
                  count: dueCount,
                  topics: dueTopics.length,
                })}
              </div>
              <div className="banner-sub">
                {t("Open their maps for a short review without losing your main route.")}
              </div>
            </div>
            {firstDueTopic && (
              <Link
                // Straight into a review session. "Start review" that lands on
                // a dashboard makes the learner find the door twice, and a
                // review sitting is a different conversation from the study one.
                onClick={() =>
                  setPendingPrompt(
                    masteryOpeningMessage("review", t, {
                      dueTitles: firstDueTopic.reviews
                        .filter((review) => review.due)
                        .slice(0, 5)
                        .map((review) => review.knowledge_point_name),
                    }),
                    MASTERY_OPENING_SCOPE
                  )
                }
                href={masterySessionRoute(
                  firstDueTopic.path_id,
                  "review",
                  firstDueTopic.content_workspace_id ?? ""
                )}
                className="btn-primary banner-btn"
              >
                <span className="truncate">
                  {t("Start review")}: {topicDisplayName(firstDueTopic, t)}
                </span>
                <ArrowRight size={14} />
              </Link>
            )}
          </section>
        )}

        {error && (
          <div
            role="alert"
            className="my-6 flex flex-wrap items-center gap-3 rounded-xl border border-[var(--red)]/25 bg-[var(--red-tint)] p-4 text-sm text-[var(--ink)]"
          >
            <span className="min-w-0 flex-1">{error}</span>
            <button type="button" onClick={onRetry} className="btn-secondary">
              {t("Retry")}
            </button>
          </div>
        )}

        {loading ? (
          <div role="status" aria-busy="true" aria-label={t("Loading…")} className="path-grid">
            {Array.from({ length: 6 }, (_, index) => (
              <div
                key={index}
                className="path-card h-[148px] animate-pulse motion-reduce:animate-none"
              />
            ))}
          </div>
        ) : activeTopics.length > 0 ? (
          <section aria-label={t("Active learning topics")} className="path-grid">
            {activeTopics.map((topic) => (
              <TopicMapCard key={libraryItemKey(topic, topic.path_id)} topic={topic} />
            ))}
          </section>
        ) : !error ? (
          <div className="card my-8 px-6 py-14 text-center">
            <Compass size={28} className="mx-auto text-[var(--faint)]" />
            <h2 className="mt-4 font-serif text-lg font-semibold text-[var(--ink)]">
              {t("Your atlas is still uncharted")}
            </h2>
            <p className="mx-auto mt-2 max-w-lg text-sm leading-relaxed text-[var(--muted)]">
              {t(
                "Tell DeepTutor what you want to learn, mix in your books, notes, and knowledge bases, and it will draft the first outline."
              )}
            </p>
            <button
              type="button"
              onClick={(event) => onCreate(event.currentTarget)}
              className="btn-primary mt-5"
            >
              <Plus size={14} />
              {t("Chart the first map")}
            </button>
          </div>
        ) : null}
      </main>
    </div>
  );
}
