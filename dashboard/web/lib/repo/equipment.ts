import { one, q } from "@/lib/db";

export interface Machine {
  norm_name: string;
  eqpt_id: string | null;
  id_source: string | null;
  suggested_id: string | null;
  suggested_reason: string | null;
  eqpt_name: string;
  plant: string | null;
  location: string | null;
  div_name: string | null;
  return_required: string | null;
  master_row_id: number | null;
  erp_name: string | null;
  erp_status: string | null;
  day_shift: number | null;
  night_shift: number | null;
  man_power_req: number | null;
  erp_line_count: number;
  in_sheet_master: boolean;
  in_id_dump: boolean;
  in_erp_eqpt_master: boolean;
  in_erp_lines: boolean;
  notes: string | null;
  job_count: number;
  open_jobs: number;
  pending_jobs: number;
  total_value: number | null;
  value_12m: number | null;
  last_job_date: string | null;
  last_job_no: string | null;
  repair_jobs: number;
}

export type MachineFilter = "all" | "with_jobs" | "no_id" | "not_in_master" | "erp_active";

const FILTERS: Record<MachineFilter, string> = {
  all: "true",
  with_jobs: "job_count > 0",
  no_id: "eqpt_id IS NULL",
  not_in_master: "NOT in_sheet_master",
  erp_active: "erp_status = 'Active'",
};

const SORTS: Record<string, string> = {
  value: "v.total_value DESC NULLS LAST",
  value12: "v.value_12m DESC NULLS LAST",
  jobs: "v.job_count DESC",
  name: "v.eqpt_name ASC",
  last: "v.last_job_date DESC NULLS LAST",
};

export async function listMachines(opts: { q?: string; filter?: MachineFilter; sort?: string; page?: number; size?: number }) {
  const params: unknown[] = [];
  const where = [FILTERS[opts.filter ?? "all"] ?? "true"];
  if (opts.q?.trim()) {
    params.push(`%${opts.q.trim()}%`);
    where.push(`(eqpt_name ILIKE $1 OR coalesce(eqpt_id,'') ILIKE $1 OR coalesce(plant,'') ILIKE $1 OR coalesce(location,'') ILIKE $1 OR coalesce(erp_name,'') ILIKE $1)`);
  }
  const size = opts.size ?? 50;
  const page = Math.max(opts.page ?? 1, 1);
  const w = where.join(" AND ");
  const [rows, cnt] = await Promise.all([
    q<Machine>(
      `SELECT *, total_value::float AS total_value, value_12m::float AS value_12m, to_char(last_job_date,'DD-Mon-YY') AS last_job_date
       FROM app.v_machine v WHERE ${w} ORDER BY ${SORTS[opts.sort ?? "value"] ?? SORTS.value}, v.eqpt_name
       LIMIT ${size} OFFSET ${(page - 1) * size}`,
      params,
    ),
    one<{ n: number }>(`SELECT count(*)::int AS n FROM app.v_machine WHERE ${w}`, params),
  ]);
  return { rows, total: cnt?.n ?? 0 };
}

export function getMachine(key: string) {
  return one<Machine>(
    `SELECT *, total_value::float AS total_value, value_12m::float AS value_12m, to_char(last_job_date,'DD-Mon-YY') AS last_job_date
     FROM app.v_machine WHERE norm_name = $1`,
    [key],
  );
}

export function machineStats() {
  return one<{ machines: number; with_id: number; no_id: number; not_in_master: number; with_jobs: number; conflicts: number }>(
    `SELECT count(*)::int AS machines, count(eqpt_id)::int AS with_id, count(*) FILTER (WHERE eqpt_id IS NULL)::int AS no_id,
            count(*) FILTER (WHERE NOT in_sheet_master)::int AS not_in_master, count(*) FILTER (WHERE job_count > 0)::int AS with_jobs,
            (SELECT count(*)::int FROM equipment.id_conflict) AS conflicts
     FROM app.v_machine`,
  );
}

export function idConflicts() {
  return q<{ ids: string; problem: string; detail: string }>(`SELECT ids, problem, detail FROM equipment.id_conflict ORDER BY problem, ids`);
}

export function topMachines(limit = 8) {
  return q<{ norm_name: string; eqpt_name: string; eqpt_id: string | null; value_12m: number; job_count: number }>(
    `SELECT norm_name, eqpt_name, eqpt_id, value_12m::float AS value_12m, job_count FROM app.v_machine
     WHERE value_12m > 0 ORDER BY value_12m DESC LIMIT ${limit}`,
  );
}
