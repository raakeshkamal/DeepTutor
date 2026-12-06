import { apiFetch, apiUrl } from "@/lib/api";

// ── Immersive reading (materials under data/user/workspace/reading) ──
//
// A *material* is a document the user reads in the reader pane. It is cut once
// into **units** and addressed by **locator** — a 1-indexed unit number that
// means page / chapter / slide / section depending on the source format. The
// unit word is carried on the material so the UI can say "page 12" or
// "chapter 3" without ever branching on the file type itself.

export type UnitKind = "page" | "chapter" | "slide" | "section" | "segment";
export type AnnotationKind = "highlight" | "underline" | "note" | "citation";
export type RenderMode = "text" | "pdf" | "epub" | "video" | "audio";
export type ContentFormat = "plain_text" | "web_markdown";

export interface MaterialInfo {
  material_id: string;
  filename: string;
  unit: UnitKind;
  unit_count: number;
  mime: string;
  title: string;
  byte_size: number;
  char_count: number;
  created_at: number;
  /** True when the original bytes can be rendered faithfully (PDF today). */
  has_raw_view: boolean;
  render_mode: RenderMode;
  extractor: string;
  content_format?: ContentFormat;
  source_type?: string;
  source_url?: string;
  revision?: number;
  annotation_count: number;
}

export interface OutlineRow {
  locator: number;
  title: string;
  level: number;
  synthesised: boolean;
  source_href?: string;
  source_anchor?: string;
}

export interface MaterialDetail extends MaterialInfo {
  outline: OutlineRow[];
  outline_text: string;
  unit_refs: UnitReference[];
}

export interface UnitReference {
  locator: number;
  source_href: string;
  title: string;
}

/**
 * A rectangle normalised to its unit box: 0..1, origin top-left, y downwards.
 *
 * Normalised because the reader re-renders at whatever zoom and width the pane
 * happens to have; storing pixels would pin a highlight to one viewport. The
 * same space is what the PDF export expects, so no second transform is needed
 * on the way out.
 */
export type NormalisedRect = [number, number, number, number];

export type ReadingTextSelector =
  | {
      type: "TextQuoteSelector";
      exact: string;
      prefix?: string;
      suffix?: string;
    }
  | {
      type: "TextPositionSelector";
      start: number;
      end: number;
    };

export interface AnnotationItem {
  annotation_id: string;
  locator: number;
  material_revision?: number;
  kind: AnnotationKind;
  color: string;
  quote: string;
  note: string;
  rects: NormalisedRect[];
  source_anchor: string;
  selectors?: ReadingTextSelector[];
  /**
   * Selector validity against the current content revision. Backend revision
   * migration marks rows "unresolved" or "ambiguous" when the stored quote
   * no longer identifies exactly one passage in the new text.
   */
  resolution?: "resolved" | "unresolved" | "ambiguous";
  /** "user" or "assistant" — the model can annotate too. */
  author: string;
  created_at: number;
  updated_at: number;
}

export interface AnnotationDraft {
  annotation_id?: string;
  locator: number;
  kind?: AnnotationKind;
  color?: string;
  quote?: string;
  note?: string;
  rects?: NormalisedRect[];
  source_anchor?: string;
  selectors?: ReadingTextSelector[];
}

const BASE = "/api/reading";

/** Surface the server's own message — it explains what the user can do next. */
async function unwrap<T>(response: Response): Promise<T> {
  if (response.ok) return (await response.json()) as T;
  let detail = `Request failed: ${response.status}`;
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body?.detail === "string" && body.detail) detail = body.detail;
    else if (
      typeof body?.detail === "object" &&
      body.detail !== null &&
      "message" in body.detail
    ) {
      detail = String((body.detail as { message: unknown }).message);
    }
  } catch {
    // Non-JSON error body (a proxy page, say) — keep the status line.
  }
  throw new Error(detail);
}

export async function getMaterial(materialId: string): Promise<MaterialDetail> {
  return unwrap(
    await apiFetch(apiUrl(`${BASE}/materials/${materialId}`), {
      cache: "no-store",
    }),
  );
}

export async function listAnnotations(
  materialId: string,
): Promise<AnnotationItem[]> {
  return unwrap(
    await apiFetch(apiUrl(`${BASE}/materials/${materialId}/annotations`), {
      cache: "no-store",
    }),
  );
}

export async function saveAnnotation(
  materialId: string,
  draft: AnnotationDraft,
): Promise<AnnotationItem> {
  return unwrap(
    await apiFetch(apiUrl(`${BASE}/materials/${materialId}/annotations`), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(draft),
    }),
  );
}

export async function deleteAnnotation(
  materialId: string,
  annotationId: string,
): Promise<void> {
  await unwrap(
    await apiFetch(
      apiUrl(`${BASE}/materials/${materialId}/annotations/${annotationId}`),
      { method: "DELETE" },
    ),
  );
}
