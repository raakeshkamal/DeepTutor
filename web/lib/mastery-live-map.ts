/**
 * Keep the on-screen mastery scores in step with the server.
 *
 * A score changes when a turn lands or when another tab marks a point known.
 * The outline must show the new ring without a reload, and it must not re-render
 * the whole page when nothing moved — re-rendering an outline of a hundred rows
 * on a timer is worse than a reload.
 */

import type { MapKnowledgePoint, MasteryMap } from "@/lib/learning-api";

/** The fields that drive the ring and the status text, and nothing else. */
function pointSignature(point: MapKnowledgePoint): string {
  return [point.id, point.status, point.mastery, point.mastery_source, point.deferred].join("|");
}

/** Stable text for everything the outline shows, in order. */
export function mapSignature(map: MasteryMap | null | undefined): string {
  if (!map) return "";
  const parts: string[] = [];
  for (const module of map.modules) {
    parts.push(`m:${module.id}:${module.mastered}/${module.total}:${module.name}:${module.objective}`);
    for (const point of module.knowledge_points) {
      parts.push(pointSignature(point));
    }
  }
  return parts.join("\n");
}

/**
 * The freshest map, or the one already on screen when they say the same thing.
 *
 * Returning the previous object lets React skip the re-render: every consumer
 * compares by reference, so an unchanged poll costs a string compare and
 * nothing more.
 */
export function mergeLiveMap(
  previous: MasteryMap | null | undefined,
  incoming: MasteryMap | null | undefined,
): MasteryMap | undefined {
  if (!incoming) return previous ?? undefined;
  if (!previous) return incoming;
  return mapSignature(previous) === mapSignature(incoming) ? previous : incoming;
}

/** How often a visible outline asks the server for new scores. */
export const LIVE_MAP_POLL_MS = 15_000;
