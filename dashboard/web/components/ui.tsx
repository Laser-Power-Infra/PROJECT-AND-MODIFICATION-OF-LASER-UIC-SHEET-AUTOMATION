import { inr, money } from "@/lib/format";

export function PageHeader({ title, sub, right }: { title: string; sub?: React.ReactNode; right?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end gap-3">
      <div className="min-w-0">
        <h1 className="text-2xl font-bold">{title}</h1>
        {sub ? <div className="text-[13px] muted">{sub}</div> : null}
      </div>
      <div className="ml-auto flex flex-wrap items-center gap-2">{right}</div>
    </div>
  );
}

export function Kpi({ label, value, hint, tone, href }: { label: string; value: React.ReactNode; hint?: React.ReactNode; tone?: "good" | "warn" | "bad"; href?: string }) {
  const color = tone ? `var(--${tone})` : undefined;
  const Box = href ? "a" : "div";
  return (
    <Box href={href} className={`panel block px-4 py-3 ${href ? "transition hover:border-[var(--accent)] hover:shadow-md" : ""}`}>
      <div className="text-xs muted">{label}</div>
      <div className="mt-0.5 text-2xl font-semibold tabular-nums" style={{ color }}>
        {value}
      </div>
      {hint ? <div className="text-xs muted">{hint}</div> : null}
      {href ? <div className="mt-1 text-[11px] accent">View list →</div> : null}
    </Box>
  );
}

export function Card({ title, children, right, className = "" }: { title: string; children: React.ReactNode; right?: React.ReactNode; className?: string }) {
  return (
    <section className={`panel p-5 ${className}`}>
      <div className="mb-3 flex items-center gap-2">
        <h2 className="text-sm font-semibold">{title}</h2>
        <div className="ml-auto text-xs muted">{right}</div>
      </div>
      {children}
    </section>
  );
}

/** Horizontal bars: label, bar, count (+ value). One hue; length carries the data. */
export function Bars({ data, showValue = false, href }: { data: { label: string; n: number; value?: number | null }[]; showValue?: boolean; href?: (label: string) => string }) {
  const max = Math.max(1, ...data.map((d) => d.n));
  if (!data.length) return <div className="text-xs muted">No data</div>;
  return (
    <div className="space-y-1.5">
      {data.map((d) => {
        const label = <span className="truncate" title={d.label}>{d.label}</span>;
        return (
          <div key={d.label} className="grid grid-cols-[minmax(0,10rem)_1fr_auto] items-center gap-2 text-[12px]">
            {href ? <a href={href(d.label)} className="truncate hover:underline">{label}</a> : label}
            <div className="h-3 rounded-sm bg-[var(--soft)]">
              <div className="h-3 rounded-sm" style={{ width: `${(d.n / max) * 100}%`, background: "var(--accent)", opacity: 0.85 }} />
            </div>
            <span className="tabular-nums muted">
              {inr(d.n)}
              {showValue && d.value ? ` · ${money(d.value)}` : ""}
            </span>
          </div>
        );
      })}
    </div>
  );
}

/** Vertical columns for a time series. */
export function Columns({ data }: { data: { label: string; n: number; value?: number | null }[] }) {
  const max = Math.max(1, ...data.map((d) => d.n));
  return (
    <div className="flex h-40 items-end gap-1">
      {data.map((d) => (
        <div key={d.label} className="flex min-w-0 flex-1 flex-col items-center gap-1" title={`${d.label}: ${d.n} jobs${d.value ? `, ${money(d.value)}` : ""}`}>
          <span className="text-[10px] tabular-nums muted">{d.n || ""}</span>
          <div className="w-full rounded-t-sm" style={{ height: `${(d.n / max) * 110}px`, background: "var(--accent)", opacity: 0.85 }} />
          <span className="w-full truncate text-center text-[10px] muted">{d.label}</span>
        </div>
      ))}
    </div>
  );
}

export function StageChip({ stage }: { stage: string }) {
  const tone =
    stage === "CLOSED" ? "var(--good)" : stage === "CANCELLED" ? "var(--muted)" : stage === "PENDING MD APPROVAL" ? "var(--warn)" : "var(--accent)";
  return (
    <span className="chip" style={{ color: tone, borderColor: tone }}>
      {stage}
    </span>
  );
}
