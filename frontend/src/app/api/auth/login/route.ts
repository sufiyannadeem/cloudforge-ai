import { loginBucket } from "@/lib/login-admission";
import { boundedBody, BodyLimitError } from "@/lib/bounded-body";
import { NextRequest, NextResponse } from "next/server";
import {
  authenticateAccount,
  CSRF_COOKIE,
  safeNextPath,
  SESSION_COOKIE,
} from "@/lib/auth";
import { originMatchesRequest, secureAuthCookies } from "@/lib/csrf";
import { dashboardDestination } from "@/lib/role-access";

export const runtime = "nodejs";

export async function POST(request: NextRequest) {
  const origin = request.headers.get("origin");
  if (!originMatchesRequest(origin, request.url, request.headers.get("host"))) {
    return NextResponse.json({ error: "Invalid request origin" }, { status: 403 });
  }

  let bucket: number;
  try { bucket = loginBucket(request.headers); }
  catch { return NextResponse.json({ error: "Invalid proxy identity" }, { status: 400 }); }

  let body: unknown;
  try {
    const bytes = await boundedBody(request.body, request.headers.get("content-length"), 4096, 3000);
    body = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
  } catch (error) {
    return NextResponse.json({ error: "Invalid login request" },
      { status: error instanceof BodyLimitError ? error.status : 400 });
  }

  if (!body || typeof body !== "object") {
    return NextResponse.json({ error: "Invalid login request" }, { status: 400 });
  }
  const input = body as Record<string, unknown>;
  const username = typeof input.username === "string" ? input.username : "";
  const password = typeof input.password === "string" ? input.password : "";

  const result = await authenticateAccount(username, password, bucket);
  if (!result.ok) {
    const error = {
      401: "Invalid username or password",
      429: "Too many login attempts. Try again later.",
      503: "Authentication service unavailable",
    }[result.status];
    return NextResponse.json({ error }, { status: result.status });
  }

  const { token, session } = result;
  const secure = secureAuthCookies(origin);
  const maxAge = session.exp - Math.floor(Date.now() / 1000);
  const response = NextResponse.json({ ok: true, redirectTo: dashboardDestination(session.role, safeNextPath(typeof input.next === "string" ? input.next : null)) });
  response.cookies.set(SESSION_COOKIE, token, {
    httpOnly: true,
    secure,
    sameSite: "lax",
    path: "/",
    maxAge,
  });
  response.cookies.set(CSRF_COOKIE, session.csrf, {
    httpOnly: false,
    secure,
    sameSite: "strict",
    path: "/",
    maxAge,
  });
  response.headers.set("Cache-Control", "no-store");
  return response;
}
