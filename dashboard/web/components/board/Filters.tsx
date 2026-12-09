"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

type Opts = { workTypes: string[]; approvalTypes: string[]; fys: string[] };
const STATUSES = ["PENDING", "WITH MD SIR", "NOT APPROVED", "APPROVED", "CLOSED", "CANCELLED", "STORE ISSUE"];
const KEYS = ["q", "status", "book", "work_type", "approval_type", "fy", "from", "to"] as const;

/** One row of filters. Every change updates the URL (so a filtered list can be shared / bookmarked). */
export default function Filters({ unit, values, opts }: { unit: string; values: Record<string, string | undefined>; opts: Opts }) {
  const router = useRouter();
  const [v, setV] = useState<Record<string, string>>(() => Object.fromEntries(KEYS.map((k) => [k, values[k] ?? ""])));
  useEffect(() => setV(Object.fromEntries(KEYS.map((k) => [k, values[k] ?? ""]))), [values]);

  const go = (next: Record<string, string>) => {
    const u = new URLSearchParams();
    for (const k of KEYS) if (next[k]) u.set(k, next[k]);
    router.push(`/jobs/${unit}${u.toString() ? "?" + u : ""}`);
  };
  const set = (k: string, val: string) => { const n = { ...v, [k]: val }; setV(n); if (k !== "q") go(n); };
  useEffect(() => {                                   // search box: wait until typing stops
    if (v.q === (values.q ?? "")) return;
    const t = setTimeout(() => go(v), 400);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [v.q]);
  const any = KEYS.some((k) => v[k]);

  const sel = (k: string, label: string, items: string[]) => (
    <select className="input" value={v[k]} onChange={(e) => set(k, e.target.value)} aria-label={label}>
      <option value="">{label}: all</option>
      {items.map((i) => <option key={i} value={i}>{i}</option>)}
    </select>
  );

  return (
    <div className="panel flex flex-wrap items-center gap-2 p-3">
      <input className="input min-w-[240px] flex-1" placeholder="Search job no, work, machine, requester…" value={v.q}
        onChange={(e) => setV({ ...v, q: e.target.value })} />
      {sel("status", "Status", STATUSES)}
      {sel("book", "Register", ["PROJECT / MODIFICATION", "STORE ISSUE"])}
      {sel("work_type", "Work type", opts.workTypes)}
      {sel("approval_type", "Approval type", opts.approvalTypes)}
      {sel("fy", "Year", opts.fys)}
      <label className="flex items-center gap-1 text-[12px] muted">From
        <input type="date" className="input" value={v.from} onChange={(e) => set("from", e.target.value)} /></label>
      <label className="flex items-center gap-1 text-[12px] muted">To
        <input type="date" className="input" value={v.to} onChange={(e) => set("to", e.target.value)} /></label>
      {any ? <button className="btn" onClick={() => { const n = Object.fromEntries(KEYS.map((k) => [k, ""])); setV(n); go(n); }}>✕ Clear</button> : null}
    </div>
  );
}
