"""Sheet -> Postgres mirror. Reads every tab, writes core.sheet_tab / core.sheet_row. Never writes to the sheet.

Only `data` (the sheet value) is touched; `overrides` (dashboard edits) are left alone, so a pull never undoes an edit.
Rows that disappear from the sheet are flagged in_sheet=false, never deleted.
"""
import hashlib
import json
import re

from psycopg2.extras import Json, execute_values

from .sheets import Sheet
from .tabs import settings


def col_letter(i: int) -> str:
    s, i = "", i + 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "tab"


def column_keys(header: list[str], width: int) -> list[dict]:
    """Stable JSON keys from header text: whitespace collapsed, blanks -> 'COL X', duplicates -> 'NAME (X)'."""
    cols, seen = [], set()
    for i in range(width):
        h = header[i] if i < len(header) else ""
        k = re.sub(r"\s+", " ", str(h)).strip()
        if not k:
            k = f"COL {col_letter(i)}"
        if k.upper() in seen:
            k = f"{k} ({col_letter(i)})"
        seen.add(k.upper())
        cols.append({"key": k, "header": str(h), "idx": i, "letter": col_letter(i)})
    return cols


DATE_RE = re.compile(r"^(\d{1,2}[-/ .][A-Za-z]{3,9}[-/ .,]+\d{2,4}|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})(\s+\d{1,2}:\d{2}.*)?$")
NUM_RE = re.compile(r"^-?[₹Rs. ]*-?[\d,]+(\.\d+)?%?$")


def infer_types(cols: list[dict], rows: list[dict]) -> None:
    """col['type'] = date | number | bool | text, from the values (>= 80% of filled cells)."""
    for col in cols:
        vals = [str(r["data"][col["key"]]).strip() for r in rows if col["key"] in r["data"]][:2000]
        t = "text"
        if vals:
            n = len(vals)
            if sum(v.upper() in ("TRUE", "FALSE") for v in vals) >= 0.8 * n:
                t = "bool"
            elif sum(bool(DATE_RE.match(v)) for v in vals) >= 0.8 * n:
                t = "date"
            elif sum(bool(NUM_RE.match(v)) for v in vals) >= 0.8 * n and not col["key"].upper().endswith(("NO", "NO.", "CODE", "ID")):
                t = "number"
        col["type"] = t
        col["filled"] = len(vals)


