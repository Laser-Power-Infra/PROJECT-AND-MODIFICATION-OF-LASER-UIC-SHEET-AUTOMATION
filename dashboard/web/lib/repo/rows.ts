import { randomUUID } from "crypto";
import { q, tx } from "@/lib/db";
import type { Column, Row, RowQuery, Tab } from "@/lib/types";

const VAL = `(r.data || r.overrides)`;
const MAX_VALUE = 50_000;

function sortExpr(col: Column | undefined, p: (v: unknown) => string): string {
  if (!col) return "r.row_no";
  const v = `${VAL}->>${p(col.key)}`;
  if (col.type === "date") return `core.to_date(${v})`;
  if (col.type === "number") return `core.to_num(${v})`;
  return `lower(${v})`;
}

/** Paged rows of one tab with search, per-column filters, sort and view (all/edited/added/gone/hidden). */
export async function listRows(tab: Tab, o: RowQuery): Promise<{ rows: Row[]; total: number }> {
  const params: unknown[] = [tab.id];
  const p = (v: unknown) => {
    params.push(v);
    return `$${params.length}`;
  };
  const where = ["r.tab_id = $1"];
  switch (o.view ?? "all") {
    case "edited": where.push("r.overrides <> '{}'::jsonb", "NOT r.hidden"); break;
    case "added": where.push("r.origin = 'dashboard'", "NOT r.hidden"); break;
    case "gone": where.push("NOT r.in_sheet", "r.origin = 'sheet'"); break;
    case "hidden": where.push("r.hidden"); break;
    default: where.push("NOT r.hidden");
  }
  if (o.q?.trim()) where.push(`${VAL}::text ILIKE ${p(`%${o.q.trim()}%`)}`);
  if (o.stage) where.push(`r.id IN (SELECT row_id FROM app.v_job WHERE tab_id = $1 AND stage = ${p(o.stage)})`);
  const known = new Map(tab.columns.map((c) => [c.key, c]));
  for (const [k, v] of Object.entries(o.filters ?? {})) {
    if (!known.has(k) || !v.trim()) continue;
    if (v.trim() === "(blank)") where.push(`coalesce(btrim(${VAL}->>${p(k)}), '') = ''`);
    else where.push(`${VAL}->>${p(k)} ILIKE ${p(`%${v.trim()}%`)}`);
  }
  const whereSql = where.join(" AND ");
  const countParams = [...params];
  const col = o.sort ? known.get(o.sort) : undefined;
  const dir = o.dir === "asc" ? "ASC" : "DESC";
  const order = col
    ? `${sortExpr(col, p)} ${dir} NULLS LAST, r.row_no DESC NULLS FIRST`
    : `r.row_no ${dir} NULLS FIRST, r.id DESC`;
  const size = Math.min(Math.max(o.size, 1), 10_000);
  const sql = `SELECT r.id, r.row_no, r.row_key, r.origin, r.in_sheet, r.hidden, r.data, r.overrides, r.edited_at, r.edited_by
               FROM core.sheet_row r WHERE ${whereSql} ORDER BY ${order}
               LIMIT ${size} OFFSET ${Math.max(o.page - 1, 0) * size}`;
  const [rows, cnt] = await Promise.all([
    q<Row>(sql, params),
    q<{ n: number }>(`SELECT count(*)::int AS n FROM core.sheet_row r WHERE ${whereSql}`, countParams),
  ]);
  return { rows, total: cnt[0]?.n ?? 0 };
}

function checkKey(tab: Tab, key: string) {
  if (!tab.columns.some((c) => c.key === key)) throw new HttpError(400, `Unknown column: ${key}`);
}

export class HttpError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function loadRow(c: { query: (s: string, p: unknown[]) => Promise<{ rows: unknown[] }> }, id: number) {
  const r = await c.query(
    `SELECT r.*, t.columns FROM core.sheet_row r JOIN core.sheet_tab t ON t.id = r.tab_id WHERE r.id = $1 FOR UPDATE OF r`,
    [id],
  );
  const row = r.rows[0] as (Row & { tab_id: number; columns: Column[] }) | undefined;
  if (!row) throw new HttpError(404, "Row not found");
  return row;
}

/** Edit one cell. */
export function updateCell(id: number, key: string, value: string, user: string): Promise<Row> {
  return updateCells(id, { [key]: value }, user);
}

/** Edit several cells of one row in one transaction (row form "Save").
 *  A value equal to the sheet value removes the override (cell goes back to "as in sheet"). */
