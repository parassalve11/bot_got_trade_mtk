import { NextRequest, NextResponse } from "next/server";
import { backendFetch, SESSION_COOKIE } from "@/lib/backend";

export async function POST(request: NextRequest) {
  let body: { login?: unknown; password?: unknown; server?: unknown; viewer?: unknown };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "invalid_request" }, { status: 400 });
  }
  const viewer = body.viewer === true;
  const login = Number(body.login);
  if (typeof body.password !== "string" ||
      (!viewer && (!Number.isInteger(login) || login <= 0 || typeof body.server !== "string"))) {
    return NextResponse.json({ detail: "invalid_request" }, { status: 400 });
  }
  // The password is forwarded to the bot once and never stored by the dashboard.
  // Copy/paste often adds spaces around the password; MT5 passwords never start or end with one.
  const res = await backendFetch("/login", {
    method: "POST",
    body: viewer
      ? { password: body.password.trim() }
      : { login, password: body.password.trim(), server: String(body.server).trim() },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    return NextResponse.json({ detail: data.detail ?? "login_failed" }, { status: res.status });
  }
  const response = NextResponse.json({ role: data.role });
  response.cookies.set(SESSION_COOKIE, data.token, {
    httpOnly: true,
    // Secure cookies are dropped by browsers on plain-http pages other than localhost (e.g. a VPS
    // at http://<ip>:72), so follow the protocol the browser actually used.
    secure: (request.headers.get("x-forwarded-proto") ?? request.nextUrl.protocol.replace(":", "")) === "https",
    sameSite: "strict",
    path: "/",
    maxAge: Math.max(60, Math.floor(data.expires_at - Date.now() / 1000)),
  });
  // Not a secret: only tells the pages to hide action buttons (the bot enforces the role itself).
  response.cookies.set("bfx_role", data.role === "viewer" ? "viewer" : "admin", {
    httpOnly: false,
    secure: (request.headers.get("x-forwarded-proto") ?? request.nextUrl.protocol.replace(":", "")) === "https",
    sameSite: "strict",
    path: "/",
    maxAge: Math.max(60, Math.floor(data.expires_at - Date.now() / 1000)),
  });
  return response;
}
