"""Equipment Master: Google Sheet tab + ERP (SFG Data API) -> PostgreSQL database `equipment_master`.

Tables (re-filled on every run):
  sheet_equipment_master   'Equipment Master' tab of the job sheet (Eqpt Id, name, plant, location, division)
  erp_feed_eqpt_master     ERP /feed_eqpt_master   (production machines: shifts, manpower, Active/Inactive)
  erp_input_api_eqpt       ERP /input_api          (machine names used in line commitments, with line count)
View:
  equipment_compare        one row per machine name: in sheet? in ERP? + what is missing

Run:  python equipment_to_db.py     (Postgres server URL from env PG_URL or secrets/pg_url.txt, no db name)
"""
import json
import os
import re
from collections import Counter

import psycopg2
import requests
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from psycopg2.extras import execute_values

from common import ROOT
from gsheet import Sheet

DB = "equipment_master"


def norm(x):
    """'EXTRUDER No-60' == 'EXTRUDER NO - 60' == 'EXTRUDER NO.60'"""
    x = re.sub(r"\bNO\b\.?|NUMBER", "", (x or "").upper().replace("\xa0", " "))
    return re.sub(r"[^A-Z0-9]", "", x)


def server_url():
    u = os.getenv("PG_URL") or (ROOT / "secrets" / "pg_url.txt").read_text().strip()
    return u.rstrip("/")


def main():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    erp = cfg["erp"]["url"].rstrip("/")

    # ---- read ----
    v = Sheet(cfg["sheet_id"]).get("'Equipment Master'!A1:F")
    hdr, rows = v[0], [r + [""] * (6 - len(r)) for r in v[1:] if any(c.strip() for c in r)]
    fe = requests.get(f"{erp}/feed_eqpt_master", params={"limit": 100000}, timeout=120).json()
    ia = requests.get(f"{erp}/input_api", params={"limit": 100000}, timeout=300).json()
    ia_count = Counter((r.get("eqpt") or "").strip() for r in ia if (r.get("eqpt") or "").strip())

    # ---- create db ----
    admin = psycopg2.connect(server_url() + "/postgres")
    admin.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    with admin.cursor() as c:
        c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (DB,))
        if not c.fetchone():
            c.execute(f'CREATE DATABASE "{DB}"')
    admin.close()

    con = psycopg2.connect(server_url() + "/" + DB)
    with con, con.cursor() as c:
        c.execute("""
        DROP VIEW IF EXISTS equipment_compare;
        CREATE TABLE IF NOT EXISTS sheet_equipment_master (
            eqpt_id text, eqpt_name text, plant text, location text, div_name text, return_required text,
            norm_name text, loaded_at timestamptz DEFAULT now());
        CREATE TABLE IF NOT EXISTS erp_feed_eqpt_master (
            eqpt_name text, day_shift int, night_shift int, man_power_req int, status text,
            norm_name text, loaded_at timestamptz DEFAULT now());
        CREATE TABLE IF NOT EXISTS erp_input_api_eqpt (
            eqpt_name text, line_count int, norm_name text, loaded_at timestamptz DEFAULT now());
        TRUNCATE sheet_equipment_master, erp_feed_eqpt_master, erp_input_api_eqpt;
        """)
        execute_values(c, "INSERT INTO sheet_equipment_master (eqpt_id,eqpt_name,plant,location,div_name,return_required,norm_name) VALUES %s",
                       [tuple(x.strip() or None for x in r[:6]) + (norm(r[1]),) for r in rows])
        i = lambda x: int(x) if str(x or "").strip().lstrip("-").isdigit() else None
        execute_values(c, "INSERT INTO erp_feed_eqpt_master (eqpt_name,day_shift,night_shift,man_power_req,status,norm_name) VALUES %s",
                       [(r["EQPT_ID_NAME"].strip(), i(r.get("DAY_SHIFT")), i(r.get("NIGHT_SHIFT")), i(r.get("MAN_POWER_REQ")),
                         r.get("STATUS"), norm(r["EQPT_ID_NAME"])) for r in fe if r.get("EQPT_ID_NAME")])
        execute_values(c, "INSERT INTO erp_input_api_eqpt (eqpt_name,line_count,norm_name) VALUES %s",
                       [(n, k, norm(n)) for n, k in ia_count.items()])
        c.execute("""
        CREATE VIEW equipment_compare AS
        WITH s AS (SELECT norm_name, min(eqpt_id) eqpt_id, min(eqpt_name) sheet_name, min(plant) plant, min(location) location,
                          min(div_name) div_name, count(*) sheet_rows FROM sheet_equipment_master GROUP BY norm_name),
             f AS (SELECT norm_name, min(eqpt_name) erp_name, min(status) erp_status, min(man_power_req) man_power_req
                   FROM erp_feed_eqpt_master GROUP BY norm_name),
             l AS (SELECT norm_name, min(eqpt_name) line_name, sum(line_count) line_count FROM erp_input_api_eqpt GROUP BY norm_name)
        SELECT coalesce(s.norm_name, f.norm_name, l.norm_name) AS norm_name,
               s.eqpt_id, s.sheet_name, coalesce(f.erp_name, l.line_name) AS erp_name, s.plant, s.location, s.div_name,
               f.erp_status, f.man_power_req, l.line_count,
               s.norm_name IS NOT NULL AS in_sheet, f.norm_name IS NOT NULL AS in_erp_eqpt_master, l.norm_name IS NOT NULL AS in_erp_lines,
               CASE WHEN s.norm_name IS NULL THEN 'MISSING IN SHEET'
                    WHEN f.norm_name IS NULL AND l.norm_name IS NULL THEN 'ONLY IN SHEET (not a production machine in ERP)'
                    WHEN s.location IS NULL OR s.div_name IS NULL THEN 'IN BOTH - sheet location/division blank'
                    ELSE 'IN BOTH' END AS result,
               coalesce(s.sheet_rows, 0) > 1 AS duplicate_name_in_sheet
        FROM s FULL JOIN f ON f.norm_name = s.norm_name
               FULL JOIN l ON l.norm_name = coalesce(s.norm_name, f.norm_name);
        """)
        c.execute("SELECT result, count(*) FROM equipment_compare GROUP BY 1 ORDER BY 2 DESC")
        for r in c.fetchall():
            print(f"{r[1]:5}  {r[0]}")
    con.close()
    print(f"sheet {len(rows)} rows, ERP feed_eqpt_master {len(fe)}, ERP line machines {len(ia_count)} -> db {DB}")


if __name__ == "__main__":
    main()
