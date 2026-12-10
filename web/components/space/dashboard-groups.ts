/**
 * The /space hub's sections: what each resource is called, where it lives,
 * its icon and live count. Shared by the hub, the sidebar shelf, the ⌘K
 * palette and the page bar, so it carries no component code.
 *
 * Mastery-only (LEAR-144): every surface these groups pointed at was
 * deleted with its route (/space, /notebooks, /knowledge-bases, /agents,
 * /memory, ...), and each rendered row was a 404. Both shelves are empty
 * now and render no rows. The shape stays so consumers keep one code
 * path; restore items here when a surface returns.
 */
import type { LucideIcon } from "lucide-react";

export type Lang = { en: string };

export type DashKey =
  | "agents"
  | "knowledge"
  | "memory"
  | "chat_history"
  | "notebooks"
  | "journal"
  | "question_bank"
  | "personas"
  | "skills"
  | "mcp"
  | "cli_apps"
  | "whisper";

export interface DashboardItem {
  key: DashKey;
  href: string;
  icon: LucideIcon;
  title: Lang;
  blurb: Lang;
  /**
   * Unit shown after the live count, e.g. "168 conversations". Omitted
   * together with ``load`` for a tile that has nothing to count.
   */
  unit?: Lang;
  /** Icon-tile accent — full class strings so Tailwind keeps them. */
  tile: string;
  /**
   * Live count for the tile. Optional: a surface with no countable rows (an
   * ephemeral room, say) renders as title + blurb instead of showing a
   * permanently-loading number.
   */
  load?: () => Promise<number>;
  /** GitHub handle of the contributor this surface came from. */
  credit?: string;
  /**
   * Turn capability this surface needs, when it is not served by this
   * repository. The tile is withheld unless the backend registry actually
   * holds the name, so a stock install never offers a room whose capability
   * was never installed (#963).
   */
  requiresCapability?: string;
}

export interface DashboardGroup {
  label: Lang;
  items: DashboardItem[];
}

/** Empty while no live resource surface exists (LEAR-144). */
export const DASHBOARD_GROUPS: DashboardGroup[] = [
  {
    label: { en: "Conversations & Materials" },
    items: [],
  },
  {
    label: { en: "More Projects" },
    items: [],
  },
];

/**
 * Account-level: the agents, presets, playbooks, connectors and memory that
 * travel with the learner into every workspace. The sidebar gives these their
 * own shelf, apart from the workspace's materials above.
 */
export const PERSONALIZATION_GROUPS: DashboardGroup[] = [
  {
    label: { en: "Personalization" },
    items: [],
  },
];

/**
 * The groups to render, given what the backend can actually serve.
 *
 * `isAvailable` is null while the probe is in flight: gated tiles stay hidden
 * until then, so a surface whose capability was never installed does not flash
 * into view and out again — an ungated tile is never affected. A group left
 * with no tiles is dropped along with its heading, or "More Projects" would
 * render as a title over nothing (#963).
 */
export function visibleGroups(
  groups: DashboardGroup[],
  isAvailable: ((name: string) => boolean) | null,
): DashboardGroup[] {
  return groups
    .map((group) => ({
      ...group,
      items: group.items.filter(
        (item) =>
          !item.requiresCapability ||
          (isAvailable?.(item.requiresCapability) ?? false),
      ),
    }))
    .filter((group) => group.items.length > 0);
}
