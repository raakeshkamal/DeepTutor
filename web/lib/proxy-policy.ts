// Pure request-routing policy for the Next.js middleware (web/proxy.ts).

const RETIRED_PAGE_PATHS = new Set<string>();

/** Exact retired pages that would otherwise collide with a dynamic route. */
export function isRetiredPagePath(pathname: string): boolean {
  return RETIRED_PAGE_PATHS.has(pathname);
}

// Paths whose responses come from the backend, not the Next app. The middleware
// rewrites these to DEEPTUTOR_API_BASE_URL so the browser can use frontend-
// relative URLs and let the rewrite bridge the origin gap.
export function isBackendPath(pathname: string): boolean {
  return (
    pathname.startsWith("/api/") ||
    isWebSocketPath(pathname) ||
    pathname.startsWith("/files/")
  );
}

export function isWebSocketPath(pathname: string): boolean {
  return pathname === "/ws" || pathname.startsWith("/ws/");
}
