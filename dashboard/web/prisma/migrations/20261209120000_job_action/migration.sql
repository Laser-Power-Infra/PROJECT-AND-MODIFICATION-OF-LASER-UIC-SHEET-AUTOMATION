-- Dashboard approval actions (only CREATE, nothing dropped or changed in existing tables)
CREATE TABLE IF NOT EXISTS "core"."job_action" (
    "id" BIGSERIAL NOT NULL,
    "row_id" BIGINT NOT NULL,
    "job_no" TEXT,
    "action" TEXT NOT NULL,
    "note" TEXT,
    "done_by" TEXT,
    "done_at" TIMESTAMPTZ(6) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT "job_action_pkey" PRIMARY KEY ("id"),
    CONSTRAINT "job_action_action_check" CHECK ("action" IN ('APPROVED', 'NOT_APPROVED', 'TO_MD', 'RESET', 'NOTE')),
    CONSTRAINT "job_action_row_id_fkey" FOREIGN KEY ("row_id") REFERENCES "core"."sheet_row"("id") ON DELETE CASCADE ON UPDATE NO ACTION
);
CREATE INDEX IF NOT EXISTS "job_action_row" ON "core"."job_action"("row_id", "done_at" DESC);
