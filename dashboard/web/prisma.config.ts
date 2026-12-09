import fs from "node:fs";
import { defineConfig } from "prisma/config";
import { databaseUrl } from "./lib/dburl";

// Local runs: read .env.local / ../.env (KEY=VALUE) when the variables are not set already. Docker passes them in.
for (const f of [".env.local", "../.env"]) {
  if (!fs.existsSync(f)) continue;
  for (const line of fs.readFileSync(f, "utf8").split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)\s*$/);
    if (m && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, "");
  }
}

export default defineConfig({
  schema: "prisma/schema.prisma",
  migrations: { path: "prisma/migrations" },
  // docker build runs `prisma generate` without any database variables: a placeholder is enough there
  datasource: { url: databaseUrl() || "postgresql://build-only/none" },
});
