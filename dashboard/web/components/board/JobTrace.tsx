"use client";
import { useEffect, useState } from "react";
import type { Step, TraceItem } from "@/lib/repo/trace";

const num = (n: number | null | undefined) => (n == null ? "–" : n.toLocaleString("en-IN", { maximumFractionDigits: 2 }));
const rs = (n: number | null | undefined) => (n == null ? "–" : "₹" + num(n));
const DOT: Record<Step["state"], string> = { done: "var(--good)", now: "var(--warn)", bad: "var(--bad)", info: "var(--accent)", todo: "#cbd5e1" };

/** Job from request to close + items with last price, new price, difference and stock. Same for every login. */
export default function JobTrace({ rowId, role, tick }: { rowId: number; role: string; tick: number }) {
  const [d, setD] = useState<{ steps: Step[]; items: TraceItem[] } | null>(null);
  const [err, setErr] = useState("");
  const [again, setAgain] = useState(0);
  useEffect(() => {
    let live = true;
    fetch(`/api/jobs/${rowId}/trace`)
      .then(async (r) => { const b = await r.json(); if (!r.ok) throw new Error(b.error || "Failed"); return b; })
      .then((b) => { if (live) { setD(b); setErr(""); } })
      .catch((e: Error) => { if (live) setErr(e.message); });
    return () => { live = false; };
  }, [rowId, tick, again]);
  if (err) return <div className="text-[12px]" style={{ color: "var(--bad)" }}>Could not load the job trace: {err}</div>;
  if (!d) return <div className="text-[12px] muted">Loading…</div>;
  return (
    <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
      <section className="panel p-4">
        <h3 className="mb-3 text-[13px] font-semibold">Job trace</h3>
        <ol>
          {d.steps.map((s, i) => (
            <li key={i} className="relative pb-3 pl-5 last:pb-0">
              {i < d.steps.length - 1 ? <span className="absolute left-[5px] top-3 h-full w-px bg-[var(--line)]" /> : null}
              <span className="absolute left-0 top-[5px] h-[11px] w-[11px] rounded-full border-2"
                style={{ borderColor: DOT[s.state], background: s.state === "todo" ? "#fff" : DOT[s.state] }} />
              <div className={`text-[13px] font-medium ${s.state === "todo" ? "muted" : ""}`}
                style={s.state === "now" || s.state === "bad" ? { color: DOT[s.state] } : undefined}>{s.label}</div>
              {s.at || s.by ? <div className="text-[12px] tabular-nums">{[s.at, s.by].filter(Boolean).join(" · ")}</div> : null}
              {s.note ? <div className="line-clamp-2 text-[11px] muted" title={s.note}>{s.note}</div> : null}
            </li>
          ))}
        </ol>
      </section>
      <section className="panel min-w-0 p-4">
        <h3 className="text-[13px] font-semibold">Item price and stock</h3>
        {d.items.length ? <Items items={d.items} admin={role === "admin"} reload={() => setAgain((n) => n + 1)} />
          : <div className="text-[12px] muted">No item with a quantity is written in this job.</div>}
      </section>
    </div>
  );
}

function Diff({ i }: { i: TraceItem }) {
  if (i.diff == null || !i.last || i.rate == null) return <span className="text-[11px] muted">{i.why ?? "–"}</span>;
  const txt = i.diff === 0 ? "Same" : `${i.diff > 0 ? "▲" : "▼"} ${num(Math.abs(i.diff))}%`;
  if (!i.last.sure) return <div className="muted"><div>{txt}</div><div className="text-[11px]">Check the item first</div></div>;
  return (
    <div className="font-semibold" style={{ color: i.diff > 0 ? "var(--bad)" : i.diff < 0 ? "var(--good)" : undefined }}>
      <div>{txt}</div>
      {i.diff !== 0 ? <div className="text-[11px] font-normal">{i.diff > 0 ? "+" : "−"}{rs(Math.abs(i.rate - i.last.rate))}</div> : null}
    </div>
  );
}

