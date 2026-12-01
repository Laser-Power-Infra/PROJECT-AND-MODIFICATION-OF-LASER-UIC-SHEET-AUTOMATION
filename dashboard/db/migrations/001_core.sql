-- Core: every Google-Sheet tab mirrored as rows of JSON, plus dashboard edits kept apart from sheet values.
--   data       = value in the sheet at the last pull (worker owns it, overwritten on every pull)
--   overrides  = values edited in the dashboard (web owns it); effective value = data || overrides
-- So the sheet pull never wipes a dashboard edit, and an edit can be reverted to the sheet value.

CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS app;
CREATE SCHEMA IF NOT EXISTS equipment;

CREATE TABLE IF NOT EXISTS core.sheet_tab (
    id             serial PRIMARY KEY,
    gid            bigint UNIQUE,                 -- Google sheetId (tab id)
    title          text   NOT NULL UNIQUE,
    slug           text   NOT NULL UNIQUE,
    grp            text   NOT NULL DEFAULT 'other', -- jobs | masters | manpower | review | bot | archive | other
    sort           int    NOT NULL DEFAULT 100,
    header_row     int    NOT NULL DEFAULT 1,
    key_column     text,                          -- column key used as row identity (JOB NO, Eqpt Id ...); null = row number
    columns        jsonb  NOT NULL DEFAULT '[]',  -- [{key, header, idx}] in sheet order
    preamble       jsonb  NOT NULL DEFAULT '[]',  -- title/notes rows above the header row
    row_count      int    NOT NULL DEFAULT 0,
    in_sheet       boolean NOT NULL DEFAULT true,
    sync_enabled   boolean NOT NULL DEFAULT true,
    last_synced_at timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS core.sheet_row (
    id            bigserial PRIMARY KEY,
    tab_id        int    NOT NULL REFERENCES core.sheet_tab(id) ON DELETE CASCADE,
    row_key       text   NOT NULL,                -- key column value, or 'row:<n>', or 'new:<uuid>' for dashboard rows
    row_no        int,                            -- current row number in the sheet; null = created in dashboard
    data          jsonb  NOT NULL DEFAULT '{}',
    overrides     jsonb  NOT NULL DEFAULT '{}',
    hash          text,
    origin        text   NOT NULL DEFAULT 'sheet', -- sheet | dashboard
    in_sheet      boolean NOT NULL DEFAULT true,   -- false = row vanished from the sheet (kept, never deleted)
    hidden        boolean NOT NULL DEFAULT false,  -- deleted in dashboard (soft)
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(), -- last change coming from the sheet
    edited_at     timestamptz,                        -- last change from the dashboard
    edited_by     text,
    UNIQUE (tab_id, row_key)
);
CREATE INDEX IF NOT EXISTS sheet_row_tab_rowno ON core.sheet_row (tab_id, row_no);

CREATE TABLE IF NOT EXISTS core.cell_edit (           -- audit of every dashboard change
    id          bigserial PRIMARY KEY,
    row_id      bigint REFERENCES core.sheet_row(id) ON DELETE CASCADE,
    tab_id      int,
    column_key  text,
    old_value   text,
    new_value   text,
    action      text NOT NULL DEFAULT 'edit',        -- edit | revert | add_row | hide_row | restore_row
    edited_by   text,
    edited_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS cell_edit_row ON core.cell_edit (row_id);

CREATE TABLE IF NOT EXISTS core.sync_run (
    id            bigserial PRIMARY KEY,
    kind          text NOT NULL DEFAULT 'sheet',     -- sheet | equipment | erp
    trigger       text,                              -- schedule | manual | startup
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,
    ok            boolean,
    tabs          int,
    rows_new      int,
    rows_changed  int,
    rows_gone     int,
    message       text
);

CREATE TABLE IF NOT EXISTS core.sync_request (        -- "Sync now" button; the worker polls this
    id            bigserial PRIMARY KEY,
    kind          text NOT NULL DEFAULT 'sheet',
    requested_by  text,
    requested_at  timestamptz NOT NULL DEFAULT now(),
    picked_at     timestamptz
);

CREATE OR REPLACE VIEW core.v_row AS
SELECT r.*, t.title AS tab_title, t.slug AS tab_slug, t.grp AS tab_grp, (r.data || r.overrides) AS val
FROM core.sheet_row r
JOIN core.sheet_tab t ON t.id = r.tab_id;
