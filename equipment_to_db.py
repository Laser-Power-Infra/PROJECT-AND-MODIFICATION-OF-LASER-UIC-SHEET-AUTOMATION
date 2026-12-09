"""Equipment data: Google Sheet + ERP (SFG Data API) -> PostgreSQL database `project-and-modification`, schema `bot`
(same database as the dashboard; the old separate database `equipment_master` is no longer written).
Nothing is written to the sheet or the ERP; both are only read.

Raw tables (re-filled on every run):
  sheet_equipment_master   'Equipment Master' tab (Eqpt Id, name, plant, location, division, return required)
  sheet_id_dump            'ID DUMP' tab (machine name + plant, no id)
  sheet_job_equipment      EQUIPMENT ID + EQUIPMENT name used on every job (LASER/UIC project + store issue tabs)
  erp_feed_eqpt_master     ERP /feed_eqpt_master (production machines: shifts, manpower, Active/Inactive)
  erp_input_api            ERP /input_api (line commitments, full rows)

Merged:
  equipment                one row per machine (sheet + ERP joined on the normalised name) with the best Eqpt ID:
                             id_source = EQUIPMENT MASTER | JOB SHEET (n jobs) | NONE
                             suggested_id = next free id in the same series (e.g. EXTRUDER NO-55 = U1EX000027 ->
                             EXTRUDER NO-56 = U1EX000028?) - only a hint, must be verified
  equipment_id_conflicts   same id used for different machines / same machine with different ids
Views:
  equipment_compare        in sheet? in ERP? what is missing (kept for older queries)

Run:  python equipment_to_db.py     (Postgres server URL from env PG_URL or secrets/pg_url.txt, without db name)
"""
import json
import os
import re
from collections import Counter, defaultdict

import psycopg2
import requests
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from psycopg2.extras import Json, execute_values

from common import ROOT
from gsheet import Sheet

DB = os.getenv("PG_DB", "project-and-modification")   # ONE database with the dashboard (was "equipment_master")
SCHEMA = "bot"                                          # bot tables live in schema bot (dashboard: core / equipment / app)
ID_RE = re.compile(r"^[A-Z0-9]{2,6}\d{4,6}$")
JOB_TABS = [("LASER PROJECT/ MODIFICATION", "LASER"), ("LASER STORE ISSUE/OTHER WORK", "LASER"),
            ("UIC PROJECT/ MODIFICATION", "UIC"), ("UIC STORE ISSUE/OTHER WORK", "UIC")]


def norm(x):
    """'EXTRUDER No-60' == 'EXTRUDER NO - 60' == 'EXTRUDER NO.60'"""
    x = re.sub(r"\bNO\b\.?|NUMBER", "", (x or "").upper().replace("\xa0", " "))
    return re.sub(r"[^A-Z0-9]", "", x)


def series(name):
    """'EXTRUDER NO-56' -> ('EXTRUDER', 56); 'SKIP MACHINE (12+7) - 3' -> ('SKIPMACHINE127', 3)"""
    m = re.match(r"^(.*?)(\d+)\D*$", norm(name))
    return (m.group(1), int(m.group(2))) if m and m.group(1) else (None, None)


def clean(x):
    x = (x or "").strip()
    return x or None


def server_url():
    from common import pg_url
    u = pg_url()
    if not u:
        raise RuntimeError("PG_URL missing in .env")
    return u


def read_sheet(cfg):
    sh = Sheet(cfg["sheet_id"])
    em = sh.get("'Equipment Master'!A1:F")
    master = [r + [""] * (6 - len(r)) for r in em[1:] if any(c.strip() for c in r)]
    dump = [r + [""] * (2 - len(r)) for r in sh.get("'ID DUMP'!A2:B") if r and r[0].strip()]
    jobs, raw = [], []
    for tab, unit in JOB_TABS:
        v = sh.get(f"'{tab}'!A1:AZ")
        raw.append((tab, unit, v))
        hdr = [h.strip().upper() for h in v[0]]
        col = lambda name: hdr.index(name) if name in hdr else None
        ci, cn, cj, cd, cl = col("EQUIPMENT ID"), col("EQUIPMENT"), col("JOB NO"), col("DATE"), col("LOCATION")
        for i, r in enumerate(v[1:], start=2):
            g = lambda c: r[c].strip() if c is not None and c < len(r) else ""
            if g(ci) or g(cn):
                jobs.append((tab, unit, i, g(cj), g(cd), g(ci).upper(), g(cn), g(cl)))
    log = sh.get("'WA SYNC LOG'!A1:L")
    return master, dump, jobs, raw, log


