"""Item price + stock history for the job screen (schema trace). Read-only on the ERP and the sheet.

refresh_erp  STOCK_REPORT, ITX_FY_MONTHLY (GRNI), STK_OPENING_FY + STK_MOVEMENT_FY -> trace.item / grn / stock_month
parse_jobs   DETAILS OF JOB lines 'NAME (CODE) - 10 NOS @ Rs 2,790' -> trace.job_item, matched to an ERP item
Name rules are the same as the bot's erp.py (name_tokens / name_score); godown rules the same as config.json "erp"."""
import hashlib
import re
from collections import Counter, defaultdict

import requests
from psycopg2.extras import Json, execute_values

from . import config

STOCK, FY, OPENING, MOVES = "oracle_894e5742", "oracle_itx_fy_monthly", "oracle_b7535c84", "oracle_817039f9"
SKIP_GODOWNS = {"G0019"}
SKIP_WORDS = ["(OLD)", "NON-MOVING", "NON MOVING", "FG ", "SCRAP", "REJECT", " WIP"]
MIN_SCORE = 0.75

NAME_STOP = {"REQUIRED", "REQUIREMENT", "FOR", "OF", "AND", "THE", "WITH", "NEW", "PCS", "PC", "NOS", "NO", "QTY", "X",
             "TO", "IN", "ON", "PURCHASE", "REPLACEMENT", "MACHINE", "TYPE", "SIZE", "MAKE", "ITEM", "SET", "USE",
             "PRODUCTION", "AT", "BY", "FROM", "REQ"}
LINE_RE = re.compile(r"^(?P<name>.+?)\s+-\s+(?P<qty>\d[\d,]*(?:\.\d+)?)\s*(?P<um>[A-Za-z][A-Za-z.]*)?\s*"
                     r"(?:@\s*Rs\.?\s*(?P<rate>\d[\d,]*(?:\.\d+)?))?", re.I)
CODE_RE = re.compile(r"\b[A-Z]{1,3}\d{5,8}\b")
NOT_ITEM = re.compile(r"\b(CHARGES?|FREIGHT|LABOUR|TRANSPORT\w*|GST)\b", re.I)


def num(x):
    try:
        return float(str(x or 0).replace(",", ""))
    except ValueError:
        return 0.0


def name_tokens(s):
    s = re.sub(r"SQ\.?\s*MM", "SQMM", (s or "").upper())
    s = re.sub(r"(?<=\d)(?=[A-Z])|(?<=[A-Z])(?=\d)", " ", s)
    out = set()
    for t in re.split(r"[^A-Z0-9.]+", s):
        t = t.strip(".")
        if not t or t in NAME_STOP:
            continue
        if re.fullmatch(r"\d+(\.\d+)?", t):
            t = f"{float(t):g}" if float(t) < 1e6 else t
        elif len(t) < 2:
            continue
        out.add(t)
    return out


def is_num(t):
    return bool(re.fullmatch(r"\d+(\.\d+)?", t))


def norm(name):
    """Same item written again -> same key (codes in brackets do not matter for spacing / punctuation)."""
    return re.sub(r"[^A-Z0-9.]+", " ", (name or "").upper()).strip()


def parse_details(text):
    """Item lines of DETAILS OF JOB. Lines without a quantity (freight, terms, vendor) are not items."""
    out = []
    usd = bool(re.search(r"\b(USD|EUR|EURO|CNY|RMB)\b", text or "", re.I))
    for ln in (text or "").splitlines():
        m = LINE_RE.match(ln.strip())
        if not m or ln.strip().startswith("(") or NOT_ITEM.search(m["name"]):
            continue
        name = m["name"].strip()
        code = next(iter(CODE_RE.findall(name.upper())), "")
        out.append({"name": name, "norm": norm(name), "qty": num(m["qty"]), "um": (m["um"] or "").upper().strip(".") or None,
                    "rate": num(m["rate"]) if m["rate"] else None, "foreign": usd, "code": code})
    return out