export function updateCells(id: number, values: Record<string, string>, user: string): Promise<Row> {
  return tx(async (c) => {
    const row = await loadRow(c, id);
    const keys = new Set(row.columns.map((col) => col.key));
    const overrides = { ...row.overrides };
    let changed = 0;
    for (const [key, raw] of Object.entries(values)) {
      const value = String(raw ?? "");
      if (!keys.has(key)) throw new HttpError(400, `Unknown column: ${key}`);
      if (value.length > MAX_VALUE) throw new HttpError(400, "Value too long");
      const old = overrides[key] ?? row.data[key] ?? "";
      if (old === value) continue;
      if (value === (row.data[key] ?? "")) delete overrides[key];
      else overrides[key] = value;
      changed++;
      await c.query(
        `INSERT INTO core.cell_edit (row_id, tab_id, column_key, old_value, new_value, action, edited_by)
         VALUES ($1,$2,$3,$4,$5,'edit',$6)`,
        [id, row.tab_id, key, old, value, user],
      );
    }
    if (!changed) return row;
    const r = await c.query(
      `UPDATE core.sheet_row SET overrides = $2::jsonb, edited_at = now(), edited_by = $3 WHERE id = $1
       RETURNING id, row_no, row_key, origin, in_sheet, hidden, data, overrides, edited_at, edited_by`,
      [id, JSON.stringify(overrides), user],
    );
    return r.rows[0] as Row;
  });
}

/** Drop the dashboard edit of one cell (back to the sheet value). */
export function revertCell(id: number, key: string, user: string): Promise<Row> {
  return tx(async (c) => {
    const row = await loadRow(c, id);
    if (!(key in row.overrides)) return row;
    const r = await c.query(
      `UPDATE core.sheet_row SET overrides = overrides - $2::text, edited_at = now(), edited_by = $3 WHERE id = $1
       RETURNING id, row_no, row_key, origin, in_sheet, hidden, data, overrides, edited_at, edited_by`,
      [id, key, user],
    );
    await c.query(
      `INSERT INTO core.cell_edit (row_id, tab_id, column_key, old_value, new_value, action, edited_by)
       VALUES ($1,$2,$3,$4,$5,'revert',$6)`,
      [id, row.tab_id, key, row.overrides[key], row.data[key] ?? "", user],
    );
    return r.rows[0] as Row;
  });
}

export function setHidden(id: number, hidden: boolean, user: string): Promise<Row> {
  return tx(async (c) => {
    const row = await loadRow(c, id);
    const r = await c.query(
      `UPDATE core.sheet_row SET hidden = $2, edited_at = now(), edited_by = $3 WHERE id = $1
       RETURNING id, row_no, row_key, origin, in_sheet, hidden, data, overrides, edited_at, edited_by`,
      [id, hidden, user],
    );
    await c.query(
      `INSERT INTO core.cell_edit (row_id, tab_id, action, edited_by) VALUES ($1,$2,$3,$4)`,
      [id, row.tab_id, hidden ? "hide_row" : "restore_row", user],
    );
    return r.rows[0] as Row;
  });
}

/** New row created in the dashboard (kept apart from sheet rows: origin = 'dashboard'). */
export function addRow(tab: Tab, values: Record<string, string>, user: string): Promise<Row> {
  const clean: Record<string, string> = {};
  for (const [k, v] of Object.entries(values)) {
    checkKey(tab, k);
    const s = String(v ?? "");
    if (s.length > MAX_VALUE) throw new HttpError(400, "Value too long");
    if (s.trim()) clean[k] = s;
  }
  if (!Object.keys(clean).length) throw new HttpError(400, "Fill at least one field");
  return tx(async (c) => {
    const r = await c.query(
      `INSERT INTO core.sheet_row (tab_id, row_key, row_no, data, overrides, origin, in_sheet, edited_at, edited_by)
       VALUES ($1, $2, NULL, '{}'::jsonb, $3::jsonb, 'dashboard', false, now(), $4)
       RETURNING id, row_no, row_key, origin, in_sheet, hidden, data, overrides, edited_at, edited_by`,
      [tab.id, `new:${randomUUID()}`, JSON.stringify(clean), user],
    );
    const row = r.rows[0] as Row;
    await c.query(
      `INSERT INTO core.cell_edit (row_id, tab_id, action, new_value, edited_by) VALUES ($1,$2,'add_row',$3,$4)`,
      [row.id, tab.id, JSON.stringify(clean), user],
    );
    return row;
  });
}
