import { pageUser } from "@/lib/auth";
import { notFound } from "next/navigation";
import DataGrid from "@/components/DataGrid";
import Generic from "@/components/insights/Generic";
import JobRegister from "@/components/insights/JobRegister";
import SyncButton from "@/components/SyncButton";
import { PageHeader } from "@/components/ui";
import { ago } from "@/lib/format";
import { getTab } from "@/lib/repo/tabs";
import { defaultColumns, insightsFor, shortTitle, STAGES } from "@/lib/sections";

export const dynamic = "force-dynamic";

const SHEET_URL = `https://docs.google.com/spreadsheets/d/${process.env.SHEET_ID || "1QDkqtsd8zgqj-RQxSOQ6YGVWa33THOCGwpYTFP-7u1w"}/edit`;

export default async function TabPage({ params, searchParams }: { params: Promise<{ slug: string }>; searchParams: Promise<{ q?: string; stage?: string }> }) {
  await pageUser();
  const { slug } = await params;
  const { q, stage } = await searchParams;
  const tab = await getTab(slug);
  if (!tab) notFound();
  const kind = insightsFor(tab);
  return (
    <div className="space-y-4">
      <PageHeader
        title={shortTitle(tab.title)}
        sub={<>Google Sheet tab · header row {tab.header_row}{tab.key_column ? ` · rows identified by ${tab.key_column}` : ""} · synced {ago(tab.last_synced_at)}</>}
        right={
          <>
            <a className="btn" href={`${SHEET_URL}#gid=${tab.gid}`} target="_blank" rel="noreferrer">Open sheet ↗</a>
            <SyncButton last={tab.last_synced_at} />
          </>
        }
      />
      {kind === "job-register" ? <JobRegister tabId={tab.id} slug={tab.slug} /> : <Generic tab={tab} />}
      <div id="rows">
        <DataGrid
          key={`${slug}:${q ?? ""}:${stage ?? ""}`}
          slug={slug}
          columns={tab.columns}
          keyColumn={tab.key_column}
          initialQ={q ?? ""}
          initialStage={stage ?? ""}
          defaultCols={defaultColumns(tab)}
          stages={kind === "job-register" ? STAGES : []}
        />
      </div>
    </div>
  );
}
