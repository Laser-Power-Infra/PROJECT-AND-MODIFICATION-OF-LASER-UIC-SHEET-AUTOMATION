import { Bars, Card, Columns, Kpi } from "@/components/ui";
import { inr, money } from "@/lib/format";
import { groupJobs, jobKpis, monthlyTrend } from "@/lib/repo/jobs";

/** Dashboard block for a job register tab (or all 4 when tabId is undefined). */
export default async function JobRegister({ tabId, slug }: { tabId?: number; slug?: string }) {
  const go = (stage: string) => (slug ? `/tabs/${slug}?stage=${encodeURIComponent(stage)}#rows` : undefined);
  const [k, stage, wt, at, fy, trend] = await Promise.all([
    jobKpis(tabId),
    groupJobs("stage", tabId),
    groupJobs("work_type", tabId, 10),
    groupJobs("approval_type", tabId, 10),
    groupJobs("fy", tabId),
    monthlyTrend(12, tabId),
  ]);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi label="Jobs (all time)" value={inr(k.jobs)} hint={`${inr(k.jobs_30d)} in last 30 days`} />
        <Kpi label="Pending MD approval" value={inr(k.pending)} hint={money(k.value_pending)} tone={k.pending ? "warn" : undefined} href={go("PENDING MD APPROVAL")} />
        <Kpi label="Open (approved)" value={inr(k.open)} hint={money(k.value_open)} href={go("OPEN")} />
        <Kpi label="Closed" value={inr(k.closed)} tone="good" href={go("CLOSED")} />
        <Kpi label="Cancelled" value={inr(k.cancelled)} href={go("CANCELLED")} />
        <Kpi label="This FY" value={money(k.value_fy)} hint={`${inr(k.jobs_fy)} jobs`} />
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3">
        <Card title="Jobs per month" right="last 12 months">
          <Columns data={trend.map((t) => ({ label: t.month, n: t.n, value: t.value }))} />
        </Card>
        <Card title="Stage" right="count · approved value">
          <Bars data={stage} showValue />
        </Card>
        <Card title="Financial year" right="count · approved value">
          <Bars data={fy} showValue />
        </Card>
        <Card title="Work type">
          <Bars data={wt} showValue />
        </Card>
        <Card title="Approval type" className="lg:col-span-2 xl:col-span-2">
          <Bars data={at} showValue />
        </Card>
      </div>
    </div>
  );
}
