import { handle, userOf } from "@/lib/http";
import { lastSheetSync, pendingSyncRequest, requestSync } from "@/lib/repo/sync";

export const dynamic = "force-dynamic";

export async function GET() {
  return handle(async () => ({ last: await lastSheetSync(), pending: (await pendingSyncRequest())?.n ?? 0 }));
}

// POST {kind: 'sheet'|'erp'} -> the worker picks it up within ~10 s
export async function POST(req: Request) {
  return handle(async () => {
    const b = (await req.json().catch(() => ({}))) as { kind?: string };
    await requestSync(b.kind === "erp" ? "erp" : "sheet", await userOf(req, ["admin", "approver", "md"]));
    return { ok: true };
  });
}
