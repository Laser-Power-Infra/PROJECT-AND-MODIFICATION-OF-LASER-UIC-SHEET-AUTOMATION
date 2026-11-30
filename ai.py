"""Gemini: one call per request bundle (text + up to N quotation images/PDFs) -> strict JSON."""
import base64
import re
import json
import time

import requests

from common import STATE, gemini_key

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

SYSTEM = """You turn WhatsApp approval-group messages of a cable factory (Laser Power & Infra, Kharagpur; UIC unit) into one job-register row.
Read the message text and the attached quotation images/PDFs carefully. Copy numbers exactly; never guess a rate, qty or total.

kind:
- new_request: someone asks approval to buy/repair/make something or asks store issue (even if rate is missing).
- update: new info about an earlier request/job (revised rate, delivery, stock, reminder, reply to a query).
- other: greetings, ok/thanks, chat, questions without a request.

Rules for new_request (sheet style, ALL CAPS):
- work_description: short, "<ITEM/WORK> REQUIRED FOR <MACHINE/PURPOSE>", max ~90 chars.
- items: one entry per quoted line: item (with size/make), code (item code if given), qty (number), unit (NOS/KG/LTR/MTR/SET/ROLL/JOB),
  rate (number, per unit, before GST). Copy digits exactly.
  HANDWRITTEN corrections on a quotation (struck-through printed rate with a new number written near it, "LP-174", "negotiate") OVERRIDE the printed rate:
  use the handwritten number and set note "NEGOTIATED (printed X)". If unreadable, keep printed rate and add the item to unsure.
  Handwritten qty changes (e.g. "2 Pcs" -> "1 Nos") override printed qty. Items marked "NO"/crossed out are left out.
  rate and qty must use the same unit (rate per KG -> qty in KG). A pack price ("40 Ltrs - 29685") -> qty 1, unit PACK, rate 29685.
  amount: the printed line total if shown, else null.
  If several options/vendors are shown, use only the highlighted/ticked/handwritten-selected one (else L1).
- charges: freight/packing/installation lines with a rupee amount > 0.
- less: total rupees to subtract (buy-back of old items, flat discount), else 0. Never put buy-back lines in items.
- written_total: a handwritten/approved final amount on the quote (e.g. "53,000/-"), else null.
- vendor: selected vendor name (add "- L1 OF n" if a comparison of n quotes is shown). terms: max 60 chars, e.g. "GST 18% EXTRA, FREIGHT INCL., 100% ADVANCE".
- equipment: machine name as written (e.g. "EXTRUDER No-36", "SIOPLAS No-2", "FORKLIFT-28"); "LOCATION" if no machine.
- location: shed/area if stated (e.g. "SHED-5", "POLYPARK", "KHARAGPUR"), else "".
- work_type / approval_type / account_posting: pick ONLY from the given lists.
  Spares/consumables to buy -> SPARE PURCHASE...STORE ISSUE + STORE & CONSUMABLES; repair parts -> REPAIR & MAINTENANCE + REP_MAINTENANCE;
  outside vendor service/labour/testing/AMC -> REPAIR MAINTENANCE BY OUT SOURCE + REP_MAINTENANCE; new machine/asset/building -> CAPITAL PURCHASE or PROJECT + CAPITAL;
  only issue from store, nothing to buy -> STORE ISSUE.
- name: requester full name from signature/text in CAPS, else "".
- missing: what is needed but absent: "rate", "vendor", "quotation", "photo", "drawing", "qty". Empty if complete.
- unsure: fields/items you are not sure about (blurry, handwritten, conflicting numbers). Empty if sure.
- job_no: any JOB23-xxxxx / JOB_U23-xxxxx / JOB_S23-xxxxx mentioned, else "".
- category: SPARE, CONSUMABLE, MODIFICATION, NEW_PROJECT, CIVIL (building/shed/road/toilet/foundation/painting of building),
  AMC (annual maintenance contract/renewal), POLLUTION (pollution board/ETP/emission), CHILLER (chiller/TR/cooling tower),
  REPAIR (repair of machine/part), SERVICE (testing/certification/outside service).
- CIVIL: if site photo, drawing/sketch or contractor quotation is absent, add "photo" / "drawing" / "quotation" to missing.
- priority: MOST_URGENT for chiller/TR/cooling tower; URGENT if breakdown/urgent/production stopped; else NORMAL.
- confidence: 0..1, how sure you are that items, qty, rates and vendor are read correctly (blurry/handwritten -> lower).
- Messages can be Hinglish, Bengali or English; write all output fields in English.
- summary: one plain English line (for the log)."""


