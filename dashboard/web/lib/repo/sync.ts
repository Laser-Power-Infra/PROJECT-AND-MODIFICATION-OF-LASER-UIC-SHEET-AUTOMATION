import { one, q } from "@/lib/db";

export interface SyncRun {
  id: number;
  kind: string;
  trigger: string | null;
  started_at: string;
  finished_at: string | null;
  ok: boolean | null;
  rows_new: number | null;
  rows_changed: number | null;
  rows_gone: number | null;
  message: string | null;
}

export function lastSheetSync() {
  return one<SyncRun>(`SELECT * FROM core.sync_run WHERE kind = 'sheet' AND ok IS NOT NULL ORDER BY id DESC LIMIT 1`);
}

export function syncRuns(limit = 60) {
  return q<SyncRun>(`SELECT * FROM core.sync_run ORDER BY id DESC LIMIT ${limit}`);
}

export function requestSync(kind: "sheet" | "erp", user: string) {
  return q(`INSERT INTO core.sync_request (kind, requested_by) VALUES ($1, $2)`, [kind, user]);
}

export function pendingSyncRequest() {
  return one<{ n: number }>(`SELECT count(*)::int AS n FROM core.sync_request WHERE picked_at IS NULL`);
}

export function recentEdits(limit = 100) {
  return q<{
    id: number; edited_at: string; edited_by: string | null; action: string; column_key: string | null;
    old_value: string | null; new_value: string | null; tab_title: string; tab_slug: string; row_key: string; row_no: number | null;
  }>(
    `SELECT e.id, e.edited_at, e.edited_by, e.action, e.column_key, e.old_value, e.new_value, t.title AS tab_title, t.slug AS tab_slug,
            r.row_key, r.row_no
     FROM core.cell_edit e JOIN core.sheet_tab t ON t.id = e.tab_id LEFT JOIN core.sheet_row r ON r.id = e.row_id
     ORDER BY e.id DESC LIMIT ${limit}`,
  );
}

/** Latest WhatsApp-bot activity (the bot writes 'WA SYNC LOG' in the sheet; we read the mirror). */
export function botActivity(limit = 10) {
  return q<Record<string, string>>(
    `SELECT (r.data || r.overrides) AS v FROM core.sheet_row r JOIN core.sheet_tab t ON t.id = r.tab_id
     WHERE t.title = 'WA SYNC LOG' AND NOT r.hidden ORDER BY r.row_no DESC NULLS FIRST LIMIT ${limit}`,
  ).then((rows) => rows.map((r) => (r as unknown as { v: Record<string, string> }).v));
}