class Matcher:
    """Item name -> ERP item. Every size in the request must be in the ERP name; closest name first."""

    def __init__(self, items, bought=()):
        self.tok = {c: name_tokens(n) for c, n in items.items()}
        self.bought = set(bought)
        self.idx = defaultdict(set)
        for c, ts in self.tok.items():
            for t in ts:
                if not is_num(t):
                    self.idx[t].add(c)
        self.memo = {}

    def find(self, name, n=4):
        key = norm(name)
        if key not in self.memo:
            self.memo[key] = self._find(name, n)
        return self.memo[key]

    def _find(self, name, n):
        a = name_tokens(name)
        words = [t for t in a if not is_num(t)]
        nums = [t for t in a if is_num(t)]
        if not words:
            return []
        hits = []
        for c, k in Counter(c for w in words for c in self.idx.get(w, ())).items():
            b = self.tok[c]
            if any(t not in b for t in nums):
                continue
            sc = k / len(words)
            if not nums and any(is_num(t) for t in b):
                sc *= 0.85
            if sc >= MIN_SCORE:
                hits.append((-sc, len(b - a), c not in self.bought, c))
        return [h[3] for h in sorted(hits)[:n]]


def _table(name):
    rows, off = [], 0
    while True:
        r = requests.get(f"{config.ERP_URL}/{name}", params={"limit": 100000, "offset": off}, timeout=300)
        r.raise_for_status()
        page = r.json()
        rows += page
        if len(page) < 100000:
            return rows
        off += 100000


def usable(r):
    g = (r.get("GODOWN_NAME") or "").upper()
    return (r.get("GODOWN_CODE") or "").upper() not in SKIP_GODOWNS and not any(w in g for w in SKIP_WORDS)


def stock_months(opening, moves, now, months):
    """{(code, mon): (received, issued, closing)} for every month of the FY; the running month closes at today's stock."""
    rec, iss = Counter(), Counter()
    codes = set(opening)
    for code, mon, r, i in moves:
        rec[code, mon] += r
        iss[code, mon] += i
        codes.add(code)
    out = {}
    for c in codes:
        bal = opening.get(c, 0)
        for m in months:
            bal += rec[c, m] - iss[c, m]
            out[c, m] = (rec[c, m], iss[c, m], now.get(c, 0) if m == months[-1] else bal)
    return out


