import { NextRequest, NextResponse } from "next/server";
import { resolveBackendApiBase } from "./lib/backend-runtime-config";
import { prepareBackendForwardHeaders } from "./lib/backend-forward";
import { isBackendPath, isRetiredPagePath, isWebSocketPath } from "./lib/proxy-policy";

// Backend base URL for the /api/* and /ws/* rewrites. The launcher exports
// DEEPTUTOR_API_BASE_URL from data/user/settings/system.json (preferring
// next_public_api_base, then next_public_api_base_external, then
// http://127.0.0.1:${BACKEND_PORT}). This last-resort default applies only
// when nothing exported the variable at all.
//
// The loopback is spelled as the IPv4 literal, not localhost: on a dual-stack
// host that name resolves to ::1 first, while uvicorn binds 0.0.0.0 (IPv4
// only), so every rewrite would fail to connect.
const API_BASE_URL = resolveBackendApiBase();

export function proxy(req: NextRequest): NextResponse {
  const { pathname, search } = req.nextUrl;

  if (isRetiredPagePath(pathname)) {
    return new NextResponse(null, { status: 404 });
  }

  // Bridge the origin gap: forward backend-relative paths to the API server.
  if (isBackendPath(pathname)) {
    return NextResponse.rewrite(new URL(pathname + search, API_BASE_URL), {
      request: {
        headers: prepareBackendForwardHeaders(req.headers, {
          allowWebSocketUpgrade:
            req.method === "GET" && isWebSocketPath(pathname),
        }),
      },
    });
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    "/((?!_next/static|_next/image|favicon.ico|api/knowledge-bases(?:$|/[^/]+/upload(?:/|$))).*)",
  ],
};
