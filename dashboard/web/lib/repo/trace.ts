import { prisma } from "@/lib/prisma";
import { HttpError } from "@/lib/repo/rows";
import { rateDiff } from "@/lib/rate";

/** One job from start to end (who / when) and its items with old price, new price and stock. Tables: schema trace. */

export interface Step {
  label: string;
  at: string | null;          // "12-Dec-26 10:42", or only the date when the time is not known
  by: string | null;
  note: string | null;
  state: "done" | "now" | "todo" | "bad" | "info";
}
export interface Purchase { date: string; vendor: string; qty: number; rate: number }
export interface StockMonth { mon: string; received: number; issued: number; closing: number }
export interface PastJob { job_no: string; date: string | null; qty: number | null; um: string | null; rate: number | null; status: string | null }
export interface TraceItem {
  name: string; norm: string; qty: number | null; um: string | null; rate: number | null;
  code: string | null; erp_name: string | null; erp_um: string | null;
  code_sure: boolean;         // the ERP item is certain: code was in the request, or admin confirmed the name
  set_by: string | null;
  cands: { code: string; name: string }[];
  last: { rate: number; date: string | null; from: string; sure: boolean } | null;
  diff: number | null;        // % now vs last; null = cannot be compared
  why: string | null;         // why it cannot be compared
  stock: number | null;
  godowns: { name: string; qty: number }[];
  purchases: Purchase[]; months: StockMonth[]; past: PastJob[];
}

const T = `AT TIME ZONE 'Asia/Kolkata', 'DD-Mon-YY HH24:MI'`;

interface JobRow {
  job_no: string | null; book: string; stage: string; requester: string | null; job_date: string | null; md_approved: boolean | null;
  approval_date: string | null; material_po_no: string | null; grn_no: string | null; grn_date: string | null; received: string | null;
  end_date: string | null; seen: string | null; last_action: string;
}
interface Ev { kind: string; at: string; ts: number; by: string | null; note: string | null; grp: string | null; msg_at: string | null }
type Mid = Step & { ts: number };

const ACTION: Record<string, [string, Step["state"]]> = {
  APPROVED: ["Approved", "done"], NOT_APPROVED: ["Not approved", "bad"], TO_MD: ["Sent to MD sir", "info"],
  RESET: ["Back to pending", "info"], NOTE: ["Note", "info"],
};

