import { NextResponse, type NextRequest } from "next/server";

// Optimistic check only (cookie present); pages and APIs check the session itself (lib/auth.ts).
const OPEN = ["/login", "/api/auth/login", "/api/health"];

export function proxy(req: NextRequest) {
  const p = req.nextUrl.pathname;
  if (OPEN.some((o) => p === o || p.startsWith(o + "/"))) return NextResponse.next();
  if (req.cookies.get("pmd_session")) return NextResponse.next();
  if (p.startsWith("/api/")) return NextResponse.json({ error: "Please log in" }, { status: 401 });
  const u = new URL("/login", req.url);
  if (p !== "/") u.searchParams.set("next", p + req.nextUrl.search);
  return NextResponse.redirect(u);
}

export const config = { matcher: ["/((?!_next/|favicon.ico).*)"] };