def num(x):
    try:
        return float(str(x).replace(",", "").replace("Rs", "").strip())
    except ValueError:
        return None


def day(x):
    import datetime as dt
    for f in ("%d-%b-%y", "%d-%b-%Y", "%d-%B-%y", "%d-%B-%Y", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return dt.datetime.strptime(str(x).strip(), f).date()
        except ValueError:
            pass
    return None


def job_rows(raw):
    """Every job row of the 4 job tabs: key columns typed + the whole row as JSON."""
    out = []
    for tab, unit, v in raw:
        hdr = [h.strip() for h in v[0]]
        for i, r in enumerate(v[1:], start=2):
            d = {h: (r[k].strip() if k < len(r) else "") for k, h in enumerate(hdr) if h}
            if not (d.get("DATE") or d.get("WORK DESCRIPTION (SHORT)")):   # blank rows carry a pre-filled JOB NO
                continue
            g = lambda *names: next((d[n] for n in names if d.get(n)), "")
            out.append((tab, unit, i, g("JOB NO") or None, day(g("DATE")), g("DATE") or None,
                        g("EQUIPMENT ID").upper() or None, g("EQUIPMENT") or None, norm(g("EQUIPMENT")),
                        g("LOCATION") or None, g("WORK TYPE") or None, g("APPROVAL TYPE OF STORE ISSUE/PROJECT") or None,
                        g("WORK DESCRIPTION (SHORT)") or None, g("ACCOUNT POSTING TYPE") or None, num(g("APPROVED VALUE")),
                        g("APPROVAL OF MD SIR").upper() == "TRUE", day(g("APPROVAL DATE")),
                        g("MATERIAL PO NO") or None, g("GRN NO") or None, g("NAME") or None, g("PROJECT STATUS") or None,
                        Json(d)))
    return out


def main():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    erp = cfg["erp"]["url"].rstrip("/")
    master, dump, jobs, raw, synclog = read_sheet(cfg)
    fe = [r for r in requests.get(f"{erp}/feed_eqpt_master", params={"limit": 100000}, timeout=120).json() if r.get("EQPT_ID_NAME")]
    ia = requests.get(f"{erp}/input_api", params={"limit": 100000}, timeout=300).json()

    # ---------- merge ----------
    m_by = defaultdict(list)                      # norm name -> master rows
    for r in master:
        m_by[norm(r[1])].append(r)
    d_by = {}
    for n, p in dump:
        d_by.setdefault(norm(n), (n.strip(), p.strip()))
    fe_by = {}
    for r in fe:
        fe_by.setdefault(norm(r["EQPT_ID_NAME"]), r)
    lines = Counter(norm(r.get("eqpt")) for r in ia if (r.get("eqpt") or "").strip())
    line_name = {norm(r["eqpt"]): r["eqpt"].strip() for r in ia if (r.get("eqpt") or "").strip()}
    j_ids = defaultdict(Counter)                  # norm name -> ids seen on jobs
    j_cnt, j_last = Counter(), {}
    id_names = defaultdict(Counter)               # id -> names seen (master + jobs)
    for tab, unit, row, job, date, eid, name, loc in jobs:
        k = norm(name)
        if k:
            j_cnt[k] += 1
            j_last.setdefault(k, (date, job))
        if eid and ID_RE.match(eid):
            if k:
                j_ids[k][eid] += 1
            id_names[eid][name.strip().upper()] += 1
    for r in master:
        if r[0].strip():
            id_names[r[0].strip().upper()][r[1].strip().upper()] += 1
    used_ids = set(id_names)

    # id series: (series name) -> {number: id}, from the master and from ids used on jobs
    ser = defaultdict(dict)
    for r in master:
        s, num = series(r[1])
        if s and r[0].strip():
            ser[s][num] = r[0].strip().upper()
    for k, ids in j_ids.items():
        s, num = series(k)
        if s and num not in ser[s]:
            ser[s][num] = ids.most_common(1)[0][0]

    def suggest(name):
        s, num = series(name)
        if not s or not ser.get(s):
            return None, None
        known = ser[s]
        below = max((k for k in known if k < num), default=None)
        if below is None:
            return None, None
        above = min((k for k in known if k > num), default=None)
        m = re.match(r"^(.*?)(\d+)$", known[below])
        if not m:
            return None, None
        guess = m.group(1) + str(int(m.group(2)) + (num - below)).zfill(len(m.group(2)))
        if guess in used_ids:
            return None, None
        hint = f", no.{above} = {known[above]}" if above is not None else ""
        return guess, f"series {s}: no.{below} = {known[below]}{hint} -> no.{num} = {guess} (not used anywhere) - VERIFY"

    keys = list(dict.fromkeys(list(m_by) + list(fe_by) + list(lines)))
    merged = []
    for k in keys:
        if not k:
            continue
        mr = m_by.get(k, [])
        f = fe_by.get(k)
        name = (mr[0][1] if mr else None) or (f or {}).get("EQPT_ID_NAME") or line_name.get(k)
        eid, src = (mr[0][0].strip().upper() or None) if mr else None, None
        if eid:
            src = "EQUIPMENT MASTER"
        elif j_ids.get(k):
            eid, n = j_ids[k].most_common(1)[0]
            src = f"JOB SHEET ({n} jobs)"
        sug, why = (None, None) if eid else suggest(name)
        dp = d_by.get(k)
        plant = clean(mr[0][2]) if mr else (dp[1] if dp else None)
        notes = []
        if len(mr) > 1:
            notes.append(f"{len(mr)} rows in Equipment Master: " + ", ".join(r[0] for r in mr))
        if not mr and dp:
            notes.append("plant from ID DUMP")
        if f and f.get("STATUS") == "Inactive" and j_last.get(k):
            notes.append(f"Inactive in ERP but last job {j_last[k][1]} ({j_last[k][0]})")
        i = lambda x: int(x) if str(x or "").strip().isdigit() else None
        merged.append((
            k, eid, src, sug, why, name.strip().replace("\xa0", " "), plant, clean(mr[0][3]) if mr else None,
            clean(mr[0][4]) if mr else None, clean(mr[0][5]) if mr else None,
            (f or {}).get("EQPT_ID_NAME"), (f or {}).get("STATUS"), i((f or {}).get("DAY_SHIFT")),
            i((f or {}).get("NIGHT_SHIFT")), i((f or {}).get("MAN_POWER_REQ")), lines.get(k, 0),
            j_cnt.get(k, 0), (j_last.get(k) or (None, None))[1], (j_last.get(k) or (None, None))[0],
            bool(mr), bool(dp), bool(f), lines.get(k, 0) > 0, "; ".join(notes) or None))

    conflicts = []
    for eid, names in id_names.items():
        ns = {norm(n) for n in names}
        if len(ns) > 1:
            conflicts.append((eid, "ONE ID - DIFFERENT MACHINES", " | ".join(f"{n} ({c})" for n, c in names.most_common())))
    for k, ids in j_ids.items():
        allids = set(ids) | ({m_by[k][0][0].strip().upper()} if m_by.get(k) and m_by[k][0][0].strip() else set())
        if len(allids) > 1:
            conflicts.append((", ".join(sorted(allids)), "ONE MACHINE - DIFFERENT IDS",
                              f"{(m_by.get(k) or [[None, k]])[0][1]}: " + ", ".join(f"{i} ({ids.get(i, 0)} jobs)" for i in sorted(allids))))

    # ---------- write ----------
    admin = psycopg2.connect(server_url() + "/postgres")
    admin.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    with admin.cursor() as c:
        c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (DB,))
        if not c.fetchone():
            c.execute(f'CREATE DATABASE "{DB}"')
    admin.close()

    con = psycopg2.connect(server_url() + "/" + DB)
    with con, con.cursor() as c:
        c.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"; SET search_path TO "{SCHEMA}"')
        c.execute("""
        DROP VIEW IF EXISTS equipment_compare;
        DROP VIEW IF EXISTS equipment_spend;
        DROP TABLE IF EXISTS erp_input_api_eqpt;
        CREATE TABLE IF NOT EXISTS sheet_equipment_master (eqpt_id text, eqpt_name text, plant text, location text,
            div_name text, return_required text, norm_name text, loaded_at timestamptz DEFAULT now());
        CREATE TABLE IF NOT EXISTS sheet_id_dump (eqpt_name text, plant text, norm_name text, loaded_at timestamptz DEFAULT now());
        CREATE TABLE IF NOT EXISTS sheet_job_equipment (tab text, unit text, sheet_row int, job_no text, job_date text,
            eqpt_id text, eqpt_name text, location text, norm_name text, loaded_at timestamptz DEFAULT now());
        CREATE TABLE IF NOT EXISTS erp_feed_eqpt_master (eqpt_name text, day_shift int, night_shift int, man_power_req int,
            status text, norm_name text, loaded_at timestamptz DEFAULT now());
        CREATE TABLE IF NOT EXISTS erp_input_api (eqpt_name text, norm_name text, line_id text, row jsonb, loaded_at timestamptz DEFAULT now());
        DROP TABLE IF EXISTS equipment;
        CREATE TABLE equipment (
            norm_name text PRIMARY KEY, eqpt_id text, id_source text, suggested_id text, suggested_reason text,
            eqpt_name text, plant text, location text, div_name text, return_required text,
            erp_name text, erp_status text, day_shift int, night_shift int, man_power_req int, erp_line_count int,
            job_count int, last_job_no text, last_job_date text,
            in_sheet_master bool, in_id_dump bool, in_erp_eqpt_master bool, in_erp_lines bool, notes text,
            loaded_at timestamptz DEFAULT now());
        DROP TABLE IF EXISTS equipment_id_conflicts;
        CREATE TABLE equipment_id_conflicts (ids text, problem text, detail text, loaded_at timestamptz DEFAULT now());
        TRUNCATE sheet_equipment_master, sheet_id_dump, sheet_job_equipment, erp_feed_eqpt_master, erp_input_api;
        """)
        i = lambda x: int(x) if str(x or "").strip().isdigit() else None
        execute_values(c, "INSERT INTO sheet_equipment_master (eqpt_id,eqpt_name,plant,location,div_name,return_required,norm_name) VALUES %s",
                       [tuple(clean(x) for x in r[:6]) + (norm(r[1]),) for r in master])
        execute_values(c, "INSERT INTO sheet_id_dump (eqpt_name,plant,norm_name) VALUES %s",
                       [(clean(n), clean(p), norm(n)) for n, p in dump])
        execute_values(c, "INSERT INTO sheet_job_equipment (tab,unit,sheet_row,job_no,job_date,eqpt_id,eqpt_name,location,norm_name) VALUES %s",
                       [tuple(clean(x) if isinstance(x, str) else x for x in j) + (norm(j[6]),) for j in jobs])
        execute_values(c, "INSERT INTO erp_feed_eqpt_master (eqpt_name,day_shift,night_shift,man_power_req,status,norm_name) VALUES %s",
                       [(r["EQPT_ID_NAME"].strip(), i(r.get("DAY_SHIFT")), i(r.get("NIGHT_SHIFT")), i(r.get("MAN_POWER_REQ")),
                         r.get("STATUS"), norm(r["EQPT_ID_NAME"])) for r in fe])
        execute_values(c, "INSERT INTO erp_input_api (eqpt_name,norm_name,line_id,row) VALUES %s",
                       [((r.get("eqpt") or "").strip() or None, norm(r.get("eqpt")), r.get("line_id"), Json(r)) for r in ia])
        execute_values(c, """INSERT INTO equipment (norm_name,eqpt_id,id_source,suggested_id,suggested_reason,eqpt_name,plant,location,
                       div_name,return_required,erp_name,erp_status,day_shift,night_shift,man_power_req,erp_line_count,job_count,
                       last_job_no,last_job_date,in_sheet_master,in_id_dump,in_erp_eqpt_master,in_erp_lines,notes) VALUES %s""", merged)
        if conflicts:
            execute_values(c, "INSERT INTO equipment_id_conflicts (ids,problem,detail) VALUES %s", conflicts)
        c.execute("""
        CREATE VIEW equipment_compare AS
        SELECT *, CASE WHEN NOT in_sheet_master AND (in_erp_eqpt_master OR in_erp_lines) THEN 'MISSING IN SHEET MASTER'
                       WHEN in_sheet_master AND NOT (in_erp_eqpt_master OR in_erp_lines) THEN 'ONLY IN SHEET'
                       WHEN location IS NULL OR div_name IS NULL THEN 'IN BOTH - sheet location/division blank'
                       ELSE 'IN BOTH' END AS result
        FROM equipment;
        """)
        # ---- every job + the bot's log (for machine-wise spend, pending jobs, dashboards) ----
        c.execute("""
        DROP VIEW IF EXISTS equipment_spend;
        DROP TABLE IF EXISTS sheet_jobs;
        CREATE TABLE sheet_jobs (tab text, unit text, sheet_row int, job_no text, job_date date, job_date_text text,
            eqpt_id text, eqpt_name text, norm_name text, location text, work_type text, approval_type text,
            work_description text, account_posting text, approved_value numeric, md_approved bool, approval_date date,
            material_po_no text, grn_no text, requester text, project_status text, row jsonb,
            loaded_at timestamptz DEFAULT now());
        DROP TABLE IF EXISTS wa_sync_log;
        CREATE TABLE wa_sync_log (logged_at text, grp text, unit text, sender text, action text, tab text, sheet_row text,
            job_no text, value text, summary text, check_note text, msg_ids text, loaded_at timestamptz DEFAULT now());
        """)
        execute_values(c, """INSERT INTO sheet_jobs (tab,unit,sheet_row,job_no,job_date,job_date_text,eqpt_id,eqpt_name,norm_name,
            location,work_type,approval_type,work_description,account_posting,approved_value,md_approved,approval_date,
            material_po_no,grn_no,requester,project_status,row) VALUES %s""", job_rows(raw), page_size=1000)
        if len(synclog) > 1:
            execute_values(c, "INSERT INTO wa_sync_log (logged_at,grp,unit,sender,action,tab,sheet_row,job_no,value,summary,check_note,msg_ids) VALUES %s",
                           [tuple((r + [""] * 12)[:12]) for r in synclog[1:]])
        c.execute("""
        CREATE VIEW equipment_spend AS
        SELECT e.eqpt_id, e.eqpt_name, e.plant, e.erp_status,
               count(j.*) AS jobs, sum(j.approved_value) AS total_value,
               sum(j.approved_value) FILTER (WHERE j.job_date >= current_date - 365) AS value_last_12m,
               count(j.*) FILTER (WHERE j.work_type ILIKE '%%REPAIR%%' OR j.approval_type ILIKE '%%REPAIR%%') AS repair_jobs,
               max(j.job_date) AS last_job_date
        FROM equipment e JOIN sheet_jobs j ON (j.eqpt_id = e.eqpt_id OR (j.eqpt_id IS NULL AND j.norm_name = e.norm_name))
        GROUP BY 1,2,3,4;
        """)
        c.execute("SELECT count(*), count(*) FILTER (WHERE NOT md_approved), round(sum(approved_value)) FROM sheet_jobs")
        print("jobs / not approved / total value:", c.fetchone())
        c.execute("SELECT result, count(*) FROM equipment_compare GROUP BY 1 ORDER BY 2 DESC")
        for r in c.fetchall():
            print(f"{r[1]:5}  {r[0]}")
        c.execute("""SELECT coalesce(id_source,'NONE'), count(*), count(suggested_id) FROM equipment
                     WHERE in_erp_eqpt_master OR in_erp_lines GROUP BY 1 ORDER BY 2 DESC""")
        print("ERP machines - id found from:", c.fetchall())
        c.execute("SELECT problem, count(*) FROM equipment_id_conflicts GROUP BY 1")
        print("id conflicts:", c.fetchall())
    con.close()
    print(f"sheet master {len(master)}, id dump {len(dump)}, job rows {len(jobs)}, ERP eqpt {len(fe)}, ERP lines {len(ia)} -> db {DB}")


if __name__ == "__main__":
    main()
