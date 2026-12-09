import { pageUser } from "@/lib/auth";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Card, Kpi, PageHeader, StageChip } from "@/components/ui";
import { inr, money } from "@/lib/format";
import { getMachine } from "@/lib/repo/equipment";
import { jobsOfMachine } from "@/lib/repo/jobs";

export const dynamic = "force-dynamic";

export default async function MachinePage({ params }: { params: Promise<{ key: string }> }) {
  await pageUser();
  const { key } = await params;
  const norm = decodeURIComponent(key);
  const [m, jobs] = await Promise.all([getMachine(norm), jobsOfMachine(norm)]);
  if (!m) notFound();
  const facts: [string, React.ReactNode][] = [
    ["Eqpt ID", m.eqpt_id ?? (m.suggested_id ? `${m.suggested_id}? (suggested)` : "–")],
    ["ID source", m.id_source ?? "–"],
    ["Plant", m.plant ?? "–"],
    ["Location", m.location ?? "–"],
    ["Division", m.div_name ?? "–"],
    ["Return required", m.return_required ?? "–"],
    ["ERP name / status", `${m.erp_name ?? "–"} / ${m.erp_status ?? "–"}`],
    ["Shifts (day / night) · manpower", `${m.day_shift ?? "–"} / ${m.night_shift ?? "–"} · ${m.man_power_req ?? "–"}`],
    ["ERP line commitments", inr(m.erp_line_count)],
    ["In", [m.in_sheet_master && "sheet master", m.in_id_dump && "ID dump", m.in_erp_eqpt_master && "ERP master", m.in_erp_lines && "ERP lines"].filter(Boolean).join(", ") || "–"],
  ];
  return (
    <div className="space-y-4">
      <PageHeader
        title={m.eqpt_name}
        sub={<Link className="accent" href="/equipment">← Equipment</Link>}
        right={
          <Link className="btn" href={`/tabs/equipment-master?q=${encodeURIComponent(m.eqpt_id ?? m.eqpt_name)}`}>
            {m.in_sheet_master ? "Edit in Equipment Master" : "Add to Equipment Master"}
          </Link>
        }
      />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Kpi label="Jobs" value={inr(m.job_count)} />
        <Kpi label="Open / pending" value={`${m.open_jobs} / ${m.pending_jobs}`} />
        <Kpi label="Repair jobs" value={inr(m.repair_jobs)} />
        <Kpi label="Total spend" value={money(m.total_value)} />
        <Kpi label="Spend 12 months" value={money(m.value_12m)} />
      </div>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card title="Master data">
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[12.5px]">
            {facts.map(([k, v]) => (
              <div key={k} className="contents"><dt className="muted">{k}</dt><dd>{v}</dd></div>
            ))}
          </dl>
          {m.suggested_reason ? <p className="mt-2 text-xs" style={{ color: "var(--warn)" }}>{m.suggested_reason}</p> : null}
          {m.notes ? <p className="mt-2 text-xs muted">{m.notes}</p> : null}
        </Card>
        <Card title="Job history" right={`${jobs.length} jobs`} className="xl:col-span-2">
          <div className="max-h-[60vh] overflow-auto">
            <table className="w-full text-[12.5px]">
              <thead className="sticky top-0 bg-[var(--panel)] text-left text-[11px] muted">
                <tr><th className="py-1">Job</th><th>Date</th><th>Work</th><th>Type</th><th className="text-right">Value</th><th>Stage</th></tr>
              </thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.row_id} className="border-t line align-top">
                    <td className="py-1 pr-2 whitespace-nowrap"><Link className="accent" href={`/tabs/${j.tab_slug}?q=${encodeURIComponent(j.job_no ?? "")}`}>{j.job_no ?? "–"}</Link> <span className="text-[11px] muted">{j.unit}</span></td>
                    <td className="pr-2 whitespace-nowrap">{j.job_date}</td>
                    <td className="max-w-[320px] pr-2">{j.description}</td>
                    <td className="pr-2 text-[11px]">{j.approval_type ?? j.work_type}</td>
                    <td className="pr-2 text-right tabular-nums">{money(j.approved_value)}</td>
                    <td><StageChip stage={j.stage} /></td>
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
