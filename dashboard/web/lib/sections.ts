/**
 * Section registry - the one place to plug features into the UI.
 *  - GROUPS: sidebar sections (tab.grp from worker/pmd/tabs.py)
 *  - insightsFor(tab): which dashboard block a tab page shows above its grid.
 *  - defaultColumns(tab): columns shown in the grid at first (the rest via "Columns" or the row form).
 * New tab in the sheet -> appears automatically under "Other" with generic insights.
 * Custom dashboard for a tab -> add a kind here + a component in components/insights/.
 */
import type { Tab } from "@/lib/types";

export const GROUPS: { key: string; label: string; icon: string }[] = [
  { key: "jobs", label: "Jobs", icon: "🛠" },
  { key: "masters", label: "Masters", icon: "📋" },
  { key: "manpower", label: "Manpower", icon: "👷" },
  { key: "review", label: "Review & approvals", icon: "✅" },
  { key: "bot", label: "WhatsApp bot", icon: "💬" },
  { key: "other", label: "Other", icon: "📄" },
  { key: "archive", label: "Archive", icon: "🗄" },
];

export type InsightKind = "job-register" | "generic";

export function insightsFor(tab: Tab): InsightKind {
  if (tab.grp === "jobs" && !/^JOB PROGRESS/i.test(tab.title)) return "job-register";
  return "generic";
}

/** Quick filters above the grid of a job register. */
export const STAGES = [
  { key: "", label: "All" },
  { key: "PENDING MD APPROVAL", label: "Pending MD approval" },
  { key: "OPEN", label: "Open" },
  { key: "CLOSED", label: "Closed" },
  { key: "CANCELLED", label: "Cancelled" },
];

const JOB_COLUMNS = [
  "DATE", "JOB NO", "EQUIPMENT", "LOCATION", "WORK TYPE", "APPROVAL TYPE OF STORE ISSUE/PROJECT",
  "WORK DESCRIPTION (SHORT)", "APPROVED VALUE", "APPROVAL OF MD SIR", "APPROVAL DATE", "NAME", "PROJECT STATUS",
];

/** null = show every column. */
export function defaultColumns(tab: Tab): string[] | null {
  if (insightsFor(tab) === "job-register") return JOB_COLUMNS.filter((k) => tab.columns.some((c) => c.key === k));
  if (tab.columns.length > 14) return tab.columns.slice(0, 12).map((c) => c.key);
  return null;
}

export function shortTitle(title: string) {
  return title.replace(/\s*\/\s*/g, " / ").replace(/\s+/g, " ").trim();
}
