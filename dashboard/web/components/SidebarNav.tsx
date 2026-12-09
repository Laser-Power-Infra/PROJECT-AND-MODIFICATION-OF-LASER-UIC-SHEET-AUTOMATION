"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { LogoutButton } from "@/components/auth/AuthForm";

type Item = { href: string; label: string; count?: number };
type Group = { key: string; label: string; icon: string; items: Item[] };

const MAIN: (Item & { icon: string })[] = [
  { href: "/jobs/laser", label: "LASER jobs", icon: "🏭" },
  { href: "/jobs/uic", label: "UIC jobs", icon: "🏗️" },
  { href: "/equipment", label: "Equipment", icon: "⚙️" },
];
const MORE: (Item & { icon: string })[] = [
  { href: "/overview", label: "Charts overview", icon: "📊" },
  { href: "/sync", label: "Sync & edit log", icon: "🔄" },
];

/** Sidebar: highlights the open page, search box for tabs, collapsible groups; slide-over on phones. */
export default function SidebarNav({ groups, user }: { groups: Group[]; user: { name: string; role: string } }) {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [find, setFind] = useState("");
  const [closed, setClosed] = useState<Set<string>>(() => new Set(groups.map((g) => g.key)));
  const [more, setMore] = useState(false);
  useEffect(() => setOpen(false), [path]);

  const f = find.trim().toLowerCase();
  const active = (href: string) => path === href || path.startsWith(href + "/");

  return (
    <>
      <button className="btn fixed left-3 top-3 z-30 md:hidden" onClick={() => setOpen((o) => !o)} aria-label="Menu">☰ Menu</button>
      <aside
        className={`fixed inset-y-0 left-0 z-20 w-72 shrink-0 overflow-y-auto border-r line bg-white px-3 py-4 pt-16 transition-transform md:sticky md:top-0 md:h-screen md:translate-x-0 md:pt-4 ${
          open ? "translate-x-0 shadow-xl" : "-translate-x-full"
        }`}
      >
        <Link href="/jobs/laser" className="mb-4 block px-2">
          <div className="text-[16px] font-bold">Project &amp; Modification</div>
          <div className="text-xs muted">LASER · UIC jobs and approvals</div>
        </Link>

        <div className="mb-3 space-y-0.5">
          {MAIN.map((m) => (
            <NavItem key={m.href} href={m.href} active={active(m.href)}>
              <span className="w-5 text-center">{m.icon}</span> {m.label}
            </NavItem>
          ))}
        </div>

        <button className="mb-2 flex w-full items-center px-2 text-left text-[11px] font-semibold uppercase tracking-wider muted"
          onClick={() => setMore((m) => !m)}>
          More (sheet tabs, logs) <span className="ml-auto">{more || f ? "▾" : "▸"}</span>
        </button>
        {more || f ? <div className="mb-3 space-y-0.5">
          {MORE.map((m) => (
            <NavItem key={m.href} href={m.href} active={active(m.href)}>
              <span className="w-5 text-center">{m.icon}</span> {m.label}
            </NavItem>
          ))}
        </div> : null}
        <input className="input mb-3 w-full" placeholder="Find a sheet tab…" value={find} onChange={(e) => setFind(e.target.value)} />

        {more || f ? <nav className="space-y-3">
          {groups.map((g) => {
            const items = f ? g.items.filter((i) => i.label.toLowerCase().includes(f)) : g.items;
            if (!items.length) return null;
            const isClosed = !f && closed.has(g.key) && !items.some((i) => active(i.href));
            return (
              <div key={g.key}>
                <button
                  className="flex w-full items-center gap-2 px-2 pb-1 text-left text-[11px] font-semibold uppercase tracking-wider muted"
                  onClick={() => setClosed((s) => { const n = new Set(s); if (n.has(g.key)) n.delete(g.key); else n.add(g.key); return n; })}
                >
                  <span>{g.icon}</span> {g.label}
                  <span className="ml-auto">{isClosed ? "▸" : "▾"}</span>
                </button>
                {isClosed ? null : items.map((i) => (
                  <NavItem key={i.href} href={i.href} active={active(i.href)}>
                    <span className="truncate">{i.label}</span>
                    {i.count != null ? <span className="ml-auto pl-2 text-[11px] muted">{i.count.toLocaleString("en-IN")}</span> : null}
                  </NavItem>
                ))}
              </div>
            );
          })}
        </nav> : null}
        <div className="mt-6 border-t line pt-3 px-2 text-[12px]">
          <div className="font-semibold">{user.name}</div>
          <div className="mb-2 muted">{{ admin: "Admin", approver: "Approver", md: "MD sir – final approval", viewer: "View only" }[user.role] ?? user.role}
            {" · "}<Link className="accent" href="/password">change password</Link></div>
          <LogoutButton />
        </div>
      </aside>
    </>
  );
}

function NavItem({ href, active, children }: { href: string; active: boolean; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      className={`flex items-center gap-2 rounded-lg px-2 py-1.5 text-[13px] ${active ? "bg-[var(--accent-soft)] font-semibold text-[var(--accent)]" : "hover:bg-[var(--soft)]"}`}
    >
      {children}
    </Link>
  );
}
