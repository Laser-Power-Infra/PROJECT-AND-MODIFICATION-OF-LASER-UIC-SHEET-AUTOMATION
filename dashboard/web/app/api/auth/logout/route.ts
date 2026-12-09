import { logout } from "@/lib/auth";
import { handle } from "@/lib/http";

export const dynamic = "force-dynamic";

export async function POST() {
  return handle(async () => { await logout(); return { ok: true }; });
}
