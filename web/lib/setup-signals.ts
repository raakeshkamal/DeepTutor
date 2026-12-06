import type { StreamEvent } from "@/features/chat/model/protocol";
import { toolResultMetadata } from "@/lib/tool-event";

/**
 * Reading the setup capability's signals off a turn's event stream.
 *
 * Kept as pure functions, apart from the components that render them, for the
 * same reason `lib/ask-user-state.ts` is: the interesting logic is which events
 * count and how they are deduplicated, and that deserves tests that do not need
 * a DOM.
 *
 * Mirrors the metadata written by `deeptutor/capabilities/setup/tools.py`.
 */

/** Hand-off card shown when a step needs a credential the assistant must not touch. */
export interface SetupCredentialData {
  service: string;
  label: string;
  settingsPath: string;
  reason: string;
}

function toolMetadataOf(event: StreamEvent): Record<string, unknown> | null {
  if (event.type !== "tool_result") return null;
  return toolResultMetadata(event.metadata);
}

/**
 * The most recent credential hand-off in this message, if any.
 *
 * `settingsPath` is required to be an in-app settings route: it is rendered as
 * a navigation target, and constraining it here means a malformed or hostile
 * value cannot turn the card into an open redirect.
 */
export function extractSetupCredential(
  events: StreamEvent[] | undefined,
): SetupCredentialData | null {
  if (!events || events.length === 0) return null;
  let latest: SetupCredentialData | null = null;
  for (const event of events) {
    const toolMetadata = toolMetadataOf(event);
    if (!toolMetadata) continue;
    const raw = toolMetadata.setup_credential;
    if (!raw || typeof raw !== "object") continue;
    const payload = raw as Record<string, unknown>;
    const settingsPath = String(payload.settings_path ?? "").trim();
    if (!settingsPath.startsWith("/settings")) continue;
    latest = {
      service: String(payload.service ?? ""),
      label: String(payload.label ?? ""),
      settingsPath,
      reason: String(payload.reason ?? ""),
    };
  }
  return latest;
}
