"use client";

import { useEffect } from "react";
import { useParams, useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";

import { MASTERY_HOME } from "@/lib/learning-routes";
import { fetchMasteryTopic } from "@/lib/learning-api";
import { masteryActiveSessionRoute } from "@/lib/mastery-mode";
import { scopedUrl } from "@/lib/workspace-scope";

/**
 * The topic overview page is gone. A path opens straight into its active
 * session — the atlas cards link there directly, and this route remains only
 * so older links and bookmarks land in the same place instead of on a dead
 * page. The map itself lives in the session's Outline tab.
 */
export default function MasteryTopicRedirectPage() {
  const params = useParams<{ pathId: string }>();
  const router = useRouter();
  const pathId = String(params.pathId || "");

  useEffect(() => {
    let alive = true;
    fetchMasteryTopic(pathId)
      .then((topic) => {
        if (alive) router.replace(masteryActiveSessionRoute(topic));
      })
      .catch(() => {
        if (alive) router.replace(scopedUrl(MASTERY_HOME));
      });
    return () => {
      alive = false;
    };
  }, [pathId, router]);

  return (
    <div className="flex h-full items-center justify-center text-[var(--muted)]">
      <Loader2 className="h-5 w-5 animate-spin" aria-label="Loading" />
    </div>
  );
}
