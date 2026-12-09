import { login } from "@/lib/auth";
import { handle } from "@/lib/http";

export const dynamic = "force-dynamic";

export async function POST(req: Request) {
  return handle(async () => {
    const b = (await req.json().catch(() => ({}))) as { username?: string; password?: string };
    const u = await login(String(b.username ?? ""), String(b.password ?? ""));
    return { ok: true, must_change: u.must_change, name: u.name };
  });
}
