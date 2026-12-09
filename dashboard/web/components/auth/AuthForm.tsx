"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

export function LoginForm() {
  const router = useRouter();
  const next = useSearchParams().get("next") || "/jobs/laser";
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    const r = await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: u, password: p }) });
    const b = await r.json().catch(() => ({}));
    setBusy(false);
    if (!r.ok) return setErr(b.error || "Login failed");
    router.replace(b.must_change ? "/password" : next.startsWith("/") ? next : "/jobs/laser");
    router.refresh();
  };
  return (
    <form onSubmit={go} className="space-y-3">
      <input className="input w-full" placeholder="Login ID" autoComplete="username" value={u} onChange={(e) => setU(e.target.value)} autoFocus />
      <input className="input w-full" type="password" placeholder="Password" autoComplete="current-password" value={p} onChange={(e) => setP(e.target.value)} />
      {err ? <div className="text-[12px]" style={{ color: "var(--bad)" }}>{err}</div> : null}
      <button className="btn btn-primary w-full justify-center" disabled={busy || !u || !p}>{busy ? "Signing in…" : "Sign in"}</button>
    </form>
  );
}

export function PasswordForm({ first }: { first: boolean }) {
  const router = useRouter();
  const [o, setO] = useState("");
  const [n, setN] = useState("");
  const [n2, setN2] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async (e: React.FormEvent) => {
    e.preventDefault(); setErr("");
    if (n !== n2) return setErr("The two new passwords are not the same");
    setBusy(true);
    const r = await fetch("/api/auth/password", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ old: o, password: n }) });
    const b = await r.json().catch(() => ({}));
    setBusy(false);
    if (!r.ok) return setErr(b.error || "Failed");
    router.replace("/jobs/laser");
    router.refresh();
  };
  return (
    <form onSubmit={go} className="space-y-3">
      <input className="input w-full" type="password" placeholder={first ? "One-time password" : "Current password"} autoComplete="current-password" value={o} onChange={(e) => setO(e.target.value)} autoFocus />
      <input className="input w-full" type="password" placeholder="New password (min 8 characters)" autoComplete="new-password" value={n} onChange={(e) => setN(e.target.value)} />
      <input className="input w-full" type="password" placeholder="New password again" autoComplete="new-password" value={n2} onChange={(e) => setN2(e.target.value)} />
      {err ? <div className="text-[12px]" style={{ color: "var(--bad)" }}>{err}</div> : null}
      <button className="btn btn-primary w-full justify-center" disabled={busy || !o || !n || !n2}>{busy ? "Saving…" : "Save new password"}</button>
    </form>
  );
}

export function LogoutButton() {
  const router = useRouter();
  return (
    <button className="btn w-full justify-center" onClick={async () => { await fetch("/api/auth/logout", { method: "POST" }); router.replace("/login"); router.refresh(); }}>
      Log out
    </button>
  );
}
