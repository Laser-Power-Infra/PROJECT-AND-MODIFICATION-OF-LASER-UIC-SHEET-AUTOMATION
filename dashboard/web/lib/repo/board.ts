import { prisma } from "@/lib/prisma";
import type { User } from "@/lib/auth";
import { allowed } from "@/lib/roles";
import { HttpError } from "@/lib/repo/rows";

/** Simple job board for LASER / UIC: one status per job, filters, and the approval actions. All via Prisma. */

export const UNITS = { laser: "LASER", uic: "UIC" } as const;
export type UnitSlug = keyof typeof UNITS;

export const STATUSES = ["PENDING", "WITH MD SIR", "NOT APPROVED", "APPROVED", "CLOSED", "CANCELLED", "STORE ISSUE"] as const;
export type Status = (typeof STATUSES)[number];

export const ACTIONS = ["APPROVED", "NOT_APPROVED", "TO_MD", "RESET", "NOTE"] as const;
export type Action = (typeof ACTIONS)[number];

export interface Filters {
  q?: string;
  status?: string;
  book?: string;          // PROJECT / MODIFICATION | STORE ISSUE
  work_type?: string;
  approval_type?: string;
  fy?: string;
  from?: string;          // yyyy-mm-dd
  to?: string;
  page?: number;
}

export interface BoardJob {
  row_id: number;
  job_no: string | null;
  job_date: string | null;
  book: string;
  equipment: string | null;
  eqpt_id: string | null;
  location: string | null;
  description: string | null;
  details: string | null;
  approved_value: number | null;
  requester: string | null;
  work_type: string | null;
  approval_type: string | null;
  work_order_no: string | null;
  material_po_no: string | null;
  approval_date: string | null;
  status: Status;
  note: string | null;
  note_by: string | null;
  note_at: string | null;
  wait_days: number | null;   // days in the present stage
}

export const PAGE_SIZE = 50;

// status: closed/cancelled from the sheet; then MD approval; then the last dashboard action
const BASE = `
WITH act AS (
  SELECT DISTINCT ON (row_id) row_id, action, done_at FROM core.job_action
  WHERE action IN ('APPROVED','NOT_APPROVED','TO_MD','RESET') ORDER BY row_id, done_at DESC
), lastnote AS (
  SELECT DISTINCT ON (row_id) row_id, note, done_by, done_at FROM core.job_action
  WHERE coalesce(note, '') <> '' ORDER BY row_id, done_at DESC
), b AS (
  SELECT v.row_id::int AS row_id, v.job_no, v.job_date, to_char(v.job_date, 'DD-Mon-YY') AS job_date_txt, v.book,
         v.equipment, v.eqpt_id, v.location, v.description, v.details, v.approved_value::float8 AS approved_value,
         v.requester, v.work_type, v.approval_type, v.work_order_no, v.material_po_no,
         to_char(v.approval_date, 'DD-Mon-YY') AS approval_date, v.fy,
         CASE WHEN v.stage = 'CANCELLED' THEN 'CANCELLED'
              WHEN v.stage = 'CLOSED' THEN 'CLOSED'
              WHEN v.book = 'STORE ISSUE' THEN 'STORE ISSUE'
              WHEN v.md_approved THEN 'APPROVED'
              WHEN act.action = 'NOT_APPROVED' THEN 'NOT APPROVED'
              WHEN act.action = 'TO_MD' THEN 'WITH MD SIR'
              ELSE 'PENDING' END AS status,
         n.note, n.done_by AS note_by, to_char(n.done_at AT TIME ZONE 'Asia/Kolkata', 'DD-Mon HH24:MI') AS note_at,
         ((now() AT TIME ZONE 'Asia/Kolkata')::date - CASE WHEN v.md_approved THEN v.approval_date
              WHEN act.action IN ('TO_MD', 'NOT_APPROVED') THEN (act.done_at AT TIME ZONE 'Asia/Kolkata')::date
              ELSE v.job_date END) AS wait_days
  FROM app.v_job v
  LEFT JOIN act ON act.row_id = v.row_id
  LEFT JOIN lastnote n ON n.row_id = v.row_id
  WHERE v.unit = $1 AND v.job_no IS NOT NULL
)`;

