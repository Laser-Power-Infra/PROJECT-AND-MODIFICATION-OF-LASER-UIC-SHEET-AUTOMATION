-- Job trace + item price / stock history. Only new tables, in their own schema (nothing existing is changed).
CREATE SCHEMA IF NOT EXISTS trace;

-- exact WhatsApp time of a message (WA SYNC LOG only has the time the bot worked on it)
CREATE TABLE IF NOT EXISTS trace.wa_msg (
    msg_id  text PRIMARY KEY,
    sent_at timestamptz NOT NULL
);

-- ERP item with today's usable stock
CREATE TABLE IF NOT EXISTS trace.item (
    code      text PRIMARY KEY,
    name      text NOT NULL,
    um        text,
    stock     numeric NOT NULL DEFAULT 0,
    godowns   jsonb NOT NULL DEFAULT '[]',      -- [{"name","qty"}]
    loaded_at timestamptz NOT NULL DEFAULT now()
);

-- purchases (GRN) per item / month / vendor. Months that leave the ERP feed (new FY) stay here.
CREATE TABLE IF NOT EXISTS trace.grn (
    code     text NOT NULL,
    mon      text NOT NULL,                     -- yyyy-mm
    vendor   text NOT NULL,
    grn_date date NOT NULL,                     -- last GRN of that month
    qty      numeric NOT NULL,
    rate     numeric NOT NULL,
    PRIMARY KEY (code, mon, vendor)
);

CREATE TABLE IF NOT EXISTS trace.stock_month (
    code     text NOT NULL,
    mon      text NOT NULL,
    received numeric NOT NULL,
    issued   numeric NOT NULL,
    closing  numeric NOT NULL,
    PRIMARY KEY (code, mon)
);

-- item lines read from DETAILS OF JOB
CREATE TABLE IF NOT EXISTS trace.job_src (
    row_id bigint PRIMARY KEY REFERENCES core.sheet_row(id) ON DELETE CASCADE,
    src    text NOT NULL
);
CREATE TABLE IF NOT EXISTS trace.job_item (
    row_id  bigint NOT NULL REFERENCES core.sheet_row(id) ON DELETE CASCADE,
    line_no int NOT NULL,
    name    text NOT NULL,
    norm    text NOT NULL,
    qty     numeric,
    um      text,
    rate    numeric,
    foreign_cur boolean NOT NULL DEFAULT false,
    code    text,                               -- best ERP item
    match   text,                               -- code (written in the request) | name (guess)
    cands   jsonb NOT NULL DEFAULT '[]',        -- other possible codes
    PRIMARY KEY (row_id, line_no)
);
CREATE INDEX IF NOT EXISTS job_item_norm ON trace.job_item (norm);

-- admin's answer "this name is this ERP item" (code NULL = not in ERP)
CREATE TABLE IF NOT EXISTS trace.item_link (
    norm    text PRIMARY KEY,
    code    text,
    set_by  text NOT NULL,
    set_at  timestamptz NOT NULL DEFAULT now()
);
