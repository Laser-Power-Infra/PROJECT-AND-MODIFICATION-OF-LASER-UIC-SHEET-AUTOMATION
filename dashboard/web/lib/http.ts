import { NextResponse } from "next/server";
import { HttpError } from "@/lib/repo/rows";

/** Who is editing: Cloudflare Access puts the signed-in email in this header; local runs fall back to 'dashboard'. */
export function userOf(req: Request): string {
  return (
    req.headers.get("cf-access-authenticated-user-email") ||
    req.headers.get("x-forwarded-user") ||
    "dashboard"
  ).slice(0, 200);
}

export function handle(fn: () => Promise<unknown>) {
  return fn()
    .then((data) => NextResponse.json(data))
    .catch((e: unknown) => {
      if (e instanceof HttpError) return NextResponse.json({ error: e.message }, { status: e.status });
      console.error(e);
      return NextResponse.json({ error: "Server error" }, { status: 500 });
    });
}
