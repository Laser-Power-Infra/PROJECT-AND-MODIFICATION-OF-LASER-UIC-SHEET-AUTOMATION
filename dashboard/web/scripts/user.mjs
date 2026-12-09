// Create a dashboard login, or reset its password. Prints a ONE-TIME password (must be changed at first login).
//   node scripts/user.mjs <login id> "<name shown in WhatsApp>" <admin|approver|md|viewer>
//   node scripts/user.mjs shambhu "Shambhu da" approver
// Database: DATABASE_URL, or PG_URL (+ PG_DB) from the environment / .env.local / ../.env
import crypto from "node:crypto";
import fs from "node:fs";
import pg from "pg";

for (const f of [".env.local", "../.env", "../../.env"]) {
  if (!fs.existsSync(f)) continue;
  for (const line of fs.readFileSync(f, "utf8").split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)\s*$/);
    if (m && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, "");
  }
}
const url = process.env.DATABASE_URL || `${(process.env.PG_URL || "").replace(/\/+$/, "")}/${process.env.PG_DB || "project-and-modification"}`;
const [username, name, role = "viewer"] = process.argv.slice(2);
if (!username || !name || !["admin", "approver", "md", "viewer"].includes(role)) {
  console.error('usage: node scripts/user.mjs <login id> "<name>" <admin|approver|md|viewer>');
  process.exit(1);
}
const abc = "ABCDEFGHJKMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789";
const pw = Array.from(crypto.randomBytes(10), (b) => abc[b % abc.length]).join("");
const salt = crypto.randomBytes(16).toString("hex");
const hash = `scrypt$${salt}$${crypto.scryptSync(pw, salt, 64).toString("hex")}`;
const c = new pg.Client({ connectionString: url });
await c.connect();
await c.query(
  `INSERT INTO core.app_user (username, name, role, password_hash, must_change) VALUES ($1,$2,$3,$4,true)
   ON CONFLICT (username) DO UPDATE SET name = $2, role = $3, password_hash = $4, must_change = true, active = true`,
  [username.toLowerCase(), name, role, hash],
);
await c.query(`DELETE FROM core.app_session WHERE user_id = (SELECT id FROM core.app_user WHERE username = $1)`, [username.toLowerCase()]);
await c.end();
console.log(`${username.toLowerCase()}\t${pw}\t${name}\t${role}`);
