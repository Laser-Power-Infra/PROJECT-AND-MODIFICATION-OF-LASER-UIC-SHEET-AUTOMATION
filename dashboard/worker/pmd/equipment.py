"""Equipment master merge (port of approval-sheet-sync/equipment_to_db.py, but reading the DB mirror instead of the sheet).

Sources : 'Equipment Master' + 'ID DUMP' tabs, Eqpt IDs used on the 4 job tabs (effective values, so dashboard edits count),
          ERP /feed_eqpt_master + /input_api (cached in equipment.erp_* , refreshed every ERP_EVERY_HOURS).
Output  : equipment.machine (one row per machine, best Eqpt ID + series-based hint), equipment.id_conflict.
Jobs are linked to machines live in SQL (app.v_job.machine_key) - nothing to rebuild when a job changes.
"""
import re
from collections import Counter, defaultdict

import requests
from psycopg2.extras import Json, execute_values

from . import config

ID_RE = re.compile(r"^[A-Z0-9]{2,6}\d{4,6}$")


def norm(x) -> str:
    x = re.sub(r"\bNO\b\.?|NUMBER", "", (x or "").upper().replace("\xa0", " "))
    return re.sub(r"[^A-Z0-9]", "", x)


def series(name):
    m = re.match(r"^(.*?)(\d+)\D*$", norm(name))
    return (m.group(1), int(m.group(2))) if m and m.group(1) else (None, None)


def clean(x):
    x = (x or "").strip()
    return x or None


def _int(x):
    return int(x) if str(x or "").strip().isdigit() else None


def refresh_erp(con) -> dict:
    fe = [r for r in requests.get(f"{config.ERP_URL}/feed_eqpt_master", params={"limit": 100000}, timeout=120).json()
          if r.get("EQPT_ID_NAME")]
    ia = requests.get(f"{config.ERP_URL}/input_api", params={"limit": 100000}, timeout=300).json()
    with con, con.cursor() as c:
        c.execute("TRUNCATE equipment.erp_eqpt, equipment.erp_line")
        execute_values(c, "INSERT INTO equipment.erp_eqpt (eqpt_name,norm_name,day_shift,night_shift,man_power_req,status) VALUES %s",
                       [(r["EQPT_ID_NAME"].strip(), norm(r["EQPT_ID_NAME"]), _int(r.get("DAY_SHIFT")), _int(r.get("NIGHT_SHIFT")),
                         _int(r.get("MAN_POWER_REQ")), r.get("STATUS")) for r in fe])
        execute_values(c, "INSERT INTO equipment.erp_line (eqpt_name,norm_name,line_id,row) VALUES %s",
                       [((r.get("eqpt") or "").strip() or None, norm(r.get("eqpt")), r.get("line_id"), Json(r)) for r in ia],
                       page_size=1000)
    return {"erp_eqpt": len(fe), "erp_lines": len(ia)}


def _tab_rows(c, title):
    c.execute("""SELECT r.id, r.data || r.overrides FROM core.sheet_row r JOIN core.sheet_tab t ON t.id=r.tab_id
                 WHERE t.title=%s AND NOT r.hidden AND (r.in_sheet OR r.origin='dashboard') ORDER BY r.row_no NULLS LAST""", (title,))
    return c.fetchall()


