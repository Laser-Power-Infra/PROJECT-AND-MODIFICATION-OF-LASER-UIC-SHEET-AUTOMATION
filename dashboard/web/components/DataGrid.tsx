"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Column, Row, RowView } from "@/lib/types";

type Stage = { key: string; label: string };

/**
 * Editable grid for one sheet tab.
 *  - ✎ on a row (or double-click) opens a form with every field of that row; one Save stores all changes.
 *  - Single click on a cell edits it in place (Enter = save, Shift+Enter = new line, Esc = cancel).
 *  - Purple cell = changed in the dashboard (hover shows the sheet value, ↺ reverts). The Google Sheet is never changed.
 */
export default function DataGrid({
  slug, columns, keyColumn, initialQ = "", initialStage = "", defaultCols = null, stages = [],
}: {
  slug: string; columns: Column[]; keyColumn: string | null; initialQ?: string; initialStage?: string;
  defaultCols?: string[] | null; stages?: Stage[];
}) {
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(50);
  const [q, setQ] = useState(initialQ);
  const [qLive, setQLive] = useState(initialQ);
  const [stage, setStage] = useState(initialStage);
  const [sort, setSort] = useState<string | undefined>();
  const [dir, setDir] = useState<"asc" | "desc">("desc");
  const [view, setView] = useState<RowView>("all");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [showFilters, setShowFilters] = useState(false);
  const [shown, setShown] = useState<string[] | null>(defaultCols);
  const [colsOpen, setColsOpen] = useState(false);
  const [form, setForm] = useState<Row | "new" | null>(null);
  const [loading, setLoading] = useState(false);
  const [toast, setToast] = useState<{ text: string; bad?: boolean } | null>(null);
  const [editing, setEditing] = useState<{ id: number; key: string } | null>(null);
  const [draft, setDraft] = useState("");
  const storeKey = `pmd:cols:${slug}`;

  useEffect(() => {
    try {
      const v = localStorage.getItem(storeKey);
      if (v) setShown(JSON.parse(v));
    } catch { /* storage blocked */ }
  }, [storeKey]);

  function saveShown(next: string[] | null) {
    setShown(next);
    try {
      if (next) localStorage.setItem(storeKey, JSON.stringify(next));
      else localStorage.removeItem(storeKey);
    } catch { /* storage blocked */ }
  }

  function say(text: string, bad = false) {
    setToast({ text, bad });
    setTimeout(() => setToast(null), bad ? 5000 : 2000);
  }

  useEffect(() => {
    const t = setTimeout(() => { setQ(qLive); setPage(1); }, 300);
    return () => clearTimeout(t);
  }, [qLive]);

  const params = useMemo(() => {
    const sp = new URLSearchParams({ page: String(page), size: String(size), dir, view });
    if (q) sp.set("q", q);
    if (sort) sp.set("sort", sort);
    if (stage) sp.set("stage", stage);
    const f = Object.fromEntries(Object.entries(filters).filter(([, v]) => v.trim()));
    if (Object.keys(f).length) sp.set("f", JSON.stringify(f));
    return sp;
  }, [page, size, dir, view, q, sort, stage, filters]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await fetch(`/api/tabs/${slug}/rows?${params}`);
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || "Could not load rows");
      setRows(j.rows);
      setTotal(j.total);
    } catch (e) {
      say((e as Error).message, true);
    } finally {
      setLoading(false);
    }
  }, [slug, params]);

  useEffect(() => { load(); }, [load]);

  async function patch(id: number, body: object, okText = "Saved ✓") {
    const r = await fetch(`/api/rows/${id}`, { method: "PATCH", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json();
    if (!r.ok) { say(j.error || "Save failed", true); return false; }
    setRows((rs) => rs.map((x) => (x.id === id ? j : x)));
    say(okText);
    return true;
  }

  function startEdit(r: Row, key: string) {
    setEditing({ id: r.id, key });
    setDraft(r.overrides[key] ?? r.data[key] ?? "");
  }

  async function commit() {
    if (!editing) return;
    const { id, key } = editing;
    setEditing(null);
    const r = rows.find((x) => x.id === id);
    if (!r || (r.overrides[key] ?? r.data[key] ?? "") === draft) return;
    await patch(id, { key, value: draft });
  }

  function headerClick(key: string) {
    if (sort === key) setDir((d) => (d === "asc" ? "desc" : "asc"));
    else { setSort(key); setDir("asc"); }
    setPage(1);
  }

  function resetAll() {
    setQLive(""); setStage(""); setFilters({}); setView("all"); setSort(undefined); setDir("desc"); setPage(1);
  }

  // key column first (sticky), then the chosen columns in sheet order
  const keyCol = columns.find((c) => c.key === keyColumn);
  const visible = columns.filter((c) => c !== keyCol && (!shown || shown.includes(c.key)));
  const pages = Math.max(1, Math.ceil(total / size));
  const csvHref = `/api/tabs/${slug}/rows?${new URLSearchParams({ ...Object.fromEntries(params), format: "csv" })}`;
  const anyFilter = !!(q || stage || view !== "all" || Object.values(filters).some((v) => v.trim()));

  function cell(r: Row, c: Column, sticky = false) {
    const edited = c.key in r.overrides;
    const val = r.overrides[c.key] ?? r.data[c.key] ?? "";
    const isEditing = editing?.id === r.id && editing.key === c.key;
    const base = `${edited ? "cell-edited" : ""} ${sticky ? "sticky left-0 z-[5] bg-white font-semibold" : ""}`;
    const tip = edited ? `Sheet value: ${r.data[c.key] || "(blank)"}\nChanged by ${r.edited_by ?? "?"}` : val.length > 30 ? val : undefined;
    if (c.type === "bool") {
      const on = val.toUpperCase() === "TRUE";
      return (
        <td key={c.key} className={`px-3 py-2 text-center ${base}`} title={tip}>
          <input type="checkbox" className="h-4 w-4 cursor-pointer" checked={on} onChange={() => patch(r.id, { key: c.key, value: on ? "FALSE" : "TRUE" })} />
        </td>
      );
    }
    return (
      <td
        key={c.key}
        className={`relative max-w-[280px] cursor-text px-3 py-2 ${base} ${c.type === "number" ? "text-right tabular-nums" : ""}`}
        title={tip}
        onClick={() => !isEditing && startEdit(r, c.key)}
      >
        {isEditing ? (
          <textarea
            autoFocus
            className="input absolute left-0 top-0 z-20 min-h-[70px] w-[340px] shadow-xl"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commit}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); commit(); }
              if (e.key === "Escape") setEditing(null);
            }}
          />
        ) : null}
        <div className="truncate">{val || <span className="text-gray-300">—</span>}</div>
        {edited && !isEditing ? (
          <button className="absolute right-1 top-1 rounded bg-white px-1 text-[11px] shadow" title="Undo: back to sheet value"
            onClick={(e) => { e.stopPropagation(); patch(r.id, { revert: c.key }, "Back to sheet value"); }}>↺</button>
        ) : null}
      </td>
    );
  }

  return (
    <div className="panel overflow-hidden">
      {/* quick filters */}
      {stages.length ? (
        <div className="flex flex-wrap items-center gap-2 border-b line px-3 py-2">
          <span className="text-xs muted">Show:</span>
          {stages.map((s) => (
            <button key={s.key} className={`chip ${stage === s.key ? "chip-on" : ""}`} onClick={() => { setStage(s.key); setPage(1); }}>{s.label}</button>
          ))}
        </div>
      ) : null}

      {/* toolbar */}
      <div className="flex flex-wrap items-center gap-2 border-b line px-3 py-2">
        <div className="relative">
          <span className="pointer-events-none absolute left-2.5 top-1.5 text-gray-400">🔍</span>
          <input className="input w-72 pl-8" placeholder="Search job no, machine, work…" value={qLive} onChange={(e) => setQLive(e.target.value)} />
        </div>
        <button className="btn btn-primary" onClick={() => setForm("new")}>＋ Add row</button>
        <button className={`btn ${showFilters ? "chip-on" : ""}`} onClick={() => setShowFilters((s) => !s)}>Filter by column</button>
        <div className="relative">
          <button className="btn" onClick={() => setColsOpen((o) => !o)}>Columns ({visible.length + (keyCol ? 1 : 0)}/{columns.length})</button>
          {colsOpen ? (
            <div className="panel absolute z-30 mt-1 max-h-96 w-80 overflow-y-auto p-3 shadow-xl">
              <div className="mb-2 flex gap-3 text-xs">
                <button className="accent" onClick={() => saveShown(null)}>Show all</button>
                <button className="accent" onClick={() => saveShown(defaultCols)}>Default</button>
                <button className="ml-auto muted" onClick={() => setColsOpen(false)}>Close ✕</button>
              </div>
              {columns.map((c) => (
                <label key={c.key} className="flex items-center gap-2 py-1 text-[13px]">
                  <input type="checkbox" disabled={c === keyCol} checked={c === keyCol || !shown || shown.includes(c.key)}
                    onChange={() => {
                      const cur = shown ?? columns.map((x) => x.key);
                      saveShown(cur.includes(c.key) ? cur.filter((k) => k !== c.key) : [...cur, c.key]);
                    }} />
                  <span className="truncate">{c.key}</span>
                </label>
              ))}
            </div>
          ) : null}
        </div>
        <select className="input" value={view} onChange={(e) => { setView(e.target.value as RowView); setPage(1); }}>
          <option value="all">All rows</option>
          <option value="edited">Changed in dashboard</option>
          <option value="added">Added in dashboard</option>
          <option value="gone">Removed from sheet</option>
          <option value="hidden">Hidden rows</option>
        </select>
        {anyFilter ? <button className="btn" onClick={resetAll}>✕ Clear filters</button> : null}
        <a className="btn" href={csvHref}>⤓ Excel (CSV)</a>
        <span className="ml-auto text-[13px] muted">{loading ? "Loading…" : `${total.toLocaleString("en-IN")} rows`}</span>
      </div>

      {/* table */}
      <div className="max-h-[72vh] overflow-auto">
        <table className="grid-table w-max min-w-full border-separate border-spacing-0 text-[13px]">
          <thead className="sticky top-0 z-10 bg-gray-50">
            <tr>
              <th className="sticky left-0 z-20 w-10 bg-gray-50 px-2 py-2" />
              {keyCol ? <Th c={keyCol} sort={sort} dir={dir} onClick={headerClick} sticky /> : null}
              {visible.map((c) => <Th key={c.key} c={c} sort={sort} dir={dir} onClick={headerClick} />)}
            </tr>
            {showFilters ? (
              <tr>
                <th className="sticky left-0 z-20 bg-gray-50" />
                {[...(keyCol ? [keyCol] : []), ...visible].map((c) => (
                  <th key={c.key} className="bg-gray-50 px-2 py-1">
                    <input className="input w-full min-w-[100px] py-1 text-[12px] font-normal" placeholder="contains… / (blank)"
                      value={filters[c.key] ?? ""} onChange={(e) => { setFilters((f) => ({ ...f, [c.key]: e.target.value })); setPage(1); }} />
                  </th>
                ))}
              </tr>
            ) : null}
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="group align-top" onDoubleClick={() => setForm(r)}>
                <td className="sticky left-0 z-[5] bg-white px-2 py-2 text-center">
                  <button className="rounded-md px-1.5 py-0.5 text-[13px] hover:bg-[var(--accent-soft)]" title="Open full row to view / edit" onClick={() => setForm(r)}>✎</button>
                  {r.origin === "dashboard" ? <div className="badge mt-1" style={{ color: "var(--edited-line)" }}>NEW</div> : null}
                  {!r.in_sheet && r.origin === "sheet" ? <div className="badge mt-1" style={{ color: "var(--bad)" }} title="No longer in the Google Sheet">gone</div> : null}
                </td>
                {keyCol ? cell(r, keyCol, true) : null}
                {visible.map((c) => cell(r, c))}
              </tr>
            ))}
            {!rows.length && !loading ? (
              <tr><td colSpan={visible.length + 2} className="px-3 py-10 text-center muted">No rows match. {anyFilter ? <button className="accent" onClick={resetAll}>Clear filters</button> : null}</td></tr>
            ) : null}
          </tbody>
        </table>
      </div>

      {/* pager */}
      <div className="flex flex-wrap items-center gap-2 border-t line px-3 py-2 text-[13px]">
        <button className="btn" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>‹ Previous</button>
        <span>Page <b>{page}</b> of {pages}</span>
        <button className="btn" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next ›</button>
        <select className="input" value={size} onChange={(e) => { setSize(Number(e.target.value)); setPage(1); }}>
          {[25, 50, 100, 250, 500].map((n) => <option key={n} value={n}>{n} rows per page</option>)}
        </select>
        <span className="ml-auto text-xs muted">Click a cell to edit · ✎ opens the full row · purple = changed here (sheet not touched)</span>
      </div>

      {form ? (
        <RowForm
          slug={slug}
          columns={columns}
          keyColumn={keyColumn}
          row={form === "new" ? null : form}
          onClose={() => setForm(null)}
          onSaved={(row, isNew) => {
            setForm(null);
            if (isNew) { say("Row added ✓"); setView("added"); setPage(1); load(); }
            else { setRows((rs) => rs.map((x) => (x.id === row.id ? row : x))); say("Saved ✓"); }
          }}
          onHide={async (row) => { if (await patch(row.id, { hidden: !row.hidden }, row.hidden ? "Row restored" : "Row hidden")) { setForm(null); load(); } }}
        />
      ) : null}

      {toast ? (
        <div className="fixed bottom-5 left-1/2 z-50 -translate-x-1/2 rounded-lg px-4 py-2 text-sm font-medium text-white shadow-lg"
          style={{ background: toast.bad ? "var(--bad)" : "#111827" }}>{toast.text}</div>
      ) : null}
    </div>
  );
}

