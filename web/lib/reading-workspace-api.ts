import { activeWorkspaceId, scopedUrl } from "@/lib/workspace-scope";
import type { LearningOrigin } from "@/lib/learning-library";
import { apiFetch, apiUrl } from "@/lib/api";

const BASE = "/api/reading";

export type ReadingSourceKind =
  | "file"
  | "web"
  | "video"
  | "youtube"
  | "bilibili"
  | "audio";
export type ReadingIngestionStatus =
  | "queued"
  | "processing"
  | "ready"
  | "failed";

export interface ReadingLibraryMaterial extends LearningOrigin {
  material_id: string;
  content_id: string;
  filename: string;
  title: string;
  source_kind: ReadingSourceKind;
  source_url: string;
  mime: string;
  render_mode: "text" | "pdf" | "epub" | "video" | "audio";
  cover_url: string;
  duration_seconds: number;
  status: ReadingIngestionStatus;
  progress: number;
  error_code: string;
  error_detail: string;
  created_at: number;
  updated_at: number;
  last_opened_at: number;
  /** Stored source size; 0 until the material is ready. */
  size_bytes?: number;
  /** Extracted units — pages for a PDF, sections for a web page. */
  unit_count?: number;
  /** Every collection holding this material; empty means unassigned. */
  collections?: ReadingMaterialCollection[];
  /** Server-owned reading-quiz reward total for this material. */
  quiz_stars?: number;
}

export interface ReadingMaterialCollection {
  workspace_id: string;
  title: string;
}

export interface ReadingWorkspaceTab {
  material: ReadingLibraryMaterial;
  tab_order: number;
  pinned: boolean;
  opened: boolean;
  added_at: number;
}

export interface ReadingWorkspace extends LearningOrigin {
  workspace_id: string;
  title: string;
  description: string;
  /** Folder tint: a palette key, or "" for the neutral default. */
  color?: string;
  active_material_id: string | null;
  created_at: number;
  updated_at: number;
  tabs: ReadingWorkspaceTab[];
}

async function unwrap<T>(response: Response): Promise<T> {
  if (response.ok) return (await response.json()) as T;
  let message = `Request failed: ${response.status}`;
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") message = body.detail;
  } catch {
    // Keep the HTTP status for proxy/non-JSON responses.
  }
  throw new Error(message);
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  return unwrap(
    await apiFetch(apiUrl(`${BASE}${path}`), {
      cache: "no-store",
      ...init,
      headers: init?.body
        ? { "Content-Type": "application/json", ...init.headers }
        : init?.headers,
    }),
  );
}

/**
 * Content id the server would derive for these bytes — sha256 truncated to 16
 * hex chars, matching `deeptutor.reading.store.content_hash`. Hashing happens
 * before the upload so a duplicate is caught while the user can still choose,
 * which means reading the whole file into memory: past the ceiling we fall back
 * to name-only matching rather than freezing the tab on a 500 MB lecture.
 */
const CONTENT_HASH_CEILING = 96 * 1024 * 1024;

/**
 * One question the learner could ask about what they are reading right now.
 *
 * Written by the task model against the open material, the passage in view
 * and the last exchange — a prompt for *their* next question, never an
 * answer. Returns "" whenever there is nothing worth offering (cold model,
 * timeout, a sentence that came back looking like an answer), and the
 * composer then keeps the static placeholder it has always had.
 */

/** Just enough to name a collection. See ``fetchReadingCollectionIndex``. */
export interface ReadingCollectionLabel {
  workspace_id: string;
  title: string;
}

/**
 * The id → title map, without each collection's tab list.
 *
 * The sidebar files reading conversations under their collection and reloads
 * on every stream end, so it wants the labels and nothing else; the full
 * listing ships every material, cover and unit count to render a heading.
 */
export async function fetchReadingCollectionIndex(
  init?: RequestInit,
): Promise<ReadingCollectionLabel[]> {
  try {
    const result = await json<{ collections?: ReadingCollectionLabel[] }>(
      "/workspaces/index",
      init,
    );
    return Array.isArray(result.collections) ? result.collections : [];
  } catch {
    // A sidebar that cannot name a collection still lists its conversations.
    return [];
  }
}
