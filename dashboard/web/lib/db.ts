import { Pool, type PoolClient } from "pg";

// One pool per process (survives Next dev hot reloads).
const g = globalThis as unknown as { __pmdPool?: Pool };
export const pool =
  g.__pmdPool ??
  new Pool({ connectionString: process.env.DATABASE_URL, max: 10, application_name: "pmd-web" });
if (process.env.NODE_ENV !== "production") g.__pmdPool = pool;

export async function q<T = Record<string, unknown>>(sql: string, params: unknown[] = []): Promise<T[]> {
  const r = await pool.query(sql, params);
  return r.rows as T[];
}

export async function one<T = Record<string, unknown>>(sql: string, params: unknown[] = []): Promise<T | null> {
  return (await q<T>(sql, params))[0] ?? null;
}

export async function tx<T>(fn: (c: PoolClient) => Promise<T>): Promise<T> {
  const c = await pool.connect();
  try {
    await c.query("BEGIN");
    const out = await fn(c);
    await c.query("COMMIT");
    return out;
  } catch (e) {
    await c.query("ROLLBACK");
    throw e;
  } finally {
    c.release();
  }
}
