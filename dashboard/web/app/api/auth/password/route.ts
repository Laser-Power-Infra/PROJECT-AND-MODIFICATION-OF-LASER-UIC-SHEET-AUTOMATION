import { changePassword } from "@/lib/auth";
import { handle } from "@/lib/http";

export const dynamic = "force-dynamic";

export async function POST(req: Request) {
  return handle(async () => {
    const b = (await req.json().catch(() => ({}))) as { old?: string; password?: string };
    await changePassword(String(b.old ?? ""), String(b.password ?? ""));
    return { ok: true };
  });
}
