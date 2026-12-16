"use client";
import { useRouter } from "next/navigation";
import { Fragment, useEffect, useState } from "react";
import type { BoardJob } from "@/lib/repo/board";
import { allowed } from "@/lib/roles";
import JobTrace from "./JobTrace";

const TONE: Record<string, string> = {
  PENDING: "var(--warn)", "WITH MD SIR": "#7c3aed", "NOT APPROVED": "var(--bad)", APPROVED: "var(--accent)",
  CLOSED: "var(--good)", CANCELLED: "var(--muted)", "STORE ISSUE": "var(--muted)",
};
const OPEN = new Set(["PENDING", "WITH MD SIR", "NOT APPROVED"]);
const LABEL: Record<string, string> = {
  APPROVED: "Approved", NOT_APPROVED: "Not approved", TO_MD: "Moved to MD sir", RESET: "Back to pending", NOTE: "Note",
};

const money = (n: number | null) => (n == null ? "–" : "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 0 }));

/** Where the job is now, and since how many days. */
const NOW: Record<string, string> = {
  PENDING: "Waiting for approval", "WITH MD SIR": "Waiting for MD sir", "NOT APPROVED": "Stopped", APPROVED: "Approved, work running",
};
function WhereNow({ j }: { j: BoardJob }) {
  if (!NOW[j.status]) return <span className="muted">–</span>;
  const d = j.wait_days == null ? null : Math.max(0, j.wait_days);
  return (
    <>
      <div>{NOW[j.status]}</div>
      <div className="text-[11px] muted">{d == null ? "date not known" : d === 0 ? "since today" : d === 1 ? "since 1 day" : `since ${d.toLocaleString("en-IN")} days`}</div>
    </>
  );
}

export function StatusChip({ status }: { status: string }) {
  const c = TONE[status] ?? "var(--muted)";
  return <span className="badge whitespace-nowrap" style={{ color: c }}>{status}</span>;
}

export default function JobList({ rows, role }: { rows: BoardJob[]; role: string }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!rows.length) return <div className="panel p-8 text-center muted">No jobs match these filters.</div>;
  return (
    <div className="panel overflow-x-auto">
      <table className="w-full text-[13px]">
        <thead className="bg-[var(--soft)] text-left text-[11px] uppercase tracking-wide muted">
          <tr>
            <th className="px-3 py-2">Job</th>
            <th className="px-3 py-2">Work</th>
            <th className="px-3 py-2 text-right">Value</th>
            <th className="px-3 py-2">Requested by</th>
            <th className="px-3 py-2">Status / note</th>
            <th className="px-3 py-2">Where now</th>
            <th className="px-3 py-2">Action</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((j) => (
            <Fragment key={j.row_id}>
              <tr className={`cursor-pointer border-t line align-top hover:bg-[var(--accent-soft)] ${open === j.row_id ? "bg-[var(--accent-soft)]" : ""}`}
                onClick={() => setOpen(open === j.row_id ? null : j.row_id)}>
                <td className="whitespace-nowrap px-3 py-2">
                  <div className="font-semibold">{j.job_no}</div>
                  <div className="text-[11px] muted">{j.job_date}</div>
                </td>
                <td className="max-w-[380px] px-3 py-2">
                  <div className="line-clamp-2 font-medium">{j.description || "–"}</div>
                  <div className="truncate text-[11px] muted">{[j.equipment, j.work_type].filter(Boolean).join(" · ")}</div>
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{money(j.approved_value)}</td>
                <td className="max-w-[140px] truncate px-3 py-2">{j.requester || "–"}</td>
                <td className="max-w-[260px] px-3 py-2">
                  <StatusChip status={j.status} />
                  {j.note ? <div className="mt-1 line-clamp-2 text-[11px] muted" title={j.note}>📝 {j.note}</div> : null}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-[12px]"><WhereNow j={j} /></td>
                <td className="px-3 py-2" onClick={(e) => e.stopPropagation()}>
                  {OPEN.has(j.status) ? <Actions job={j} can={allowed(role, j.status)} role={role} /> : null}
                </td>
              </tr>
              {open === j.row_id ? (
                <tr className="border-t line bg-[#fbfcfe]">
                  <td colSpan={7} className="px-3 py-3"><Details job={j} can={allowed(role, j.status)} role={role} /></td>
                </tr>
              ) : null}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}

async function send(rowId: number, action: string, note: string) {
  const r = await fetch(`/api/jobs/${rowId}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action, note }) });
  const b = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(b.error || "Failed");
}

/** Approve / Not approved / Move to MD sir. Each asks for a note on the stage before saving. */
function Actions({ job, can, role }: { job: BoardJob; can: string[]; role: string }) {
  const router = useRouter();
  const [mode, setMode] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const save = async () => {
    setBusy(true); setErr("");
    try { await send(job.row_id, mode!, note); setMode(null); setNote(""); router.refresh(); }
    catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  if (mode) {
    const title = { APPROVED: "Approve", NOT_APPROVED: "Not approved", TO_MD: "Move to MD sir", NOTE: "Add note", RESET: "Back to pending" }[mode];
    return (
      <div className="w-[260px] space-y-1.5">
        <div className="text-[12px] font-semibold">{title} – {job.job_no}</div>
        <textarea className="input h-16 w-full" autoFocus value={note} onChange={(e) => setNote(e.target.value)}
          placeholder={mode === "NOT_APPROVED" ? "Why not approved? (required)" : "Note on the stage (optional)"} />
        <div className="text-[11px] muted">{{
          APPROVED: "Sheet gets ticked and ✅ is posted in the job's WhatsApp group (within 2 min).",
          NOT_APPROVED: "Reason goes to REMARKS and ❌ NOT APPROVED is posted in the group.",
          TO_MD: "Sent ONLY to MD sir on WhatsApp (not the group). The group is told after MD sir approves.",
        }[mode] ?? ""}</div>
        {err ? <div className="text-[11px]" style={{ color: "var(--bad)" }}>{err}</div> : null}
        <div className="flex gap-1.5">
          <button className="btn btn-primary" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save"}</button>
          <button className="btn" disabled={busy} onClick={() => { setMode(null); setErr(""); }}>Cancel</button>
        </div>
      </div>
    );
  }
  if (!can.includes("APPROVED") && !can.includes("TO_MD")) {
    return job.status === "WITH MD SIR" ? <span className="text-[12px]" style={{ color: "#7c3aed" }}>Waiting for MD sir</span> : null;
  }
  const finalWord = role === "md" || job.status === "WITH MD SIR" ? "✓ Final approve" : "✓ Approve";
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex gap-1.5">
        {can.includes("APPROVED") ? <button className="btn" style={{ color: "var(--good)", borderColor: "var(--good)" }} onClick={() => setMode("APPROVED")}>{finalWord}</button> : null}
        {can.includes("NOT_APPROVED") ? <button className="btn" style={{ color: "var(--bad)", borderColor: "var(--bad)" }} onClick={() => setMode("NOT_APPROVED")}>✕ Not approved</button> : null}
      </div>
      {can.includes("TO_MD") ? (
        <button className="btn" style={{ color: "#7c3aed", borderColor: "#7c3aed" }} onClick={() => setMode("TO_MD")}>→ Move to MD sir</button>
      ) : null}
    </div>
  );
}

type Hist = { id: number; action: string; note: string | null; by: string | null; at: string; sent: string | null; sentOk: boolean };

/** Expanded row: all job fields, note box, history of actions. */
function Details({ job, can, role }: { job: BoardJob; can: string[]; role: string }) {
  const router = useRouter();
  const [hist, setHist] = useState<Hist[] | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    fetch(`/api/jobs/${job.row_id}`).then((r) => r.json()).then((h) => live && setHist(Array.isArray(h) ? h : [])).catch(() => live && setHist([]));
    return () => { live = false; };
  }, [job.row_id, tick]);
  const run = async (action: string, n: string) => {
    setBusy(true); setErr("");
    try { await send(job.row_id, action, n); setNote(""); setTick((t) => t + 1); router.refresh(); } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  const field = (k: string, v: string | number | null) => (
    <div><div className="text-[11px] muted">{k}</div><div className="font-medium">{v ?? "–"}</div></div>
  );
  return (
    <div className="sticky left-3 max-w-[calc(100vw-6rem)] space-y-4">
    <JobTrace key={job.status} rowId={job.row_id} role={role} tick={tick} />
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="grid grid-cols-2 gap-x-4 gap-y-2 text-[12.5px] lg:col-span-2">
        {field("Register", job.book)}
        {field("Approval type", job.approval_type)}
        {field("Equipment", [job.equipment, job.eqpt_id].filter(Boolean).join(" · ") || null)}
        {field("Location", job.location)}
        {field("Work order no", job.work_order_no)}
        {field("Material PO no", job.material_po_no)}
        {field("MD approval date", job.approval_date)}
        {field("Value", money(job.approved_value))}
        <div className="col-span-2"><div className="text-[11px] muted">Details of job</div><div className="whitespace-pre-wrap">{job.details || "–"}</div></div>
      </div>
      <div className="space-y-2">
        <div className="text-[12px] font-semibold">Stage note</div>
        <textarea className="input h-16 w-full" value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. quotation asked again, waiting for vendor…" />
        <div className="flex flex-wrap gap-1.5">
          {can.includes("NOTE") ? <button className="btn btn-primary" disabled={busy || !note.trim()} onClick={() => run("NOTE", note)}>Add note</button> : null}
          {can.includes("RESET") ? (
            <button className="btn" disabled={busy} onClick={() => run("RESET", note)} title="Removes an approval given in this dashboard">↺ Back to pending</button>
          ) : null}
        </div>
        {err ? <div className="text-[11px]" style={{ color: "var(--bad)" }}>{err}</div> : null}
        <div className="text-[12px] font-semibold">Buttons pressed here</div>
        {hist === null ? <div className="text-[12px] muted">Loading…</div> : !hist.length ? <div className="text-[12px] muted">None yet</div> : (
          <ul className="space-y-1 text-[12px]">
            {hist.map((h) => (
              <li key={h.id} className="border-l-2 line pl-2">
                <span className="font-medium">{LABEL[h.action] ?? h.action}</span>
                <span className="muted"> · {new Date(h.at).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" })} · {h.by}</span>
                {h.note ? <div>{h.note}</div> : null}
                {h.sent ? <div className="text-[11px]" style={{ color: h.sentOk ? "var(--good)" : "var(--warn)" }}>{h.sentOk ? "✓ WhatsApp: " : "⏳ "}{h.sent}</div> : null}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
    </div>
  );
}
