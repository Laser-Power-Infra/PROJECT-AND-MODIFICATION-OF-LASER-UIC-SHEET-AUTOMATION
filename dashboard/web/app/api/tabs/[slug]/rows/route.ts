import { NextResponse } from "next/server";
import { handle, userOf } from "@/lib/http";
import { addRow, HttpError, listRows } from "@/lib/repo/rows";
import { getTab } from "@/lib/repo/tabs";
import type { RowView } from "@/lib/types";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ slug: string }> };

async function tabOr404(slug: string) {
  const tab = await getTab(slug);
  if (!tab) throw new HttpError(404, "Tab not found");
  return tab;
}

function csvCell(v: unknown) {
  const s = String(v ?? "");
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

// GET ?page=1&size=50&q=&sort=<column key>&dir=asc|desc&view=all|edited|added|gone|hidden&f=<json {key: text}>&format=csv
export async function GET(req: Request, { params }: Ctx) {
  const { slug } = await params;
  const sp = new URL(req.url).searchParams;
  let filters: Record<string, string> = {};
  try {
    filters = JSON.parse(sp.get("f") || "{}");
  } catch {
    /* ignore bad filter */
  }
  const csv = sp.get("format") === "csv";
  const opts = {
    page: csv ? 1 : Number(sp.get("page") || 1),
    size: csv ? 10_000 : Number(sp.get("size") || 50),
    q: sp.get("q") || undefined,
    sort: sp.get("sort") || undefined,
    dir: (sp.get("dir") as "asc" | "desc") || "desc",
    view: (sp.get("view") as RowView) || "all",
    filters,
    stage: sp.get("stage") || undefined,
  };
  if (!csv) return handle(async () => listRows(await tabOr404(slug), opts));

  try {
    const tab = await tabOr404(slug);
    const { rows } = await listRows(tab, opts);
    const head = ["Sheet row", ...tab.columns.map((c) => c.key)];
    const lines = [head.map(csvCell).join(",")];
    for (const r of rows) {
      const v = { ...r.data, ...r.overrides };
      lines.push([r.row_no ?? "new", ...tab.columns.map((c) => v[c.key] ?? "")].map(csvCell).join(","));
    }
    return new NextResponse("﻿" + lines.join("\n"), {
      headers: {
        "content-type": "text/csv; charset=utf-8",
        "content-disposition": `attachment; filename="${slug}.csv"`,
      },
    });
  } catch (e) {
    const status = e instanceof HttpError ? e.status : 500;
    return NextResponse.json({ error: (e as Error).message }, { status });
  }
}

// POST {values: {key: value}} -> new dashboard row
export async function POST(req: Request, { params }: Ctx) {
  const { slug } = await params;
  return handle(async () => {
    const body = (await req.json().catch(() => ({}))) as { values?: Record<string, string> };
    return addRow(await tabOr404(slug), body.values ?? {}, await userOf(req, ["admin"]));
  });
}
