"""WhatsApp approval groups -> PROJECT AND MODIFICATION sheet.

python sync.py --once          one run (writes)
python sync.py --once --dry    one run, print rows, write nothing, checkpoint not moved
python sync.py                 loop every interval_minutes (Docker)
"""
import datetime as dt
import os
import re
import sys
import time
import traceback
import zlib

import ai
from common import load_config, pg_db, pg_url, read_state, write_state
from gsheet import Sheet, norm
from erp import item_code
from wa import Evolution

JOB_RE = re.compile(r"\bJOB(?:_[US])?23-\d{4,5}\b", re.I)
STORE_RE = re.compile(r"\bSTORE\s*(ISSUES?|TRANSFER|TRANSFAR|TRANSFOR)\b", re.I)
APPROVED_RE = re.compile(r"\bapproved\b", re.I)
NOT_APPROVAL_LINE_RE = re.compile(r"(noted|query|not\s+approved|hold|reject)", re.I)
APPROVAL_DATE_RE = re.compile(r"\((?:[\d/]+/)?(\d{1,2}-[A-Za-z]{3}-\d{2})\)")
# reminder-only text: every word is one of these -> no Gemini call
FILLER = set("urgent urgently approval approvals approve aproval pending panding pandig require required requires "
             "need needed please pls plz sir madam maam mam ma'am immediate immediately very kindly is for the of "
             "still waiting ok okay thanks thank you noted reminder".split())
ALREADY_RE = re.compile(r"\b(already|alredy|allready|attached|attach|attachment|shared|given|provided|mentioned|above|upar|"
                        r"diya|dia|bheja|bhej|present|check again|recheck)\b|\b(in|on|see) (the )?(excel|sheet|pdf|file|doc|"
                        r"document|quotation|quote|photo|image|attachment|xl|xls)\b|rate (is )?(in|there)", re.I)
DIFFERENT_RE = re.compile(r"\b(different|another|new|separate|alag|dusra|doosra|naya|not same|other)\b", re.I)
NOT_STOCK_RE = re.compile(r"(different|wrong|another|other)\s+(item|code|material)|item\s*code\b.*\b(different|wrong)|"
                          r"not\s+(in|available|there)\b|no\s+stock|not\s+in\s+(any|the)?\s*(store|godown)|godown.*\bnot\b|"
                          r"store\s+(me|mein)\s+nahi|nahi\s+hai", re.I)
CHASE_RE = re.compile(r"\b(pend\w*|pand\w*|waiting|status|urgent\w*|approv\w*|aproval|remind\w*|job\s*(no|number))\b", re.I)
REVIEW_HEADER = ["Time", "Group", "Requested by", "Target tab", "Why review", "DATE", "EQUIPMENT", "WORK DESCRIPTION (SHORT)",
                 "APPROVED VALUE", "DETAILS OF JOB", "APPROVAL TYPE", "WORK TYPE", "ACCOUNT POSTING TYPE", "Flags / check",
                 "Status", "Msg ids"]
