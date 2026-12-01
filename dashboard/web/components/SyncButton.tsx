"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";

/** Asks the worker for an immediate sheet pull, then refreshes the page when it has run. */
export default function SyncButton({ last }: { last: string | null }) {
  const [busy, setBusy] = useState(false);
  const router = useRouter();
  async function go() {
    setBusy(true);
    await fetch("/api/sync", { method: "POST", body: JSON.stringify({ kind: "sheet" }) });
    const before = last;
    for (let i = 0; i < 30; i++) {
      await new Promise((r) => setTimeout(r, 3000));
      const s = await fetch("/api/sync").then((r) => r.json()).catch(() => null);
      if (s?.last?.started_at && s.last.started_at !== before && !s.pending) break;
    }
    setBusy(false);
    router.refresh();
  }
  return (
    <button className="btn" onClick={go} disabled={busy} title="Pull the Google Sheet now (runs every 2 min anyway)">
      {busy ? "Syncing…" : "⟳ Sync now"}
    </button>
  );
}
