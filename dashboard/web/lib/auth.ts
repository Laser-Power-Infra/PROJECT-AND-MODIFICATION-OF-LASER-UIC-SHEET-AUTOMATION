import crypto from "node:crypto";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { prisma } from "@/lib/prisma";
import { HttpError } from "@/lib/repo/rows";

export const COOKIE = "pmd_session";
const DAYS = 7;
export type Role = "admin" | "approver" | "md" | "viewer";
export interface User { id: number; username: string; name: string; role: Role; must_change: boolean }

// ---- passwords: scrypt with a random salt, "scrypt$salt$hash" ----
export function hashPassword(pw: string): string {
  const salt = crypto.randomBytes(16).toString("hex");
  return `scrypt$${salt}$${crypto.scryptSync(pw, salt, 64).toString("hex")}`;
}
export function checkPassword(pw: string, stored: string): boolean {
  const [kind, salt, hash] = stored.split("$");
  if (kind !== "scrypt" || !salt || !hash) return false;
  const a = crypto.scryptSync(pw, salt, 64);
  const b = Buffer.from(hash, "hex");
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}
const sha = (t: string) => crypto.createHash("sha256").update(t).digest("hex");

// ---- sessions: random token in an httpOnly cookie, only its hash in the database ----
export async function login(username: string, password: string): Promise<User> {
  const u = await prisma.app_user.findUnique({ where: { username: username.trim().toLowerCase() } });
  if (!u || !u.active || !checkPassword(password, u.password_hash)) throw new HttpError(401, "Wrong login id or password");
  const token = crypto.randomBytes(32).toString("base64url");
  await prisma.app_session.create({ data: { token_hash: sha(token), user_id: u.id, expires_at: new Date(Date.now() + DAYS * 86400e3) } });
  await prisma.app_user.update({ where: { id: u.id }, data: { last_login_at: new Date() } });
  (await cookies()).set(COOKIE, token, {
    httpOnly: true, sameSite: "lax", path: "/", maxAge: DAYS * 86400,
    secure: process.env.NODE_ENV === "production" && process.env.COOKIE_INSECURE !== "1",
  });
  return pick(u);
}

export async function logout() {
  const c = await cookies();
  const t = c.get(COOKIE)?.value;
  if (t) await prisma.app_session.deleteMany({ where: { token_hash: sha(t) } });
  c.delete(COOKIE);
}

function pick(u: { id: number; username: string; name: string; role: string; must_change: boolean }): User {
  return { id: u.id, username: u.username, name: u.name, role: u.role as Role, must_change: u.must_change };
}

/** Signed-in user, or null. */
export async function currentUser(): Promise<User | null> {
  const t = (await cookies()).get(COOKIE)?.value;
  if (!t) return null;
  const s = await prisma.app_session.findUnique({ where: { token_hash: sha(t) }, include: { user: true } });
  if (!s || s.expires_at < new Date() || !s.user.active) return null;
  return pick(s.user);
}

/** API guard: signed in (and password already changed), optionally one of the roles. */
export async function requireUser(roles?: Role[]): Promise<User> {
  const u = await currentUser();
  if (!u) throw new HttpError(401, "Please log in");
  if (u.must_change) throw new HttpError(403, "Change your one-time password first");
  if (roles && !roles.includes(u.role)) throw new HttpError(403, "Your login cannot do this");
  return u;
}

export async function changePassword(oldPw: string, newPw: string) {
  const u = await currentUser();
  if (!u) throw new HttpError(401, "Please log in");
  if (newPw.length < 8) throw new HttpError(400, "New password: at least 8 characters");
  const row = await prisma.app_user.findUniqueOrThrow({ where: { id: u.id } });
  if (!checkPassword(oldPw, row.password_hash)) throw new HttpError(400, "Current password is wrong");
  if (oldPw === newPw) throw new HttpError(400, "Choose a new password");
  await prisma.app_user.update({ where: { id: u.id }, data: { password_hash: hashPassword(newPw), must_change: false } });
}

/** Pages: signed-in user or redirect to /login; a one-time password must be changed first. */
export async function pageUser(): Promise<User> {
  const u = await currentUser();
  if (!u) redirect("/login");
  if (u.must_change) redirect("/password");
  return u;
}
