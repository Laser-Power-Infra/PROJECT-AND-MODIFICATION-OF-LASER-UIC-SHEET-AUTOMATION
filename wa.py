"""WhatsApp (Evolution API) - read group messages and media."""
import base64
import datetime as dt
import os

import requests

from common import evolution_key

SKIP_TYPES = {"reactionMessage", "stickerMessage", "protocolMessage", "pollUpdateMessage",
              "messageContextInfo", "senderKeyDistributionMessage", "editedMessage"}
MEDIA_TYPES = {"imageMessage", "documentMessage", "documentWithCaptionMessage"}


class Evolution:
    def __init__(self, cfg):
        self.base = os.getenv("EVOLUTION_URL", cfg["evolution"]["url"]).rstrip("/")
        self.inst = os.getenv("EVOLUTION_INSTANCE", cfg["evolution"]["instance"])
        self.h = {"apikey": evolution_key(), "Content-Type": "application/json"}

    def _post(self, path, body):
        r = requests.post(f"{self.base}{path}/{self.inst}", json=body, headers=self.h, timeout=90)
        if r.status_code >= 400:   # keep Evolution's reason (e.g. "exists": false) in the log, not just the code
            raise requests.HTTPError(f"{r.status_code} {path}: {r.text[:300]}", response=r)
        return r.json()

    def messages(self, gid, since_ts, field="remoteJid"):
        """All messages of a chat newer than since_ts, oldest first, simplified.
        field="remoteJidAlt" finds 1:1 messages that WhatsApp files under the person's LID (xxx@lid)."""
        out, seen, page = [], set(), 1
        while True:
            data = self._post("/chat/findMessages", {"where": {"key": {field: gid}}, "page": page, "offset": 50})
            box = data.get("messages", data) if isinstance(data, dict) else {"records": data}
            recs = box.get("records", [])
            older = False
            for m in recs:
                ts = int(m.get("messageTimestamp") or 0)
                if ts <= since_ts:
                    older = True
                    continue
                s = simplify(m)
                if s and s["id"] not in seen:
                    seen.add(s["id"])
                    out.append(s)
            pages = box.get("pages", 1) or 1
            if older or page >= pages or not recs:
                break
            page += 1
        return sorted(out, key=lambda x: x["ts"])

    def send(self, to, text, mentioned=None, quoted_id=None, quoted_text=""):
        """Send a text to a number ("9198...") or group jid. Returns the sent message id."""
        body = {"number": to, "text": text}
        ment = [m for m in (mentioned or []) if is_phone(m)]   # LID ids / names make Evolution answer 400
        if ment:
            body["mentioned"] = ment
        if quoted_id:
            body["quoted"] = {"key": {"id": quoted_id}, "message": {"conversation": quoted_text or "."}}
        r = self._post("/message/sendText", body)
        return ((r or {}).get("key") or {}).get("id", "")

    def media(self, msg_id):
        """Returns (mime, bytes) or None."""
        try:
            b = self._post("/chat/getBase64FromMediaMessage", {"message": {"key": {"id": msg_id}}})
            return b.get("mimetype") or "image/jpeg", base64.b64decode(b["base64"])
        except Exception:
            return None


def is_phone(x):
    """A real WhatsApp number (digits only, 10-13 long). LID ids are longer, names are not digits."""
    d = str(x or "").split("@")[0].lstrip("+")
    return d.isdigit() and 10 <= len(d) <= 13 and not str(x).endswith("@lid")


def simplify(m):
    mtype = m.get("messageType", "")
    if mtype in SKIP_TYPES:
        return None
    msg = m.get("message") or {}
    if mtype == "documentWithCaptionMessage":
        inner = (msg.get(mtype) or {}).get("message", {}).get("documentMessage", {})
    else:
        inner = msg.get(mtype) or {}
    if not isinstance(inner, dict):
        inner = {}
    text = msg.get("conversation") or inner.get("text") or inner.get("caption") or ""
    ctx = m.get("contextInfo") or inner.get("contextInfo") or {}
    key = m.get("key") or {}
    push = m.get("pushName") or ""
    # new records: key.participant = "<lid>@lid"; older ones only have pushName = "<lid>"
    sender = (key.get("participant") or "").split("@")[0] or (push if push.isdigit() else "")
    phone = (key.get("participantAlt") or "").split("@")[0]
    ts = int(m["messageTimestamp"])
    return {
        "id": m["key"]["id"], "ts": ts,
        "date": dt.datetime.fromtimestamp(ts).strftime("%d-%b-%y").lstrip("0"),
        "sender": sender, "phone": phone, "push": "" if push.isdigit() else push,
        "type": mtype, "text": text.strip(),
        "file": inner.get("fileName") or "",
        "mime": inner.get("mimetype") or "",
        "quoted": ctx.get("stanzaId"),
        "quoted_text": ((ctx.get("quotedMessage") or {}).get("conversation") or
                        ((ctx.get("quotedMessage") or {}).get("extendedTextMessage") or {}).get("text") or "")[:300],
        "is_media": mtype in MEDIA_TYPES,
        "from_me": bool(key.get("fromMe")),
    }