def build(con) -> dict:
    with con, con.cursor() as c:
        master = [(rid, [str(v.get(k, "")).strip() for k in ("Eqpt Id", "Eqpt ID Name", "Plant", "Location", "DIV_NAME", "RETURN REQUIRED")])
                  for rid, v in _tab_rows(c, "Equipment Master")]
        master = [(rid, r) for rid, r in master if r[0] or r[1]]
        dump = [(str(v.get("Eqpt ID Name", "")).strip(), str(v.get("Plant", "")).strip()) for _, v in _tab_rows(c, "ID DUMP")]
        c.execute("""SELECT upper(btrim(coalesce(val->>'EQUIPMENT ID',''))), coalesce(val->>'EQUIPMENT','')
                     FROM core.v_row WHERE tab_grp='jobs' AND tab_title NOT ILIKE 'JOB PROGRESS%%' AND NOT hidden""")
        jobs = c.fetchall()
        c.execute("SELECT eqpt_name, norm_name, day_shift, night_shift, man_power_req, status FROM equipment.erp_eqpt")
        fe = c.fetchall()
        c.execute("SELECT norm_name, min(eqpt_name), count(*) FROM equipment.erp_line WHERE norm_name<>'' GROUP BY 1")
        lines = {r[0]: (r[1], r[2]) for r in c.fetchall()}

        m_by = defaultdict(list)
        for rid, r in master:
            m_by[norm(r[1])].append((rid, r))
        d_by = {}
        for n, p in dump:
            if n:
                d_by.setdefault(norm(n), (n, p))
        fe_by = {}
        for r in fe:
            fe_by.setdefault(r[1], r)
        j_ids, id_names = defaultdict(Counter), defaultdict(Counter)
        for eid, name in jobs:
            k = norm(name)
            if eid and ID_RE.match(eid):
                if k:
                    j_ids[k][eid] += 1
                id_names[eid][name.strip().upper()] += 1
        for _, r in master:
            if r[0]:
                id_names[r[0].upper()][r[1].upper()] += 1
        used = set(id_names)

        ser = defaultdict(dict)
        for _, r in master:
            s, n = series(r[1])
            if s and r[0]:
                ser[s][n] = r[0].upper()
        for k, ids in j_ids.items():
            s, n = series(k)
            if s and n not in ser[s]:
                ser[s][n] = ids.most_common(1)[0][0]

        def suggest(name):
            s, n = series(name)
            if not s or not ser.get(s):
                return None, None
            known = ser[s]
            below = max((k for k in known if k < n), default=None)
            if below is None:
                return None, None
            above = min((k for k in known if k > n), default=None)
            m = re.match(r"^(.*?)(\d+)$", known[below])
            if not m:
                return None, None
            guess = m.group(1) + str(int(m.group(2)) + (n - below)).zfill(len(m.group(2)))
            if guess in used:
                return None, None
            hint = f", no.{above} = {known[above]}" if above is not None else ""
            return guess, f"series {s}: no.{below} = {known[below]}{hint} -> no.{n} = {guess} (not used anywhere) - VERIFY"

        merged = []
        for k in dict.fromkeys(list(m_by) + list(fe_by) + list(lines)):
            if not k:
                continue
            mr, f, ln = m_by.get(k, []), fe_by.get(k), lines.get(k)
            name = (mr[0][1][1] if mr else None) or (f[0] if f else None) or (ln[0] if ln else None) or k
            eid = (mr[0][1][0].upper() or None) if mr else None
            src = "EQUIPMENT MASTER" if eid else None
            if not eid and j_ids.get(k):
                eid, n = j_ids[k].most_common(1)[0]
                src = f"JOB SHEET ({n} jobs)"
            sug, why = (None, None) if eid else suggest(name)
            dp = d_by.get(k)
            m0 = mr[0][1] if mr else None
            notes = []
            if len(mr) > 1:
                notes.append(f"{len(mr)} rows in Equipment Master: " + ", ".join(r[1][0] for r in mr))
            if not mr and dp:
                notes.append("plant from ID DUMP")
            merged.append((k, eid, src, sug, why, name.replace("\xa0", " ").strip(),
                           clean(m0[2]) if m0 else (dp[1] if dp else None), clean(m0[3]) if m0 else None,
                           clean(m0[4]) if m0 else None, clean(m0[5]) if m0 else None, mr[0][0] if mr else None,
                           f[0] if f else None, f[5] if f else None, f[2] if f else None, f[3] if f else None,
                           f[4] if f else None, ln[1] if ln else 0,
                           bool(mr), bool(dp), bool(f), bool(ln), "; ".join(notes) or None))

        conflicts = []
        for eid, names in id_names.items():
            if len({norm(n) for n in names}) > 1:
                conflicts.append((eid, "ONE ID - DIFFERENT MACHINES", " | ".join(f"{n} ({c_})" for n, c_ in names.most_common())))
        for k, ids in j_ids.items():
            allids = set(ids) | ({m_by[k][0][1][0].upper()} if m_by.get(k) and m_by[k][0][1][0] else set())
            if len(allids) > 1:
                label = m_by[k][0][1][1] if m_by.get(k) else k
                conflicts.append((", ".join(sorted(allids)), "ONE MACHINE - DIFFERENT IDS",
                                  f"{label}: " + ", ".join(f"{i} ({ids.get(i, 0)} jobs)" for i in sorted(allids))))

        c.execute("DELETE FROM equipment.machine; DELETE FROM equipment.id_conflict;")
        execute_values(c, """INSERT INTO equipment.machine (norm_name,eqpt_id,id_source,suggested_id,suggested_reason,eqpt_name,
                plant,location,div_name,return_required,master_row_id,erp_name,erp_status,day_shift,night_shift,man_power_req,
                erp_line_count,in_sheet_master,in_id_dump,in_erp_eqpt_master,in_erp_lines,notes) VALUES %s""", merged, page_size=1000)
        if conflicts:
            execute_values(c, "INSERT INTO equipment.id_conflict (ids,problem,detail) VALUES %s", conflicts)
    return {"machines": len(merged), "conflicts": len(conflicts)}
