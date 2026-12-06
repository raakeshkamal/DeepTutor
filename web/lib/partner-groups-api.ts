/** Typed client for first-class Partner Groups. */

import { apiFetch, apiUrl } from "@/lib/api";
import { browserStorage } from "@/shared/storage";
import type { PartnerInfo } from "@/lib/partners-api";
import type { StreamEvent } from "@/features/chat/model/protocol";

export interface PartnerGroupMember extends Pick<
  PartnerInfo,
  | "partner_id"
  | "name"
  | "description"
  | "emoji"
  | "color"
  | "avatar"
  | "running"
> {}

export interface PartnerGroup {
  group_id: string;
  owner_id: string;
  name: string;
  description: string;
  member_ids: string[];
  members: PartnerGroupMember[];
  discussion_mode: "panel_parallel" | string;
  shared_memory: "whiteboard" | string;
  emoji: string;
  color: string;
  created_at: string;
  updated_at: string;
  version: number;
}

async function json<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as {
      detail?: string;
    };
    throw new Error(body.detail || `Request failed: ${response.status}`);
  }
  return (await response.json()) as T;
}

export async function listPartnerGroups(): Promise<PartnerGroup[]> {
  return json(
    await apiFetch(apiUrl("/api/partner-groups"), { cache: "no-store" }),
  );
}

export async function getPartnerGroup(groupId: string): Promise<PartnerGroup> {
  return json(
    await apiFetch(
      apiUrl(`/api/partner-groups/${encodeURIComponent(groupId)}`),
      {
        cache: "no-store",
      },
    ),
  );
}

export interface PartnerGroupSession {
  session_key: string;
  title: string;
  message_count: number;
  updated_at: string;
  created_at: string;
}

export async function listPartnerGroupSessions(
  groupId: string,
): Promise<PartnerGroupSession[]> {
  return json(
    await apiFetch(
      apiUrl(`/api/partner-groups/${encodeURIComponent(groupId)}/sessions`),
      { cache: "no-store" },
    ),
  );
}
