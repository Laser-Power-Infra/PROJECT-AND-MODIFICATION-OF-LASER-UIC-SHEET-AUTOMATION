"""Google Sheets READ-ONLY access (same OAuth token as approval-sheet-sync: secrets/token.json)."""
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from . import config


class Sheet:
    def __init__(self, sheet_id: str = config.SHEET_ID):
        tok = config.SECRETS_DIR / "token.json"
        self.creds = Credentials.from_authorized_user_file(str(tok))
        self.id = sheet_id
        self._api = None

    def _client(self):
        if not self.creds.valid:
            self.creds.refresh(Request())
            try:                                   # secrets may be mounted read-only: refresh in memory is enough
                (config.SECRETS_DIR / "token.json").write_text(self.creds.to_json())
            except OSError:
                pass
            self._api = None
        if self._api is None:
            self._api = build("sheets", "v4", credentials=self.creds, cache_discovery=False).spreadsheets()
        return self._api

    def tabs(self) -> list[dict]:
        """[{gid, title}] in sheet order."""
        meta = self._client().get(spreadsheetId=self.id, fields="sheets.properties(sheetId,title,index)").execute(num_retries=6)
        return [{"gid": s["properties"]["sheetId"], "title": s["properties"]["title"]} for s in meta["sheets"]]

    def values(self, titles: list[str]) -> dict[str, list[list[str]]]:
        """Formatted values of whole tabs, one batch request per 8 tabs."""
        out = {}
        for i in range(0, len(titles), 8):
            part = titles[i:i + 8]
            res = self._client().values().batchGet(
                spreadsheetId=self.id, ranges=[f"'{t}'" for t in part], majorDimension="ROWS",
            ).execute(num_retries=6)
            for t, vr in zip(part, res.get("valueRanges", [])):
                out[t] = vr.get("values", [])
        return out