def schema(cfg, unit):
    a = cfg["allowed"]
    s = lambda: {"type": "STRING"}
    return {
        "type": "OBJECT",
        "properties": {
            "kind": {"type": "STRING", "enum": ["new_request", "update", "other"]},
            "job_no": s(), "summary": s(),
            "equipment": s(), "location": s(),
            "work_type": {"type": "STRING", "enum": a["work_type"]},
            "approval_type": {"type": "STRING", "enum": a[f"approval_type_{unit}"]},
            "account_posting": {"type": "STRING", "enum": a["account_posting"]},
            "work_description": s(),
            "items": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                "item": s(), "code": s(), "qty": {"type": "NUMBER", "nullable": True}, "unit": s(),
                "rate": {"type": "NUMBER", "nullable": True}, "amount": {"type": "NUMBER", "nullable": True},
                "note": s()}, "required": ["item"]}},
            "charges": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                "name": s(), "amount": {"type": "NUMBER"}}, "required": ["name", "amount"]}},
            "less": {"type": "NUMBER", "nullable": True},
            "written_total": {"type": "NUMBER", "nullable": True},
            "vendor": s(), "terms": s(), "name": s(),
            "category": {"type": "STRING", "enum": ["SPARE", "CONSUMABLE", "MODIFICATION", "NEW_PROJECT", "CIVIL",
                                                    "AMC", "POLLUTION", "CHILLER", "REPAIR", "SERVICE"]},
            "priority": {"type": "STRING", "enum": ["MOST_URGENT", "URGENT", "NORMAL"]},
            "confidence": {"type": "NUMBER"},
            "missing": {"type": "ARRAY", "items": s()},
            "unsure": {"type": "ARRAY", "items": s()},
        },
        "required": ["kind", "summary", "job_no", "missing", "unsure"],
    }


CACHE = STATE / "ai_cache.json"


class LimitHit(Exception):
    """Daily Gemini call limit reached - bundle waits (checkpoint not moved) and resumes tomorrow."""


def calls_today():
    start = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    try:
        with (STATE / "gemini_usage.jsonl").open(encoding="utf-8") as f:
            return sum(1 for line in f if line.strip() and json.loads(line)["t"] >= start)
    except FileNotFoundError:
        return 0


def extract(cfg, unit, group_name, bundle, media):
    """Cached: a bundle that is retried after an error is never sent to Gemini twice."""
    key = "|".join(m["id"] for m in bundle)
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        cache = {}
    if key in cache:
        return cache[key]
    limit = cfg["gemini"].get("max_calls_per_day", 150)
    if calls_today() >= limit:
        raise LimitHit(f"Gemini daily limit {limit} reached - will continue tomorrow")
    x = _extract(cfg, unit, group_name, bundle, media)
    cache[key] = x
    CACHE.write_text(json.dumps(dict(list(cache.items())[-500:])), encoding="utf-8")
    return x