function where(f: Filters, withStatus: boolean) {
  // $1 is the unit, so filter values start at $2; every "?" in a condition is the same value
  const w: string[] = [];
  const p: unknown[] = [];
  const add = (sql: string, v: unknown) => { p.push(v); w.push(sql.replaceAll("?", `$${p.length + 1}`)); };
  if (f.q?.trim()) {
    add(`(job_no ILIKE ? OR description ILIKE ? OR equipment ILIKE ? OR requester ILIKE ? OR details ILIKE ? OR eqpt_id ILIKE ?)`, `%${f.q.trim()}%`);
  }
  if (withStatus && f.status) add(`status = ?`, f.status);
  if (f.book) add(`book = ?`, f.book);
  if (f.work_type) add(`work_type = ?`, f.work_type);
  if (f.approval_type) add(`approval_type = ?`, f.approval_type);
  if (f.fy) add(`fy = ?`, f.fy);
  if (f.from && /^\d{4}-\d{2}-\d{2}$/.test(f.from)) add(`job_date >= ?::date`, f.from);
  if (f.to && /^\d{4}-\d{2}-\d{2}$/.test(f.to)) add(`job_date <= ?::date`, f.to);
  return { sql: w.length ? "WHERE " + w.join(" AND ") : "", params: p };
}

export async function listJobs(unit: string, f: Filters) {
  const w = where(f, true);
  const page = Math.max(1, f.page || 1);
  const rows = await prisma.$queryRawUnsafe<(BoardJob & { job_date_txt: string | null })[]>(
    `${BASE} SELECT row_id, job_no, job_date_txt, book, equipment, eqpt_id, location, description, details, approved_value,
            requester, work_type, approval_type, work_order_no, material_po_no, approval_date, status, note, note_by, note_at, wait_days
     FROM b ${w.sql}
     ORDER BY (status IN ('PENDING','WITH MD SIR','NOT APPROVED')) DESC, job_date DESC NULLS LAST, job_no DESC
     LIMIT ${PAGE_SIZE} OFFSET ${(page - 1) * PAGE_SIZE}`,
    unit, ...w.params,
  );
  const total = await prisma.$queryRawUnsafe<{ n: number }[]>(`${BASE} SELECT count(*)::int AS n FROM b ${w.sql}`, unit, ...w.params);
  return { rows: rows.map(({ job_date_txt, ...r }) => ({ ...r, job_date: job_date_txt })), total: total[0]?.n ?? 0, page };
}

/** Count + value per status with every filter except the status itself (the status cards on top). */
export async function statusCounts(unit: string, f: Filters) {
  const w = where(f, false);
  return prisma.$queryRawUnsafe<{ status: Status; n: number; value: number | null }[]>(
    `${BASE} SELECT status, count(*)::int AS n, sum(approved_value)::float8 AS value FROM b ${w.sql} GROUP BY status`,
    unit, ...w.params,
  );
}

export async function filterOptions(unit: string) {
  const [wt, at, fy] = await Promise.all([
    prisma.$queryRawUnsafe<{ v: string }[]>(`SELECT DISTINCT work_type AS v FROM app.v_job WHERE unit = $1 AND work_type IS NOT NULL ORDER BY 1`, unit),
    prisma.$queryRawUnsafe<{ v: string }[]>(`SELECT DISTINCT approval_type AS v FROM app.v_job WHERE unit = $1 AND approval_type IS NOT NULL ORDER BY 1`, unit),
    prisma.$queryRawUnsafe<{ v: string }[]>(`SELECT DISTINCT fy AS v FROM app.v_job WHERE unit = $1 AND fy IS NOT NULL ORDER BY 1 DESC`, unit),
  ]);
  return { workTypes: wt.map((r) => r.v), approvalTypes: at.map((r) => r.v), fys: fy.map((r) => r.v) };
}

