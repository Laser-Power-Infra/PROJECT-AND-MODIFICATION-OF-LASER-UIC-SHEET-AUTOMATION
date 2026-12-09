import { NextResponse } from "next/server";
import { requireUser, type Role } from "@/lib/auth";
import { HttpError } from "@/lib/repo/rows";

/** Who is editing: the signed-in dashboard user (its name, e.g. "Shambhu da"). Throws 401/403 when not allowed. */
export async function userOf(_req: Request, roles: Role[] = ["admin", "approver", "md"]): Promise<string> {
  return (await requireUser(roles)).name;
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