def build_rows(values: list[list[str]], cfg: dict) -> tuple[list[dict], list[list[str]], list[dict]]:
    hr = cfg["header"]
    preamble = values[: hr - 1]
    header = values[hr - 1] if len(values) >= hr else []
    body = values[hr:]
    width = max([len(header)] + [len(r) for r in body] or [0])
    cols = column_keys(header, width)
    keys = [c["key"] for c in cols]
    key_col = next((c["key"] for c in cols if cfg["key"] and c["key"].upper() == cfg["key"].upper()), None)
    req = {r.upper() for r in (cfg["require"] or [])}
    req_keys = [k for k in keys if k.upper() in req]

    rows, used = [], set()
    for n, r in enumerate(body, start=hr + 1):
        d = {keys[i]: v for i, v in enumerate(r) if i < len(keys) and str(v).strip() != ""}
        if not d or (req_keys and not any(k in d for k in req_keys)):
            continue
        rk = str(d.get(key_col, "")).strip().upper() if key_col else ""
        rk = rk or f"row:{n}"
        if rk in used:
            rk = f"{rk}#row{n}"
        used.add(rk)
        h = hashlib.md5(json.dumps(d, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        rows.append({"row_key": rk, "row_no": n, "data": d, "hash": h})
    infer_types(cols, rows)
    return rows, preamble, cols


def sync(con, sheet: Sheet | None = None) -> dict:
    sheet = sheet or Sheet()
    tabs = sheet.tabs()
    values = sheet.values([t["title"] for t in tabs])
    stats = {"tabs": 0, "new": 0, "changed": 0, "gone": 0}

    with con, con.cursor() as c:
        for t in tabs:
            cfg = settings(t["title"])
            rows, preamble, cols = build_rows(values.get(t["title"], []), cfg)
            key_col = next((x["key"] for x in cols if cfg["key"] and x["key"].upper() == cfg["key"].upper()), None)
            c.execute(
                """INSERT INTO core.sheet_tab (gid, title, slug, grp, sort, header_row, key_column, columns, preamble,
                                               row_count, in_sheet, last_synced_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,now())
                   ON CONFLICT (gid) DO UPDATE SET title=EXCLUDED.title, grp=EXCLUDED.grp, sort=EXCLUDED.sort,
                       header_row=EXCLUDED.header_row, key_column=EXCLUDED.key_column, columns=EXCLUDED.columns,
                       preamble=EXCLUDED.preamble, row_count=EXCLUDED.row_count, in_sheet=true, last_synced_at=now()
                   RETURNING id, sync_enabled""",
                (t["gid"], t["title"], _unique_slug(c, t), cfg["group"], cfg["sort"], cfg["header"], key_col,
                 Json(cols), Json(preamble), len(rows)))
            tab_id, enabled = c.fetchone()
            if not enabled:
                continue
            stats["tabs"] += 1

            c.execute("SELECT row_key, hash, row_no, in_sheet FROM core.sheet_row WHERE tab_id=%s AND origin='sheet'", (tab_id,))
            have = {r[0]: r[1:] for r in c.fetchall()}
            new, changed, moved = [], [], []
            for r in rows:
                old = have.get(r["row_key"])
                if old is None:
                    new.append((tab_id, r["row_key"], r["row_no"], Json(r["data"]), r["hash"]))
                elif old[0] != r["hash"]:
                    changed.append((r["row_key"], r["row_no"], Json(r["data"]), r["hash"]))
                elif old[1] != r["row_no"] or not old[2]:
                    moved.append((r["row_key"], r["row_no"]))
            if new:
                execute_values(c, """INSERT INTO core.sheet_row (tab_id, row_key, row_no, data, hash) VALUES %s
                                     ON CONFLICT (tab_id, row_key) DO UPDATE SET row_no=EXCLUDED.row_no, data=EXCLUDED.data,
                                         hash=EXCLUDED.hash, in_sheet=true, updated_at=now()""", new, page_size=1000)
            if changed:
                execute_values(c, f"""UPDATE core.sheet_row s SET row_no=v.row_no, data=v.data, hash=v.hash,
                                          in_sheet=true, updated_at=now()
                                      FROM (VALUES %s) v(row_key, row_no, data, hash)
                                      WHERE s.tab_id={int(tab_id)} AND s.row_key=v.row_key""",
                               changed, template="(%s, %s::int, %s::jsonb, %s)", page_size=1000)
            if moved:
                execute_values(c, f"""UPDATE core.sheet_row s SET row_no=v.row_no, in_sheet=true
                                      FROM (VALUES %s) v(row_key, row_no)
                                      WHERE s.tab_id={tab_id} AND s.row_key=v.row_key""",
                               moved, template="(%s, %s::int)", page_size=1000)
            seen = {r["row_key"] for r in rows}
            gone = [k for k, v in have.items() if k not in seen and v[2]]
            if gone:
                c.execute("UPDATE core.sheet_row SET in_sheet=false, row_no=NULL WHERE tab_id=%s AND row_key = ANY(%s)",
                          (tab_id, gone))
            stats["new"] += len(new)
            stats["changed"] += len(changed)
            stats["gone"] += len(gone)

        c.execute("UPDATE core.sheet_tab SET in_sheet=false WHERE NOT (gid = ANY(%s))", ([t["gid"] for t in tabs],))
    return stats


def _unique_slug(c, t) -> str:
    """Slug from title; keeps the slug a tab already has (links stay valid after a rename)."""
    c.execute("SELECT slug FROM core.sheet_tab WHERE gid=%s", (t["gid"],))
    row = c.fetchone()
    if row:
        return row[0]
    base = slugify(t["title"])
    slug, n = base, 2
    while True:
        c.execute("SELECT 1 FROM core.sheet_tab WHERE slug=%s", (slug,))
        if not c.fetchone():
            return slug
        slug, n = f"{base}-{n}", n + 1