CLOSED_BEFORE = dt.date(2025, 4, 1)          # R5: jobs before Apr-2025 are closed
DATE_FMTS = ("%d-%b-%y", "%d-%B-%y", "%d-%b-%Y", "%d-%B-%Y", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d")


def sheet_date(s):
    s = str(s).strip()
    for f in DATE_FMTS:
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


LOG_HEADER = ["Time", "Group", "Unit", "Sender", "Action", "Tab", "Row", "Job no", "Value", "Summary", "Check", "Msg ids"]

DRY = "--dry" in sys.argv
LOGGED_IDS = None        # msg ids in WA SYNC LOG, loaded once per process


def office_note(m, text):
    """An instruction for the AI added to a bundle (reprocess note / "new job" re-run); never sent anywhere."""
    return dict(m, id=f"note-{zlib.crc32(text.encode()):08x}", text="NOTE FROM OFFICE: " + text, is_media=False, type="text",
                file="", quoted="", quoted_text="", from_me=False)


def save_msg_times(msgs):
    """Exact WhatsApp time of the messages -> trace.wa_msg ("request received" on the dashboard). Never stops the bot."""
    vals = [(m["id"], m["ts"]) for m in msgs if m.get("id") and m.get("ts") and not str(m["id"]).startswith("note-")]
    if not vals or not pg_url():
        return
    try:
        import psycopg2
        con = psycopg2.connect(pg_url() + "/" + pg_db(), connect_timeout=10)
        try:
            with con, con.cursor() as c:
                c.executemany("INSERT INTO trace.wa_msg (msg_id, sent_at) VALUES (%s, to_timestamp(%s)) ON CONFLICT DO NOTHING", vals)
        finally:
            con.close()
    except Exception as e:
        log("MSG TIME NOT SAVED", repr(e)[:120])


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def bundles_of(msgs, gap_min):
    out = []
    for m in msgs:
        if out and out[-1][-1]["sender"] == m["sender"] and m["ts"] - out[-1][-1]["ts"] <= gap_min * 60:
            out[-1].append(m)
        else:
            out.append([m])
    return out


GEMINI_MIME = {"application/pdf", "image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
EXT_MIME = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
            ".heic": "image/heic", ".heif": "image/heif", ".gif": "image/gif", ".bmp": "image/bmp", ".tif": "image/tiff",
            ".tiff": "image/tiff", ".xlsx": "xlsx", ".xlsm": "xlsx", ".xls": "xls", ".csv": "text/csv", ".docx": "docx",
            ".doc": "doc", ".pptx": "pptx", ".odt": "odf", ".ods": "odf", ".odp": "odf", ".rtf": "rtf", ".txt": "text/plain",
            ".zip": "zip", ".htm": "text/html", ".html": "text/html", ".eml": "text/plain", ".json": "text/plain"}
TEXT_LIMIT = 30000


def _rows(out, cells):
    cells = ["" if v is None else (f"{v:g}" if isinstance(v, float) else str(v)) for v in cells]
    if any(c.strip() for c in cells):
        out.append(" | ".join(cells).rstrip(" |"))


def _xml_text(xml, para_tags=("</w:p>", "</a:p>", "</text:p>", "</text:h>"), row_tag=None):
    """Office XML -> text: paragraphs on new lines, table cells joined with ' | '."""
    s = xml.decode("utf-8", "ignore")
    s = re.sub(r"(</w:p>\s*)?</w:tc>|(</text:p>\s*)?</table:table-cell>", " | ", s)
    s = re.sub(r"</w:tr>|</table:table-row>", "\n", s)
    for t in para_tags:
        s = s.replace(t, "\n")
    s = re.sub(r"<w:tab/>|<w:br/>", " ", s)
    s = re.sub(r"<[^>]+>", "", s)
    import html
    s = html.unescape(s)
    return "\n".join(l.strip(" |") for l in s.splitlines() if l.strip(" |"))


def _ole_strings(data):
    """Old binary .doc / unknown OLE file: readable UTF-16 and ASCII runs (rough, but rates / items come through)."""
    u = re.findall(rb"(?:[\x20-\x7e]\x00){4,}", data)
    a = re.findall(rb"[\x20-\x7e\r\n\t]{6,}", data)
    txt = [x.decode("utf-16le", "ignore") for x in u] or [x.decode("latin-1") for x in a]
    return "\n".join(t.strip() for t in txt if t.strip() and not re.fullmatch(r"[\W_]+", t.strip()))


def file_text(kind, data):
    """Text out of any office / text document; "" if nothing readable."""
    import io
    import zipfile
    out = []
    if kind == "xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        for ws in wb.worksheets:
            out.append(f"## Sheet: {ws.title}")
            for r in ws.iter_rows(values_only=True):
                _rows(out, r)
    elif kind == "xls":
        import xlrd
        wb = xlrd.open_workbook(file_contents=data)
        for ws in wb.sheets():
            out.append(f"## Sheet: {ws.name}")
            for i in range(ws.nrows):
                _rows(out, ws.row_values(i))
    elif kind in ("docx", "pptx", "odf"):
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        if kind == "docx":
            parts = ["word/document.xml"] + sorted(n for n in names if re.match(r"word/(header|footer)\d*\.xml", n))
        elif kind == "pptx":
            parts = sorted((n for n in names if re.match(r"ppt/slides/slide\d+\.xml", n)),
                           key=lambda n: int(re.findall(r"\d+", n)[-1]))
        else:
            parts = ["content.xml"]
        for n in parts:
            if n in names:
                out.append(_xml_text(z.read(n)))
    elif kind == "rtf":
        s = data.decode("latin-1", "ignore")
        s = re.sub(r"\\'([0-9a-f]{2})", lambda m: bytes.fromhex(m.group(1)).decode("latin-1"), s)
        s = re.sub(r"\\(par|line|row)\b", "\n", s)
        s = re.sub(r"\\cell\b", " | ", s)
        s = re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", s)
        out.append(s)
    elif kind == "doc":
        out.append(_ole_strings(data))
    elif kind == "text/html":
        s = re.sub(r"(?s)<(script|style).*?</\1>", "", data.decode("utf-8", "ignore"))
        out.append(re.sub(r"<[^>]+>", " ", s))
    else:                                                    # txt / csv / json / eml
        for enc in ("utf-8", "utf-16", "latin-1"):
            try:
                out.append(data.decode(enc))
                break
            except UnicodeDecodeError:
                continue
    return "\n".join(o for o in out if o).strip()[:TEXT_LIMIT]


def sniff(mime, data, name=""):
    """What the file really is: WhatsApp often sends documents as application/octet-stream."""
    import os
    mime = (mime or "").split(";")[0].lower()
    ext = EXT_MIME.get(os.path.splitext((name or "").lower())[1])
    head = data[:4000]
    if data[:4] == b"%PDF":
        return "application/pdf"
    if data[:4] == b"PK\x03\x04":
        import io
        import zipfile
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile:
            return "zip"
        if "word/document.xml" in names:
            return "docx"
        if any(n.startswith("xl/") for n in names):
            return "xlsx"
        if any(n.startswith("ppt/") for n in names):
            return "pptx"
        if "content.xml" in names and "mimetype" in names:
            return "odf"
        return "zip"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":       # old Office (OLE)
        return "xls" if ext == "xls" or "excel" in mime else "doc"
    if data[:5] == b"{\\rtf":
        return "rtf"
    if mime.startswith("image/") or ext and ext.startswith("image/"):
        return mime if mime.startswith("image/") else ext
    if "spreadsheetml" in mime:
        return "xlsx"
    if "wordprocessingml" in mime:
        return "docx"
    if "presentationml" in mime:
        return "pptx"
    if "ms-excel" in mime:
        return "xls"
    if "msword" in mime:
        return "doc"
    return ext or mime


def usable_media(mime, data, name="", depth=0):
    """Any attachment -> what the AI can read: PDFs / photos as they are (other image formats converted to PNG),
    every document type (Word, Excel, PowerPoint, OpenOffice, RTF, text, CSV, HTML) as text, ZIPs opened."""
    if not data:
        return []
    kind = sniff(mime, data, name)
    label = f"File: {name}\n" if name else ""
    try:
        if kind in GEMINI_MIME:
            return [(kind, data)]
        if kind.startswith("image/"):                        # gif / bmp / tiff ... -> PNG
            import io
            from PIL import Image
            im = Image.open(io.BytesIO(data))
            im.seek(0)
            buf = io.BytesIO()
            im.convert("RGB").save(buf, "PNG")
            return [("image/png", buf.getvalue())]
        if kind == "zip":
            if depth > 1:
                return []
            import io
            import zipfile
            z = zipfile.ZipFile(io.BytesIO(data))
            out = []
            for n in sorted(z.namelist()):
                if not n.endswith("/") and z.getinfo(n).file_size < 15_000_000:
                    out += usable_media("", z.read(n), n.split("/")[-1], depth + 1)
            return out
        txt = file_text(kind, data)
        if txt:
            return [("text/plain", (label + txt).encode("utf-8"))]
        log("FILE EMPTY / NOT READABLE", name, kind)
    except Exception as e:
        log("FILE NOT READ", name, kind, repr(e)[:150])
    return []


STOP = set("REQUIRED FOR THE AND OF WITH NOS NO PCS RS GST EXTRA FREIGHT INCL L1 MM KG LTR SET".split())


def words(s):
    return {w for w in re.findall(r"[A-Z0-9]{2,}", str(s).upper()) if w not in STOP}


def eq_key(s):
    s = re.sub(r"NO(?=\d)", "", str(s).upper())
    return re.sub(r"[^A-Z0-9]", "", s)


def eq_key(name):
    """'SIOPLAS No-1' / 'SIOPLASS - 01' -> ('SIOPL', 1); 'SIOPLASS LINE 3' -> ('SIOPL', 3)."""
    u = str(name or "").upper()
    w = re.findall(r"[A-Z]{3,}", u)
    n = re.findall(r"\d+", u)
    return (w[0][:5] if w else "", int(n[-1]) if n else None)


class Runner:
    def __init__(self):
        self.cfg = load_config()
        self.sheet = Sheet(self.cfg["sheet_id"])
        self.evo = Evolution(self.cfg)
        self.jobs = read_state("jobs.json", {})        # msg id -> {tab,row,job}
        self.recent = read_state("recent.json", [])    # [{key,unit,ts,job}]
        self._equip = None
        self._jobidx = None
        self.dry, self.log = DRY, log
        from approvals import Router
        from erp import ERP
        self.router = Router(self)
        self.erp = ERP(self.cfg)
        t = self.cfg["tabs"]
        if not DRY:
            self.sheet.ensure_tab(t["log"], LOG_HEADER)

    # ---------- helpers ----------
    def equipment_id(self, name):
        if not name or name.upper() == "LOCATION" or re.search(r"&|,| AND ", name.upper()):
            return ""
        if self._equip is None:
            rows = self.sheet.get(f"'{self.cfg['tabs']['equipment_master']}'!A2:B")
            self._equip = {}
            for r in rows:
                if len(r) >= 2:
                    self._equip.setdefault(eq_key(r[1]), []).append(r[0])
        hits = self._equip.get(eq_key(name), [])
        return hits[0] if len(hits) == 1 else ""

    def write_log(self, g, b, action, tab="", row="", job="", value="", summary="", check=""):
        rec = [dt.datetime.now().strftime("%d-%b-%y %H:%M"), g["name"], g["unit"],
               b[0]["push"] or b[0]["phone"] or b[0]["sender"], action, tab, row, job, value, summary, check,
               " ".join(m["id"] for m in b)]
        log("LOG", rec[4:11])
        if not DRY:
            self.sheet.append(self.cfg["tabs"]["log"], [rec])
            save_msg_times(b)

    def locate_job(self, job):
        """JOB NO -> (tab, row); the three JOB NO columns are read once per run."""
        if self._jobidx is None:
            t = self.cfg["tabs"]
            self._jobidx = {}
            for tab in dict.fromkeys((t["LASER"]["project"], t["LASER"]["store_issue"], t["UIC"]["project"])):
                for i, v in enumerate(self.sheet.column(tab, "JOB NO")):
                    if str(v).strip():
                        self._jobidx.setdefault(str(v).strip().upper(), (tab, i + 2))
        return self._jobidx.get(job.upper(), (None, None))

    def already_in_sheet(self, tab, x, header_row=1, desc_h="WORK DESCRIPTION (SHORT)", val_h="APPROVED VALUE",
                         det_h="DETAILS OF JOB", job_h="JOB NO", eq_h="EQUIPMENT"):
        """Match against the last 80 filled rows (team still enters by hand). Returns job no / row or None."""
        hdr = self.sheet.headers(tab, header_row)
        end = self.sheet.next_row(tab, list(hdr)[0] if header_row != 1 else "DATE", header_row)
        start = max(header_row + 1, end - 80)
        from gsheet import col_letter
        rows = self.sheet.get(f"'{tab}'!A{start}:{col_letter(max(hdr.values()))}{end}")
        g = lambda r, h: (r[hdr[h]] if h in hdr and hdr[h] < len(r) else "")
        want = words(x.get("work_description", "") + " " + x.get("details", ""))
        val = x.get("approved_value") or 0
        mine_eq = eq_key(x.get("equipment"))
        for i, r in enumerate(rows):
            other = eq_key(g(r, norm(eq_h)) if norm(eq_h) in hdr else "")
            if mine_eq[0] and mine_eq[0] == other[0] and None not in (mine_eq[1], other[1]) and mine_eq[1] != other[1]:
                continue        # same machine family, different number (SIOPLAS-1 vs SIOPLASS LINE 3) -> a new request
            have = words(g(r, desc_h) + " " + g(r, det_h))
            try:
                v = float(str(g(r, val_h)).replace(",", "").replace("Rs", "").strip() or 0)
            except ValueError:
                v = 0
            same_val = val and v and abs(v - val) <= max(1, 0.01 * val)
            if val and v and not same_val:
                continue        # both amounts known and different -> a new request (e.g. NANO DIE 3,53,280 vs 60,720)
            overlap = len(want & have) / max(1, min(len(want), len(have)))
            if (same_val and overlap >= 0.3) or overlap >= 0.7:
                return g(r, job_h) or f"row {start + i}"
        return None

    def rowval(self, tab, row, header):
        """One API read per row (cached for this run) instead of one per cell - Sheets allows 60 reads/min."""
        if not hasattr(self, "_rows"):
            self._rows = {}
        if (tab, row) not in self._rows:
            r = self.sheet.get(f"'{tab}'!{row}:{row}")
            self._rows[(tab, row)] = r[0] if r else []
        hdr, r = self.sheet.headers(tab), self._rows[(tab, row)]
        i = hdr.get(norm(header))
        return r[i] if i is not None and i < len(r) else ""

    def job_is_closed(self, tab, row):
        """R5: job dated before 01-Apr-2025."""
        d = sheet_date(self.rowval(tab, row, "DATE"))
        return bool(d and d < CLOSED_BEFORE)

    def history(self, tab, rows_back=3000):
        """Last N job rows of a tab: (date, equipment key, job no, description words, value, details)."""
        if not hasattr(self, "_hist"):
            self._hist = {}
        if tab not in self._hist:
            hdr = self.sheet.headers(tab)
            end = self.sheet.next_row(tab)
            from gsheet import col_letter
            rows = self.sheet.get(f"'{tab}'!A{max(2, end - rows_back)}:{col_letter(max(hdr.values()))}{end}")
            g = lambda r, h: (r[hdr[h]] if h in hdr and hdr[h] < len(r) else "")

            def num(s):
                try:
                    return float(str(s).replace(",", "").replace("Rs", "").strip() or 0)
                except ValueError:
                    return 0.0
            self._hist[tab] = [(sheet_date(g(r, "DATE")), eq_key(g(r, "EQUIPMENT")), g(r, "JOB NO"),
                                words(g(r, "WORK DESCRIPTION (SHORT)")), num(g(r, "APPROVED VALUE")),
                                g(r, "DETAILS OF JOB")) for r in rows]
        return self._hist[tab]

    def last_rates(self, x, unit):
        """R9/R10: last purchase rate per item code from the LASER job history (DETAILS lines '... (CODE) - q U @ Rs R').
        Returns (text for message/remarks, suggestion APPROVE / NEGOTIATE / CHECK RATE or '')."""
        hist = self.history(self.cfg["tabs"]["LASER"]["project"])
        notes, sugg = [], []

        def judge(rate, last):
            if unit == "UIC":
                return "APPROVE" if rate <= last else "NEGOTIATE"
            return "NEGOTIATE" if rate > last * 1.10 else ("APPROVE" if rate <= last else "CHECK RATE")
        for it in x.get("items") or []:
            code, rate = item_code(it.get("code")), it.get("rate")
            if not code or not rate:
                continue
            if self.erp.on:                     # ERP purchase history (GRN) first
                try:
                    p = self.erp.purchases(code, 5)
                except Exception as e:
                    log("ERP ERROR", repr(e)[:100])
                    p = []
                if p:
                    d0, v0, _q, r0 = p[0]
                    sugg.append(judge(rate, r0))
                    notes.append(f"{code} last Rs {ai.inr(r0)} ({v0[:25]} {d0})"
                                 + (f", prev {', '.join('Rs ' + ai.inr(r) for _d, _v, _q2, r in p[1:3])}" if len(p) > 1 else ""))
                    continue
            for d, _e, job, _w, _v, det in reversed(hist):
                if code not in det.upper():
                    continue
                line = next((ln for ln in det.splitlines() if code in ln.upper()), "")
                m = re.search(r"@\s*Rs\.?\s*([\d,]+(?:\.\d+)?)", line, re.I)
                if not m:
                    continue
                last = float(m.group(1).replace(",", ""))
                if not last:
                    continue
                sugg.append(judge(rate, last))
                notes.append(f"{code} last Rs {ai.inr(last)} ({job} {d.strftime('%d-%b-%y') if d else ''})"
                             + (" LASER REF" if unit == "UIC" else ""))
                break
        if not sugg:
            return "", ""
        s = "NEGOTIATE" if "NEGOTIATE" in sugg else ("CHECK RATE" if "CHECK RATE" in sugg else "APPROVE")
        return "; ".join(notes), s

    def stock_check(self, x):
        """R4: usable ERP stock (G0019 excluded) of the coded items. Returns (text, fully_covered).
        Partly covered items keep only the balance qty (amount recomputed)."""
        if not self.erp.on or x.get("approval_type") == "STORE ISSUE":
            return "", False
        items = x.get("items") or []
        notes, covered, changed = [], 0, False
        x["stock_by_name"] = self.stock_by_name(items)
        for it in items:
            code, q = item_code(it.get("code")), it.get("qty")
            if not code or not q:
                continue
            try:
                st = self.erp.stock(code)
            except Exception as e:
                log("ERP ERROR", repr(e)[:100])
                return "", False
            have = sum(s[2] for s in st)
            if have <= 0:
                continue
            where = ", ".join(f"{gc} {gn[:22]}: {ai.inr(qq)}" for gc, gn, qq in st[:3])
            notes.append(f"{code} {ai.inr(have)} in store ({where})")
            if have >= q:
                covered += 1
                notes[-1] += f" -> ENOUGH IN STORE for {ai.inr(q)}, check before buying"
            else:
                it["qty"], it["amount"], changed = q - have, None, True
                it["note"] = ((it.get("note") or "") + f" BUY BALANCE {ai.inr(q - have)} (STOCK {ai.inr(have)})").strip()
        full = bool(items) and covered == len(items)
        if changed and not full:
            ai.finish(x)
        return "; ".join(notes), full

    def stock_by_name(self, items):
        """Items sent WITHOUT an item code: look the name up in the ERP stock report. Only flagged (approver /
        store to confirm), never used to cut the qty, because a name match can be a near miss."""
        cfg = self.cfg.get("erp") or {}
        if not cfg.get("match_by_name", True):
            return ""
        notes = []
        for it in items:
            name = (it.get("item") or "").strip()
            if item_code(it.get("code")) or not name:
                continue
            try:
                hits = self.erp.by_name(name, cfg.get("name_min_score", 0.75))
            except Exception as e:
                log("ERP NAME ERROR", repr(e)[:100])
                return ""
            for sc, code, ename, st in hits[:2]:
                have = sum(s[2] for s in st)
                where = ", ".join(f"{gc} {gn[:22]}: {ai.inr(qq)}" for gc, gn, qq in st[:2])
                notes.append(f"'{name[:40]}' may be {code} {ename[:45]} - {ai.inr(have)} in store ({where})")
        if notes:
            log("STOCK BY NAME", "; ".join(notes)[:300])
        return "; ".join(notes)

    def store_issue_posted(self, g, b, x, job):
        """Store issue / transfer: job entered without approval -> tell the requester in the group."""
        tag = f"@{b[0]['phone']}" if b[0]["phone"] else (x.get("name") or b[0]["push"])
        self.router.send(g["gid"], f"{tag} Job created: *{job}* (STORE ISSUE) - {x.get('work_description')}. "
                                   f"No approval needed, please collect from store.",
                         mentioned=[b[0]["phone"]], quoted_id=b[0]["id"], what="STORE ISSUE JOB")

    def already_posted(self, g, b, x, job, value):
        """Request matched a row already in the sheet (hand entry / earlier message): tell the requester the JOB no
        in the group; not approved yet -> send that job to the approver (once)."""
        if not str(job).upper().startswith("JOB"):
            return
        tab, row = self.locate_job(job)
        if not tab:
            return
        rv = lambda h: str(self.rowval(tab, row, h) or "").strip()
        item = " - ".join(v for v in (rv("WORK DESCRIPTION (SHORT)"), rv("EQUIPMENT")) if v)
        amt = rv("APPROVED VALUE")
        tag = f"@{b[0]['phone']}" if b[0]["phone"] else (x.get("name") or b[0]["push"])
        head = (f"{tag} This request is already in the sheet as *{job}* - {item}"
                f"{(' (Rs ' + amt + ')') if amt else ''}, entered {rv('DATE')}.")
        if rv("APPROVAL OF MD SIR").upper() == "TRUE":
            text = f"{head} It is *APPROVED* ({rv('APPROVAL DATE')}). Please proceed with PO."
        else:
            known = self.router.st["jobs"].get(job)
            text = f"{head} Approval is pending" + (" - it is already with the approver." if known else " - now sent to the approver.")
            if not known:
                self.router.add_job({"job": job, "tab": tab, "row": row, "unit": g["unit"], "gid": g["gid"], "group": g["name"],
                                     "phone": b[0]["phone"], "requester": x.get("name") or b[0]["push"],
                                     "item": item or x.get("work_description") or "",
                                     "value": float(amt.replace(",", "")) if amt.replace(",", "").replace(".", "").isdigit() else value,
                                     "vendor": (x.get("vendor") or "").upper(), "date": rv("DATE") or b[0]["date"],
                                     "prio": "NORMAL", "last": "", "suggestion": "", "stock": "",
                                     "check": "re-asked in group, already in sheet (check equipment: "
                                              f"request says {x.get('equipment') or '-'})", "codes": []})
        text += " If this is a different job, please reply here."
        self.router.send(g["gid"], text, mentioned=[b[0]["phone"]], quoted_id=b[0]["id"], what="ALREADY IN SHEET")

    def is_request(self, ob):
        t = " ".join(m["text"] for m in ob)
        w = re.findall(r"[a-z']+", t.lower())
        if any(m["is_media"] for m in ob) or JOB_RE.search(t):
            return True
        return len(t) >= 40 and not all(x in FILLER for x in w) and not ALREADY_RE.search(t)

    def recheck_reply(self, g, b):
        """Requester says the info is already there ("rate is in the excel", "already attached", "upar diya hai"),
        or replies to a bot message ("please share rate" / "already in the sheet as JOB..") -> the earlier request
        (the quoted one, else the sender's latest request without a job) is checked again together with this
        message, once. "Different / new job" under an "already in the sheet" reply -> entered as a new job."""
        texts = " ".join(m["text"] for m in b)
        qids = [m["quoted"] for m in b if m.get("quoted")]
        if any(q in self.jobs for q in qids):
            return False
        try:
            allm = self.evo.messages(g["gid"], int(time.time()) - self.cfg.get("chase_days", 30) * 86400)
        except Exception as e:
            log("RECHECK FETCH FAILED", repr(e)[:120])
            return False
        byid = {m["id"]: m for m in allm}
        force, want, to_bot = False, set(), False
        for q in qids:
            qm = byid.get(q)
            if not qm:
                continue
            if qm["from_me"]:
                to_bot = True
                if "already in the sheet" in qm["text"] and DIFFERENT_RE.search(texts):
                    force = True                       # "this is a different job" -> new job, no same-request skip
                if qm.get("quoted"):
                    want.add(qm["quoted"])             # bot reply quoted the original request
            else:
                want.add(q)
        tag = f"@{b[0]['phone']}" if b[0].get("phone") else "\x00"
        stock_dispute = bool(NOT_STOCK_RE.search(texts)) and any(
            m["from_me"] and "is available in stock" in m["text"] and tag in m["text"]
            and 0 < b[0]["ts"] - m["ts"] < 3 * 86400 for m in allm)
        if stock_dispute:                      # "my item code is different / not in store" -> his request as a purchase
            force, want = True, set()
        if not (want or to_bot or ALREADY_RE.search(texts) or stock_dispute):
            return False
        old = [m for m in allm if not m["from_me"] and m["ts"] < b[0]["ts"]]
        bundles = bundles_of(old, self.cfg["bundle_gap_minutes"])
        target = next((ob for ob in bundles if any(m["id"] in want for m in ob)), None) if want else None
        if not target and not want:                    # no quote: the sender's latest request that has no job
            reqs = [ob for ob in bundles if ob[0]["sender"] == b[0]["sender"] and self.is_request(ob)
                    and not any(m["id"] in self.jobs for m in ob)]
            target = reqs[-1] if reqs else None
        if not target or (not force and any(m["id"] in self.jobs for m in target)):
            return False
        done = self.router.st.setdefault("chased", {})
        key = f"recheck:{target[0]['id']}:{'new' if force else 'again'}"
        if key in done:
            return False
        done[key] = time.time()
        self.write_log(g, b, "RECHECK EARLIER REQUEST" + (" - AS NEW JOB" if force else ""), summary=texts[:150],
                       check="earlier request: " + " ".join(m["id"] for m in target))
        ids = {m["id"] for m in target}
        extra = [dict(m, quoted_text="") if force else m for m in b if m["id"] not in ids]
        if stock_dispute:
            extra.append(office_note(b[-1], "STOCK DISPUTED: the requester says the item the bot found in store is a "
                                             "different item / not in any store. This is a PURCHASE request (kind new_request); "
                                             "use the item code the requester gave."))
        elif force:
            extra.append(office_note(b[-1], "the requester says this is a NEW, separate request (not the job already "
                                             "in the sheet). Treat it as kind new_request, not an update."))
        self.handle(g, target + extra, force=force, renotify=not force)
        return True

    def group_approval(self, g, b):
        """config group_approvers {lid: name}: a senior writes "Approved (by MD sir on phone)" ON a request / bot
        message in the group (18-Dec-26 Sanjay on Building-C). The job = JOB no in the quoted text, else the job of
        the quoted request, else the ONE open job its words fit. Not found -> False (normal handling)."""
        from approvals import classify, ASKING
        texts = " ".join(m["text"] for m in b)
        if classify(texts) != "APPROVED" or ASKING.search(texts) or len(texts) > 150:
            return False
        q = next((m["quoted"] for m in b if m.get("quoted")), None)
        if not q:
            return False
        name = self.cfg["group_approvers"][b[0]["sender"]]
        job = self.jobs[q]["job"] if q in self.jobs else ""
        if not job:
            try:
                allm = self.evo.messages(g["gid"], int(time.time()) - self.cfg.get("chase_days", 30) * 86400)
            except Exception as e:
                log("GROUP APPROVAL FETCH FAILED", repr(e)[:120])
                return False
            byid = {m["id"]: m for m in allm}
            qm = byid.get(q) or {}
            bundle = next((ob for ob in bundles_of([m for m in allm if not m["from_me"]], self.cfg["bundle_gap_minutes"])
                           if any(m["id"] == q for m in ob)), [qm] if qm else [])
            job = next((self.jobs[m["id"]]["job"] for m in bundle if m["id"] in self.jobs), "")
            ctx = " ".join(f"{m.get('text', '')} {m.get('file', '')}" for m in bundle)
            jm = JOB_RE.search(ctx + " " + (qm.get("quoted_text") or ""))
            job = job or (jm.group(0).upper() if jm else "") or self.router.match_job(ctx, with_md=True)
        if not job:
            return False
        md = re.search(r"\b(md|deepak)\b", texts, re.I)
        by = f"MD sir (on phone, per {name})" if md else name
        try:
            j = self.router.dashboard_job(job)
        except ValueError:
            return False
        self.write_log(g, b, f"GROUP APPROVAL ({name})", job=job, summary=texts[:150])
        self.router.decide(j, "APPROVED", by, texts, b[0]["date"], mid=b[0]["id"])
        self.router.save()
        return True

    def chase(self, g, b):
        """Requester writes "approval pending" (no job no): find the request it is about - the quoted message,
        else the sender's latest real request in this group (last chase_days) - and recheck it:
        job known -> post JOB no + status in the group (not approved -> make sure it is with the approver);
        never entered -> run the request again (already-in-sheet check, else new job)."""
        m0 = b[0]
        quoted = next((m["quoted"] for m in b if m.get("quoted")), None)
        if quoted in self.jobs:
            target = None
            job = self.jobs[quoted]["job"]
        else:
            days = self.cfg.get("chase_days", 30)
            try:
                old = [m for m in self.evo.messages(g["gid"], int(time.time()) - days * 86400)
                       if not m["from_me"] and m["ts"] < m0["ts"]]
            except Exception as e:
                log("CHASE FETCH FAILED", repr(e)[:120])
                return
            byid = {m["id"]: m for m in old}
            for _ in range(4):                 # "Reminder 2" -> "Kindly approve" -> the request: follow the chain
                qm = byid.get(quoted)
                if not (qm and qm.get("quoted") and not qm["is_media"] and len(qm["text"]) < 150 and CHASE_RE.search(qm["text"])):
                    break
                quoted = qm["quoted"]
            reqs = []
            for ob in ([] if quoted in self.jobs else bundles_of(old, self.cfg["bundle_gap_minutes"])):
                if quoted and any(m["id"] == quoted for m in ob):
                    reqs = [ob]
                    break
                if ob[0]["sender"] != m0["sender"]:
                    continue
                if self.is_request(ob):
                    reqs.append(ob)
            if quoted in self.jobs:
                reqs = [None]
            elif not reqs:
                self.write_log(g, b, "CHASE - NO EARLIER REQUEST FOUND", summary=m0["text"][:150], check="CHECK")
                return
            target = reqs[-1]
            job = self.jobs[quoted]["job"] if target is None else \
                next((self.jobs[m["id"]]["job"] for m in target if m["id"] in self.jobs), "")
        chased = self.router.st.setdefault("chased", {})
        tid = job or target[0]["id"]
        if time.time() - chased.get(tid, 0) < self.cfg.get("chase_gap_hours", 12) * 3600:
            self.write_log(g, b, "CHASE - ALREADY RECHECKED", job=job, summary=m0["text"][:150])
            return
        chased[tid] = time.time()
        if job:
            self.write_log(g, b, "CHASE - RECHECK", job=job, summary=m0["text"][:150])
            self.already_posted(g, b, {"name": m0["push"]}, job, "")
        else:
            self.write_log(g, b, "CHASE - REQUEST RUN AGAIN", summary=" ".join(m["text"] for m in target)[:150],
                           check="earlier request had no job: " + " ".join(m["id"] for m in target))
            self.handle(g, target, renotify=True)

    def stock_available(self, g, b, x, stock_txt):
        """R4: everything is in store -> no purchase job; pick-up message in the group, row in the review queue."""
        names = ", ".join((it.get("item") or "")[:40] for it in x.get("items") or [])
        tag = f"@{b[0]['phone']}" if b[0]["phone"] else (x.get("name") or b[0]["push"])
        self.router.send(g["gid"], f"{tag} {names} is available in stock: {stock_txt}. Please issue from store; no purchase needed.",
                         mentioned=[b[0]["phone"]], what="STOCK AVAILABLE")
        rt = self.cfg["tabs"].get("review", "WA REVIEW QUEUE")
        rec = [dt.datetime.now().strftime("%d-%b-%y %H:%M"), g["name"], x.get("name") or b[0]["push"], "-",
               "STOCK AVAILABLE - issue from store, no purchase job", b[0]["date"], x.get("equipment") or "LOCATION",
               x.get("work_description"), x.get("approved_value") or "", x.get("details"), x.get("approval_type"),
               x.get("work_type"), x.get("account_posting"), stock_txt, "STOCK - NO PURCHASE", " ".join(m["id"] for m in b)]
        if DRY:
            log("DRY STOCK", rec)
        else:
            self.sheet.ensure_tab(rt, REVIEW_HEADER)
            self.sheet.append(rt, [rec])
        self.write_log(g, b, "STOCK AVAILABLE - NO PURCHASE", rt, summary=x["summary"], check=stock_txt)

    def fill_grn(self):
        """After approval: GRN NO / GRN date / MATERIAL PO NO / Material Received Status from ERP GRNs of the job's items."""
        if not self.erp.on:
            return
        for j in self.router.st["jobs"].values():
            if j.get("grn") or not j.get("codes") or j.get("status") in ("REJECTED",):
                continue
            try:                               # one bad job must not stop the GRN fill of the others
                self._fill_grn_job(j)
            except Exception as e:
                log("ERP GRN ERROR", j.get("job"), repr(e)[:200])
        self.router.save()

    def _fill_grn_job(self, j):
        jd = sheet_date(j.get("date", ""))
        hits = []
        for code in j["codes"]:
            for grn, d, po, vend, q, rate in self.erp.grns(code):
                if jd and dt.date.fromisoformat(d) < jd:
                    continue
                if j.get("vendor") and not (words(vend) & words(j["vendor"])):
                    continue
                hits.append((grn, d, po))
        if not hits:
            return
        grn = sorted(set(hits), key=lambda h: h[1])
        vals = {"GRN NO": ", ".join(h[0] for h in grn), "GRN date": dt.date.fromisoformat(grn[-1][1]).strftime("%d-%b-%y"),
                "MATERIAL PO NO": ", ".join(sorted({h[2] for h in grn if h[2]})),
                "Material Received Status": "RECEIVED" if len({c for c in j["codes"]}) <= len(grn) else "PARTIAL"}
        row_now = {h: self.rowval(j["tab"], j["row"], h) for h in vals}
        vals = {h: v for h, v in vals.items() if not row_now.get(h)}      # never overwrite what people filled
        if vals and not DRY:
            self.sheet.write_row(j["tab"], j["row"], vals, mark={"color": self.cfg["highlight"]["color"],
                                                                  "note": "AUTO from ERP (GRN)"})
        j["grn"] = grn[-1][0]
        log("GRN FILLED" if vals else "GRN ALREADY IN SHEET", j["job"], vals)
        self.write_log({"name": "ERP", "unit": j["unit"]}, [{"push": "ERP", "phone": "", "sender": "ERP", "id": ""}],
                       "GRN FROM ERP", j["tab"], j["row"], j["job"], summary=str(vals)[:200])

    def last_amc(self, tab, x):
        """R8: value of the previous AMC for the same work in the last ~15 months."""
        want = words(x.get("work_description", "")) - {"AMC", "RENEWAL", "REQUIRED"}
        today = dt.date.today()
        for d, _e, job, w, v, det in reversed(self.history(tab)):
            if d and (today - d).days <= 460 and v and ("AMC" in w or "AMC" in det.upper()):
                w = w - {"AMC", "RENEWAL", "REQUIRED"}
                if want and len(want & w) / max(1, min(len(want), len(w))) >= 0.5:
                    return v, job
        return None, None

    def repeat_repair(self, tab, x):
        """R6: same machine + similar work in the last 12 months -> 'JOB.. dd-Mon-yy' else None."""
        eq = eq_key(x.get("equipment") or "")
        if not eq or eq == "LOCATION":
            return None
        want = words(x.get("work_description", "")) - words(x.get("equipment", "")) - {"REPAIR", "REPAIRING", "REQUIRED"}
        today = dt.date.today()
        for d, e, job, w, _v, _det in reversed(self.history(tab)):
            if d and (today - d).days <= 365 and e == eq:
                w = w - {"REPAIR", "REPAIRING", "REQUIRED"}
                if want and len(want & w) / max(1, min(len(want), len(w))) >= 0.5:
                    return f"{job} {d.strftime('%d-%b-%y')}"
        return None

    def mark(self, g, b):
        """Highlight + note for every cell this system writes."""
        h = self.cfg.get("highlight") or {}
        if not h.get("color"):
            return None
        when = dt.datetime.now().strftime("%d-%b-%y %H:%M")
        who = b[0]["push"] or b[0]["phone"] or b[0]["sender"]
        return {"color": h["color"], "note": f"{h.get('note', 'AUTO from WhatsApp')}\n{g['name']} - {who} - {b[0]['date']}\nwritten {when}"}

    # ---------- handlers ----------
    def handle_approval(self, g, b):
        """Puja's 'Approved (dd-Mon-yy) ...' posts: every JOB no on a line that is not a Noted/Query line."""
        done = False
        for m in b:
            if not APPROVED_RE.search(m["text"].split(chr(10))[0]):
                continue
            d = APPROVAL_DATE_RE.search(m["text"])
            date = d.group(1) if d else m["date"]
            by = "Shambhu da" if "shambhu" in m["text"].lower() else "MD"
            targets, desc, approved = [], {}, []
            for line in m["text"].splitlines():
                if NOT_APPROVAL_LINE_RE.match(line.strip()):
                    continue
                # "JOB23-03145 - HYDRAULIC PUMP ... ; JOB23-03146 - ..." -> text after each job no
                for part in re.split(r"(?=\bJOB(?:_[US])?23-\d)", line, flags=re.I):
                    j = JOB_RE.search(part)
                    if j:
                        targets.append(j.group(0).upper())
                        desc[j.group(0).upper()] = part[j.end():]
            if m["quoted"] in self.jobs and not targets:
                targets.append(self.jobs[m["quoted"]]["job"])
            for job in dict.fromkeys(targets):
                tab, row = self.locate_job(job)
                if not row:
                    self.write_log(g, [m], "APPROVAL - JOB NOT FOUND", job=job, summary=m["text"][:200], check="CHECK")
                    continue
                if self.job_is_closed(tab, row):
                    self.write_log(g, [m], "OLD JOB (before Apr-2025) - IGNORED", tab, row, job)
                    continue
                want = words(desc.get(job, ""))
                if len(want) >= 2:     # line names the work -> must match the row, else the job no is someone else's
                    have = words(self.rowval(tab, row, "WORK DESCRIPTION (SHORT)") + " " +
                                 self.rowval(tab, row, "DETAILS OF JOB"))
                    if len(want & have) / max(1, min(len(want), len(have))) < 0.3:
                        self.write_log(g, [m], "APPROVAL - JOB NO / WORK MISMATCH", tab, row, job,
                                       summary=desc[job][:200], check="CHECK: job no points to other work")
                        continue
                if not DRY:
                    self.sheet.write_row(tab, row, {"APPROVAL OF MD SIR": True, "APPROVAL DATE": date},
                                         mark=self.mark(g, [m]))
                self.write_log(g, [m], f"APPROVED ({by})", tab, row, job, summary=date)
                self.router.closed_in_group(job, by)
                approved.append(self.requester_of(job, tab, row))
                done = True
            if not targets:
                self.write_log(g, [m], "APPROVAL - NO JOB NO", summary=m["text"][:200], check="CHECK")
            self.router.group_approved(g["gid"], approved, by, date)
        return done

    def requester_of(self, job, tab, row):
        """(job, item, phone, name) of who asked for the job: routed job first, else the sheet's NAME column."""
        j = self.router.st["jobs"].get(job) or {}
        if j:
            return job, j.get("item", ""), j.get("phone", ""), j.get("requester", "")
        name = self.rowval(tab, row, "NAME") if "NAME" in self.sheet.headers(tab) else ""
        digits = re.sub(r"\D", "", name or "")
        phone = ("91" + digits[-10:]) if len(digits) >= 10 else ""
        name = re.sub(r"\(?\+?[\d\s-]{10,}\)?", "", name or "").strip()
        return job, self.rowval(tab, row, "WORK DESCRIPTION (SHORT)"), phone, name

    def handle(self, g, b, reviewed=False, force=False, renotify=False):
        """reviewed=True: Puja ma'am said OK on the review message -> enter even if big / unsure.
        force=True: re-run asked by hand (config reprocess_ids) -> no duplicate / already-in-sheet skip.
        renotify=True: (config renotify_ids) a request skipped as already-in-sheet -> run again so the JOB no is posted."""
        if all(m.get("from_me") for m in b):     # our own bot posts (approval / follow-up messages)
            return
        texts = " ".join(m["text"] for m in b)
        has_media = any(m["is_media"] for m in b)
        approver = b[0]["sender"] in self.cfg["approvers"] or b[0]["phone"] in self.cfg["approvers"]

        if approver:                       # approvals / "entered" notes: rules only, no Gemini
            if b[0]["sender"] == self.router.reviewer_lid() and b[0]["phone"]:
                self.router.st["reviewer_phone"] = b[0]["phone"]          # Puja ma'am's number for review messages
            if not self.handle_approval(g, b) and texts:
                self.write_log(g, b, "NOTE (approver)", summary=texts[:200])
            return
        if b[0]["sender"] in (self.cfg.get("group_approvers") or {}) and not has_media and self.group_approval(g, b):
            return                         # "Approved by MD sir on phone" from a senior, on a request -> job approved
        ws = re.findall(r"[a-z']+", texts.lower())
        says_present = ALREADY_RE.search(texts) or (DIFFERENT_RE.search(texts) and any(m.get("quoted") for m in b))
        if not has_media and not JOB_RE.search(texts) and not (force or renotify or reviewed) and len(texts) < 250 \
                and says_present and self.recheck_reply(g, b):
            return                         # "rate already given / see the excel" -> earlier request checked again
        if not (force or renotify or reviewed) and not JOB_RE.search(texts) and any(m.get("quoted") for m in b) \
                and (has_media or len(texts) >= 20) and not (len(texts) < 150 and CHASE_RE.search(texts) and not has_media) \
                and self.recheck_reply(g, b):
            return                         # photos / quotation sent as a reply to the request or to the bot's ask
        quoted_chase = any(m.get("quoted") for m in b) and len(texts) < 150 and CHASE_RE.search(texts)
        if not has_media and not JOB_RE.search(texts) and (len(texts) < 20 or all(w in FILLER for w in ws) or quoted_chase):
            if CHASE_RE.search(texts) and not (force or renotify or reviewed):
                self.chase(g, b)           # "approval pending" -> recheck the sender's earlier request
            return                         # ok / thanks / emoji

        media, cap = [], self.cfg["gemini"]["max_media_per_request"]
        for m in b:
            if m["is_media"] and len(media) < cap:
                got = self.evo.media(m["id"])
                if got:
                    media += usable_media(*got, name=m.get("file") or "")[:cap - len(media)]
        try:
            x = ai.extract(self.cfg, g["unit"], g["name"], b, media)
        except ai.BadAnswer as e:
            self.write_log(g, b, "NOT READ - ENTER BY HAND", summary=(texts or b[0]["file"])[:200], check=f"CHECK: {e}")
            return
        x["job_no"] = (x.get("job_no") or "").upper()
        check = ", ".join(x.get("unsure") or [])

        if x["kind"] == "other":           # logged so the msg id is "done" -> never sent to AI again
            self.write_log(g, b, "CHAT (no action)", summary=x.get("summary") or texts[:150])
            return
        if x["kind"] == "update" and (force or renotify) and x.get("work_description") and not (
                x["job_no"] or any(m.get("quoted") in self.jobs for m in b)):
            x["kind"] = "new_request"      # re-run of a request that never got a job -> enter it
        if x["kind"] == "update" and force and x.get("work_description") and x.get("approved_value"):
            x["kind"] = "new_request"      # re-run asked as a NEW job -> never folded into the old job
        if x["kind"] == "update":
            job = x["job_no"] or next((self.jobs[m["quoted"]]["job"] for m in b if m["quoted"] in self.jobs), "")
            tab, row = self.locate_job(job) if job else (None, None)
            if not row and not (force or renotify) and self.recheck_reply(g, b):
                return
            if row and self.job_is_closed(tab, row):
                self.write_log(g, b, "OLD JOB (before Apr-2025) - IGNORED", tab, row, job, summary=x["summary"])
                return
            if row and not DRY and "REMARKS" in self.sheet.headers(tab):
                old = self.rowval(tab, row, "REMARKS")
                self._rows.pop((tab, row), None)
                self.sheet.write_row(tab, row, {"REMARKS": (old + "\n" if old else "") + f"{b[0]['date']} AUTO (WhatsApp): {x['summary']}"},
                                     mark=self.mark(g, b))
            self.write_log(g, b, "UPDATE" if row else "UPDATE - JOB NOT FOUND", tab or "", row or "", job,
                           summary=x["summary"], check=check)
            return

        # ---- new request ----
        key = eq_key(x.get("work_description", ""))[:60]
        now = b[0]["ts"]
        self.recent = [r for r in self.recent if now - r["ts"] < 15 * 86400]     # R12: 15 days
        val = x.get("approved_value") or 0
        mine = words(x.get("work_description", ""))

        def same(r):
            if r["key"] == key:
                return True
            w = set(r.get("words") or [])
            ov = len(mine & w) / max(1, min(len(mine), len(w)))
            return bool(val and r.get("value") and abs(r["value"] - val) <= max(1, 0.01 * val) and ov >= 0.5)
        dup = None if (force or renotify) else next((r for r in self.recent if same(r) and not (reviewed and r.get("job") == "review")), None)
        if dup:
            same = dup["unit"] == g["unit"]
            self.write_log(g, b, "DUPLICATE - SKIPPED" if same else f"ALSO IN {dup['unit']} GROUP - SKIPPED",
                           job=dup.get("job", ""), summary=x["summary"], check="" if same else "CHECK: LASER or UIC?")
            return

        t = self.cfg["tabs"]
        stock_txt, stock_full = self.stock_check(x)                                                   # R4
        if stock_full and any(m["text"].startswith("NOTE FROM OFFICE: STOCK DISPUTED") for m in b):
            stock_full = False                 # requester said the store item is a different one -> purchase job
            stock_txt = f"requester says NOT in store / different item (bot matched: {stock_txt}) - check"
        if stock_full:
            self.stock_available(g, b, x, stock_txt)
            self.recent.append({"key": key, "unit": g["unit"], "ts": now, "value": val, "words": sorted(mine), "job": "stock"})
            return
        value = x.get("approved_value")
        cat, prio = x.get("category") or "", x.get("priority") or "NORMAL"
        # store issue / store transfer: nothing to buy -> no rate, no approval; enter the job directly
        store_issue = x.get("approval_type") == "STORE ISSUE" or bool(STORE_RE.search(
            " ".join(str(x.get(k) or "") for k in ("work_description", "summary", "details"))))
        if store_issue:
            x["approval_type"] = "STORE ISSUE"
            x["missing"] = [m for m in x.get("missing") or [] if m.lower() not in ("rate", "vendor", "quotation")]
        missing = [s.lower() for s in x.get("missing") or []]
        civil_need = ("photo", "drawing", "quotation") if self.cfg.get("civil_hold_for_photos") else ("quotation",)
        civil_gap = cat == "CIVIL" and any(k in missing for k in civil_need) and not value                # R3
        civil_check = [k for k in ("photo", "drawing") if cat == "CIVIL" and k in missing and not civil_gap]
        if not store_issue and (value in (None, 0) or "rate" in missing or civil_gap):                # R2 / R3
            tab, hr = t["awaiting_rate"], t["awaiting_rate_header_row"]
            hit = self.already_in_sheet(tab, x, hr, desc_h="ITEM", val_h="-", det_h="RATE / SUPPLIER", job_h="JOB NO (AFTER ENTRY)",
                                       eq_h="MACHINE")
            if hit:
                self.write_log(g, b, "ALREADY IN AWAITING RATE", tab, job=hit, summary=x["summary"])
                return
            row = self.sheet.next_row(tab, "Received on (WhatsApp)", hr)
            status = "Awaiting photos & drawings" if civil_gap else "Awaiting rate"
            vals = {"Received on (WhatsApp)": b[0]["date"], "Requested by": x.get("name") or b[0]["push"],
                    "Item": x.get("work_description"), "Qty": "", "Machine": x.get("equipment"),
                    "Missing": ", ".join(x.get("missing") or ["rate"]), "Status": status,
                    "Rate / supplier": x.get("details")}
            if DRY:
                log("DRY AWAITING", tab, row, vals)
            else:
                self.sheet.write_row(tab, row, vals, header_row=hr, mark=self.mark(g, b))
            self.write_log(g, b, status.upper(), tab, row, summary=x["summary"], check=check)
            self.router.add_awaiting({"tab": tab, "row": row, "gid": g["gid"], "phone": b[0]["phone"],
                                      "requester": x.get("name") or b[0]["push"], "item": x.get("work_description") or "",
                                      "civil": civil_gap, "date": b[0]["date"]})
            self.recent.append({"key": key, "unit": g["unit"], "ts": now, "value": val, "words": sorted(mine), "job": ""})
            return

        store_only = store_issue and g["unit"] == "LASER"
        tab = t[g["unit"]]["store_issue" if store_only else "project"]
        hit = None if force else self.already_in_sheet(tab, x)
        if hit:
            self.write_log(g, b, "ALREADY IN SHEET - SKIPPED", tab, job=hit, value=value, summary=x["summary"])
            self.recent.append({"key": key, "unit": g["unit"], "ts": now, "value": val, "words": sorted(mine), "job": hit})
            self.already_posted(g, b, x, hit, value)
            return
        # flags written in front of REMARKS
        flags = []
        if prio == "MOST_URGENT" or cat == "CHILLER":                                                  # R7
            flags.append("MOST URGENT (CHILLER) - send to approver + MD now")
        elif prio == "URGENT":
            flags.append("URGENT")
        auto = ""                                                                                      # R8
        if cat == "POLLUTION":
            auto = "POLLUTION JOB"
        elif cat == "AMC":
            prev, pjob = self.last_amc(tab, x)
            if prev and value and value <= prev * 1.05:
                auto = f"AMC +{(value / prev - 1) * 100:.1f}% vs {pjob} Rs {ai.inr(prev)}"
            else:
                flags.append(f"AMC: last {pjob} Rs {ai.inr(prev)} -> above 5%, normal approval" if prev else
                             "AMC: last AMC value not found in sheet - normal approval")
        if auto:
            flags.append(f"AUTO-APPROVE RULE ({auto})")
        if stock_txt:
            flags.append(f"STOCK: {stock_txt} - buy only balance")
        if civil_check:
            flags.append("CHECK: no site " + " / ".join(civil_check) + " given (quotation is there)")
        if x.get("stock_by_name"):
            flags.append(f"CHECK: STOCK (no item code, matched by name): {x['stock_by_name']} - confirm with store before buying")
        last_txt, suggestion = self.last_rates(x, g["unit"])                                           # R9 / R10
        if last_txt:
            flags.append(f"LAST RATE: {last_txt} -> {suggestion}")
        rep =self.repeat_repair(tab, x) if cat == "REPAIR" or "REPAIR" in (x.get("approval_type") or "") else None
        if rep:                                                                                        # R6
            flags.append(f"REPEAT REPAIR ({rep}) - ask Sanjay ji: repair or new?")

        # human review queue: low confidence or > Rs 10 lakh (not chiller) -> not entered, Puja checks first
        conf = x.get("confidence")
        lim = self.cfg.get("review", {}).get("max_value", 1000000)
        why = []
        if conf is not None and conf < self.cfg.get("review", {}).get("min_confidence", 0.8):
            why.append(f"AI confidence {conf:.2f}")
        if value and value > lim and cat != "CHILLER":
            why.append(f"value above Rs {ai.inr(lim)}")
        if why and not self.cfg.get("review", {}).get("enabled", True):
            flags.append("CHECK: " + ", ".join(why))       # review off (2-Dec): enter + send to Shambhu da with the reason
            why = []
        if why and not store_issue and not reviewed:
            rt = t.get("review", "WA REVIEW QUEUE")
            rec = [dt.datetime.now().strftime("%d-%b-%y %H:%M"), g["name"], x.get("name") or b[0]["push"], tab,
                   ", ".join(why), b[0]["date"], x.get("equipment") or "LOCATION", x.get("work_description"),
                   value or "", x.get("details"), x.get("approval_type"), x.get("work_type"), x.get("account_posting"),
                   "; ".join(flags + ([f"CHECK: {check}"] if check else [])), "PENDING REVIEW", " ".join(m["id"] for m in b)]
            if DRY:
                log("DRY REVIEW", rec)
            else:
                self.sheet.ensure_tab(rt, REVIEW_HEADER)
                self.sheet.append(rt, [rec])
            self.write_log(g, b, "REVIEW QUEUE (not entered)", rt, value=value, summary=x["summary"], check=", ".join(why))
            self.router.ask_review(g, b, x, value, why, flags, check, tab)
            self.recent.append({"key": key, "unit": g["unit"], "ts": now, "value": val, "words": sorted(mine), "job": "review"})
            return

        row = self.sheet.next_row(tab)
        vals = {
            "DATE": b[0]["date"],
            "EQUIPMENT ID": self.equipment_id(x.get("equipment")),
            "EQUIPMENT": x.get("equipment") or "LOCATION",
            "LOCATION": x.get("location"),
            "WORK TYPE": x.get("work_type"),
            "APPROVAL TYPE OF STORE ISSUE/PROJECT": x.get("approval_type"),
            "WORK DESCRIPTION (SHORT)": x.get("work_description"),
            "ACCOUNT POSTING TYPE": x.get("account_posting"),
            "APPROVED VALUE": value,
            "DETAILS OF JOB": x.get("details"),
            "NAME": x.get("name") or b[0]["push"].upper(),
            "REMARKS": " | ".join(["AUTO (WhatsApp)"] + flags + ([f"CHECK: {check}"] if check else [])),
        }
        if DRY:
            log("DRY ROW", tab, row, vals)
            job = "(dry)"
        else:
            self.sheet.write_row(tab, row, vals, never=self.cfg["never_write_headers"], mark=self.mark(g, b))
            job = self.sheet.cell(tab, "JOB NO", row)
            if self._jobidx is not None and job:
                self._jobidx[job.upper()] = (tab, row)
            for m in b:
                self.jobs[m["id"]] = {"tab": tab, "row": row, "job": job}
        self.recent.append({"key": key, "unit": g["unit"], "ts": now, "value": val, "words": sorted(mine), "job": job})
        self.write_log(g, b, "NEW JOB" + (" - MOST URGENT" if "MOST URGENT" in " ".join(flags) else ""),
                       tab, row, job, value, x["summary"], "; ".join(flags + ([check] if check else [])))

        # ---- approval routing (sends only when routing.enabled) ----
        self.router.rate_arrived(b[0]["phone"], mine, job, b[0]["date"], x.get("name") or b[0]["push"])                             # R2
        if not job:
            return
        if store_issue:                                                                                # no approval needed
            self.store_issue_posted(g, b, x, job)
            return
        if rep and not auto:                                                                           # R6: ask Sanjay ji
            name, num = self.router.person("approver_l2")
            self.router.send(num, f"Repeat repair: {x.get('work_description')} ({x.get('equipment')}) - earlier {rep}. "
                                  f"New request {job} Rs {ai.inr(value) if value else '-'}. Repair again or buy new?",
                             what="REPEAT REPAIR ASK")
        info = {"job": job, "tab": tab, "row": row, "unit": g["unit"], "gid": g["gid"], "group": g["name"],
                "phone": b[0]["phone"], "requester": x.get("name") or b[0]["push"],
                "item": f"{x.get('work_description')} - {x.get('equipment') or ''}".strip(" -"),
                "value": value, "vendor": (x.get("vendor") or "").upper(), "date": b[0]["date"],
                "prio": "MOST_URGENT" if (prio == "MOST_URGENT" or cat == "CHILLER") else prio,
                "last": last_txt, "suggestion": suggestion or ("CHECK" if check else ""),
                "check": "; ".join([f[7:] for f in flags if f.startswith("CHECK: ")] + ([check[:200]] if check else [])),
                "stock": (stock_txt + " - buy balance") if stock_txt else
                         (f"by name, check: {x['stock_by_name']}" if x.get("stock_by_name") else ("Nil" if self.erp.on else "")),
                "codes": [item_code(it.get("code")) for it in x.get("items") or [] if item_code(it.get("code"))]}
        if not (auto and self.router.auto_approve(info, auto)):
            self.router.add_job(info)

    # ---------- run ----------
    # ---------- queue: every message is stored first, then worked one by one ----------
    OVERLAP = 2 * 86400          # re-read the last 2 days every run -> late-synced messages are not missed
    MAX_TRIES = 5                # after this the item goes to "failed" + WA SYNC LOG + alert (never silently dropped)

    def load_queue(self):
        q = read_state("queue.json", None)
        if q is None:            # first start: everything up to the old checkpoints / seen list is already done
            ckpt = read_state("checkpoint.json", {})
            start = int(dt.datetime.fromisoformat(self.cfg["start_date"]).timestamp())
            q = {"items": [], "done": list(self.router.st.get("seen", [])), "failed": [],
                 "floor": {gid: ckpt.get(gid, start) for gid in self.cfg["groups"]},
                 "floor_replies": int(time.time()) - 86400, "last": {}}
        return q

    def save_queue(self, q):
        if not DRY:
            q["done"] = q["done"][-20000:]
            q["failed"] = q["failed"][-500:]
            write_state("queue.json", q)

    def logged_ids(self):
        """Msg ids already in WA SYNC LOG (the sheet survives container / folder / state changes -> never read twice).
        Read once per container start only (1 Sheets call); after that queue.json keeps the done list."""
        global LOGGED_IDS
        if LOGGED_IDS is None:
            try:
                col = self.sheet.get(f"'{self.cfg['tabs']['log']}'!L2:L")
            except Exception as e:
                raise RuntimeError(f"WA SYNC LOG not readable, intake skipped this run: {e!r}"[:200])
            LOGGED_IDS = {i for r in col if r for i in str(r[0]).split()}
            log(f"WA SYNC LOG: {len(LOGGED_IDS)} msg ids already done")
        return LOGGED_IDS

    def enter_reviewed(self, ref, by):
        """Puja ma'am OK on a review message -> find the request (WA REVIEW QUEUE row with this msg id), enter it."""
        rt = self.cfg["tabs"].get("review", "WA REVIEW QUEUE")
        rows = self.sheet.get(f"'{rt}'!A1:P")
        hdr = {h: i for i, h in enumerate(rows[0])}
        idx = next((i for i, r in enumerate(rows) if i and len(r) > 15 and ref in r[15].split()), None)
        if idx is None:
            raise RuntimeError(f"review row for {ref} not found")
        r = rows[idx]
        status = r[hdr["Status"]] if len(r) > hdr["Status"] else ""
        if not status.upper().startswith("PENDING"):
            return status                                  # already done -> nothing twice
        gid = next(k for k, v in self.cfg["groups"].items() if v["name"] == r[1])
        ids = r[15].split()
        msgs = [m for m in self.evo.messages(gid, int(time.time()) - 30 * 86400) if m["id"] in ids]
        if not msgs:
            raise RuntimeError(f"messages {ref} not found in WhatsApp")
        self.handle(dict(self.cfg["groups"][gid], gid=gid), msgs, reviewed=True)
        job = (self.jobs.get(msgs[0]["id"]) or {}).get("job", "")
        new = f"ENTERED {job} (OK by {by})" if job else f"OK by {by} - see WA SYNC LOG"
        if not DRY:
            self.sheet.write_row(rt, idx + 1, {"Status": new})
        return new

    def close_review(self, ref, status):
        rt = self.cfg["tabs"].get("review", "WA REVIEW QUEUE")
        rows = self.sheet.get(f"'{rt}'!P1:P")
        idx = next((i for i, r in enumerate(rows) if r and ref in r[0].split()), None)
        if idx is not None and not DRY:
            self.sheet.write_row(rt, idx + 1, {"Status": status})

    def intake(self, q):
        """Read groups + approver chats and put every new, settled request in the queue (oldest first)."""
        done = set(q["done"]) | {m["id"] for it in q["items"] for m in it["msgs"]} | \
               {m["id"] for it in q["failed"] for m in it["msgs"]} | set(self.jobs) | self.logged_ids()
        start = int(dt.datetime.fromisoformat(self.cfg["start_date"]).timestamp())
        cutoff = time.time() - self.cfg["settle_minutes"] * 60
        added = 0
        for gid, g in self.cfg["groups"].items():
            since = max(q["floor"].get(gid, start), q["last"].get(gid, start) - self.OVERLAP)
            msgs = [m for m in self.evo.messages(gid, since) if m["id"] not in done and not m["from_me"]]
            for b in bundles_of(msgs, self.cfg["bundle_gap_minutes"]):
                if b[-1]["ts"] > cutoff:          # sender still typing / sending photos -> next run
                    break
                q["items"].append({"kind": "bundle", "gid": gid, "msgs": b, "tries": 0, "added": int(time.time())})
                q["last"][gid] = max(q["last"].get(gid, 0), b[-1]["ts"])
                added += 1
        if self.router.on:                       # approver 1:1 replies (Shambhu da / Sanjay ji / MD sir on a job message)
            since = max(q["floor_replies"], q["last"].get("replies", 0) - self.OVERLAP)
            for lvl in ("approver_l1", "approver_l2", "reviewer", "md"):
                name, num = self.router.person(lvl)
                if not num:
                    continue
                jid = (self.router.cfg.get(lvl) or {}).get("jid") or f"{num}@s.whatsapp.net"
                msgs = self.evo.messages(jid, since) + self.evo.messages(f"{num}@s.whatsapp.net", since, "remoteJidAlt")
                for m in {m["id"]: m for m in msgs}.values():
                    if m["from_me"] or not m["text"] or m["id"] in done:
                        continue
                    done.add(m["id"])
                    q["items"].append({"kind": "reply", "lvl": lvl, "msgs": [m], "tries": 0, "added": int(time.time())})
                    q["last"]["replies"] = max(q["last"].get("replies", 0), m["ts"])
                    added += 1
        added += self.reprocess(q)
        q["items"].sort(key=lambda it: it["msgs"][0]["ts"])
        if added:
            log(f"QUEUE +{added} (now {len(q['items'])} waiting)")
        self.save_queue(q)

    def reprocess(self, q):
        """config reprocess_ids: msg ids wrongly skipped -> queued once more (forced), each id only once.
        config renotify_ids: msg ids skipped as already-in-sheet -> run once more only to post the JOB no."""
        re_ids = [i for i in self.cfg.get("renotify_ids") or [] if i not in q.setdefault("reprocessed", [])]
        want = [i for i in self.cfg.get("reprocess_ids") or [] if i not in q["reprocessed"]] + re_ids
        notes = self.cfg.get("reprocess_notes") or {}
        if not want:
            return 0
        added = 0
        for gid, g in self.cfg["groups"].items():
            msgs = [m for m in self.evo.messages(gid, int(time.time()) - self.cfg.get("reprocess_days", 20) * 86400) if not m["from_me"]]
            for b in bundles_of(msgs, self.cfg["bundle_gap_minutes"]):
                ids = {m["id"] for m in b}
                hit = [w for w in want if w.split("#")[0] in ids]      # "ID#2": the same message re-run once more
                if hit:
                    renot = any(i in re_ids for i in hit)
                    note = " ".join(notes[k] for k in hit + [h.split("#")[0] for h in hit] if k in notes)
                    if note:
                        b = b + [office_note(b[-1], note)]
                    q["items"].append({"kind": "bundle", "gid": gid, "msgs": b, "tries": 0, "added": int(time.time()),
                                       "force": not renot, "renotify": renot})
                    q["reprocessed"] += hit
                    want = [i for i in want if i not in hit]
                    added += 1
                    log("REPROCESS", gid, hit)
        return added

    def flush_reviews(self):
        """review.enabled false: requests still PENDING REVIEW are entered and sent to the approver."""
        if self.cfg.get("review", {}).get("enabled", True) or DRY:
            return
        rt = self.cfg["tabs"].get("review", "WA REVIEW QUEUE")
        try:
            rows = self.sheet.get(f"'{rt}'!A1:P")
        except Exception:
            return
        if not rows:
            return
        st = rows[0].index("Status") if "Status" in rows[0] else 14
        for r in rows[1:]:
            if len(r) > 15 and len(r) > st and r[st].upper().startswith("PENDING") and r[15].split():
                try:
                    log("REVIEW OFF - ENTER", r[15].split()[0], self.enter_reviewed(r[15].split()[0], "auto - review off"))
                except Exception as e:
                    log("REVIEW FLUSH ERROR", r[15][:40], repr(e)[:150])

    def sweep_unapproved(self):
        """Once a day (sweep.time): LASER + UIC job rows dated in the last sweep.days whose APPROVAL OF MD SIR is not
        TRUE and that the bot never routed (hand entries) -> sent to the approver like a new job; then the normal
        reminder / escalation / 5-day re-send applies. At most sweep.max_per_day, oldest first."""
        sc = self.cfg.get("sweep") or {}
        rs = self.router.st
        today = dt.date.today().isoformat()
        if not sc.get("enabled", True) or not self.router.on or rs.get("last_sweep") == today \
                or dt.datetime.now().strftime("%H:%M") < sc.get("time", "10:00"):
            return
        since = dt.date.today() - dt.timedelta(days=sc.get("days", 30))
        found = []
        for unit in ("LASER", "UIC"):
            tab = self.cfg["tabs"][unit]["project"]
            hdr = self.sheet.headers(tab)
            end = self.sheet.next_row(tab)
            start = max(2, end - sc.get("rows_back", 400))
            rows = self.sheet.get(f"'{tab}'!A{start}:AF{end}")
            col = lambda r, h: (r[hdr[norm(h)]] if norm(h) in hdr and hdr[norm(h)] < len(r) else "").strip()
            for i, r in enumerate(rows):
                job, desc = col(r, "JOB NO").upper(), col(r, "WORK DESCRIPTION (SHORT)")
                d = sheet_date(col(r, "DATE"))
                if not JOB_RE.fullmatch(job) or not desc or not d or d < since or d < CLOSED_BEFORE:
                    continue
                if col(r, "APPROVAL OF MD SIR").upper() == "TRUE" or job in rs["jobs"]:
                    continue
                if col(r, "APPROVAL TYPE OF STORE ISSUE/PROJECT").upper().strip() == "STORE ISSUE":
                    continue                                   # store issue needs no approval
                amt = col(r, "APPROVED VALUE").replace(",", "")
                found.append((d, {"job": job, "tab": tab, "row": start + i, "unit": unit, "gid": "", "group": "",
                                  "phone": "", "requester": col(r, "NAME") or "-",
                                  "item": " - ".join(v for v in (desc, col(r, "EQUIPMENT")) if v),
                                  "value": float(amt) if re.fullmatch(r"\d+(\.\d+)?", amt) else "",
                                  "vendor": "", "date": col(r, "DATE"), "prio": "NORMAL", "last": "", "suggestion": "",
                                  "stock": "", "codes": [],
                                  "check": f"entered by hand on {col(r, 'DATE')}, approval still pending (found by daily check)"}))
        found.sort(key=lambda x: x[0])
        cap = sc.get("max_per_day", 10)
        for _, j in found[:cap]:
            try:                                       # group + requester from the "Entered for MD approval" note
                self.router.find_origin(j)
            except Exception as e:
                log("ORIGIN ERROR", j["job"], repr(e)[:100])
            self.router.add_job(j)
            log("SWEEP -> APPROVER", j["job"], j["tab"], j["row"])
        rs["last_sweep"] = today
        self.router.save()
        if found:
            g = {"name": "Daily unapproved check", "unit": ""}
            b = [{"push": "bot", "phone": "", "sender": "bot", "id": ""}]
            self.write_log(g, b, f"SWEEP: {min(len(found), cap)} of {len(found)} unapproved hand-entered jobs sent to approver",
                           summary=", ".join(j["job"] for _, j in found[:cap])[:300],
                           check=("rest tomorrow: " + ", ".join(j["job"] for _, j in found[cap:]))[:200] if len(found) > cap else "")

    def announce_approved(self):
        """Every announce.every_minutes: LASER + UIC rows dated in the last announce.days with APPROVAL OF MD SIR TRUE
        whose approval was never posted in the WhatsApp group (no bot post, no "Approved .. JOB.." line) -> posted
        in the request's group, quoting the request and tagging the requester. Each job only once."""
        ac = self.cfg.get("announce") or {}
        rs = self.router.st
        now = time.time()
        if not ac.get("enabled", True) or not self.router.on or DRY                 or now - rs.get("last_announce", 0) < ac.get("every_minutes", 60) * 60:
            return
        rs["last_announce"] = now
        done = rs.setdefault("announced", {})
        since = dt.date.today() - dt.timedelta(days=ac.get("days", 20))
        sent, cap = [], ac.get("max_per_run", 10)
        for unit in ("LASER", "UIC"):
            tab = self.cfg["tabs"][unit]["project"]
            hdr = self.sheet.headers(tab)
            end = self.sheet.next_row(tab)
            start = max(2, end - 150)
            rows = self.sheet.get(f"'{tab}'!A{start}:AF{end}")
            col = lambda r, h: (r[hdr[norm(h)]] if norm(h) in hdr and hdr[norm(h)] < len(r) else "").strip()
            for i, r in enumerate(rows):
                job, desc = col(r, "JOB NO").upper(), col(r, "WORK DESCRIPTION (SHORT)")
                d = sheet_date(col(r, "DATE"))
                if not JOB_RE.fullmatch(job) or not desc or not d or d < since or job in done:
                    continue
                if col(r, "APPROVAL OF MD SIR").upper() != "TRUE":
                    continue
                if col(r, "APPROVAL TYPE OF STORE ISSUE/PROJECT").upper().strip() == "STORE ISSUE":
                    continue
                j = rs["jobs"].get(job)
                if j and j.get("announced") == "APPROVED":
                    done[job] = "bot"
                    continue
                if self.router.approval_in_group(job, unit):
                    done[job] = "group"                # Puja / bot already told it
                    continue
                if len(sent) >= cap:
                    continue
                if not j:
                    j = {"job": job, "tab": tab, "row": start + i, "unit": unit, "gid": "", "group": "", "phone": "",
                         "requester": col(r, "NAME") or "-", "item": " - ".join(v for v in (desc, col(r, "EQUIPMENT")) if v),
                         "status": "APPROVED", "decided_by": "sheet", "decided_at": now}
                if not j.get("gid"):
                    self.router.find_origin(j)
                if not j.get("gid"):
                    done[job] = "no group"             # request is older than the WhatsApp history / entered by hand only
                    log("ANNOUNCE - NO GROUP", job)
                    continue
                by = j.get("decided_by") if j.get("decided_by") not in (None, "", "sheet") else ""
                date = col(r, "APPROVAL DATE") or dt.date.today().strftime("%d-%b-%y")
                if self.router.post_decision(j, "APPROVED", by, date):
                    done[job] = "posted"
                    j.pop("post_pending", None)
                    sent.append(job)
                    self.write_log({"name": j.get("group", ""), "unit": unit},
                                   [{"push": "bot", "phone": "", "sender": "bot", "id": ""}],
                                   "APPROVAL POSTED IN GROUP (was missing)", tab, start + i, job, summary=desc[:150])
        self.router.save()

    def work(self, q):
        """Process the queue one item at a time; an item leaves the queue only after it succeeded."""
        while q["items"]:
            it = q["items"][0]
            b = it["msgs"]
            try:
                if it["kind"] == "reply":
                    self.router.process_reply(it["lvl"], b[0])
                else:
                    self.handle(dict(self.cfg["groups"][it["gid"]], gid=it["gid"]), b, reviewed=it.get("force", False),
                                force=it.get("force", False), renotify=it.get("renotify", False))
            except (ai.BudgetHit, ai.LimitHit) as e:
                log("AI PAUSED", str(e))
                if isinstance(e, ai.BudgetHit):
                    self.router.budget_alert(str(e))
                if isinstance(e, ai.CreditOut) and time.time() - self.router.st.get("credit_alert", 0) > 6 * 3600:
                    self.router.st["credit_alert"] = time.time()
                    self.router.alert(f"AI credit EMPTY - WhatsApp requests are waiting (not lost), "
                                      f"{len(q['items'])} in queue. Add Anthropic credit (or raise the Gemini spend cap). {str(e)[:200]}")
                    self.router.save()
                self.work_replies(q)                     # approver replies need no AI: never blocked by a paused request
                return                                   # waits in the queue, nothing lost
            except Exception as e:
                it["tries"] += 1
                it["error"] = repr(e)[:300]
                log("ERROR", it.get("gid") or it.get("lvl"), b[0]["id"], f"try {it['tries']}/{self.MAX_TRIES}", repr(e))
                traceback.print_exc()
                if it["tries"] < self.MAX_TRIES:
                    self.save_queue(q)
                    self.router.alert(f"queue item {b[0]['id']} failed (try {it['tries']}): {repr(e)[:150]}")
                    return                               # keep order: retry this same item next run
                q["items"].pop(0)
                q["failed"].append(it)
                g = self.cfg["groups"].get(it.get("gid"), {"name": "approver reply", "unit": ""})
                try:
                    self.write_log(dict(g), b, "FAILED - ENTER BY HAND", summary=" ".join(m["text"] for m in b)[:200],
                                   check=it["error"][:150])
                except Exception:
                    pass
                self.router.alert(f"GAVE UP after {self.MAX_TRIES} tries - please enter by hand: {b[0]['push']}: "
                                  f"{b[0]['text'][:120]} ({it['error'][:100]})")
                self.save_queue(q)
                continue
            q["items"].pop(0)
            q["done"].extend(m["id"] for m in b)
            self.save_queue(q)
            if not DRY:
                write_state("jobs.json", self.jobs)
                write_state("recent.json", self.recent)
                self.router.save()

    def work_replies(self, q):
        """AI paused: still apply approver 1:1 replies (plain code); failed ones stay for the normal retry."""
        for it in [x for x in q["items"] if x["kind"] == "reply"]:
            try:
                self.router.process_reply(it["lvl"], it["msgs"][0])
            except Exception as e:
                log("ERROR", it.get("lvl"), it["msgs"][0]["id"], "reply while AI paused", repr(e))
                continue
            q["items"].remove(it)
            q["done"].extend(m["id"] for m in it["msgs"])
        self.save_queue(q)
        if not DRY:
            self.router.save()

    def run(self):
        q = self.load_queue()
        self.intake(q)
        self.work(q)
        self.flush_reviews()
        if not DRY:
            write_state("jobs.json", self.jobs)
            write_state("recent.json", self.recent)
        try:                                   # 95% of the monthly AI budget -> one reminder
            self.router.budget_warning()
        except Exception as e:
            log("BUDGET WARNING ERROR", repr(e)[:150])
        try:                                   # ERP: GRN / PO for entered jobs
            self.fill_grn()
        except Exception as e:
            log("ERP GRN ERROR", repr(e)[:200])
        try:                                   # daily: hand-entered jobs still unapproved -> approver
            self.sweep_unapproved()
        except Exception as e:
            log("SWEEP ERROR", repr(e)[:200])
        try:                                   # hourly: approved jobs (bot, Puja or ticked in the sheet) not yet told in the group
            self.announce_approved()
        except Exception as e:
            log("ANNOUNCE ERROR", repr(e)[:200])
        try:                                   # approvals: send / replies / reminders / escalation / digests
            self.router.cycle()
        except Exception as e:
            log("ROUTING ERROR", repr(e))
            traceback.print_exc()
            self.router.alert(f"routing: {repr(e)[:200]}")


def main():
    once = "--once" in sys.argv or DRY
    while True:
        try:
            cfg = load_config()
            Runner().run()
        except Exception:
            traceback.print_exc()
            cfg = load_config()
        if once:
            break
        nightly_equipment_db(cfg)
        time.sleep(cfg["interval_minutes"] * 60)


def nightly_equipment_db(cfg):
    """Once a day (config equipment_db_time, default 02:00): sheet + ERP equipment -> Postgres project-and-modification, schema bot.
    Only reads the sheet. Skipped when no Postgres URL is configured (secrets/pg_url.txt or PG_URL)."""
    from common import SECRETS
    at = cfg.get("equipment_db_time", "02:00")
    today = dt.date.today().isoformat()
    if dt.datetime.now().strftime("%H:%M") < at or read_state("equipment_db.json", {}).get("day") == today:
        return
    from common import pg_url
    if not pg_url():
        return
    try:
        import equipment_to_db
        equipment_to_db.main()
        write_state("equipment_db.json", {"day": today, "ok": True})
    except Exception as e:
        log("EQUIPMENT DB ERROR", repr(e)[:200])
        write_state("equipment_db.json", {"day": today, "ok": False, "error": repr(e)[:300]})


if __name__ == "__main__":
    main()