function Cell({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="min-w-0 tabular-nums md:text-right"><div className="text-[11px] muted">{label}</div>{children}</div>;
}

/** One block per item: name, then price now / last price / difference / stock (2 x 2 on a phone). Click = history. */
function Items({ items, admin, reload }: { items: TraceItem[]; admin: boolean; reload: () => void }) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <div className="text-[13px]">
      {items.map((i, n) => (
        <div key={n} className="border-t line py-3 first:border-t-0">
          <div className="grid gap-x-4 gap-y-2 md:grid-cols-[minmax(0,1fr)_440px]">
            <div className="min-w-0">
              <button type="button" className="cursor-pointer break-words text-left font-medium hover:underline" aria-expanded={open === n} onClick={() => setOpen(open === n ? null : n)}>
                {i.name}
              </button>
              <div className="text-[11px] muted">Qty {num(i.qty)} {i.um}</div>
              {i.code ? (
                <div className="text-[11px]" style={{ color: i.code_sure ? "var(--good)" : "var(--warn)" }}>
                  {i.code_sure ? "ERP item: " : "Maybe: "}{i.erp_name ?? i.code} ({i.code})
                </div>
              ) : null}
              <button type="button" className="accent mt-0.5 cursor-pointer text-[12px] hover:underline" onClick={() => setOpen(open === n ? null : n)}>
                {open === n ? "Hide old price and stock" : "See old price and stock"}
              </button>
            </div>
            <div className="grid grid-cols-2 gap-x-4 gap-y-2 md:grid-cols-[80px_130px_100px_82px]">
              <Cell label="Price now"><span className="font-semibold">{i.why === "Rate is not in rupees" ? num(i.rate) : rs(i.rate)}</span></Cell>
              <Cell label="Last price">
                {i.last ? <>{rs(i.last.rate)}<div className="text-[11px] muted">{i.last.date}</div><div className="truncate text-[11px] muted" title={i.last.from}>{i.last.from}</div></>
                  : <span className="text-[11px] muted">No old record</span>}
              </Cell>
              <Cell label="Difference"><Diff i={i} /></Cell>
              <Cell label="Stock now">
                {i.stock == null ? <span className="text-[11px] muted">Not known</span> : `${num(i.stock)} ${i.erp_um ?? ""}`}
                {i.stock != null && i.stock < 0 ? <div className="text-[11px]" style={{ color: "var(--warn)" }}>Minus in ERP, ask store</div> : null}
              </Cell>
            </div>
          </div>
          {open === n ? <div className="mt-2"><History i={i} admin={admin} reload={reload} /></div> : null}
        </div>
      ))}
    </div>
  );
}

const L = "py-1 pr-3 text-left font-medium";
const R = "py-1 pl-2 text-right font-medium";
const r = "py-1 pl-2 text-right tabular-nums";

