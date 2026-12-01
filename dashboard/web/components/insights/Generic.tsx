import { Bars, Card, Kpi } from "@/components/ui";
import { ago, inr } from "@/lib/format";
import { columnDistribution, tabStats } from "@/lib/repo/tabs";
import type { Tab } from "@/lib/types";

/** Auto dashboard for any tab: counts + charts of the low-cardinality columns (status, type, location...). */
export default async function Generic({ tab }: { tab: Tab }) {
  const [s, dist] = await Promise.all([tabStats(tab.id), columnDistribution(tab.id)]);
  const textCols = new Set(tab.columns.filter((c) => c.type === "text").map((c) => c.key));
  const by = new Map<string, { label: string; n: number }[]>();
  for (const d of dist) {
    if (!textCols.has(d.key)) continue;
    if (!by.has(d.key)) by.set(d.key, []);
    by.get(d.key)!.push({ label: d.value, n: d.n });
  }
  const charts = [...by.entries()]
    .map(([key, vals]) => ({ key, vals: vals.sort((a, b) => b.n - a.n), filled: vals.reduce((a, v) => a + v.n, 0) }))
    .filter((c) => c.vals.length >= 2 && c.vals.length <= 15 && c.filled >= Math.max(3, s.rows * 0.3))
    .sort((a, b) => b.filled - a.filled)
    .slice(0, 6);

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Kpi label="Rows" value={inr(s.rows)} hint={`synced ${ago(tab.last_synced_at)}`} />
        <Kpi label="Columns" value={inr(tab.columns.length)} />
        <Kpi label="Rows edited here" value={inr(s.edited_rows)} hint={`${inr(s.edits_7d)} edits in 7 days`} />
        <Kpi label="Rows added here" value={inr(s.added_rows)} />
        <Kpi label="Gone from sheet" value={inr(s.gone_rows)} tone={s.gone_rows ? "warn" : undefined} />
      </div>
      {tab.preamble.length ? (
        <div className="panel px-4 py-2 text-xs muted">{tab.preamble.map((r) => r.filter(Boolean).join(" · ")).filter(Boolean).join(" — ")}</div>
      ) : null}
      {charts.length ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3">
          {charts.map((c) => (
            <Card key={c.key} title={c.key} right={`${inr(c.filled)} filled`}>
              <Bars data={c.vals.slice(0, 10)} />
            </Card>
          ))}
        </div>
      ) : null}
    </div>
  );
}
