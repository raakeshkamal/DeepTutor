/** Typed client for the /api/partners backend. */

import { apiFetch, apiUrl } from "@/lib/api";
import type { LLMSelection } from "@/features/chat/model/protocol";
import type { ChatWorkspaceRegistration } from "@/lib/workspaces-api";

export interface PartnerInfo {
  partner_id: string;
  name: string;
  description: string;
  /** Account that created the partner; empty for admin-managed ones. */
  owner_id?: string;
  workspace_id?: string;
  /**
   * Whether the signed-in user may configure this partner (its owner, or an
   * admin). False for a partner merely assigned to them, whose response is
   * reduced to identity fields — so read this rather than re-deriving it.
   */
  can_manage?: boolean;
  /** List endpoints: channel name keys only. Detail: full (masked) dict. */
  channels: string[] | Record<string, unknown>;
  llm_selection?: LLMSelection | null;
  backup_llm_selection?: LLMSelection | null;
  model?: string | null;
  language?: string;
  emoji?: string;
  color?: string;
  avatar?: string;
  soul_origin?: { type?: string; id?: string };
  enabled_tools?: string[] | null;
  builtin_tools?: string[] | null;
  mcp_tools?: string[] | null;
  running: boolean;
  started_at: string | null;
  last_reload_error?: string | null;
  provisioning?: ProvisioningReport;
  start_error?: string;
}

export interface ProvisioningReport {
  copied: Record<string, string[]>;
  errors: { type: string; name: string; error: string }[];
}

export interface PartnerSessionInfo {
  session_key: string;
  /** Opening user message, trimmed — the conversation's human label. */
  title?: string;
  message_count: number;
  updated_at: string;
  last_message: string;
  archived?: boolean;
  /** The platform conversation this session belongs to, when the channel said. */
  chat_id?: string;
  /** "group" or "direct"; absent when the channel does not distinguish them. */
  scope?: string;
}

export interface ConfirmPartnerDraftPayload {
  name?: string;
  description?: string;
  soul?: string;
  language?: string;
  emoji?: string;
  color?: string;
  start?: boolean;
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as {
      detail?: string | { message?: string };
    };
    const detail = body.detail;
    const msg =
      typeof detail === "string"
        ? detail
        : (detail?.message ?? `Request failed: ${res.status}`);
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export async function listPartners(): Promise<PartnerInfo[]> {
  return json(await apiFetch(apiUrl("/api/partners"), { cache: "no-store" }));
}

export async function getPartner(
  partnerId: string,
  options?: { includeSecrets?: boolean },
): Promise<PartnerInfo> {
  const query = options?.includeSecrets ? "?include_secrets=true" : "";
  return json(
    await apiFetch(
      apiUrl(`/api/partners/${encodeURIComponent(partnerId)}${query}`),
    ),
  );
}

export async function confirmPartnerDraft(
  draftId: string,
  payload: ConfirmPartnerDraftPayload,
): Promise<PartnerInfo> {
  return json(
    await apiFetch(
      apiUrl(`/api/partners/drafts/${encodeURIComponent(draftId)}/confirm`),
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    ),
  );
}

export async function getPartnerSessions(
  partnerId: string,
): Promise<PartnerSessionInfo[]> {
  return json(
    await apiFetch(
      apiUrl(`/api/partners/${encodeURIComponent(partnerId)}/sessions`),
      { cache: "no-store" },
    ),
  );
}

async function postSessionAction(
  partnerId: string,
  action: "archive" | "resume" | "delete",
  sessionKey: string,
): Promise<{ active_session_key: string | null }> {
  return json(
    await apiFetch(
      apiUrl(
        `/api/partners/${encodeURIComponent(partnerId)}/sessions/${action}`,
      ),
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_key: sessionKey }),
      },
    ),
  );
}
