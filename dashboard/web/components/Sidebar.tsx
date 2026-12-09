import { listTabs } from "@/lib/repo/tabs";
import { GROUPS, shortTitle } from "@/lib/sections";
import SidebarNav from "./SidebarNav";

export default async function Sidebar({ user }: { user: { name: string; role: string } }) {
  const tabs = await listTabs().catch(() => []);
  const known = new Set(GROUPS.map((g) => g.key));
  const groups = GROUPS.map((g) => ({
    ...g,
    items: tabs
      .filter((t) => (known.has(t.grp) ? t.grp : "other") === g.key)
      .map((t) => ({ href: `/tabs/${t.slug}`, label: shortTitle(t.title), count: t.row_count })),
  })).filter((g) => g.items.length);
  return <SidebarNav groups={groups} user={user} />;
}
