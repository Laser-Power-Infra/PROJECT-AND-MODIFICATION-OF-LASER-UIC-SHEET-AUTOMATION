import { pageUser } from "@/lib/auth";
import Link from "next/link";
import SyncButton from "@/components/SyncButton";
import { Card, PageHeader } from "@/components/ui";
import { when } from "@/lib/format";
import { lastSheetSync, recentEdits, syncRuns } from "@/lib/repo/sync";

export const dynamic = "force-dynamic";

export default async function SyncPage() {
  await pageUser();
  const [runs, edits, last] = await Promise.all([syncRuns(60), recentEdits(150), lastSheetSync()]);
  return (
    <div className="space-y-4">
      <PageHeader
        title="Sync & edit log"
        sub="Worker pulls the Google Sheet every 2 min (read-only) and rebuilds the equipment merge; ERP machine feed every 6 h."
        right={<SyncButton last={last?.started_at ?? null} />}
      />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card title="Dashboard edits" right="latest 150">
          <div className="max-h-[70vh] overflow-auto">
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 bg-[var(--panel)] text-left text-[11px] muted">
                <tr><th className="py-1">When</th><th>Who</th><th>Tab / row</th><th>Change</th></tr>
              </thead>
              <tbody>
                {edits.map((e) => (
                  <tr key={e.id} className="border-t line align-top">
                    <td className="py-1 pr-2 whitespace-nowrap">{when(e.edited_at)}</td>
                    <td className="pr-2">{e.edited_by}</td>
                    <td className="pr-2"><Link className="accent" href={`/tabs/${e.tab_slug}`}>{e.tab_title}</Link> <span className="muted">{e.row_no ?? e.row_key}</span></td>
                    <td>
                      {e.action === "edit" || e.action === "revert" ? (
                        <><b>{e.column_key}</b>: <span className="muted line-through">{e.old_value || "(blank)"}</span> → {e.new_value || "(blank)"}{e.action === "revert" ? " (revert)" : ""}</>
                      ) : (
                        e.action.replace("_", " ")
                      )}
                    </td>
                  </tr>
                ))}
                {!edits.length ? <tr><td className="py-3 muted" colSpan={4}>No edits yet</td></tr> : null}
              </tbody>
            </table>
          </div>
        </Card>
        <Card title="Sync runs" right="latest 60">
          <div className="max-h-[70vh] overflow-auto">
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 bg-[var(--panel)] text-left text-[11px] muted">
                <tr><th className="py-1">Started</th><th>Kind</th><th>Trigger</th><th>Result</th></tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id} className="border-t line align-top">
                    <td className="py-1 pr-2 whitespace-nowrap">{when(r.started_at)}</td>
                    <td className="pr-2">{r.kind}</td>
                    <td className="pr-2">{r.trigger}</td>
                    <td style={{ color: r.ok === false ? "var(--bad)" : undefined }}>{r.ok == null ? "running…" : r.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  );
}
