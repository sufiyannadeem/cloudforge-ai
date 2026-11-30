import { browserSecurityHeaders } from "@/lib/security-headers";
import { NextRequest, NextResponse } from "next/server";
import { publicOrigin } from "@/lib/csrf";
import { pageDecision } from "@/lib/role-access";
import { SESSION_COOKIE, verifySessionToken } from "@/lib/auth";

export async function proxy(request: NextRequest) {
  const nonce = Buffer.from(crypto.getRandomValues(new Uint8Array(32))).toString("base64");
  const headers = browserSecurityHeaders(nonce, process.env.NODE_ENV === "production");
  const requestHeaders = new Headers(request.headers);
  // Override supplied CSP/nonces; Next uses this request CSP for hydration scripts.
  requestHeaders.set("Content-Security-Policy", headers["Content-Security-Policy"]);
  requestHeaders.set("x-nonce", nonce);
  const response = await authorizedResponse(request, requestHeaders);
  for (const [key, value] of Object.entries(headers)) response.headers.set(key, value);
  return response;
}

async function authorizedResponse(request: NextRequest, requestHeaders: Headers) {
  const pathname = request.nextUrl.pathname;
  if (
    pathname === "/login" ||
    pathname.startsWith("/api/auth/") ||
    pathname.startsWith("/api/proxy/") ||
    pathname.startsWith("/_next/") ||
    pathname === "/favicon.ico"
  ) {
    return NextResponse.next({ request: { headers: requestHeaders } });
  }

  const session = await verifySessionToken(request.cookies.get(SESSION_COOKIE)?.value);
  if (pathname.startsWith("/api/")) {
    if (!session) {
      return NextResponse.json({ error: { message: "Authentication required" } },
        { status: 401, headers: { "Cache-Control": "no-store" } });
    }
    if (session.role === "developer" && pathname === "/api/health-check") {
      return NextResponse.json({ error: { message: "Operator permission required" } }, { status: 403 });
    }
    return NextResponse.next({ request: { headers: requestHeaders } });
  }

  const decision = pageDecision(session?.role ?? null, pathname);
  if (decision === "allow") return NextResponse.next({ request: { headers: requestHeaders } });
  if (decision === "deny") {
    return NextResponse.rewrite(new URL("/access-denied", request.url), {
      status: 403, headers: { "Cache-Control": "no-store" }, request: { headers: requestHeaders },
    });
  }

  const loginUrl = new URL("/login", publicOrigin(request.url));
  loginUrl.searchParams.set("next", `${pathname}${request.nextUrl.search}`);
  return NextResponse.redirect(loginUrl);
}

export const config = {
  matcher: ["/((?!api/auth/|api/proxy/|_next/static|_next/image|favicon.ico).*)"],
};
