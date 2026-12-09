-- WhatsApp side of a dashboard action, filled by the approval bot (only new columns)
ALTER TABLE "core"."job_action" ADD COLUMN IF NOT EXISTS "sent_at" TIMESTAMPTZ(6);
ALTER TABLE "core"."job_action" ADD COLUMN IF NOT EXISTS "send_result" TEXT;
