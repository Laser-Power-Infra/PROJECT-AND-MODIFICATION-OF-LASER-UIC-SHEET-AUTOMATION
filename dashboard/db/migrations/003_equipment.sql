-- Equipment master merged from: sheet 'Equipment Master' + 'ID DUMP' + Eqpt IDs used on jobs + ERP (SFG Data API).
-- Rebuilt by the worker (worker/pmd/equipment.py). Source edits happen in the 'Equipment Master' tab grid.

CREATE TABLE IF NOT EXISTS equipment.erp_eqpt (          -- ERP /feed_eqpt_master (refreshed every few hours)
    eqpt_name text, norm_name text, day_shift int, night_shift int, man_power_req int, status text,
    loaded_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS equipment.erp_line (          -- ERP /input_api line commitments
    eqpt_name text, norm_name text, line_id text, row jsonb,
    loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS equipment.machine (
    norm_name          text PRIMARY KEY,
    eqpt_id            text,
    id_source          text,      -- EQUIPMENT MASTER | JOB SHEET (n jobs) | null
    suggested_id       text,      -- next free id in the same series; hint only, verify
    suggested_reason   text,
    eqpt_name          text,
    plant              text,
    location           text,
    div_name           text,
    return_required    text,
    master_row_id      bigint,    -- core.sheet_row id of the 'Equipment Master' row (edit link)
    erp_name           text,
    erp_status         text,
    day_shift          int,
    night_shift        int,
    man_power_req      int,
    erp_line_count     int,
    in_sheet_master    boolean,
    in_id_dump         boolean,
    in_erp_eqpt_master boolean,
    in_erp_lines       boolean,
    notes              text,
    built_at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS machine_eqpt_id ON equipment.machine (eqpt_id);

CREATE TABLE IF NOT EXISTS equipment.id_conflict (
    ids text, problem text, detail text, built_at timestamptz NOT NULL DEFAULT now()
);
