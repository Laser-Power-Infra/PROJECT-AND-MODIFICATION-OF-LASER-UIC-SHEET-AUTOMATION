import { requireUser } from "@/lib/auth";
import { handle } from "@/lib/http";
import { linkItem, searchItems } from "@/lib/repo/trace";

export const dynamic = "force-dynamic";

// GET ?q= -> ERP items by name / code
export async function GET(req: Request) {
  return handle(async () => { await requireUser(["admin"]); return searchItems(new URL(req.url).searchParams.get("q") ?? ""); });
}

// POST {norm, code | null} -> admin confirms which ERP item a name is
export async function POST(req: Request) {
  return handle(async () => {
    const me = await requireUser(["admin"]);
    const b = (await req.json().catch(() => ({}))) as { norm?: string; code?: string | null };
    return linkItem(String(b.norm ?? ""), b.code ? String(b.code).toUpperCase().trim() : null, me.name);
  });
}
