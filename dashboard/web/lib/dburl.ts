/** One database for bot + dashboard: project-and-modification on the infra Postgres.
 *  DATABASE_URL wins ("" when nothing is set); else PG_URL (server, no db name) + PG_DB. PG_HOST (docker-compose, infra network) replaces host:port. */
export function databaseUrl(env: NodeJS.ProcessEnv = process.env): string {
  if (env.DATABASE_URL) return env.DATABASE_URL;
  let base = (env.PG_URL || "").replace(/\/+$/, "");
  if (base && env.PG_HOST) base = base.replace(/@[^/@]+$/, "@" + env.PG_HOST);
  if (!base) return "";   // e.g. during docker build; queries then fail with a connection error, not at import time
  return `${base}/${env.PG_DB || "project-and-modification"}`;
}
