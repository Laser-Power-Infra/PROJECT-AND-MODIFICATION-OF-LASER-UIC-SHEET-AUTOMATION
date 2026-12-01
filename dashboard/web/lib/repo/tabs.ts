import { one, q } from "@/lib/db";
import type { Tab } from "@/lib/types";

const COLS = `id, gid, title, slug, grp, sort, header_row, key_column, columns, preamble, row_count, in_sheet, last_synced_at`;

export function listTabs(): Promise<Tab[]> {
  return q<Tab>(`SELECT ${COLS} FROM core.sheet_tab WHERE in_sheet ORDER BY sort, title`);
}

export function getTab(slug: string): Promise<Tab | null> {
  return one<Tab>(`SELECT ${COLS} FROM core.sheet_tab WHERE slug = $1`, [slug]);
}

export interface TabStats {
  rows: number;
  edited_rows: number;
  added_rows: number;
  gone_rows: number;
  hidden_rows: number;
  edits_7d: number;
}

export async function tabStats(tabId: number): Promise<TabStats> {
  const r = await one<TabStats>(
    `SELECT count(*) FILTER (WHERE NOT hidden)::int AS rows,
            count(*) FILTER (WHERE overrides <> '{}'::jsonb AND NOT hidden)::int AS edited_rows,
            count(*) FILTER (WHERE origin = 'dashboard' AND NOT hidden)::int AS added_rows,
            count(*) FILTER (WHERE NOT in_sheet AND origin = 'sheet')::int AS gone_rows,
            count(*) FILTER (WHERE hidden)::int AS hidden_rows,
            (SELECT count(*)::int FROM core.cell_edit e WHERE e.tab_id = $1 AND e.edited_at > now() - interval '7 days') AS edits_7d
     FROM core.sheet_row WHERE tab_id = $1`,
    [tabId],
  );
  return r!;
}

/** Value distribution of every column (for auto charts): [{key, value, n}] - small, low-cardinality picks done by caller. */
export function columnDistribution(tabId: number) {
  return q<{ key: string; value: string; n: number }>(
    `SELECT e.key, upper(btrim(e.value)) AS value, count(*)::int AS n
     FROM core.sheet_row r, jsonb_each_text(r.data || r.overrides) e
     WHERE r.tab_id = $1 AND NOT r.hidden AND btrim(e.value) <> ''
     GROUP BY 1, 2`,
    [tabId],
  );
}