def refresh_erp(con) -> dict:
    stock, fy, opening, moves = _table(STOCK), _table(FY), _table(OPENING), _table(MOVES)
    if not stock or not fy:
        raise RuntimeError("ERP gave no stock / purchase rows - old data kept")
    names, ums, now, where = {}, {}, Counter(), defaultdict(Counter)
    for r in fy + stock:
        if r.get("ITEM_CODE"):
            names[r["ITEM_CODE"]] = (r.get("ITEM_NAME") or "").strip() or r["ITEM_CODE"]
            ums[r["ITEM_CODE"]] = r.get("UM") or ums.get(r["ITEM_CODE"])
    for r in stock:
        q = num(r.get("YRCLQTY_ENGINE"))
        if r.get("ITEM_CODE") and q and usable(r):
            now[r["ITEM_CODE"]] += q
            where[r["ITEM_CODE"]][(r.get("GODOWN_NAME") or "").strip()] += q

    grn = {}
    for r in fy:
        q = num(r.get("QTYRECD"))
        if r.get("TNATURE") == "GRNI" and q > 0 and r.get("ITEM_CODE") and r.get("MON"):
            g = grn.setdefault((r["ITEM_CODE"], r["MON"], (r.get("ACC_NAME") or "-").strip()), [0.0, 0.0, ""])
            g[0] += q
            g[1] += num(r.get("VALRECD"))
            g[2] = max(g[2], (r.get("LAST_DATE") or r["MON"] + "-01")[:10])
    grn = {k: g for k, g in grn.items() if g[1] > 0}          # GRN not valued yet: no rate to show

    op = Counter()
    for r in opening:
        if r.get("ITEM_CODE") and usable(r):
            op[r["ITEM_CODE"]] += num(r.get("OPEN_QTY"))
    mv = [(r["ITEM_CODE"], r["TXN_DAY"][:7], num(r.get("RECD")), num(r.get("ISSUED")))
          for r in moves if r.get("ITEM_CODE") and r.get("TXN_DAY") and usable(r)]
    months = sorted({m[1] for m in mv})
    sm = stock_months(op, mv, now, months) if months else {}

    with con, con.cursor() as c:
        c.execute("DELETE FROM trace.item")
        execute_values(c, "INSERT INTO trace.item (code,name,um,stock,godowns) VALUES %s",
                       [(k, n, ums.get(k), now[k], Json([{"name": g, "qty": q} for g, q in where[k].most_common(5)]))
                        for k, n in names.items()], page_size=1000)
        if grn:
            c.execute("DELETE FROM trace.grn WHERE mon >= %s", (min(k[1] for k in grn),))
            execute_values(c, "INSERT INTO trace.grn (code,mon,vendor,grn_date,qty,rate) VALUES %s",
                           [(*k, g[2], g[0], round(g[1] / g[0], 2)) for k, g in grn.items()], page_size=1000)
        if sm:
            c.execute("DELETE FROM trace.stock_month WHERE mon >= %s", (months[0],))
            execute_values(c, "INSERT INTO trace.stock_month (code,mon,received,issued,closing) VALUES %s",
                           [(*k, *v) for k, v in sm.items()], page_size=2000)
        c.execute("DELETE FROM trace.job_src")                 # match every job again with the new item list
    return {"items": len(names), "grn": len(grn), "stock_months": len(sm)}


def parse_jobs(con) -> dict:
    with con, con.cursor() as c:
        c.execute("""SELECT r.id, coalesce((r.data || r.overrides)->>'DETAILS OF JOB', ''), s.src
                     FROM core.sheet_row r JOIN core.sheet_tab t ON t.id = r.tab_id
                     LEFT JOIN trace.job_src s ON s.row_id = r.id
                     WHERE t.grp = 'jobs' AND t.title NOT ILIKE 'JOB PROGRESS%%'""")
        todo = [(i, d, h) for i, d, old in c.fetchall() if (h := hashlib.md5(d.encode()).hexdigest()) != old]
        if not todo:
            return {"changed": 0}
        c.execute("SELECT code, name FROM trace.item")
        items = dict(c.fetchall())
        c.execute("SELECT DISTINCT code FROM trace.grn")
        mt = Matcher(items, [r[0] for r in c.fetchall()])
        rows = []
        for rid, d, _ in todo:
            for n, it in enumerate(parse_details(d), 1):
                known = it["code"] in items
                hits = [] if known else mt.find(it["name"])
                code = it["code"] if known else (hits[0] if hits else None)
                rows.append((rid, n, it["name"], it["norm"], it["qty"], it["um"], it["rate"], it["foreign"], code,
                             "code" if known else ("name" if code else None), Json(hits[1:])))
        c.execute("DELETE FROM trace.job_item WHERE row_id = ANY(%s)", ([t[0] for t in todo],))
        if rows:
            execute_values(c, """INSERT INTO trace.job_item (row_id,line_no,name,norm,qty,um,rate,foreign_cur,code,match,cands)
                                 VALUES %s""", rows, page_size=1000)
        execute_values(c, """INSERT INTO trace.job_src (row_id, src) VALUES %s
                             ON CONFLICT (row_id) DO UPDATE SET src = EXCLUDED.src""", [(t[0], t[2]) for t in todo], page_size=1000)
    return {"changed": len(todo), "new": len(rows)}
