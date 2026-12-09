import { pageUser } from "@/lib/auth";
import Link from "next/link";
import { notFound } from "next/navigation";
import Filters from "@/components/board/Filters";
import JobList from "@/components/board/JobList";
import SyncButton from "@/components/SyncButton";
import { money } from "@/lib/format";
import { filterOptions, listJobs, PAGE_SIZE, statusCounts, UNITS, type Filters as F, type UnitSlug } from "@/lib/repo/board";
import { lastSheetSync } from "@/lib/repo/sync";

export const dynamic = "force-dynamic";

type SP = Record<string, string | undefined>;

// status cards on top: click = filter
const CARDS: { status: string; label: string; tone: string }[] = [
  { status: "PENDING", label: "Pending", tone: "var(--warn)" },
  { status: "WITH MD SIR", label: "With MD sir", tone: "#7c3aed" },
  { status: "NOT APPROVED", label: "Not approved", tone: "var(--bad)" },
  { status: "APPROVED", label: "Approved (running)", tone: "var(--accent)" },
  { status: "CLOSED", label: "Closed", tone: "var(--good)" },
];

export default async function UnitJobs({ params, searchParams }: { params: Promise<{ unit: string }>; searchParams: Promise<SP> }) {
  const me = await pageUser();
  const { unit: slug } = await params;
  const sp = await searchParams;
  if (!(slug in UNITS)) notFound();
  const unit = UNITS[slug as UnitSlug];
  const f: F = {
    q: sp.q, status: sp.status, book: sp.book, work_type: sp.work_type, approval_type: sp.approval_type,
    fy: sp.fy, from: sp.from, to: sp.to, page: Number(sp.page) || 1,
  };
  const [{ rows, total, page }, counts, opts, last] = await Promise.all([
    listJobs(unit, f), statusCounts(unit, f), filterOptions(unit), lastSheetSync(),
  ]);
  const by = Object.fromEntries(counts.map((c) => [c.status, c]));
  const url = (extra: SP) => {
    const u = new URLSearchParams();
    for (const [k, v] of Object.entries({ ...sp, ...extra })) if (v) u.set(k, v);
    const s = u.toString();
    return `/jobs/${slug}${s ? "?" + s : ""}`;
  };
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="space-y-4">
      {/* LASER | UIC */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="inline-flex rounded-xl border line bg-white p-1">
          {(Object.keys(UNITS) as UnitSlug[]).map((k) => (
            <Link key={k} href={`/jobs/${k}`}
              className={`rounded-lg px-6 py-2 text-[15px] font-semibold ${k === slug ? "bg-[var(--accent)] text-white" : "hover:bg-[var(--soft)]"}`}>
              {UNITS[k]}
            </Link>
          ))}
        </div>
        <div className="text-[13px] muted">{total.toLocaleString("en-IN")} jobs</div>
        <div className="ml-auto"><SyncButton last={last?.started_at ?? null} /></div>
      </div>

      {/* status cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {CARDS.map((c) => {
          const on = f.status === c.status;
          return (
            <Link key={c.status} href={url({ status: on ? undefined : c.status, page: undefined })}
              className={`panel px-4 py-3 transition hover:shadow-md ${on ? "ring-2" : ""}`}
              style={{ borderColor: on ? c.tone : undefined, ["--tw-ring-color" as string]: c.tone }}>
              <div className="text-[12px] font-medium" style={{ color: c.tone }}>{c.label}</div>
              <div className="text-2xl font-semibold tabular-nums">{(by[c.status]?.n ?? 0).toLocaleString("en-IN")}</div>
              <div className="text-[11px] muted">{money(by[c.status]?.value ?? null)}</div>
            </Link>
          );
        })}
      </div>

      <Filters unit={slug} values={sp} opts={opts} />

      <JobList rows={rows} role={me.role} />

      {pages > 1 ? (
        <div className="flex items-center justify-center gap-2 text-[13px]">
          {page > 1 ? <Link className="btn" href={url({ page: String(page - 1) })}>← Prev</Link> : null}
          <span className="muted">Page {page} of {pages}</span>
          {page < pages ? <Link className="btn" href={url({ page: String(page + 1) })}>Next →</Link> : null}
        </div>
      ) : null}
    </div>
  );
}
