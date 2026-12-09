import { PrismaPg } from "@prisma/adapter-pg";
import { PrismaClient } from "@/generated/prisma/client";
import { databaseUrl } from "@/lib/dburl";

// One Prisma client per process (survives Next dev hot reloads). Server Postgres only: project-and-modification.
const g = globalThis as unknown as { __prisma?: PrismaClient };
export const prisma =
  g.__prisma ?? new PrismaClient({ adapter: new PrismaPg({ connectionString: databaseUrl(), application_name: "pmd-web" }) });
if (process.env.NODE_ENV !== "production") g.__prisma = prisma;
