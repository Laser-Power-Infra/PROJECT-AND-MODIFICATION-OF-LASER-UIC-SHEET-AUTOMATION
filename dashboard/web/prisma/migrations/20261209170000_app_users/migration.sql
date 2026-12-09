-- Dashboard logins (only new tables)
CREATE TABLE IF NOT EXISTS "core"."app_user" (
    "id" SERIAL NOT NULL,
    "username" TEXT NOT NULL,
    "name" TEXT NOT NULL,
    "role" TEXT NOT NULL DEFAULT 'viewer',
    "password_hash" TEXT NOT NULL,
    "must_change" BOOLEAN NOT NULL DEFAULT true,
    "active" BOOLEAN NOT NULL DEFAULT true,
    "created_at" TIMESTAMPTZ(6) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "last_login_at" TIMESTAMPTZ(6),
    CONSTRAINT "app_user_pkey" PRIMARY KEY ("id"),
    CONSTRAINT "app_user_role_check" CHECK ("role" IN ('admin', 'approver', 'md', 'viewer'))
);
CREATE UNIQUE INDEX IF NOT EXISTS "app_user_username_key" ON "core"."app_user"("username");

CREATE TABLE IF NOT EXISTS "core"."app_session" (
    "id" BIGSERIAL NOT NULL,
    "token_hash" TEXT NOT NULL,
    "user_id" INTEGER NOT NULL,
    "expires_at" TIMESTAMPTZ(6) NOT NULL,
    "created_at" TIMESTAMPTZ(6) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT "app_session_pkey" PRIMARY KEY ("id"),
    CONSTRAINT "app_session_user_id_fkey" FOREIGN KEY ("user_id") REFERENCES "core"."app_user"("id") ON DELETE CASCADE ON UPDATE NO ACTION
);
CREATE UNIQUE INDEX IF NOT EXISTS "app_session_token_hash_key" ON "core"."app_session"("token_hash");
CREATE INDEX IF NOT EXISTS "app_session_user_id_idx" ON "core"."app_session"("user_id");
