import { requireUser } from "@/lib/auth";
import { handle } from "@/lib/http";
import { HttpError } from "@/lib/repo/rows";
import { jobItems, jobTrace } from "@/lib/repo/trace";

export const dynamic = "force-dynamic";

// GET -> {steps, items}: the job from request to close, and its items with price / stock history
export async function GET(_req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return handle(async () => {
    await requireUser();
    const n = Number(id);
    if (!Number.isInteger(n) || n <= 0) throw new HttpError(400, "Bad job id");
    const [steps, items] = await Promise.all([jobTrace(n), jobItems(n)]);
    return { steps, items };
  });
}
