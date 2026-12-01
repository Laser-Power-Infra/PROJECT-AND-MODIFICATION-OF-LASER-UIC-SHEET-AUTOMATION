"""Approval routing (MD guide sections 6-8): per-job message to approver, reply capture, 12h reminder,
24h escalation, group post with requester tag, MD list + daily summary, awaiting-rate follow-up,
auto-approve (AMC <=5% / pollution), failure alerts.

Everything that sends a WhatsApp message or approves by itself is OFF unless config "routing.enabled" /
"routing.auto_approve" is true. When off, each step is only written to the log ("WOULD SEND ...")."""
import datetime as dt
import re
import time

from ai import inr
from common import people_from_env, read_state, write_state, SECRETS
import json


def read_secret_json(name):
    p = SECRETS / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

PRIO = {"MOST_URGENT": 0, "URGENT": 1, "NORMAL": 2}
OPEN = ("SENT_L1", "ESCALATED")


def classify(text):
    t = (text or "").lower().strip()
    if re.search(r"\b(not\s+approved?|reject|rejected|cancel|cancelled)\b", t) or re.match(r"(no|nahi|na)\b", t):
        return "REJECTED"
    if re.search(r"\b(hold|wait|later|pending)\b", t):
        return "HOLD"
    if re.search(r"\b(approved?|ok|okay|yes|done|go ahead|proceed)\b", t) or t in ("👍", "✅", "👌"):
        return "APPROVED"
    return "QUERY"


