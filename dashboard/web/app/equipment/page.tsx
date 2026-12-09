import { pageUser } from "@/lib/auth";
import Link from "next/link";
import { Card, Kpi, PageHeader } from "@/components/ui";
import { inr, money } from "@/lib/format";
import { idConflicts, listMachines, machineStats, type MachineFilter } from "@/lib/repo/equipment";

export const dynamic = "force-dynamic";

const FILTERS: [MachineFilter, string][] = [
  ["all", "All"],
  ["with_jobs", "With jobs"],
  ["no_id", "No Eqpt ID"],
  ["not_in_master", "Missing in sheet master"],
  ["erp_active", "ERP active"],
];

export default async function EquipmentPage({ searchParams }: { searchParams: Promise<{ q?: string; filter?: MachineFilter; sort?: string; page?: string; conflicts?: string }> }) {
  await pageUser();
  const sp = await searchParams;
  const page = Number(sp.page || 1);
  const [{ rows, total }, s, conflicts] = await Promise.all([
    listMachines({ q: sp.q, filter: sp.filter, sort: sp.sort, page }),
    machineStats(),
    sp.conflicts ? idConflicts() : Promise.resolve([]),
  ]);
  const link = (o: Record<string, string | number | undefined>) => {
    const u = new URLSearchParams();
    const m = { q: sp.q, filter: sp.filter, sort: sp.sort, ...o };
    for (const [k, v] of Object.entries(m)) if (v !== undefined && v !== "") u.set(k, String(v));
    return `/equipment?${u}`;
  };
  const pages = Math.max(1, Math.ceil(total / 50));
  return (
    <div className="space-y-4">
      <PageHeader
        title="Equipment (merged master)"
        sub="Sheet 'Equipment Master' + 'ID DUMP' + Eqpt IDs used on jobs + ERP machine feed, joined on the machine name. Edit the source in the Equipment Master tab."
        right={<Link className="btn" href="/tabs/equipment-master">Edit Equipment Master tab</Link>}
      />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        <Kpi label="Machines" value={inr(s?.machines)} />
        <Kpi label="With Eqpt ID" value={inr(s?.with_id)} tone="good" />
        <Kpi label="No Eqpt ID" value={inr(s?.no_id)} tone={s?.no_id ? "warn" : undefined} />
        <Kpi label="Missing in sheet master" value={inr(s?.not_in_master)} />
        <Kpi label="With jobs" value={inr(s?.with_jobs)} />
        <Kpi label="ID conflicts" value={<Link href={link({ conflicts: 1 })}>{inr(s?.conflicts)}</Link>} tone={s?.conflicts ? "bad" : undefined} />
      </div>

      {sp.conflicts ? (
        <Card title="ID conflicts" right={<Link className="accent" href={link({ conflicts: undefined })}>close</Link>}>
          <table className="w-full text-[12.5px]">
            <tbody>
              {conflicts.map((c, i) => (
                <tr key={i} className="border-t line align-top">
                  <td className="py-1 pr-3 font-medium whitespace-nowrap">{c.ids}</td>
                  <td className="pr-3 whitespace-nowrap muted">{c.problem}</td>
                  <td>{c.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      ) : null}

      <div className="panel">
        <form className="flex flex-wrap items-center gap-2 border-b line p-2" action="/equipment">
          <input className="input w-64" name="q" defaultValue={sp.q} placeholder="Name, Eqpt ID, plant, location…" />
          <select className="input" name="filter" defaultValue={sp.filter ?? "all"}>
            {FILTERS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
          <select className="input" name="sort" defaultValue={sp.sort ?? "value"}>
            <option value="value">Total spend</option>
            <option value="value12">Spend 12 months</option>
            <option value="jobs">Job count</option>
            <option value="last">Last job</option>
            <option value="name">Name</option>
          </select>
          <button className="btn btn-primary">Apply</button>
          <span className="ml-auto text-xs muted">{inr(total)} machines</span>
        </form>
        <div className="overflow-x-auto">
          <table className="grid-table w-full border-separate border-spacing-0 text-[12.5px]">
            <thead className="text-left text-[11px] muted">
              <tr>
                <th className="px-2 py-1.5">Eqpt ID</th><th className="px-2">Machine</th><th className="px-2">Plant / location</th><th className="px-2">Div</th>
                <th className="px-2">ERP</th><th className="px-2 text-right">Jobs</th><th className="px-2 text-right">Open</th>
                <th className="px-2 text-right">Total spend</th><th className="px-2 text-right">12 months</th><th className="px-2">Last job</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.norm_name} className="hover:bg-[var(--soft)]">
                  <td className="px-2 py-1 whitespace-nowrap">
                    {m.eqpt_id ?? (m.suggested_id ? <span className="muted" title={m.suggested_reason ?? ""}>{m.suggested_id}?</span> : <span className="muted">–</span>)}
                    {m.id_source && m.id_source !== "EQUIPMENT MASTER" ? <span className="chip ml-1 muted" title={m.id_source}>job</span> : null}
                  </td>
                  <td className="px-2"><Link className="accent" href={`/equipment/${encodeURIComponent(m.norm_name)}`}>{m.eqpt_name}</Link></td>
                  <td className="max-w-[220px] truncate px-2" title={`${m.plant ?? ""} / ${m.location ?? ""}`}>{m.plant ?? m.location ?? "–"}</td>
                  <td className="px-2">{m.div_name ?? "–"}</td>
                  <td className="px-2">{m.erp_status ?? (m.in_erp_lines ? "lines" : "–")}</td>
                  <td className="px-2 text-right tabular-nums">{inr(m.job_count)}</td>
                  <td className="px-2 text-right tabular-nums">{m.open_jobs || ""}</td>
                  <td className="px-2 text-right tabular-nums">{money(m.total_value)}</td>
                  <td className="px-2 text-right tabular-nums">{money(m.value_12m)}</td>
                  <td className="px-2 whitespace-nowrap">{m.last_job_date ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="flex items-center gap-2 border-t line p-2 text-xs">
          {page > 1 ? <Link className="btn" href={link({ page: page - 1 })}>‹ Prev</Link> : null}
          <span>Page {page} / {pages}</span>
          {page < pages ? <Link className="btn" href={link({ page: page + 1 })}>Next ›</Link> : null}
        </div>
      </div>
    </div>
  );
}
