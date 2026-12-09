"""ERP (SFG Data API, read-only, http://<host>:8090/<table>?limit=&offset=).

Used tables
  oracle_894e5742  Oracle: STOCK_REPORT      stock per item / godown          -> R4 stock check (G0019 excluded)
  oracle_itx_fy_monthly  ITX_FY_MONTHLY      GRNI per item / vendor / month   -> R9/R10 last purchase rate + vendor
  oracle_itx_recent      ITX_RECENT          GRNI vouchers (last days)        -> GRN NO / GRN date / MATERIAL PO NO
Tables are cached in memory for `cache_minutes` (the API itself reloads once a day)."""
import re
import time

# ---------- item name -> ERP item (request without an item code) ----------
NAME_STOP = {"REQUIRED", "REQUIREMENT", "FOR", "OF", "AND", "THE", "WITH", "NEW", "PCS", "PC", "NOS", "NO", "QTY", "X",
             "TO", "IN", "ON", "PURCHASE", "REPLACEMENT", "MACHINE", "TYPE", "SIZE", "MAKE", "ITEM", "SET", "USE",
             "PRODUCTION", "AT", "BY", "FROM", "REQ"}


def name_tokens(s):
    """'4 Core x 2.50 Sq. mm' -> {'4', 'CORE', '2.5', 'SQMM'}: sizes normalised, filler words dropped."""
    s = re.sub(r"SQ\.?\s*MM", "SQMM", (s or "").upper())
    s = re.sub(r"(?<=\d)(?=[A-Z])|(?<=[A-Z])(?=\d)", " ", s)
    out = set()
    for t in re.split(r"[^A-Z0-9.]+", s):
        t = t.strip(".")
        if not t or t in NAME_STOP:
            continue
        if re.fullmatch(r"\d+(\.\d+)?", t):
            t = str(float(t)).rstrip("0").rstrip(".")
        elif len(t) < 2:
            continue
        out.add(t)
    return out


def _num(t):
    return bool(re.fullmatch(r"\d+(\.\d+)?", t))


def name_score(req, erp_name):
    """Share of the request's words found in the ERP name (0..1). Every size/number of the request must be there."""
    a, b = name_tokens(req), name_tokens(erp_name)
    words = [t for t in a if not _num(t)]
    if not words or any(t not in b for t in a if _num(t)):
        return 0.0
    sc = sum(t in b for t in words) / len(words)
    if not any(_num(t) for t in a) and any(_num(t) for t in b):
        sc *= 0.85                    # ERP item has a size the request does not give
    return sc

CODE_RE = re.compile(r"^[A-Z]{1,3}\d{5,8}$")     # ERP item code (SM2000007); HSN codes are digits only


def item_code(c):
    c = (c or "").upper().strip()
    return c if CODE_RE.match(c) else ""
from collections import defaultdict

import requests

STOCK, FY, RECENT = "oracle_894e5742", "oracle_itx_fy_monthly", "oracle_itx_recent"


def f(x):
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


class ERP:
    _shared = {}
    def __init__(self, cfg):
        e = cfg.get("erp") or {}
        self.on = bool(e.get("enabled"))
        self.url = e.get("url", "").rstrip("/")
        self.skip = {g.upper() for g in e.get("exclude_godowns", ["G0019"])}
        self.skip_words = [w.upper() for w in e.get("exclude_godown_words", [])]
        self.ttl = e.get("cache_minutes", 60) * 60
        self._cache = ERP._shared          # survives the per-loop Runner re-creation

    def table(self, name):
        hit = self._cache.get(name)
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1]
        rows, off = [], 0
        while True:
            r = requests.get(f"{self.url}/{name}", params={"limit": 100000, "offset": off}, timeout=180)
            r.raise_for_status()
            page = r.json()
            rows += page
            if len(page) < 100000:
                break
            off += 100000
        self._cache[name] = (time.time(), rows)
        return rows

    def _index(self, name, key="ITEM_CODE"):
        k = f"_idx_{name}"
        hit = self._cache.get(k)
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1]
        idx = defaultdict(list)
        for r in self.table(name):
            idx[(r.get(key) or "").upper()].append(r)
        self._cache[k] = (time.time(), idx)
        return idx

    # ---------- R4 ----------
    def stock(self, code):
        """Usable stock of an item: [(godown code, godown name, qty)], G0019 (old return stock) excluded."""
        out = []
        for r in self._index(STOCK).get(code.upper(), []):
            q = f(r.get("YRCLQTY_ENGINE"))
            name = (r.get("GODOWN_NAME") or "").upper()
            if q > 0 and (r.get("GODOWN_CODE") or "").upper() not in self.skip and not any(w in name for w in self.skip_words):
                out.append((r["GODOWN_CODE"], (r.get("GODOWN_NAME") or "").strip(), q))
        return out

    def by_name(self, item, min_score=0.75, n=3):
        """Request without an item code: ERP items whose name matches, that have usable stock.
        [(score, code, erp name, stock list)] best first. Only a hint - the store must confirm."""
        if len(name_tokens(item)) < 1:
            return []
        hits = []
        for code, rows in self._index(STOCK).items():
            sc = name_score(item, rows[0].get("ITEM_NAME") or "")
            if sc >= min_score:
                st = self.stock(code)
                if st:
                    hits.append((sc, code, (rows[0].get("ITEM_NAME") or "").strip(), st))
        hits.sort(key=lambda h: (-h[0], -sum(s[2] for s in h[3])))
        return hits[:n]

    def known(self, code):
        return code.upper() in self._index(STOCK) or code.upper() in self._index(FY)

    # ---------- R9 / R10 ----------
    def purchases(self, code, n=5):
        """Last n GRNs of an item this FY: [(date, vendor, qty, rate)] newest first."""
        rows = [r for r in self._index(FY).get(code.upper(), []) if r.get("TNATURE") == "GRNI" and f(r.get("QTYRECD")) > 0]
        rows.sort(key=lambda r: r.get("LAST_DATE") or r.get("MON") or "", reverse=True)
        return [(r.get("LAST_DATE") or r.get("MON"), r.get("ACC_NAME") or "", f(r["QTYRECD"]),
                 round(f(r["VALRECD"]) / f(r["QTYRECD"]), 2)) for r in rows[:n]]

    # ---------- GRN for entered jobs ----------
    def grns(self, code):
        """Recent GRN vouchers of an item: [(grn no, date, po no, vendor, qty, rate)]."""
        out = []
        for r in self._index(RECENT).get(code.upper(), []):
            if r.get("TNATURE") == "GRNI" and f(r.get("QTYRECD")) > 0:
                out.append((r["VRNO"], r["VRDATE"], r.get("ORDER_VRNO") or "", r.get("ACC_NAME") or "",
                            f(r["QTYRECD"]), f(r.get("RATE")) or round(f(r.get("VALRECD")) / f(r["QTYRECD"]), 2)))
        return sorted(out, key=lambda g: g[1])
