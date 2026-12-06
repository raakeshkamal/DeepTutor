import {
  MCP_ADMIN_BASE_PATH,
  MCP_ALL_TRANSPORTS,
  MCP_REMOTE_TRANSPORTS,
  MCP_SPACE_BASE_PATH,
  deleteSpaceMcpServer,
  getMcpSettings,
  getSpaceMcpState,
  putSpaceMcpServer,
  testMcpServer,
  testSpaceMcpServer,
  updateMcpSettings,
  type McpServerConfig,
  type McpStoreState,
  type McpTestResult,
  type McpTransport,
} from "@/lib/mcp-api";

/**
 * Everything that differs between the places MCP servers can be managed: the
 * deployment-global admin registry and the per-user one.
 *
 * The components take this object instead of an `isAdmin` flag so the two
 * surfaces differ in one declaration rather than in conditionals sprinkled
 * through the JSX — and so a new surface is a new constant, not a new branch.
 */
export interface McpSurface {
  /** API base path the request helpers below hang their routes off. */
  basePath: string;
  /** Transports offered by the form's picker, in menu order. */
  transports: readonly McpTransport[];
  /**
   * How a write is addressed. `"registry"` PUTs the whole map at `basePath`;
   * `"per-server"` writes one server at a time under `basePath/servers/{name}`.
   * The two APIs are genuinely different shapes, so the read/write helpers in
   * this module dispatch on it and the callers stay shape-agnostic.
   */
  writes: McpWriteStyle;
}

export type McpWriteStyle = "registry" | "per-server";

/**
 * A single account's own servers. Remote transports only, permanently: stdio is
 * a command executed on the host as the application user, and no per-user flag
 * makes that safe to hand out.
 */
export const SPACE_MCP_SURFACE: McpSurface = {
  basePath: MCP_SPACE_BASE_PATH,
  transports: MCP_REMOTE_TRANSPORTS,
  writes: "per-server",
};

export async function loadMcpSurface(
  surface: McpSurface,
): Promise<McpStoreState> {
  if (surface.writes === "per-server") {
    return getSpaceMcpState(surface.basePath);
  }
  return { ...(await getMcpSettings(surface.basePath)), user: null };
}

/**
 * Whether a stored config and an edited one are the same write.
 *
 * Both sides are built by this module's own normalizer / form builder, so key
 * order is stable and a structural compare is enough. It errs towards
 * "changed": a reordered header map costs one idempotent PUT, while a missed
 * change would silently drop the edit.
 */
function isSameServer(
  previous: McpServerConfig | undefined,
  next: McpServerConfig,
): boolean {
  return (
    previous !== undefined && JSON.stringify(previous) === JSON.stringify(next)
  );
}
