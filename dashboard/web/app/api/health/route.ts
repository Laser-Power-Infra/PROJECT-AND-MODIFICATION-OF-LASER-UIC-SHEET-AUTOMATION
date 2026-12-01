import { NextResponse } from "next/server";
import { lastSheetSync } from "@/lib/repo/sync";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    const last = await lastSheetSync();
    const age = last ? (Date.now() - new Date(last.started_at).getTime()) / 60000 : null;
    const ok = !!last && last.ok === true && age !== null && age < 30;
    return NextResponse.json({ ok, lastSync: last?.started_at ?? null, lastSyncOk: last?.ok ?? null }, { status: ok ? 200 : 503 });
  } catch {
    return NextResponse.json({ ok: false, error: "db" }, { status: 503 });
  }
}
