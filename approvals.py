"""Approval routing (MD guide sections 6-8): per-job message to approver, reply capture, 12h reminder,
24h escalation, group post with requester tag, MD list + daily summary, awaiting-rate follow-up,
auto-approve (AMC <=5% / pollution), failure alerts.

Everything that sends a WhatsApp message or approves by itself is OFF unless config "routing.enabled" /
"routing.auto_approve" is true. When off, each step is only written to the log ("WOULD SEND ...")."""
import datetime as dt
import re
import time

from ai import inr
from wa import is_phone
from gsheet import col_letter as gsheet_col
from common import people_from_env, read_state, write_state, SECRETS
import json


def read_secret_json(name):
    p = SECRETS / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

ASKING = re.compile(r"approval\s+(is\s+)?(required|needed|pending)|(kindly|please|pls)\s+approve|need\s+approval", re.I)
PRIO = {"MOST_URGENT": 0, "URGENT": 1, "NORMAL": 2}
OPEN = ("SENT_L1", "ESCALATED", "WITH_MD")          # WITH_MD = moved to MD sir from the dashboard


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
        num = str(p.get("number", "")) or (self.st.get("reviewer_phone", "") if key == "reviewer" else "")
        if key == "reviewer" and not num and self.reviewer_lid() and not getattr(self, "_rev_looked", False):
            self._rev_looked = True                       # once per run: her number from her own group messages
            try:
                for gid in self.r.cfg["groups"]:
                    for m in self.r.evo.messages(gid, int(time.time()) - 15 * 86400):
                        if m["sender"] == self.reviewer_lid() and m["phone"]:
                            num = self.st["reviewer_phone"] = m["phone"]
                    if num:
                        break
            except Exception as e:
                self.r.log("REVIEWER NUMBER LOOKUP FAILED", repr(e)[:100])
        return p.get("name", key), num

    def reviewer_lid(self):
        return str((self.cfg.get("reviewer") or {}).get("lid", ""))

    # ---------- review by Puja ma'am (big value / AI not sure) ----------
    def ask_review(self, g, b, x, value, why, flags, check, tab):
        """Request not entered: send it to Puja ma'am with the reason; her OK on this message enters it."""
        name, num = self.person("reviewer")
        reasons = []
        for w in why:
            if w.startswith("value above"):
                reasons.append(f"Amount is big ({w}) - needs your check before it goes for approval")
            elif w.startswith("AI confidence"):
                reasons.append(f"Bot is not sure it read the request/quote correctly ({w})")
            else:
                reasons.append(w)
        if check:
            reasons.append(f"Not clear: {check[:300]}")
        stock = next((f for f in flags if f.startswith("STOCK")), "")
        if stock:
            reasons.append(stock[:300])
        ref = b[0]["id"]
        nl = "\n"
        text = (f"*REVIEW NEEDED - not entered yet*{nl}"
                f"*Why:*{nl}" + nl.join(f"- {r}" for r in reasons) + nl + nl +
                f"Group: {g['name']}{nl}Requested by: {x.get('name') or b[0]['push']} ({b[0]['date']}){nl}"
                f"Item: {x.get('work_description')} - {x.get('equipment') or ''}{nl}"
                f"Amount: Rs {inr(value) if value else '-'} | Vendor: {x.get('vendor') or '-'}{nl}"
                f"Details: {(x.get('details') or '')[:500]}{nl}{nl}"
                f"Reply on THIS message: *OK* = enter job ({tab}) and send to {self.person('approver_l1')[0]} for approval | "
                f"*REJECT* = drop it{nl}Ref: R-{ref}")
        mid = self.send(num, text, what=f"REVIEW TO {name}")
        if mid:
            self.st["msgmap"][mid] = f"REVIEW:{ref}"
        else:
            self.r.log("REVIEW NOT SENT (no number for reviewer yet)", ref)
        self.save()

    def review_reply(self, ref, m, name):
        d = classify(m["text"])
        if d == "APPROVED":
            res = self.r.enter_reviewed(ref, name)
            self.send(m["chat"], f"Done: {res}", quoted_id=m["id"], what="REVIEW DONE") if m.get("chat") else None
            act = f"REVIEW OK ({name}) -> {res}"
        elif d == "REJECTED":
            self.r.close_review(ref, f"REJECTED by {name}: {m['text'][:100]}")
            act = f"REVIEW REJECTED ({name})"
        else:
            self.r.close_review(ref, f"PENDING REVIEW - {name}: {m['text'][:100]}")
            act = f"REVIEW NOTE ({name})"
        self.r.write_log({"name": f"{name} (1:1)", "unit": ""}, [m], act, summary=m["text"][:150])

    def sheet_link(self, tab, row):
        try:
            return f"https://docs.google.com/spreadsheets/d/{self.r.sheet.id}/edit#gid={self.r.sheet.sheet_id(tab)}&range=A{row}"
        except Exception:
            return ""

    def tag(self, j):
        return f"@{j['phone']}" if j.get("phone") else (j.get("requester") or "")

    def job_text(self, j):
        urgent = "🔴 MOST URGENT\n" if j.get("prio") == "MOST_URGENT" else ("URGENT\n" if j.get("prio") == "URGENT" else "")
        return (f"*APPROVAL REQUIRED*\n{urgent}Job No: {j['job']} | {j['unit']}\n"
                f"Item: {j['item']}\n"
                f"Amount: Rs {inr(j['value']) if j.get('value') else '-'} | Vendor: {j.get('vendor') or '-'}\n"
                f"Requested by: {j.get('requester') or '-'} ({j.get('date') or '-'})\n"
                f"Last purchase: {j.get('last') or '-'} | Stock: {j.get('stock') or 'not checked (ERP not connected)'} | "
                f"Suggestion: {j.get('suggestion') or '-'}\n"
                + (f"⚠ Check: {j['check']}\n" if j.get("check") else "") +
                f"Sheet:{j.get('link') or '-'}\n"
                f"Please reply on THIS message: Approved / Hold / Reject")

    # ---------- inputs from the sheet writer ----------
    def add_job(self, j):
        """j: job, tab, row, unit, gid, group, phone, requester, item, value, vendor, prio, date, last, suggestion."""
        j.update(status="PENDING_SEND", created=time.time(), link=self.sheet_link(j["tab"], j["row"]))
        self.st["jobs"][j["job"]] = j
        self.save()

    def add_awaiting(self, a):
        """a: tab, row, gid, phone, requester, item, civil, date."""
        a.update(last_followup=0, count=0)        # first "please share" goes out on the next cycle, not after 24h
        self.st["awaiting"].append(a)
        self.save()

    @staticmethod
    def stems(s):
        """Item words cut to 5 letters, so 'ARMOUR' and 'ARMOURING' count as the same word."""
        from sync import words
        return {w[:5] for w in words(s)}

    @classmethod
    def same_item(cls, a_item, new_item_or_words):
        w = cls.stems(a_item)
        n = cls.stems(new_item_or_words) if isinstance(new_item_or_words, str) else {x[:5] for x in new_item_or_words}
        hit = len(w & n)
        return bool(w and n) and hit >= 2 and hit / max(1, min(len(w), len(n))) >= 0.5

    @staticmethod
    def same_person(a, phone, name=""):
        """Awaiting row's requester = this sender: same phone; rows saved without a phone (LID-only sender,
        e.g. Sumit Patra's armouring cone of 24-Nov) are matched on the name instead."""
        if is_phone(a.get("phone")) and is_phone(phone):
            return a["phone"] == phone
        an = {x for x in re.findall(r"[A-Z]{3,}", str(a.get("requester") or "").upper())}
        nn = {x for x in re.findall(r"[A-Z]{3,}", str(name or "").upper())}
        joined = re.sub(r"[^A-Z]", "", str(name or "").upper())          # push name 'sumitpatra12486'
        return not (an and nn) or bool(an & nn) or any(len(x) >= 4 and x in joined for x in an)

    def close_awaiting(self, a, job, date, why=""):
        if not self.r.dry:
            self.r.sheet.write_row(a["tab"], a["row"], {"Status": "Entered", "Rate received on": date,
                                                       "Job no (after entry)": job},
                                   header_row=self.r.cfg["tabs"]["awaiting_rate_header_row"],
                                   mark={"color": self.r.cfg["highlight"]["color"]})
        self.r.log("AWAITING CLOSED", a["row"], job, why)

    def rate_arrived(self, phone, words_new, job, date, name=""):
        """R2: a request from the same requester now has a rate -> close its AWAITING row."""
        keep = []
        for a in self.st["awaiting"]:
            if self.same_person(a, phone, name) and self.same_item(a["item"], words_new):
                self.close_awaiting(a, job, date)
            else:
                keep.append(a)
        self.st["awaiting"] = keep
        self.save()

    def job_made_since(self, a):
        """JOB NO of a project-sheet row entered on/after the awaiting request for the same item (job made from a
        later message / by hand, so rate_arrived never closed the awaiting row) -> (job, date) or None."""
        unit = (self.r.cfg["groups"].get(a.get("gid")) or {}).get("unit")
        tab = ((self.r.cfg["tabs"].get(unit) or {}) if unit else {}).get("project")
        if not tab:
            return None
        hdr = self.r.sheet.headers(tab)
        end = self.r.sheet.next_row(tab, "DATE")
        rows = self.r.sheet.get(f"'{tab}'!A{max(2, end - 200)}:{gsheet_col(max(hdr.values()))}{end}")
        since = self.job_age_days({"date": a.get("date")}) + 1
        g = lambda r, h: str(r[hdr[h]]).strip() if h in hdr and hdr[h] < len(r) else ""
        for r in reversed(rows):
            job, d = g(r, "JOB NO"), g(r, "DATE")
            if job and self.job_age_days({"date": d}) <= since and self.same_item(a["item"], g(r, "WORK DESCRIPTION (SHORT)")):
                return job, d
        return None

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
    def decide(self, j, decision, by, text, date, mid=""):
        g = {"name": j.get("group", ""), "unit": j["unit"]}
        b = [{"push": by, "phone": "", "sender": by, "id": mid, "date": date}]
        if j["status"] not in OPEN + ("PENDING_SEND",):
            self.r.write_log(g, b, f"LATE REPLY ({decision}) - already {j['status']}", j["tab"], j["row"], j["job"], summary=text[:150])
            return
        j.update(status=decision, decided_by=by, decided_at=time.time(), decision_text=text)
        tab, row = j["tab"], j["row"]
        if decision == "APPROVED":
            if not self.r.dry:
                self.r.sheet.write_row(tab, row, {"APPROVAL OF MD SIR": True, "APPROVAL DATE": date}, mark=self.r.mark(g, b))
            self.post_decision(j, decision, by, date, text)
            self.st["digest"].append(f"{j['job']} - {j['item'][:60]} - Rs {inr(j['value']) if j.get('value') else '-'} ({by})")
        else:
            if not self.r.dry and "REMARKS" in self.r.sheet.headers(tab):
                old = self.r.rowval(tab, row, "REMARKS")
                self.r._rows.pop((tab, row), None)
                self.r.sheet.write_row(tab, row, {"REMARKS": (old + "\n" if old else "") + f"{date} {decision} by {by}: {text[:150]}"},
                                       mark=self.r.mark(g, b))
            if decision in ("HOLD", "REJECTED", "QUERY"):
                self.post_decision(j, decision, by, date, text)
            self.st["digest"].append(f"{j['job']} - {decision} by {by}: {text[:80]}")
        # the other approver is told it is closed
        for lvl, msg in (("approver_l1", j.get("l1_msg")), ("approver_l2", j.get("l2_msg"))):
            name, num = self.person(lvl)
            if msg and name != by and j.get("l2_msg"):
                self.send(num, f"{j['job']} is already {decision} by {by} - no action needed.", quoted_id=msg, what="CLOSED NOTE")
        self.r.write_log(g, b, f"DECISION {decision} ({by})", tab, row, j["job"], j.get("value", ""), text[:150])
        self.save()

    # ---------- group post of a decision (never silently lost) ----------
    def post_decision(self, j, decision, by, date, text=""):
        """Approved / hold / reject / query -> the requester's group. Job without a group (hand entry found by the
        daily sweep) -> the group message that mentions its JOB no is looked up first. Not sent -> retried each cycle."""
        if not j.get("gid") and time.time() - j.get("origin_tried", 0) > 3600:
            j["origin_tried"] = time.time()
            self.find_origin(j)
        if not j.get("gid") and self.job_age_days(j) > 60:
            # old hand-entered job (e.g. JOB23-01455 of 14-Apr-25 rejected "Too old" from the dashboard): its request
            # is older than the WhatsApp history, so no group can ever be found -> sheet only, no alert, no retry
            j.pop("post_pending", None)
            j["announced"] = decision
            j["sheet_only"] = True
            self.r.log("GROUP POST SKIPPED - OLD JOB", j["job"], decision, j.get("date", ""))
            return ""
        if not j.get("gid"):
            j["post_pending"] = [decision, by, date, text[:300]]
            if not j.get("post_alerted"):
                j["post_alerted"] = True
                self.r.log("GROUP POST - NO GROUP", j["job"], decision)
                self.alert(f"{j['job']} {decision} by {by} but its WhatsApp group was not found - please tell the requester by hand")
            return ""
        t = self.tag(j)
        if decision == "APPROVED":
            who = f" by {by}" if by else ""
            msg = f"✅ {t} your request *{j['job']}* - {j['item']} is *APPROVED*{who} ({date}). Please proceed with PO."
        elif decision in ("HOLD", "REJECTED"):
            word = "put on *HOLD*" if decision == "HOLD" else "*NOT APPROVED*"
            msg = f"{'⏸' if decision == 'HOLD' else '❌'} {t} your request *{j['job']}* - {j['item']} is {word} by {by} ({date}): {text[:150]}"
        else:
            msg = f"{t} query from {by} on {j['job']} - {j['item']}:\n{text}"
        mid = self.send(j["gid"], msg, mentioned=[j["phone"]] if j.get("phone") else None,
                        quoted_id=j.get("origin_msg"), what=f"GROUP {decision}")
        if mid:
            j.pop("post_pending", None)
            j["announced"] = decision
        else:
            j["post_pending"] = [decision, by, date, text[:300]]
        return mid

    @staticmethod
    def job_age_days(j):
        """Days since the job's sheet DATE ('14-Apr-25'); unknown date -> 0 (treated as recent)."""
        d = str(j.get("date") or "").strip()
        for f in ("%d-%b-%y", "%d-%b-%Y", "%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y"):
            try:
                return (dt.date.today() - dt.datetime.strptime(d, f).date()).days
            except ValueError:
                pass
        return 0

    # ---------- dashboard buttons (core.job_action in Postgres project-and-modification) ----------
    def dashboard_actions(self):
        """Approve / Not approved / Move to MD sir pressed on the dashboard (last 2 days, not sent yet):
        APPROVED     -> same as Shambhu da's "Approved": sheet ticked + date, ✅ in the job's group (requester tagged)
        NOT_APPROVED -> same as "Reject": reason in REMARKS, ❌ NOT APPROVED in the group
        TO_MD        -> full job message to MD sir; his "Approved" / "Reject" reply ON it is applied like an approver's
        Each row is marked sent_at once done (failures stay and are retried next cycle)."""
        if not (self.r.cfg.get("dashboard") or {}).get("enabled", True) or self.r.dry:
            return
        from common import pg_db, pg_url
        if not pg_url():
            return
        import psycopg2
        con = psycopg2.connect(pg_url() + "/" + pg_db(), connect_timeout=10)
        try:
            with con, con.cursor() as c:
                c.execute("""SELECT id, job_no, action, coalesce(note, ''), coalesce(done_by, ''), done_at FROM core.job_action
                             WHERE sent_at IS NULL AND action IN ('APPROVED', 'NOT_APPROVED', 'TO_MD')
                               AND done_at > now() - interval '2 days' ORDER BY done_at""")
                todo = c.fetchall()
            for aid, job, action, note, who, at in todo:
                try:
                    res = self.dashboard_action(job, action, note, who)
                    sql, args = "UPDATE core.job_action SET sent_at = now(), send_result = %s WHERE id = %s", (res[:300], aid)
                except Exception as e:
                    self.r.log("DASHBOARD ACTION FAILED", job, action, repr(e)[:150])
                    sql, args = "UPDATE core.job_action SET send_result = %s WHERE id = %s", (f"error, retrying: {repr(e)[:250]}", aid)
                with con, con.cursor() as c:
                    c.execute(sql, args)
        finally:
            con.close()

    def dashboard_name(self, who):
        """Dashboard user (Cloudflare login email) -> name for the WhatsApp text (config dashboard.users, else the
        first part of the email, 'minmoy.dholey@..' -> 'Minmoy')."""
        users = (self.r.cfg.get("dashboard") or {}).get("users") or {}
        if who in users:
            return users[who]
        if who and "@" not in who:                   # dashboard login name ("Shambhu da", "MD sir")
            return who
        base = (who or "").split("@")[0].replace("_", ".").split(".")[0]
        return base.title() if base and base != "dashboard" else "Office"

    def dashboard_job(self, job):
        """Routing job for a JOB NO: the bot's own record, else built from the sheet row (hand-entered jobs)."""
        job = (job or "").strip().upper()
        if job in self.st["jobs"]:
            return self.st["jobs"][job]
        tab, row = self.r.locate_job(job)
        if not tab:
            raise ValueError(f"{job} not found in the sheet")
        v = lambda h: str(self.r.rowval(tab, row, h) or "").strip()
        try:
            val = float(v("APPROVED VALUE").replace(",", "") or 0) or ""
        except ValueError:
            val = ""
        j = {"job": job, "tab": tab, "row": row, "unit": "UIC" if "_U23" in job else "LASER", "gid": "", "group": "", "phone": "",
             "requester": v("NAME") or "-", "item": " - ".join(x for x in (v("WORK DESCRIPTION (SHORT)"), v("EQUIPMENT")) if x),
             "value": val, "vendor": "", "prio": "NORMAL", "date": v("DATE"), "status": "SENT_L1", "l1_at": time.time(),
             "created": time.time(), "link": self.sheet_link(tab, row), "from_dashboard": True}
        if v("APPROVAL OF MD SIR").upper() == "TRUE":
            j["status"] = "APPROVED"
        self.st["jobs"][job] = j
        return j

    def dashboard_action(self, job, action, note, who):
        j = self.dashboard_job(job)
        by = self.dashboard_name(who)
        date = time.strftime("%d-%b-%y").lstrip("0")
        if action == "TO_MD":
            md_name, md = self.person("md")
            if not md:
                raise ValueError("MD number missing (people.json / .env MD_NUMBER)")
            text = (f"*FOR MD SIR APPROVAL* (sent by {by})\n" + (f"Note: {note}\n" if note else "") + self.job_text(j))
            mid = self.send(md, text, what=f"TO {md_name} (dashboard)")
            if not mid:
                raise RuntimeError("WhatsApp send to MD failed")
            self.st["msgmap"][mid] = j["job"]
            if j["status"] in OPEN + ("PENDING_SEND",):
                j.update(status="WITH_MD", md_msg=mid, md_at=time.time())
            self.r.write_log({"name": f"{md_name} (1:1)", "unit": j["unit"]}, [{"push": by, "phone": "", "sender": by, "id": mid}],
                             f"MOVED TO {md_name} (dashboard, {by})", j["tab"], j["row"], j["job"], j.get("value", ""), note[:150])
            self.save()
            return f"sent to {md_name}"
        if j["status"] not in OPEN + ("PENDING_SEND",):
            return f"no WhatsApp: job already {j['status']}"
        decision = "APPROVED" if action == "APPROVED" else "REJECTED"
        self.decide(j, decision, by, note or ("approved from dashboard" if decision == "APPROVED" else "not approved"), date)
        if j.get("sheet_only"):
            return "sheet only (old job, no WhatsApp group)"
        return "posted in group" if j.get("announced") == decision else ("group post pending: " + ("no group found" if not j.get("gid") else "send failed, retrying"))

    def find_origin(self, j):
        """gid / requester phone / message to quote for a job the bot did not create from a group message:
        the latest group message (unit's groups, last 60 days) containing its JOB no - usually Puja's
        "Entered for MD approval ... @requester JOB.." note; the @tagged person (else the sender) is the requester."""
        for gid, g in self.r.cfg["groups"].items():
            if g["unit"] != j.get("unit"):
                continue
            ms = self.group_msgs(gid)
            hits = [m for m in ms if j["job"].upper() in (m.get("text") or "").upper() and not m.get("from_me")]
            if not hits:
                continue
            m = ([h for h in hits if re.search(r"@\d{10,16}", h["text"])] or hits)[-1]   # prefer the note that tags the requester
            phones = {x["sender"]: x["phone"] for x in ms if x.get("sender") and x.get("phone")}
            tagged = re.findall(r"@(\d{10,16})", m["text"])
            lid = tagged[0] if tagged else ""
            approver = m["sender"] == self.reviewer_lid() or m["sender"] in self.r.cfg.get("approvers", [])
            phone = phones.get(lid, "") or ("" if (approver or lid) else m.get("phone", ""))
            j.update(gid=gid, group=g["name"], origin_msg=m["id"], phone=j.get("phone") or phone)
            if j.get("requester") in ("", "-", None) and not approver:
                j["requester"] = m.get("push") or "-"
            self.r.log("ORIGIN FOUND", j["job"], g["name"], m["id"])
            return True
        return False

    def group_msgs(self, gid):
        """Last 60 days of a group (bot posts included), cached for 20 min."""
        if not hasattr(self, "_gmsgs"):
            self._gmsgs = {}
        at, ms = self._gmsgs.get(gid, (0, None))
        if ms is None or time.time() - at > 1200:
            try:
                ms = self.r.evo.messages(gid, int(time.time()) - 60 * 86400)
            except Exception as e:
                self.r.log("GROUP FETCH FAILED", gid, repr(e)[:100])
                raise
            self._gmsgs[gid] = (time.time(), ms)
        return ms

    def approval_in_group(self, job, unit):
        """True if any message in the unit's groups already tells this job is approved (bot post or Puja's
        "Approved ... JOB.." line)."""
        for gid, g in self.r.cfg["groups"].items():
            if g["unit"] != unit:
                continue
            for m in self.group_msgs(gid):
                t = (m.get("text") or "").upper()
                if job.upper() in t and "APPROV" in t and not re.search(
                        r"ENTERED FOR MD|ALREADY IN THE SHEET|APPROVAL REQUIRED|APPROVAL (IS )?PENDING|NOT APPROVED|STILL PENDING", t):
                    return True
        return False

    def retry_posts(self, now):
        """Decisions whose group post did not go out (no group / send failed), incl. jobs decided before this fix."""
        for j in self.st["jobs"].values():
            p = j.get("post_pending")
            if not p and j["status"] in ("APPROVED", "HOLD", "REJECTED") and not j.get("gid") and not j.get("announced") \
                    and j.get("decided_by") not in ("sheet", None) and now - j.get("decided_at", 0) < 3 * 86400:
                p = [j["status"], j["decided_by"], time.strftime("%d-%b-%y", time.localtime(j["decided_at"])).lstrip("0"),
                     j.get("decision_text", "")]
            if p and self.post_decision(j, *p):
                self.r.log("GROUP POST SENT (retry)", j["job"], p[0])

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
        try:                                             # buttons pressed in the dashboard -> sheet + WhatsApp
            self.dashboard_actions()
        except Exception as e:
            self.r.log("DASHBOARD ACTIONS ERROR", repr(e)[:200])
        self.retry_posts(now)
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

    def process_reply(self, lvl, m):
        """One approver 1:1 message from the queue. Raises on failure -> stays in the queue and is retried."""
        name, num = self.person(lvl)
        m = dict(m, chat=num)
        rec = self.st.setdefault("recent_txt", {}).setdefault(lvl, [])   # his last texts: context for an unquoted "Approved"
        rec[:] = [x for x in rec if m.get("ts", 0) - x[0] < 1800][-10:] + ([[m.get("ts", 0), m["text"][:300]]] if m["text"] else [])
        ref = self.st["msgmap"].get(m["quoted"] or "") or ""
        mt = re.search(r"Ref: R-(\w+)", m.get("quoted_text") or "")
        if ref.startswith("REVIEW:") or mt:
            return self.review_reply(ref[7:] if ref.startswith("REVIEW:") else mt.group(1), m, name)
        if lvl == "reviewer":
            return                                       # Puja ma'am's other chat with the bot: nothing to do
        if lvl == "md" and not self.st["msgmap"].get(m["quoted"] or ""):
            self.r.write_log({"name": f"{name} (1:1)", "unit": ""}, [m], "MD MSG (no job)", summary=m["text"][:150])
            return                                       # MD sir counts only when he replies ON a job message
        job = self.st["msgmap"].get(m["quoted"] or "")
        if not (job and job in self.st["jobs"]):
            job = self.job_from_quote(m.get("quoted_text") or "")
        if job and job in self.st["jobs"] and self.st["jobs"][job]["status"] == "WITH_MD" and lvl != "md":
            # moved to MD sir: only MD sir's approval is final now
            jj = self.st["jobs"][job]
            self.send(num, f"{job} is with MD sir now - only his approval is final. Your reply was noted.", quoted_id=m["id"], what="WITH MD NOTE")
            self.r.write_log({"name": f"{name} (1:1)", "unit": jj["unit"]}, [m], f"REPLY WHILE WITH MD SIR - NOT APPLIED", jj["tab"], jj["row"], job,
                             summary=m["text"][:150])
        elif job and job in self.st["jobs"]:
            self.decide(self.st["jobs"][job], classify(m["text"]), name, m["text"], m["date"], mid=m["id"])
        elif (classify(m["text"]) == "APPROVED" and not ASKING.search(m["text"] or "")
              and self.job_from_context(lvl, m)):
            # not quoted, but he named the work himself just before / in the same text and only ONE open job fits
            # (18-Dec-26: "geared motor for mst 14 kgp ..." + "Approved please issue PO" = JOB23-03218)
            jj = self.st["jobs"][self.job_from_context(lvl, m)]
            self.decide(jj, "APPROVED", name, m["text"], m["date"], mid=m["id"])
            self.send(num, f"Taken as approval of {jj['job']} - {jj['item'][:80]}. "
                           f"If this is wrong, reply Reject on the job message.", quoted_id=m["id"], what="CONTEXT APPROVAL NOTE")
        elif classify(m["text"]) == "APPROVED":
            # guide 6.2: a general "Approved" not on a job message approves nothing -> flag to MD
            open_jobs = [j["job"] for j in self.st["jobs"].values() if j["status"] in OPEN]
            md_name, md = self.person("md")
            self.send(md, f"{name} replied \"{m['text'][:80]}\" without quoting a job message - nothing approved. "
                          f"Pending: {', '.join(open_jobs)[:300]}", what="GENERAL APPROVAL FLAG")
            self.r.log("GENERAL APPROVAL - NOT APPLIED", name, m["text"][:80])
            self.r.write_log({"name": f"{name} (1:1)", "unit": ""}, [m], "GENERAL APPROVAL - NOT APPLIED", summary=m["text"][:150])
        else:
            self.r.write_log({"name": f"{name} (1:1)", "unit": ""}, [m], "APPROVER MSG (no job)", summary=m["text"][:150])

    STOP = {"REQUIRED", "REQUIRE", "FOR", "THE", "AND", "LOCATION", "APPROVAL", "APPROVE", "APPROVED", "KINDLY", "PLEASE",
            "ISSUE", "PO", "PURCHASE", "WORK", "WITH", "FROM", "SIR", "MD", "ALREADY", "TALK", "HE", "THERE", "SITE", "NEW",
            "NOS", "QTY", "OK", "DONE", "PROCEED", "REPAIR", "REPAIRING"}

    @classmethod
    def _keys(cls, text):
        """'15 HP GEARED MOTOR ... MST-14' -> {GEARED, MOTOR, MST14, 15HP}; plural S dropped."""
        t = re.sub(r"\b([A-Z]+)[\s\-]+(\d+)\b", r"\1\2", (text or "").upper())
        t = re.sub(r"\b(\d+)\s+(HP|KW|KVA|TON|T|MM)\b", r"\1\2", t)
        out = set()
        for w in re.findall(r"[A-Z0-9]+", t):
            w = w[:-1] if len(w) > 4 and w.endswith("S") and not w[-2].isdigit() else w
            if len(w) >= 3 and w not in cls.STOP:
                out.add(w)
        return out

    def job_from_context(self, lvl, m):
        """Unquoted 'Approved' from an approver: his texts of the last 30 min must point at exactly ONE open job
        (best match >= 2 words incl. a machine/number word, next best clearly lower). Else '' -> guide 6.2 flag."""
        ctx = " ".join(t for _, t in self.st.get("recent_txt", {}).get(lvl, []))
        return self.match_job(ctx, with_md=(lvl == "md"))

    def match_job(self, ctx, with_md=False):
        """Text that names the work -> the ONE open job it fits, else ''."""
        k = self._keys(ctx)
        if len(k) < 2:
            return ""
        scored = []
        for j in self.st["jobs"].values():
            if j["status"] not in OPEN or j["status"] == "WITH_MD" and not with_md:
                continue
            hit = k & self._keys(j.get("item", ""))
            scored.append((len(hit), any(ch.isdigit() for w in hit for ch in w), j["job"]))
        scored.sort(reverse=True)
        if not scored or scored[0][0] < 2 or (not scored[0][1] and scored[0][0] < 3):
            return ""
        if len(scored) > 1 and scored[1][0] >= scored[0][0] - 1:
            return ""
        return scored[0][2]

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
        if str(self.r.rowval(tab, row, "APPROVAL OF MD SIR")).strip().upper() == "TRUE":
            self.st["jobs"][job]["status"] = "APPROVED"     # already approved in the sheet -> a repeat reply is only logged
        self.r.log("JOB REBUILT FROM QUOTE", job, tab, row, gname)
        return job

    def timers(self, now):
        rem_h, esc_h = self.cfg.get("reminder_hours", 12), self.cfg.get("escalate_hours", 24)
        l1_name, l1 = self.person("approver_l1")
        l2_name, l2 = self.person("approver_l2")
        for j in self.st["jobs"].values():
            due = j["status"] == "SENT_L1" and (now - j["l1_at"] >= esc_h * 3600 or
                                                (not j.get("reminded_at") and now - j["l1_at"] >= rem_h * 3600))
            if due:                    # approved by hand in the sheet meanwhile -> no reminder / escalation
                try:
                    self.r._rows.pop((j["tab"], j["row"]), None) if hasattr(self.r, "_rows") else None
                    if str(self.r.rowval(j["tab"], j["row"], "APPROVAL OF MD SIR")).strip().upper() == "TRUE":
                        j.update(status="APPROVED", decided_by="sheet", decided_at=now, decision_text="approved in sheet")
                        continue
                except Exception as e:
                    self.r.log("SHEET CHECK FAILED", j["job"], repr(e)[:100])
            if j["status"] == "SENT_L1" and now - j["l1_at"] >= esc_h * 3600:
                mid = self.send(l2, self.job_text(j) + f"\n(escalated: no reply from {l1_name} in {esc_h}h)", what=f"ESCALATE TO {l2_name}")
                if mid:
                    j.update(status="ESCALATED", l2_msg=mid, l2_at=now)
                    self.st["msgmap"][mid] = j["job"]
            elif j["status"] == "SENT_L1" and not j.get("reminded_at") and now - j["l1_at"] >= rem_h * 3600:
                if self.send(l1, f"Reminder: {j['job']} pending {rem_h}h - please reply on this message: Approved / Hold / Reject",
                             quoted_id=j["l1_msg"], what="REMINDER"):
                    j["reminded_at"] = now
        self.resend_stale(now, l1_name, l1)

    def resend_stale(self, now, l1_name, l1):
        """Still not approved after resend_days -> the full job message goes to the L1 approver again
        (reminder style, his reply on it counts), then again every resend_days until decided."""
        every = self.cfg.get("resend_days", 5) * 86400
        if not every or not l1:
            return
        for j in self.st["jobs"].values():
            last = j.get("resent_at") or j.get("l1_at")
            if j["status"] not in OPEN or j["status"] == "WITH_MD" or not last or now - last < every:
                continue
            try:
                self.r._rows.pop((j["tab"], j["row"]), None) if hasattr(self.r, "_rows") else None
                if str(self.r.rowval(j["tab"], j["row"], "APPROVAL OF MD SIR")).strip().upper() == "TRUE":
                    j.update(status="APPROVED", decided_by="sheet", decided_at=now, decision_text="approved in sheet")
                    continue
            except Exception as e:
                self.r.log("SHEET CHECK FAILED", j["job"], repr(e)[:100])
                continue
            days = int((now - (j.get("created") or j["l1_at"])) // 86400)
            mid = self.send(l1, f"🔁 *REMINDER - pending {days} days, still not approved*\n" + self.job_text(j),
                            what=f"RESEND {days}D")
            if mid:
                j["resent_at"] = now
                j["resends"] = j.get("resends", 0) + 1
                self.st["msgmap"][mid] = j["job"]
                self.r.write_log({"name": f"{l1_name} (1:1)", "unit": j.get("unit", "")},
                                 [{"push": "bot", "phone": "", "sender": "bot", "id": mid}], f"RESENT TO {l1_name} ({days} days pending)",
                                 j["tab"], j["row"], j["job"], j.get("value", ""), (j.get("item") or "")[:150])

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
                made = self.job_made_since(a)                  # job already made for this item -> close, no message
                if made:
                    self.close_awaiting(a, made[0], made[1], "job found in sheet")
                    continue
            except Exception as e:
                self.r.log("FOLLOW-UP CHECK FAILED", a.get("row", ""), repr(e)[:120])
                keep.append(a)
                continue
            limit = self.cfg.get("awaiting_followup_max", 3)
            if a.get("count", 0) >= limit:                     # no daily spam in the group: office checks it by hand
                self.r.log("FOLLOW-UP STOPPED", a.get("row", ""), (a.get("item") or "")[:60])
                self.alert(f"No rate after {limit} reminders in the group - please check by hand (AWAITING RATE row "
                           f"{a.get('row')}): {a.get('requester', '')} - {a.get('item', '')[:100]}")
                continue
            need = "rate / quotation" + (" and site photo + drawing" if a.get("civil") else "")
            ph = a.get("phone") if is_phone(a.get("phone")) else ""
            tag = f"@{ph}" if ph else (a.get("requester") or "")
            if self.send(a["gid"], f"{tag} please share {need} for \"{a['item']}\" so it can be sent for approval.",
                         mentioned=[ph] if ph else None, what="AWAITING FOLLOW-UP"):
                a["last_followup"], a["count"], a["fails"] = now, a["count"] + 1, 0
                if not self.r.dry:
                    old = val("REMINDERS SENT (DATES)")
                    self.r.sheet.write_row(a["tab"], a["row"], {"Reminders sent (dates)": (old + ", " if old else "") +
                                                                dt.date.today().strftime("%d-%b-%y")}, header_row=hr)
            else:                                      # failed: retry next cycle, but after 3 fails wait for the next 24h slot
                a["fails"] = a.get("fails", 0) + 1
                if a["fails"] >= 3:
                    self.r.log("FOLLOW-UP PAUSED 24h", a.get("tab", ""), a.get("row", ""), (a.get("item") or "")[:60])
                    a["last_followup"], a["fails"] = now, 0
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

    def budget_warning(self):
        """AI spend reached warn_percent (95%) of the monthly limit -> one WhatsApp per month to the alert numbers."""
        b = self.r.cfg.get("ai_budget") or {}
        lim, pct = b.get("monthly_inr"), b.get("warn_percent", 95)
        month = time.strftime("%Y-%m")
        if not lim or self.st.get("budget_warn_month") == month:
            return
        from ai import cost_month_inr
        used = cost_month_inr(self.r.cfg)
        if used < lim * pct / 100:
            return
        msg = (f"*AI budget reminder* - Rs {used:.0f} of Rs {lim} used this month ({used / lim * 100:.0f}%). "
               f"At Rs {lim} the bot pauses AI reading until the 1st of next month. "
               f"To continue, raise ai_budget.monthly_inr in config.json and push.")
        for n in self.cfg.get("alert_numbers") or []:
            if self.r.dry:
                self.r.log("WOULD SEND BUDGET WARNING", str(n)[-4:], msg[:120])
                continue
            try:
                self.r.evo.send(str(n), msg)
            except Exception as e:
                self.r.log("BUDGET WARNING FAILED", repr(e)[:100])
        self.st["budget_warn_month"] = month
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