/** A WA SYNC LOG line -> step, or null when it says nothing about the job's progress. */
function logStep(e: Ev): [string, Step["state"], string | null] | null {
  const who = e.kind.match(/\(([^)]+)\)/)?.[1] ?? e.by;
  if (/^(DECISION APPROVED|APPROVED \()/.test(e.kind)) return ["Approved", "done", who];
  if (/^DECISION (REJECTED|NOT)/.test(e.kind)) return ["Not approved", "bad", who];
  if (/^DECISION HOLD/.test(e.kind)) return ["On hold", "info", who];
  if (/^DECISION QUERY/.test(e.kind)) return ["Question asked", "info", who];
  if (/^MOVED TO/.test(e.kind)) return ["Sent to MD sir", "info", e.by];
  if (/^RESENT TO/.test(e.kind)) return ["Reminder sent", "info", e.kind.match(/^RESENT TO (.+?)(?: \(|$)/)?.[1] ?? null];
  if (/^(CHASE|ALREADY IN SHEET)/.test(e.kind)) return ["Requester asked again", "info", e.by];
  if (/^UPDATE/.test(e.kind)) return ["Request changed", "info", e.by];
  return null;
}

export async function jobTrace(rowId: number): Promise<Step[]> {
  // seen = when the dashboard first saw the row (it looks every 2 min); not used for rows of the very first load
  const [j] = await prisma.$queryRawUnsafe<JobRow[]>(
    `SELECT v.job_no, v.book, v.stage, v.requester, to_char(v.job_date, 'DD-Mon-YY') AS job_date, v.md_approved,
            to_char(v.approval_date, 'DD-Mon-YY') AS approval_date, v.material_po_no, v.grn_no,
            to_char(core.to_date(v.v->>'GRN date'), 'DD-Mon-YY') AS grn_date, core.blank(v.v->>'Material Received Status') AS received,
            to_char(v.end_date, 'DD-Mon-YY') AS end_date,
            CASE WHEN r.first_seen_at > (SELECT min(first_seen_at) + interval '12 hours' FROM core.sheet_row)
                 THEN to_char(r.first_seen_at ${T}) END AS seen,
            coalesce((SELECT action FROM core.job_action a WHERE a.row_id = r.id AND action <> 'NOTE' ORDER BY done_at DESC LIMIT 1), '') AS last_action
     FROM app.v_job v JOIN core.sheet_row r ON r.id = v.row_id WHERE v.row_id = $1`, rowId);
  if (!j) throw new HttpError(404, "Job not found");

  const [log, act] = await Promise.all([
    prisma.$queryRawUnsafe<Ev[]>(
      `SELECT d->>'Action' AS kind, to_char(t, 'DD-Mon-YY HH24:MI') AS at, extract(epoch FROM t AT TIME ZONE 'Asia/Kolkata')::float8 AS ts,
              core.blank(d->>'Sender') AS by, core.blank(d->>'Summary') AS note, core.blank(d->>'Group') AS grp,
              (SELECT to_char(min(m.sent_at) ${T}) FROM trace.wa_msg m WHERE m.msg_id = ANY(string_to_array(d->>'Msg ids', ' '))) AS msg_at
       FROM (SELECT r.data AS d, r.row_no, to_timestamp(r.data->>'Time', 'DD-Mon-YY HH24:MI')::timestamp AS t
             FROM core.sheet_row r JOIN core.sheet_tab s ON s.id = r.tab_id
             WHERE s.title = 'WA SYNC LOG' AND upper(btrim(r.data->>'Job no')) = upper($1)
               AND r.data->>'Time' ~ '^[0-9]{1,2}-[A-Za-z]{3}-[0-9]{2} [0-9]{1,2}:[0-9]{2}$') x ORDER BY t, row_no`, j.job_no ?? ""),
    prisma.$queryRawUnsafe<Ev[]>(
      `SELECT action AS kind, to_char(done_at ${T}) AS at, extract(epoch FROM done_at)::float8 AS ts, done_by AS by, note,
              NULL AS grp, NULL AS msg_at FROM core.job_action WHERE row_id = $1 ORDER BY done_at`, rowId),
  ]);

  const made = log.find((e) => /^NEW JOB/.test(e.kind));
  const steps: Step[] = [
    { label: "Request received", at: made?.msg_at ?? j.job_date, by: made?.by ?? j.requester,
      note: made ? `WhatsApp: ${made.grp ?? ""}` : "Only the date is known (entered by hand)", state: "done" },
    { label: "Job number made", at: made?.at ?? j.seen ?? j.job_date, by: made ? "WhatsApp bot" : "Entered by hand", note: null, state: "done" },
  ];

  // everything in between, oldest first. A dashboard button is also written in the log by the bot: shown once.
  const mid: Mid[] = act.filter((a) => ACTION[a.kind]).map((a) => (
    { label: ACTION[a.kind][0], at: a.at, by: a.by, note: a.note, state: ACTION[a.kind][1], ts: a.ts }));
  for (const e of log) {
    const s = e === made ? null : logStep(e);
    if (!s || mid.some((m) => m.label === s[0] && Math.abs(m.ts - e.ts) < 30 * 60)) continue;
    mid.push({ label: s[0], at: e.at, by: s[2], note: ["Approved", "Reminder sent"].includes(s[0]) ? null : e.note, state: s[1], ts: e.ts });
  }
  mid.sort((a, b) => a.ts - b.ts);
  steps.push(...mid.map(({ ts: _ts, ...s }) => s));

  const cancelled = j.stage === "CANCELLED", closed = j.stage === "CLOSED", store = j.book === "STORE ISSUE";
  if (cancelled) {
    steps.push({ label: "Cancelled", at: j.end_date, by: null, note: null, state: "bad" });
    return steps;
  }
  if (!store && j.md_approved && !mid.some((m) => m.label === "Approved")) {
    steps.push({ label: "Approved", at: j.approval_date, by: null, note: `Ticked in the sheet: ${j.approval_date ? "name and time" : "name and date"} not recorded`, state: "done" });
  } else if (!store && !j.md_approved && !closed) {
    const stopped = j.last_action === "NOT_APPROVED";
    steps.push({ label: j.last_action === "TO_MD" ? "Waiting for MD sir" : stopped ? "Stopped: not approved" : "Waiting for approval",
                 at: null, by: null, note: null, state: stopped ? "bad" : "now" });
  }
  const blank = store || j.md_approved || closed ? "Not filled in the sheet" : null;
  const got = !!j.grn_no || /^(RECEIV|CLOSE)/i.test(j.received ?? "");
  steps.push({ label: "PO", at: null, by: null, note: j.material_po_no ?? blank, state: j.material_po_no ? "done" : "todo" });
  steps.push({ label: "Material received", at: got ? j.grn_date : null, by: null, note: j.grn_no ? `GRN ${j.grn_no}` : j.received ?? blank, state: got ? "done" : "todo" });
  steps.push({ label: "Job closed", at: closed ? j.end_date : null, by: null, note: closed && !j.end_date ? "Date not filled in the sheet" : null, state: closed ? "done" : "todo" });
  return steps;
}

interface ItemRow {
  name: string; norm: string; qty: number | null; um: string | null; rate: number | null; foreign_cur: boolean;
  code: string | null; sure: boolean; set_by: string | null; erp_name: string | null; erp_um: string | null; stock: number | null;
  godowns: { name: string; qty: number }[] | null; cands: { code: string; name: string }[]; job_date: string | null;
}

export async function jobItems(rowId: number): Promise<TraceItem[]> {
  const rows = await prisma.$queryRawUnsafe<ItemRow[]>(
    `WITH i AS (
       SELECT i.*, l.set_by, (l.norm IS NOT NULL) AS linked,
              CASE WHEN i.match = 'code' THEN i.code WHEN l.norm IS NOT NULL THEN l.code ELSE i.code END AS use_code
       FROM trace.job_item i LEFT JOIN trace.item_link l ON l.norm = i.norm WHERE i.row_id = $1)
     SELECT i.name, i.norm, i.qty::float8 AS qty, i.um, i.rate::float8 AS rate, i.foreign_cur, i.use_code AS code,
            (i.match = 'code' OR i.linked) IS TRUE AS sure, i.set_by, e.name AS erp_name, e.um AS erp_um, e.stock::float8 AS stock, e.godowns,
            coalesce((SELECT jsonb_agg(jsonb_build_object('code', c.code, 'name', c.name))
                      FROM trace.item c WHERE c.code IN (SELECT jsonb_array_elements_text(i.cands))), '[]') AS cands,
            (SELECT to_char(job_date, 'YYYY-MM-DD') FROM app.v_job WHERE row_id = $1) AS job_date
     FROM i LEFT JOIN trace.item e ON e.code = i.use_code ORDER BY i.line_no`, rowId);
  if (!rows.length) return [];
  const codes = [...new Set(rows.map((r) => r.code).filter((c): c is string => !!c))];
  const norms = [...new Set(rows.map((r) => r.norm))];
  const [grn, months, past] = await Promise.all([
    prisma.$queryRawUnsafe<(Purchase & { code: string; iso: string })[]>(
      `SELECT code, to_char(grn_date, 'YYYY-MM-DD') AS iso, to_char(grn_date, 'DD-Mon-YY') AS date, vendor, qty::float8 AS qty, rate::float8 AS rate
       FROM trace.grn WHERE code = ANY($1::text[]) ORDER BY grn_date DESC`, codes),
    prisma.$queryRawUnsafe<(StockMonth & { code: string })[]>(
      `SELECT code, to_char(to_date(s.mon, 'YYYY-MM'), 'Mon-YY') AS mon, received::float8 AS received, issued::float8 AS issued, closing::float8 AS closing
       FROM trace.stock_month s WHERE code = ANY($1::text[]) ORDER BY s.mon DESC`, codes),
    prisma.$queryRawUnsafe<(PastJob & { norm: string })[]>(
      `SELECT i.norm, v.job_no, to_char(v.job_date, 'DD-Mon-YY') AS date, i.qty::float8 AS qty, i.um,
              CASE WHEN i.foreign_cur THEN NULL ELSE i.rate::float8 END AS rate, v.stage AS status
       FROM trace.job_item i JOIN app.v_job v ON v.row_id = i.row_id
       WHERE i.norm = ANY($2::text[]) AND i.row_id <> $1 AND v.job_no IS NOT NULL
         AND v.job_date <= (SELECT job_date FROM app.v_job WHERE row_id = $1) ORDER BY v.job_date DESC, v.job_no DESC`, rowId, norms),
  ]);
  return rows.map((r) => {
    const all = grn.filter((g) => g.code === r.code);
    const before = all.find((g) => !r.job_date || g.iso < r.job_date);     // a later GRN can be this very job's purchase
    const pj = past.filter((p) => p.norm === r.norm).map(({ norm: _n, ...p }) => p);
    const pr = pj.find((p) => p.rate != null && p.status !== "CANCELLED");
    const last = before ? { rate: before.rate, date: before.date, from: before.vendor, sure: r.sure }
      : pr ? { rate: pr.rate!, date: pr.date, from: pr.job_no, sure: true } : null;
    const { diff, why } = rateDiff({ now: r.rate, last: last?.rate ?? null, um: r.um, lastUm: before ? r.erp_um : pr?.um ?? null, foreign: r.foreign_cur });
    return {
      name: r.name, norm: r.norm, qty: r.qty, um: r.um, rate: r.rate, code: r.code, erp_name: r.erp_name, erp_um: r.erp_um,
      code_sure: r.sure, set_by: r.set_by, cands: r.cands, last, diff, why,
      stock: r.code ? r.stock ?? 0 : null, godowns: r.godowns ?? [],
      purchases: all.slice(0, 8).map(({ date, vendor, qty, rate }) => ({ date, vendor, qty, rate })),
      months: months.filter((m) => m.code === r.code).map(({ code: _c, ...m }) => m), past: pj.slice(0, 5),
    };
  });
}

export async function searchItems(q: string) {
  const words = q.trim().split(/\s+/).filter(Boolean).slice(0, 6);
  if (!words.length) return [];
  return prisma.$queryRawUnsafe<{ code: string; name: string; um: string | null }[]>(
    `SELECT code, name, um FROM trace.item WHERE ${words.map((_, i) => `(name ILIKE $${i + 1} OR code ILIKE $${i + 1})`).join(" AND ")}
     ORDER BY length(name) LIMIT 12`, ...words.map((w) => `%${w}%`));
}

/** Admin: "this name is this ERP item" (code null = not in ERP). Used for every job with the same name from now on. */
export async function linkItem(norm: string, code: string | null, by: string) {
  if (!norm.trim()) throw new HttpError(400, "Item name missing");
  if (code) {
    const [e] = await prisma.$queryRawUnsafe<{ code: string }[]>(`SELECT code FROM trace.item WHERE code = $1`, code);
    if (!e) throw new HttpError(400, "This item code is not in ERP");
  }
  await prisma.$executeRawUnsafe(
    `INSERT INTO trace.item_link (norm, code, set_by) VALUES ($1, $2, $3)
     ON CONFLICT (norm) DO UPDATE SET code = EXCLUDED.code, set_by = EXCLUDED.set_by, set_at = now()`, norm, code, by);
  return { ok: true };
}
