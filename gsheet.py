"""Google Sheets read/write with secrets/token.json (refreshed automatically)."""
import re
import time

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from common import SECRETS

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def col_letter(i):  # 0 -> A
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def norm(h):
    return re.sub(r"\s+", " ", str(h)).strip().upper()


class Sheet:
    def __init__(self, sheet_id):
        tok = SECRETS / "token.json"
        creds = Credentials.from_authorized_user_file(str(tok))
        if not creds.valid:
            creds.refresh(Request())
            tok.write_text(creds.to_json())
        self.api = build("sheets", "v4", credentials=creds, cache_discovery=False).spreadsheets()
        self.id = sheet_id
        self._headers = {}

    # ---------- read ----------
    def get(self, rng):
        return self.api.values().get(spreadsheetId=self.id, range=rng).execute(num_retries=6).get("values", [])

    def tabs(self):
        meta = self.api.get(spreadsheetId=self.id, fields="sheets.properties.title").execute(num_retries=6)
        return [s["properties"]["title"] for s in meta["sheets"]]

    def headers(self, tab, header_row=1):
        """{NORMALISED HEADER: column index}; first occurrence wins."""
        key = (tab, header_row)
        if key not in self._headers:
            row = self.get(f"'{tab}'!{header_row}:{header_row}")
            row = row[0] if row else []
            m = {}
            for i, h in enumerate(row):
                if norm(h) and norm(h) not in m:
                    m[norm(h)] = i
            self._headers[key] = m
        return self._headers[key]

    def column(self, tab, header, header_row=1):
        idx = self.headers(tab, header_row)[norm(header)]
        c = col_letter(idx)
        vals = self.get(f"'{tab}'!{c}{header_row + 1}:{c}")
        return [(v[0] if v else "") for v in vals]

    def next_row(self, tab, key_header="DATE", header_row=1):
        """First row after the last row whose key column is filled."""
        vals = self.column(tab, key_header, header_row)
        last = max((i for i, v in enumerate(vals) if str(v).strip()), default=-1)
        return header_row + 1 + last + 1

    def find_row(self, tab, header, value, header_row=1):
        vals = self.column(tab, header, header_row)
        for i, v in enumerate(vals):
            if str(v).strip().upper() == str(value).strip().upper():
                return header_row + 1 + i
        return None

    def cell(self, tab, header, row, header_row=1):
        c = col_letter(self.headers(tab, header_row)[norm(header)])
        v = self.get(f"'{tab}'!{c}{row}")
        return v[0][0] if v and v[0] else ""

    # ---------- write ----------
    def sheet_id(self, tab):
        if not hasattr(self, "_sids"):
            meta = self.api.get(spreadsheetId=self.id, fields="sheets.properties(title,sheetId)").execute(num_retries=6)
            self._sids = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta["sheets"]}
        return self._sids[tab]

    def _locks(self, tab):
        """Protected ranges of the tab that this account may NOT edit (warning-only ones are ignored).
        Read again every 30 min, so new protections by the sheet owner are picked up without a restart."""
        if not hasattr(self, "_lock") or time.time() - self._lock[0] > 1800:
            meta = self.api.get(spreadsheetId=self.id, fields="sheets(properties.title,protectedRanges("
                                "range,unprotectedRanges,warningOnly,requestingUserCanEdit))").execute(num_retries=6)
            self._lock = (time.time(), {s["properties"]["title"]: [
                p for p in s.get("protectedRanges", [])
                if not p.get("warningOnly") and not p.get("requestingUserCanEdit")] for s in meta["sheets"]})
        return self._lock[1].get(tab, [])

    def locked(self, tab, row, col):
        """True when cell (row 1-based, col 0-based) is in a protected range this account cannot edit."""
        inside = lambda g: (g.get("startRowIndex", 0) <= row - 1 < g.get("endRowIndex", 10 ** 9)
                            and g.get("startColumnIndex", 0) <= col < g.get("endColumnIndex", 10 ** 9))
        return any(inside(p["range"]) and not any(inside(u) for u in p.get("unprotectedRanges", []))
                   for p in self._locks(tab))

    def write_row(self, tab, row, values, never=(), header_row=1, mark=None):
        """values = {header: value}. Only the given headers are written; formula headers are skipped.
        mark = {"color": "#RRGGBB", "note": "..."}: background on every written cell + note on the first one,
        so people can see the data came from the system.
        Returns list of headers that were not found in the tab."""
        hdr = self.headers(tab, header_row)
        never = {norm(n) for n in never}
        data, missing, cols = [], [], []
        for h, v in values.items():
            if v is None or v == "":
                continue
            n = norm(h)
            if n in never:
                continue
            if n not in hdr:
                missing.append(h)
                continue
            if self.locked(tab, row, hdr[n]):      # protected by the sheet owner -> Sheets answers 400 for the whole batch
                print(f"SKIP PROTECTED {tab}!{col_letter(hdr[n])}{row} ({h})", flush=True)
                continue
            cols.append(hdr[n])
            data.append({"range": f"'{tab}'!{col_letter(hdr[n])}{row}", "values": [[v]]})
        if data:
            self.api.values().batchUpdate(spreadsheetId=self.id, body={
                "valueInputOption": "USER_ENTERED", "data": data}).execute(num_retries=6)
        if data and mark:
            sid, c = self.sheet_id(tab), mark["color"].lstrip("#")
            rgb = {k: int(c[i:i + 2], 16) / 255 for k, i in (("red", 0), ("green", 2), ("blue", 4))}
            rng = lambda col: {"sheetId": sid, "startRowIndex": row - 1, "endRowIndex": row,
                               "startColumnIndex": col, "endColumnIndex": col + 1}
            reqs = [{"repeatCell": {"range": rng(col), "cell": {"userEnteredFormat": {"backgroundColor": rgb}},
                                    "fields": "userEnteredFormat.backgroundColor"}} for col in cols]
            if mark.get("note"):
                reqs.append({"repeatCell": {"range": rng(min(cols)), "cell": {"note": mark["note"]}, "fields": "note"}})
            self.api.batchUpdate(spreadsheetId=self.id, body={"requests": reqs}).execute(num_retries=6)
        return missing

    def ensure_tab(self, tab, header):
        if tab in self.tabs():
            return
        self.api.batchUpdate(spreadsheetId=self.id, body={
            "requests": [{"addSheet": {"properties": {"title": tab}}}]}).execute(num_retries=6)
        self.append(tab, [header])

    def append(self, tab, rows):
        self.api.values().append(spreadsheetId=self.id, range=f"'{tab}'!A1",
                                 valueInputOption="USER_ENTERED", insertDataOption="INSERT_ROWS",
                                 body={"values": rows}).execute(num_retries=6)