function History({ i, admin, reload }: { i: TraceItem; admin: boolean; reload: () => void }) {
  return (
    <div className="space-y-3 rounded-lg bg-[var(--soft)] p-3 text-[12px]">
      {admin ? <Confirm i={i} reload={reload} /> : null}
      <div className="grid gap-5 xl:grid-cols-2">
        <div>
          <div className="mb-1 font-semibold">Old purchases (ERP, since Apr-26)</div>
          {!i.purchases.length ? <div className="muted">No purchase found</div> : (
            <table className="w-full">
              <thead className="text-[11px] muted"><tr><th className={L}>Date</th><th className={L}>Vendor</th><th className={R}>Qty</th><th className={R}>Rate</th></tr></thead>
              <tbody>{i.purchases.map((p, k) => (
                <tr key={k} className="border-t line">
                  <td className="whitespace-nowrap py-1 pr-3">{p.date}</td><td className="py-1 pr-3">{p.vendor}</td><td className={r}>{num(p.qty)}</td><td className={r}>{rs(p.rate)}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </div>
        <div>
          <div className="mb-1 font-semibold">Stock at month end</div>
          {!i.months.length ? <div className="muted">No stock record found</div> : (
            <table className="w-full">
              <thead className="text-[11px] muted"><tr><th className={L}>Month</th><th className={R}>Came in</th><th className={R}>Went out</th><th className={R}>Stock</th></tr></thead>
              <tbody>{i.months.map((m, k) => (
                <tr key={m.mon} className="border-t line">
                  <td className="py-1 pr-3">{m.mon}{k === 0 ? " (till now)" : ""}</td><td className={r}>{num(m.received)}</td><td className={r}>{num(m.issued)}</td><td className={`${r} font-medium`}>{num(m.closing)}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
          {i.godowns.length ? <div className="mt-1 text-[11px] muted">Kept in: {i.godowns.map((g) => `${g.name} (${num(g.qty)})`).join(", ")}</div> : null}
        </div>
      </div>
      {i.past.length ? (
        <div>
          <div className="mb-1 font-semibold">Earlier jobs for the same item</div>
          <ul className="space-y-0.5">{i.past.map((p, k) => (
            <li key={k} className="tabular-nums">{p.job_no} · {p.date ?? "–"} · {num(p.qty)} {p.um} · {p.rate != null ? rs(p.rate) : "rate not written"}</li>
          ))}</ul>
        </div>
      ) : null}
    </div>
  );
}

/** Admin only: say once which ERP item this name is; every job with the same name then uses it. */
function Confirm({ i, reload }: { i: TraceItem; reload: () => void }) {
  const [q, setQ] = useState("");
  const [found, setFound] = useState<{ code: string; name: string }[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const call = async (url: string, init?: RequestInit) => {
    setBusy(true); setErr("");
    try {
      const res = await fetch(url, init);
      const b = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(b.error || "Failed");
      return b;
    } catch (e) { setErr((e as Error).message); return null; }
    finally { setBusy(false); }
  };
  const set = async (code: string | null) => {
    const ok = await call("/api/items", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ norm: i.norm, code }) });
    if (ok) { setFound(null); setQ(""); reload(); }
  };
  if (i.code_sure && !i.set_by) return null;            // the code was written in the request: nothing to confirm
  const list = found ?? (i.set_by ? [] : i.cands);
  return (
    <div className="space-y-2 rounded-lg border line bg-white p-3">
      <div className="flex flex-wrap items-center gap-2">
        {i.set_by ? <span>Set by {i.set_by}: <b>{i.code ? `${i.erp_name} (${i.code})` : "not in ERP"}</b></span> : i.code ? (
          <>
            <span>Is this item <b>{i.erp_name} ({i.code})</b>?</span>
            <button type="button" className="btn" style={{ color: "var(--good)" }} disabled={busy} onClick={() => set(i.code)}>✓ Yes</button>
            <button type="button" className="btn" style={{ color: "var(--bad)" }} disabled={busy} onClick={() => set(null)}>✕ No</button>
          </>
        ) : <span>No ERP item found for this name.</span>}
      </div>
      <form className="flex flex-wrap gap-2" onSubmit={async (e) => { e.preventDefault(); if (q.trim()) setFound(await call(`/api/items?q=${encodeURIComponent(q)}`)); }}>
        <input className="input min-w-[220px]" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find the right item: name or code" aria-label="Find ERP item" />
        <button className="btn" disabled={busy || !q.trim()}>Search</button>
      </form>
      {list.length ? (
        <div className="flex flex-col items-start gap-1">{list.map((c) => (
          <button type="button" key={c.code} className="cursor-pointer text-left hover:underline" disabled={busy} onClick={() => set(c.code)}>
            {c.name} ({c.code}) <span className="accent">Use this</span>
          </button>
        ))}</div>
      ) : found ? <div className="muted">Nothing found</div> : null}
      {err ? <div style={{ color: "var(--bad)" }}>{err}</div> : null}
    </div>
  );
}