function Th({ c, sort, dir, onClick, sticky = false }: { c: Column; sort?: string; dir: string; onClick: (k: string) => void; sticky?: boolean }) {
  return (
    <th
      className={`max-w-[280px] cursor-pointer select-none whitespace-nowrap bg-gray-50 px-3 py-2 text-left text-[12px] font-semibold text-gray-700 hover:text-[var(--accent)] ${sticky ? "sticky left-10 z-20" : ""}`}
      onClick={() => onClick(c.key)}
      title={`Sort by ${c.key}`}
    >
      {c.key} <span className="text-gray-400">{sort === c.key ? (dir === "asc" ? "▲" : "▼") : "↕"}</span>
    </th>
  );
}

/** Full-row form (side panel) for viewing / editing / adding a row. */
function RowForm({
  slug, columns, keyColumn, row, onClose, onSaved, onHide,
}: {
  slug: string; columns: Column[]; keyColumn: string | null; row: Row | null;
  onClose: () => void; onSaved: (row: Row, isNew: boolean) => void; onHide: (row: Row) => void;
}) {
  const start = useMemo(() => {
    const v: Record<string, string> = {};
    for (const c of columns) v[c.key] = row ? (row.overrides[c.key] ?? row.data[c.key] ?? "") : "";
    return v;
  }, [columns, row]);
  const [values, setValues] = useState(start);
  const [find, setFind] = useState("");
  const [onlyFilled, setOnlyFilled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => { first.current?.focus(); }, []);

  const changed = Object.keys(values).filter((k) => values[k] !== start[k]);
  const title = row ? ((keyColumn && (row.overrides[keyColumn] ?? row.data[keyColumn])) || (row.row_no ? `Sheet row ${row.row_no}` : "New row")) : "Add new row";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function save() {
    setBusy(true); setErr(null);
    try {
      let r: Response;
      if (row) {
        if (!changed.length) return onClose();
        r = await fetch(`/api/rows/${row.id}`, { method: "PATCH", headers: { "content-type": "application/json" },
          body: JSON.stringify({ values: Object.fromEntries(changed.map((k) => [k, values[k]])) }) });
      } else {
        r = await fetch(`/api/tabs/${slug}/rows`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ values }) });
      }
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || "Save failed");
      onSaved(j, !row);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const f = find.trim().toLowerCase();
  const list = columns.filter((c) => (!f || c.key.toLowerCase().includes(f) || (values[c.key] ?? "").toLowerCase().includes(f)) && (!onlyFilled || values[c.key]));

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/30" onClick={onClose}>
      <div className="flex h-full w-full max-w-xl flex-col bg-white shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="border-b line px-5 py-4">
          <div className="flex items-start gap-3">
            <div className="min-w-0">
              <div className="text-xs muted">{row ? (row.row_no ? `Google Sheet row ${row.row_no}` : "Added in dashboard") : "Saved in the dashboard only"}</div>
              <h3 className="truncate text-lg font-semibold">{title}</h3>
            </div>
            <button className="btn ml-auto" onClick={onClose}>✕</button>
          </div>
          <div className="mt-3 flex items-center gap-2">
            <input className="input flex-1" placeholder="Find a field…" value={find} onChange={(e) => setFind(e.target.value)} />
            {row ? <label className="flex items-center gap-1 text-xs muted"><input type="checkbox" checked={onlyFilled} onChange={(e) => setOnlyFilled(e.target.checked)} /> only filled</label> : null}
          </div>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto px-5 py-4">
          {list.map((c, i) => {
            const sheetVal = row?.data[c.key] ?? "";
            const differs = row && values[c.key] !== sheetVal;
            const long = c.type === "text" && ((values[c.key] ?? "").length > 50 || /DESCRIPTION|DETAILS|REMARK|COMMENT|STAGE/i.test(c.key));
            return (
              <label key={c.key} className="block">
                <div className="mb-1 flex items-center gap-2 text-[12px] font-semibold text-gray-700">
                  {c.key}
                  {c.key === keyColumn ? <span className="badge accent">ID</span> : null}
                  {differs ? <span className="badge" style={{ color: "var(--edited-line)" }}>changed</span> : null}
                  {differs ? (
                    <button type="button" className="ml-auto text-[11px] font-normal accent" onClick={(e) => { e.preventDefault(); setValues((v) => ({ ...v, [c.key]: sheetVal })); }}>
                      ↺ use sheet value
                    </button>
                  ) : null}
                </div>
                {c.type === "bool" ? (
                  <select className="input w-40" value={(values[c.key] ?? "").toUpperCase()} onChange={(e) => setValues((v) => ({ ...v, [c.key]: e.target.value }))}>
                    <option value="">—</option>
                    <option value="TRUE">Yes (TRUE)</option>
                    <option value="FALSE">No (FALSE)</option>
                  </select>
                ) : long ? (
                  <textarea className={`input min-h-[72px] w-full ${differs ? "cell-edited" : ""}`} value={values[c.key] ?? ""} onChange={(e) => setValues((v) => ({ ...v, [c.key]: e.target.value }))} />
                ) : (
                  <input
                    ref={i === 0 ? first : undefined}
                    className={`input w-full ${differs ? "cell-edited" : ""} ${c.type === "number" ? "tabular-nums" : ""}`}
                    placeholder={c.type === "date" ? "e.g. 01-Dec-26" : ""}
                    inputMode={c.type === "number" ? "decimal" : undefined}
                    value={values[c.key] ?? ""}
                    onChange={(e) => setValues((v) => ({ ...v, [c.key]: e.target.value }))}
                  />
                )}
                {differs && sheetVal ? <div className="mt-0.5 text-[11px] muted">In sheet: {sheetVal}</div> : null}
              </label>
            );
          })}
          {!list.length ? <div className="muted">No field matches.</div> : null}
        </div>

        <div className="flex items-center gap-2 border-t line px-5 py-3">
          {row ? (
            <button className="btn" onClick={() => (row.hidden || confirm("Hide this row in the dashboard? (Google Sheet is not changed)")) && onHide(row)}>
              {row.hidden ? "Restore row" : "Hide row"}
            </button>
          ) : null}
          {err ? <span className="text-xs" style={{ color: "var(--bad)" }}>{err}</span> : null}
          <span className="ml-auto text-xs muted">{row ? `${changed.length} change${changed.length === 1 ? "" : "s"}` : ""}</span>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || (!!row && !changed.length)} onClick={save}>{busy ? "Saving…" : row ? "Save changes" : "Add row"}</button>
        </div>
      </div>
    </div>
  );
}
