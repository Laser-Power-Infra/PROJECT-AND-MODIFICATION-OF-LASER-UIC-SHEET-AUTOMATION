import { requireUser } from "@/lib/auth";
import { handle } from "@/lib/http";
import { ACTIONS, doAction, jobHistory, type Action } from "@/lib/repo/board";
import { HttpError } from "@/lib/repo/rows";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ id: string }> };

function rowId(id: string) {
  const n = Number(id);
  if (!Number.isInteger(n) || n <= 0) throw new HttpError(400, "Bad job id");
  return n;
}

// GET  -> action / note history of the job
export async function GET(_req: Request, { params }: Ctx) {
  const { id } = await params;
  return handle(async () => { await requireUser(); return jobHistory(rowId(id)); });
}

// POST {action: APPROVED | NOT_APPROVED | TO_MD | RESET | NOTE, note}
export async function POST(req: Request, { params }: Ctx) {
  const { id } = await params;
  return handle(async () => {
    const b = (await req.json().catch(() => ({}))) as { action?: string; note?: string };
    if (!ACTIONS.includes(b.action as Action)) throw new HttpError(400, "Unknown action");
    return doAction(rowId(id), b.action as Action, String(b.note ?? ""), await requireUser(["admin", "approver", "md"]));
  });
}
