export type ColType = "text" | "date" | "number" | "bool";

export interface Column {
  key: string;
  header: string;
  idx: number;
  letter: string;
  type: ColType;
  filled: number;
}

export interface Tab {
  id: number;
  gid: number;
  title: string;
  slug: string;
  grp: string;
  sort: number;
  header_row: number;
  key_column: string | null;
  columns: Column[];
  preamble: string[][];
  row_count: number;
  in_sheet: boolean;
  last_synced_at: string | null;
}

export interface Row {
  id: number;
  row_no: number | null;
  row_key: string;
  origin: "sheet" | "dashboard";
  in_sheet: boolean;
  hidden: boolean;
  data: Record<string, string>;
  overrides: Record<string, string>;
  edited_at: string | null;
  edited_by: string | null;
}

export type RowView = "all" | "edited" | "added" | "gone" | "hidden";

export interface RowQuery {
  page: number;
  size: number;
  q?: string;
  sort?: string;
  dir?: "asc" | "desc";
  view?: RowView;
  filters?: Record<string, string>;
  stage?: string;              // job registers only: PENDING MD APPROVAL | OPEN | CLOSED | CANCELLED
}