def _extract(cfg, unit, group_name, bundle, media):
    """bundle: list of simplified messages; media: list of (mime, bytes)."""
    lines = []
    for m in bundle:
        t = m["text"] or (f"[{m['type']} {m['file']}]" if m["is_media"] else "")
        q = f" (reply to: {m['quoted_text'][:150]})" if m["quoted_text"] else ""
        lines.append(f"{m['date']} {m['push'] or m['sender']}: {t}{q}")
    parts = [{"text": f"Group: {group_name} (unit {unit})\nMessages:\n" + "\n".join(lines)}]
    for mime, data in media:
        parts.append({"inline_data": {"mime_type": mime.split(";")[0], "data": base64.b64encode(data).decode()}})

    body = {
        "system_instruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": schema(cfg, unit),
            "thinkingConfig": {"thinkingBudget": 0},
            "maxOutputTokens": 4000,
        },
    }
    model = cfg["gemini"]["model"]
    for tries in range(2):                     # second try only if the JSON came back cut / broken
        for attempt in range(4):
            r = requests.post(URL.format(model=model), json=body, timeout=180,
                              headers={"x-goog-api-key": gemini_key()})
            if r.status_code in (429, 500, 503) and attempt < 3:
                time.sleep(20 * (attempt + 1))
                continue
            r.raise_for_status()
            break
        res = r.json()
        usage = res.get("usageMetadata", {})
        cand = res["candidates"][0]
        with (STATE / "gemini_usage.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(time.time()), "msg": bundle[0]["id"], "in": usage.get("promptTokenCount"),
                                "out": usage.get("candidatesTokenCount"), "end": cand.get("finishReason")}) + "\n")
        try:
            return finish(json.loads(cand["content"]["parts"][0]["text"]))
        except (json.JSONDecodeError, KeyError):
            continue
    raise BadAnswer(f"Gemini answer not valid JSON (finish {cand.get('finishReason')})")


class BadAnswer(Exception):
    """Gemini answered but not usable - log it for a person, do not block the queue."""


def inr(n):
    """Indian grouping: 262675 -> 2,62,675 ; 21.5 -> 21.50"""
    neg, n = n < 0, abs(n)
    whole, frac = divmod(round(n * 100), 100)
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        s = head + "," + tail
    return ("-" if neg else "") + s + (f".{frac:02d}" if frac else "")


def finish(x):
    """Build DETAILS OF JOB and APPROVED VALUE in code (LLM arithmetic is not trusted)."""
    lines, total, ok = [], 0.0, True
    for it in x.get("items") or []:
        name = it.get("item", "").upper() + (f" ({it['code']})" if it.get("code") else "")
        q, r, u = it.get("qty"), it.get("rate"), (it.get("unit") or "NOS").upper()
        if q is not None and r is not None:
            amt = q * r
            printed = it.get("amount")
            if printed and abs(printed - amt) > max(2, 0.02 * printed) and "NEGOTIAT" not in (it.get("note") or "").upper():
                x.setdefault("unsure", []).append(f"{name[:40]}: qty x rate {inr(amt)} vs printed {inr(printed)} - used printed")
                amt = printed
            total += amt
            line = f"{name} - {inr(q)} {u} @ Rs {inr(r)}"
        else:
            ok = False
            line = f"{name}" + (f" - {inr(q)} {u}" if q is not None else "")
        m = re.search(r"PRINTED\s*([\d.,]+)", (it.get("note") or "").upper())
        if m and r is not None and abs(float(m.group(1).replace(",", "")) - r) < 0.01:
            it["note"] = ""
        if it.get("note"):
            line += f" ({it['note'].upper()})"
        lines.append(line)
    for c in x.get("charges") or []:
        if not c.get("amount"):
            continue
        total += c["amount"]
        lines.append(f"{c['name'].upper()} - Rs {inr(c['amount'])}")
    if x.get("less"):
        total -= x["less"]
        lines.append(f"LESS - Rs {inr(x['less'])}")
    terms = (x.get("terms") or "").upper()
    terms = terms if len(terms) <= 70 else terms[:70].rsplit(",", 1)[0]
    tail = "; ".join(t for t in [(x.get("vendor") or "").upper(), terms] if t)
    if tail:
        lines.append(f"({tail})")
    x["details"] = chr(10).join(lines)
    if any("NEGOTIAT" in (it.get("note") or "").upper() for it in x.get("items") or []):
        x.setdefault("unsure", []).append("handwritten rates on quote - verify")
    x["approved_value"] = round(total, 2) if ok and total > 0 else None
    wt = x.get("written_total")
    if wt and x["approved_value"] and abs(wt - x["approved_value"]) > max(2, 0.01 * wt):
        x.setdefault("unsure", []).append(f"total: computed {inr(x['approved_value'])} vs written on quote {inr(wt)}")
    return x
