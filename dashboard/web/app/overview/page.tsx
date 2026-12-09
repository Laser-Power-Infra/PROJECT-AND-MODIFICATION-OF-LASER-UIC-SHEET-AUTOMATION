import { pageUser } from "@/lib/auth";
import Link from "next/link";
import JobRegister from "@/components/insights/JobRegister";
import SyncButton from "@/components/SyncButton";
import { Bars, Card, PageHeader, StageChip } from "@/components/ui";
import { ago, inr, money } from "@/lib/format";
import { groupJobs, pendingApprovals } from "@/lib/repo/jobs";
import { machineStats, topMachines } from "@/lib/repo/equipment";
import { botActivity, lastSheetSync } from "@/lib/repo/sync";

export const dynamic = "force-dynamic";

export default async function Overview() {
  await pageUser();
  const [last, units, pending, top, ms, bot] = await Promise.all([
    lastSheetSync(),
    groupJobs("unit"),
    pendingApprovals(12),
    topMachines(8),
    machineStats(),
    botActivity(8),
  ]);
  return (
    <div className="space-y-4">
      <PageHeader
        title="Overview"
        sub={<>All 4 job registers (LASER/UIC · project-modification/store issue) · last sheet sync {ago(last?.started_at)}{last && !last.ok ? " (FAILED)" : ""}</>}
        right={<SyncButton last={last?.started_at ?? null} />}
      />
      <JobRegister />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card title="Pending MD approval" right="last 120 days" className="xl:col-span-2">
          <div className="overflow-x-auto">
            <table className="w-full text-[12.5px]">
              <thead className="text-left text-[11px] muted">
                <tr><th className="py-1">Job</th><th>Date</th><th>Equipment</th><th>Work</th><th className="text-right">Value</th><th>By</th></tr>
              </thead>
              <tbody>
                {pending.map((j) => (
                  <tr key={j.row_id} className="border-t line">
                    <td className="py-1 pr-2"><Link className="accent" href={`/tabs/${j.tab_slug}?q=${encodeURIComponent(j.job_no ?? "")}`}>{j.job_no ?? "–"}</Link> <span className="muted text-[11px]">{j.unit}</span></td>
                    <td className="pr-2 whitespace-nowrap">{j.job_date}</td>
                    <td className="max-w-[160px] truncate pr-2">{j.equipment}</td>
                    <td className="max-w-[260px] truncate pr-2" title={j.description ?? ""}>{j.description}</td>
                    <td className="pr-2 text-right tabular-nums">{money(j.approved_value)}</td>
                    <td className="max-w-[120px] truncate">{j.requester}</td>
                  </tr>
                ))}
                {!pending.length ? <tr><td className="py-3 muted" colSpan={6}>Nothing pending</td></tr> : null}
              </tbody>
            </table>
          </div>
        </Card>
        <Card title="LASER vs UIC" right="jobs · value">
          <Bars data={units} showValue />
          <div className="mt-4 border-t line pt-3 text-xs">
            <div className="mb-1 font-semibold">Equipment master (merged)</div>
            <div className="muted">
              {inr(ms?.machines)} machines · {inr(ms?.with_id)} with Eqpt ID · {inr(ms?.no_id)} without ·{" "}
              {inr(ms?.not_in_master)} missing in sheet master · {inr(ms?.conflicts)} ID conflicts
            </div>
            <Link href="/equipment" className="accent">Open equipment →</Link>
          </div>
        </Card>
        <Card title="Top machines by spend" right="last 12 months">
          <Bars data={top.map((m) => ({ label: m.eqpt_name, n: m.job_count, value: m.value_12m }))} showValue href={(l) => `/equipment?q=${encodeURIComponent(l)}`} />
        </Card>
        <Card title="WhatsApp bot – latest activity" right={<Link className="accent" href="/tabs/wa-sync-log">all</Link>} className="xl:col-span-2">
          <ul className="space-y-1.5 text-[12.5px]">
            {bot.map((b, i) => (
              <li key={i} className="flex gap-2">
                <span className="w-28 shrink-0 muted">{b["Time"]}</span>
                <span className="w-44 shrink-0 truncate font-medium">{b["Action"]}</span>
                <span className="min-w-0 truncate">{[b["Job no"], b["Sender"], b["Summary"]].filter(Boolean).join(" · ")}</span>
              </li>
            ))}
          </ul>
        </Card>
      </div>
      <div className="text-xs muted">Stages: <StageChip stage="PENDING MD APPROVAL" /> <StageChip stage="OPEN" /> <StageChip stage="CLOSED" /> <StageChip stage="CANCELLED" /> — from APPROVAL OF MD SIR, PROJECT STATUS, HO CLOSER, job completion status.</div>
    </div>
  );
}
