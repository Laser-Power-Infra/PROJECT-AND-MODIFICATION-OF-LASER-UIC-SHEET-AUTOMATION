import { one, q } from "@/lib/db";

/** All job KPIs read app.v_job (4 job registers, effective values). tabId narrows to one register. */
function scope(tabId?: number) {
  return tabId ? { where: "WHERE tab_id = $1", params: [tabId] } : { where: "WHERE true", params: [] as unknown[] };
}

export interface JobKpis {
  jobs: number;
  pending: number;
  open: number;
  closed: number;
  cancelled: number;
  value_open: number | null;
  value_fy: number | null;
  jobs_fy: number;
  jobs_30d: number;
  value_pending: number | null;
}

export async function jobKpis(tabId?: number): Promise<JobKpis> {
  const s = scope(tabId);
  return (await one<JobKpis>(
    `SELECT count(*)::int AS jobs,
            count(*) FILTER (WHERE stage = 'PENDING MD APPROVAL')::int AS pending,
            count(*) FILTER (WHERE stage = 'OPEN')::int AS open,
            count(*) FILTER (WHERE stage = 'CLOSED')::int AS closed,
            count(*) FILTER (WHERE stage = 'CANCELLED')::int AS cancelled,
            sum(approved_value) FILTER (WHERE stage = 'OPEN')::float AS value_open,
            sum(approved_value) FILTER (WHERE stage <> 'CANCELLED' AND fy = (SELECT 'FY' || to_char(current_date - interval '3 months','YY') || '-' || to_char(current_date + interval '9 months','YY')))::float AS value_fy,
            count(*) FILTER (WHERE fy = (SELECT 'FY' || to_char(current_date - interval '3 months','YY') || '-' || to_char(current_date + interval '9 months','YY')))::int AS jobs_fy,
            count(*) FILTER (WHERE job_date >= current_date - 30)::int AS jobs_30d,
            sum(approved_value) FILTER (WHERE stage = 'PENDING MD APPROVAL')::float AS value_pending
     FROM app.v_job ${s.where}`,
    s.params,
  ))!;
}

export type Bar = { label: string; n: number; value: number | null };

export function groupJobs(dim: "stage" | "work_type" | "approval_type" | "unit" | "book" | "fy" | "account_posting", tabId?: number, limit = 12) {
  const s = scope(tabId);
  return q<Bar>(
    `SELECT coalesce(${dim}, '(blank)') AS label, count(*)::int AS n, sum(approved_value)::float AS value
     FROM app.v_job ${s.where} GROUP BY 1 ORDER BY ${dim === "fy" ? "1" : "2 DESC"} LIMIT ${limit}`,
    s.params,
  );
}

export function monthlyTrend(months = 12, tabId?: number) {
  const s = scope(tabId);
  return q<{ month: string; n: number; value: number | null }>(
    `SELECT to_char(m, 'Mon-YY') AS month, coalesce(j.n, 0)::int AS n, j.value
     FROM generate_series(date_trunc('month', current_date) - interval '${months - 1} months', date_trunc('month', current_date), interval '1 month') m
     LEFT JOIN (SELECT month, count(*) AS n, sum(approved_value)::float AS value FROM app.v_job ${s.where} GROUP BY 1) j ON j.month = m::date
     ORDER BY m`,
    s.params,
  );
}

export interface JobLite {
  row_id: number;
  tab_slug: string;
  tab_title: string;
  unit: string;
  job_no: string | null;
  job_date: string | null;
  equipment: string | null;
  description: string | null;
  approved_value: number | null;
  stage: string;
  requester: string | null;
  work_type: string | null;
  approval_type: string | null;
}

const LITE = `row_id, tab_slug, tab_title, unit, job_no, to_char(job_date,'DD-Mon-YY') AS job_date, equipment, description,
              approved_value::float AS approved_value, stage, requester, work_type, approval_type`;

export function pendingApprovals(limit = 15) {
  return q<JobLite>(
    `SELECT ${LITE} FROM app.v_job WHERE stage = 'PENDING MD APPROVAL' AND job_date >= current_date - 120
     ORDER BY app.v_job.job_date DESC NULLS LAST LIMIT ${limit}`,
  );
}

export function jobsOfMachine(machineKey: string) {
  return q<JobLite>(
    `SELECT ${LITE} FROM app.v_job WHERE machine_key = $1 ORDER BY app.v_job.job_date DESC NULLS LAST`,
    [machineKey],
  );
}