export async function jobHistory(rowId: number) {
  const rows = await prisma.job_action.findMany({ where: { row_id: BigInt(rowId) }, orderBy: { done_at: "desc" }, take: 30 });
  return rows.map((r) => ({
    id: Number(r.id), action: r.action, note: r.note, by: r.done_by, at: r.done_at.toISOString(),
    sent: r.sent_at ? r.send_result || "sent" : ["APPROVED", "NOT_APPROVED", "TO_MD"].includes(r.action) ? r.send_result || "waiting for WhatsApp bot" : null,
    sentOk: !!r.sent_at,
  }));
}

const today = () =>
  new Date().toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "2-digit", timeZone: "Asia/Kolkata" }).replace(/ /g, "-");

const MD = "APPROVAL OF MD SIR";
const MD_DATE = "APPROVAL DATE";

/** One button press. APPROVED / RESET also change the MD approval cells as dashboard edits (audited in cell_edit).
 *  Nothing goes to the Google Sheet or WhatsApp. */
async function statusOf(rowId: number): Promise<string> {
  const r = await prisma.$queryRawUnsafe<{ status: string }[]>(
    `${BASE.replace("WHERE v.unit = $1 AND", "WHERE v.row_id = $1 AND")} SELECT status FROM b`, rowId);
  if (!r[0]) throw new HttpError(404, "Job not found");
  return r[0].status;
}

export async function doAction(rowId: number, action: Action, note: string, me: User) {
  const user = me.name;
  const status = await statusOf(rowId);
  if (!allowed(me.role, status).includes(action)) {
    throw new HttpError(403, status === "WITH MD SIR" && me.role === "approver"
      ? "This job is with MD sir - only his approval is final"
      : `Not possible for your login on a job that is ${status}`);
  }
  if (!ACTIONS.includes(action)) throw new HttpError(400, "Unknown action");
  note = note.trim().slice(0, 1000);
  if (action === "NOT_APPROVED" && !note) throw new HttpError(400, "Write why it is not approved");
  if (action === "NOTE" && !note) throw new HttpError(400, "Note is empty");

  return prisma.$transaction(async (t) => {
    const row = await t.sheet_row.findUnique({ where: { id: BigInt(rowId) }, include: { sheet_tab: true } });
    if (!row || row.sheet_tab.grp !== "jobs") throw new HttpError(404, "Job not found");
    const data = (row.data ?? {}) as Record<string, string>;
    const overrides = { ...((row.overrides ?? {}) as Record<string, string>) };
    const jobNo = (overrides["JOB NO"] ?? data["JOB NO"] ?? "").trim() || null;

    const set = async (key: string, value: string | null) => {   // null = back to the sheet value
      const old = overrides[key] ?? data[key] ?? "";
      if (value === null) {
        if (!(key in overrides)) return;
        delete overrides[key];
      } else {
        if (old === value) return;
        if (value === (data[key] ?? "")) delete overrides[key];
        else overrides[key] = value;
      }
      await t.cell_edit.create({
        data: { row_id: row.id, tab_id: row.tab_id, column_key: key, old_value: old, new_value: value ?? data[key] ?? "",
                action: value === null ? "revert" : "edit", edited_by: user },
      });
    };
    if (action === "APPROVED") {
      await set(MD, "TRUE");
      await set(MD_DATE, today());
    } else if (action === "RESET" || action === "NOT_APPROVED" || action === "TO_MD") {
      await set(MD, null);                         // only removes an approval given in the dashboard
      await set(MD_DATE, null);
    }
    await t.sheet_row.update({ where: { id: row.id }, data: { overrides, edited_at: new Date(), edited_by: user } });
    await t.job_action.create({ data: { row_id: row.id, job_no: jobNo, action, note: note || null, done_by: user } });
    return { ok: true };
  });
}