class Router:
    def __init__(self, runner):
        self.r = runner
        self.cfg = dict(runner.cfg.get("routing") or {})
        people = read_secret_json("people.json")          # phone numbers are kept out of git
        people.update(people_from_env())                  # .env wins over secrets/people.json
        for k, v in people.items():
            self.cfg[k] = {**(self.cfg.get(k) or {}), **v} if isinstance(v, dict) else v
        self.on = bool(self.cfg.get("enabled"))
        self.st = read_state("routing.json", {"jobs": {}, "msgmap": {}, "digest": [], "awaiting": [],
                                              "seen": [], "last_daily": "", "last_alert": 0})

    # ---------- helpers ----------
    def save(self):
        if not self.r.dry:
            self.st["seen"] = self.st["seen"][-3000:]
            write_state("routing.json", self.st)

    def send(self, to, text, mentioned=None, quoted_id=None, what=""):
        """Real send only when routing is enabled and not dry; else log what would be sent."""
        if not to:
            return ""
        if not self.on or self.r.dry:
            self.r.log("WOULD SEND", what, to[-6:], text.replace("\n", " | ")[:160])
            return f"dry-{int(time.time() * 1000)}"
        try:
            return self.r.evo.send(to, text, mentioned, quoted_id)
        except Exception as e:  # never let a send failure stop the sheet work
            self.r.log("SEND FAILED", what, repr(e)[:120])
            return ""

    def person(self, key):
        p = self.cfg.get(key) or {}
        return p.get("name", key), str(p.get("number", ""))

    def sheet_link(self, tab, row):
        try:
            return f"https://docs.google.com/spreadsheets/d/{self.r.sheet.id}/edit#gid={self.r.sheet.sheet_id(tab)}&range=A{row}"
        except Exception:
            return ""

    def tag(self, j):
        return f"@{j['phone']}" if j.get("phone") else (j.get("requester") or "")

    def job_text(self, j):
        urgent = "🔴 MOST URGENT\n" if j["prio"] == "MOST_URGENT" else ("URGENT\n" if j["prio"] == "URGENT" else "")
        return (f"*APPROVAL REQUIRED*\n{urgent}Job No: {j['job']} | {j['unit']}\n"
                f"Item: {j['item']}\n"
                f"Amount: Rs {inr(j['value']) if j.get('value') else '-'} | Vendor: {j.get('vendor') or '-'}\n"
                f"Requested by: {j.get('requester') or '-'} ({j['date']})\n"
                f"Last purchase: {j.get('last') or '-'} | Stock: {j.get('stock') or 'not checked (ERP not connected)'} | "
                f"Suggestion: {j.get('suggestion') or '-'}\n"
                f"Sheet: {j.get('link') or '-'}\n"
                f"Please reply on THIS message: Approved / Hold / Reject")

    # ---------- inputs from the sheet writer ----------
    def add_job(self, j):
        """j: job, tab, row, unit, gid, group, phone, requester, item, value, vendor, prio, date, last, suggestion."""
        j.update(status="PENDING_SEND", created=time.time(), link=self.sheet_link(j["tab"], j["row"]))
        self.st["jobs"][j["job"]] = j
        self.save()

    def add_awaiting(self, a):
        """a: tab, row, gid, phone, requester, item, civil, date."""
        a.update(last_followup=time.time(), count=0)
        self.st["awaiting"].append(a)
        self.save()

    def rate_arrived(self, phone, words_new, job, date):
        """R2: a request from the same requester now has a rate -> close its AWAITING row."""
        from sync import words
        keep = []
        for a in self.st["awaiting"]:
            w = words(a["item"])
            same = (not phone or a.get("phone") == phone) and w and len(w & words_new) / max(1, min(len(w), len(words_new))) >= 0.5
            if same:
                if not self.r.dry:
                    self.r.sheet.write_row(a["tab"], a["row"], {"Status": "Entered", "Rate received on": date,
                                                               "Job no (after entry)": job},
                                           header_row=self.r.cfg["tabs"]["awaiting_rate_header_row"],
                                           mark={"color": self.r.cfg["highlight"]["color"]})
                self.r.log("AWAITING CLOSED", a["row"], job)
            else:
                keep.append(a)
        self.st["awaiting"] = keep
        self.save()

    def auto_approve(self, j, reason):
        """R8: AMC <=5% / pollution -> approved without approver, Job No posted, MD informed."""
        if not self.cfg.get("auto_approve"):
            self.r.log("AUTO-APPROVE (off)", j["job"], reason)
            return False
        j.update(status="PENDING_SEND", created=time.time(), link=self.sheet_link(j["tab"], j["row"]))
        self.st["jobs"][j["job"]] = j
        self.decide(j, "APPROVED", f"AUTO ({reason})", "", dt.date.today().strftime("%d-%b-%y"))
        return True

    # ---------- decisions ----------
    def decide(self, j, decision, by, text, date):
        g = {"name": j.get("group", ""), "unit": j["unit"]}
        b = [{"push": by, "phone": "", "sender": by, "id": "", "date": date}]
        if j["status"] not in OPEN + ("PENDING_SEND",):
            self.r.write_log(g, b, f"LATE REPLY ({decision}) - already {j['status']}", j["tab"], j["row"], j["job"], summary=text[:150])
            return
        j.update(status=decision, decided_by=by, decided_at=time.time(), decision_text=text)
        tab, row = j["tab"], j["row"]
        if decision == "APPROVED":
            if not self.r.dry:
                self.r.sheet.write_row(tab, row, {"APPROVAL OF MD SIR": True, "APPROVAL DATE": date}, mark=self.r.mark(g, b))
            self.send(j["gid"], f"✅ {self.tag(j)} your request *{j['job']}* - {j['item']} is *APPROVED* by {by} ({date}). "
                                f"Please proceed with PO.", mentioned=[j.get("phone")], what="GROUP APPROVED")
            self.st["digest"].append(f"{j['job']} - {j['item'][:60]} - Rs {inr(j['value']) if j.get('value') else '-'} ({by})")
        else:
            if not self.r.dry and "REMARKS" in self.r.sheet.headers(tab):
                old = self.r.rowval(tab, row, "REMARKS")
                self.r._rows.pop((tab, row), None)
                self.r.sheet.write_row(tab, row, {"REMARKS": (old + "\n" if old else "") + f"{date} {decision} by {by}: {text[:150]}"},
                                       mark=self.r.mark(g, b))
            if decision in ("HOLD", "REJECTED"):
                word = "put on *HOLD*" if decision == "HOLD" else "*REJECTED*"
                self.send(j["gid"], f"{'⏸' if decision == 'HOLD' else '❌'} {self.tag(j)} your request *{j['job']}* - {j['item']} is {word} "
                                    f"by {by} ({date}): {text[:150]}", mentioned=[j.get("phone")], what=f"GROUP {decision}")
            if decision == "QUERY":
                self.send(j["gid"], f"{self.tag(j)} query from {by} on {j['job']} - {j['item']}:\n{text}",
                          mentioned=[j.get("phone")], what="GROUP QUERY")
            self.st["digest"].append(f"{j['job']} - {decision} by {by}: {text[:80]}")
        # the other approver is told it is closed
        for lvl, msg in (("approver_l1", j.get("l1_msg")), ("approver_l2", j.get("l2_msg"))):
            name, num = self.person(lvl)
            if msg and name != by and j.get("l2_msg"):
                self.send(num, f"{j['job']} is already {decision} by {by} - no action needed.", quoted_id=msg, what="CLOSED NOTE")
        self.r.write_log(g, b, f"DECISION {decision} ({by})", tab, row, j["job"], j.get("value", ""), text[:150])
        self.save()

    # ---------- the timed cycle (called every loop) ----------
    def group_approved(self, gid, items, by, date):
        """items: [(job, item, phone, name)] approved from one group message -> one post that tags every requester."""
        if not items:
            return
        lines = [f"• {('@' + p) if p else (n or '')} *{job}* - {(item or '')[:70]}" for job, item, p, n in items]
        self.send(gid, f"✅ Your request is *APPROVED* by {by} ({date}). Please proceed with PO:" + chr(10) + chr(10).join(lines),
                  mentioned=[p for _, _, p, _ in items if p], what="GROUP APPROVED (from group)")

    def closed_in_group(self, job, by):
        """Approved in the group (Puja's "Approved" line) -> no reminder / escalation for that job any more."""
        j = self.st["jobs"].get(job)
        if j and j["status"] in OPEN + ("PENDING_SEND",):
            j.update(status="APPROVED", decided_by=by, decided_at=time.time(), decision_text="approved in group")
            self.save()

    def resend_dry(self):
        """Jobs routed while routing was OFF only got a fake ("dry-") message id -> send them for real now
        instead of reminding / escalating a message nobody received."""
        for j in self.st["jobs"].values():
            if j["status"] in OPEN and str(j.get("l1_msg", "")).startswith("dry-"):
                j["status"] = "PENDING_SEND"
                for k in ("l1_msg", "l1_at", "reminded_at", "l2_msg", "l2_at"):
                    j.pop(k, None)

    def cycle(self):
        now = time.time()
        if self.on and not self.r.dry:
            self.resend_dry()
        self.send_pending()
        self.capture_replies()
        self.timers(now)
        self.followups(now)
        self.digests(now)
        self.save()

    def send_pending(self):
        l1_name, l1 = self.person("approver_l1")
        md_name, md = self.person("md")
        todo = sorted((j for j in self.st["jobs"].values() if j["status"] == "PENDING_SEND"), key=lambda j: PRIO.get(j["prio"], 2))
        for j in todo:
            mid = self.send(l1, self.job_text(j), what=f"TO {l1_name}")
            if not mid:
                continue
            j.update(status="SENT_L1", l1_msg=mid, l1_at=time.time())
            self.st["msgmap"][mid] = j["job"]
            if j["prio"] == "MOST_URGENT":                    # R7: chiller -> MD at once
                self.send(md, "FOR INFO (MOST URGENT)\n" + self.job_text(j).replace("Please reply on THIS message: Approved / Hold / Reject", ""),
                          what=f"TO {md_name} (urgent)")

    def capture_replies(self):
        if not self.on:
            return
        open_jobs = [j for j in self.st["jobs"].values() if j["status"] in OPEN]
        if not open_jobs:
            return
        since = int(min(j["l1_at"] for j in open_jobs)) - 60
        seen = set(self.st["seen"])
        for lvl in ("approver_l1", "approver_l2"):
            name, num = self.person(lvl)
            jid = (self.cfg.get(lvl) or {}).get("jid") or f"{num}@s.whatsapp.net"
            if not num:
                continue
            try:
                msgs = self.r.evo.messages(jid, since) + self.r.evo.messages(f"{num}@s.whatsapp.net", since, "remoteJidAlt")
            except Exception as e:
                self.r.log("REPLY READ FAILED", name, repr(e)[:100])
                continue
            for m in msgs:
                if m["from_me"] or m["id"] in seen or not m["text"]:
                    continue
                self.st["seen"].append(m["id"])
                job = self.st["msgmap"].get(m["quoted"] or "")
                if not (job and job in self.st["jobs"]):
                    job = self.job_from_quote(m.get("quoted_text") or "")
                if job and job in self.st["jobs"]:
                    self.decide(self.st["jobs"][job], classify(m["text"]), name, m["text"], m["date"])
                elif classify(m["text"]) == "APPROVED":
                    # guide 6.2: a general "Approved" not on a job message approves nothing -> flag to MD
                    md_name, md = self.person("md")
                    self.send(md, f"{name} replied \"{m['text'][:80]}\" without quoting a job message - nothing approved. "
                                  f"Pending: {', '.join(j['job'] for j in open_jobs)[:300]}", what="GENERAL APPROVAL FLAG")
                    self.r.log("GENERAL APPROVAL - NOT APPLIED", name, m["text"][:80])

    def job_from_quote(self, qtext):
        """Reply quotes a bot job message whose id is not in msgmap (state lost / other container sent it):
        take the Job No from the quoted text and rebuild the job from the sheet + WA SYNC LOG."""
        mt = re.search(r"Job No:\s*\*?(JOB(?:_[US])?23-\d{4,5})", qtext or "", re.I)
        if not mt:
            return ""
        job = mt.group(1).upper()
        if job in self.st["jobs"]:
            return job
        tab, row = self.r.locate_job(job)
        if not tab:
            return ""
        field = lambda k: (re.search(rf"{k}:\s*([^\n|]*)", qtext) or [None, ""])[1].strip()
        gname, phone, ids = "", "", []
        try:
            for rec in reversed(self.r.sheet.get(f"'{self.r.cfg['tabs']['log']}'!A2:L")):
                if len(rec) > 7 and str(rec[7]).strip().upper() == job and str(rec[4]).startswith("NEW JOB"):
                    gname = rec[1]
                    ids = (rec[11] if len(rec) > 11 else "").split()
                    break
        except Exception:
            ids = []
        gid = next((k for k, v in self.r.cfg["groups"].items() if v["name"] == gname), "")
        if gid and ids:
            try:
                for m in self.r.evo.messages(gid, int(time.time()) - 20 * 86400):
                    if m["id"] in ids:
                        phone = m.get("phone") or ""
                        break
            except Exception:
                pass
        val = re.sub(r"[^\d.]", "", field("Amount").split("|")[0])
        unit = "UIC" if "_U23" in job else "LASER"
        self.st["jobs"][job] = {"job": job, "tab": tab, "row": row, "unit": unit, "gid": gid, "group": gname,
                                "phone": phone, "requester": re.sub(r"\s*\(.*", "", field("Requested by")),
                                "item": field("Item"), "value": float(val) if val else "", "prio": "NORMAL",
                                "status": "SENT_L1", "l1_at": time.time(), "rebuilt": True}
        self.r.log("JOB REBUILT FROM QUOTE", job, tab, row, gname)
        return job

    def timers(self, now):
        rem_h, esc_h = self.cfg.get("reminder_hours", 12), self.cfg.get("escalate_hours", 24)
        l1_name, l1 = self.person("approver_l1")
        l2_name, l2 = self.person("approver_l2")
        for j in self.st["jobs"].values():
            if j["status"] == "SENT_L1" and now - j["l1_at"] >= esc_h * 3600:
                mid = self.send(l2, self.job_text(j) + f"\n(escalated: no reply from {l1_name} in {esc_h}h)", what=f"ESCALATE TO {l2_name}")
                if mid:
                    j.update(status="ESCALATED", l2_msg=mid, l2_at=now)
                    self.st["msgmap"][mid] = j["job"]
            elif j["status"] == "SENT_L1" and not j.get("reminded_at") and now - j["l1_at"] >= rem_h * 3600:
                if self.send(l1, f"Reminder: {j['job']} pending {rem_h}h - please reply on this message: Approved / Hold / Reject",
                             quoted_id=j["l1_msg"], what="REMINDER"):
                    j["reminded_at"] = now

    def followups(self, now):
        """R2/R3: polite follow-up in the group every 24h until the AWAITING row status changes."""
        every = self.cfg.get("awaiting_followup_hours", 24) * 3600
        hr = self.r.cfg["tabs"]["awaiting_rate_header_row"]
        keep = []
        for a in self.st["awaiting"]:
            if now - a["last_followup"] < every:
                keep.append(a)
                continue
            try:
                r = self.r.sheet.get(f"'{a['tab']}'!{a['row']}:{a['row']}")
                hdr = self.r.sheet.headers(a["tab"], hr)
                row = r[0] if r else []
                val = lambda h: row[hdr[h]] if h in hdr and hdr[h] < len(row) else ""
                if not str(val("STATUS")).lower().startswith("awaiting") or val("JOB NO (AFTER ENTRY)"):
                    continue                                   # someone handled it -> stop following up
            except Exception:
                keep.append(a)
                continue
            need = "rate / quotation" + (" and site photo + drawing" if a.get("civil") else "")
            tag = f"@{a['phone']}" if a.get("phone") else a.get("requester", "")
            if self.send(a["gid"], f"{tag} please share {need} for \"{a['item']}\" so it can be sent for approval.",
                         mentioned=[a.get("phone")], what="AWAITING FOLLOW-UP"):
                a["last_followup"], a["count"] = now, a["count"] + 1
                if not self.r.dry:
                    old = val("REMINDERS SENT (DATES)")
                    self.r.sheet.write_row(a["tab"], a["row"], {"Reminders sent (dates)": (old + ", " if old else "") +
                                                                dt.date.today().strftime("%d-%b-%y")}, header_row=hr)
            keep.append(a)
        self.st["awaiting"] = keep

    def digests(self, now):
        md_name, md = self.person("md")
        if self.st["digest"]:                                  # after each batch: "approved by" list
            if self.send(md, "Approved / decided:\n" + "\n".join(self.st["digest"]), what="MD LIST"):
                self.st["digest"] = []
        at = self.cfg.get("daily_summary_time", "19:00")
        today = dt.date.today().isoformat()
        if dt.datetime.now().strftime("%H:%M") >= at and self.st["last_daily"] != today:
            jobs = self.st["jobs"].values()
            pend = [j["job"] for j in jobs if j["status"] == "SENT_L1"]
            esc = [j["job"] for j in jobs if j["status"] == "ESCALATED"]
            txt = (f"Daily summary {dt.date.today().strftime('%d-%b-%y')}\n"
                   f"Pending with {self.person('approver_l1')[0]}: {len(pend)} {', '.join(pend)[:400]}\n"
                   f"Escalated to {self.person('approver_l2')[0]}: {len(esc)} {', '.join(esc)[:300]}\n"
                   f"Awaiting rate / photos: {len(self.st['awaiting'])}")
            if self.send(md, txt, what="DAILY SUMMARY"):
                self.st["last_daily"] = today

    def budget_alert(self, text):
        """AI budget used up -> one WhatsApp per month to the alert numbers (Minmoy), even when routing is off."""
        month = time.strftime("%Y-%m")
        if self.st.get("budget_alert_month") == month:
            return
        msg = (f"*AI budget limit reached* - {text}.\nAI reading of WhatsApp requests is PAUSED; "
               f"messages wait and nothing is lost. It restarts on the 1st of next month, or raise "
               f"ai_budget.monthly_inr in config.json and push.")
        for n in self.cfg.get("alert_numbers") or []:
            if self.r.dry:
                self.r.log("WOULD SEND BUDGET ALERT", str(n)[-4:], msg[:120])
                continue
            try:
                self.r.evo.send(str(n), msg)
            except Exception as e:
                self.r.log("BUDGET ALERT FAILED", repr(e)[:100])
        self.st["budget_alert_month"] = month
        self.save()

    def alert(self, text):
        """Failed step -> WhatsApp to the alert numbers (at most once an hour)."""
        if time.time() - self.st.get("last_alert", 0) < 3600:
            return
        for n in self.cfg.get("alert_numbers") or []:
            msg = f"approval-sheet-sync error: {text[:300]}"
            if self.cfg.get("alerts_enabled", True) and not self.r.dry:   # alerts go even when routing is off
                try:
                    self.r.evo.send(str(n), msg)
                except Exception as e:
                    self.r.log("ALERT FAILED", repr(e)[:100])
            else:
                self.r.log("WOULD SEND ALERT", str(n)[-4:], msg[:120])
        self.st["last_alert"] = time.time()
        self.save()
