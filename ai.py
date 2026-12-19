"""Gemini: one call per request bundle (text + up to N quotation images/PDFs) -> strict JSON."""
import base64
import re
import json
import os
import time

import requests

from common import STATE, ai_key, gemini_key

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
- Internal cost estimate / budget sheet (e.g. an Excel with many cost lines, not a vendor quote): leave items empty, put its FINAL
  grand total (the latest / revised sheet if there are several) in written_total, and do NOT list rate/quotation/vendor in missing.
- "<weight> x <rate> per kg" (e.g. "273x95 per kg") means qty <weight> KG at rate <rate> per KG.
- A message starting "NOTE FROM OFFICE:" is an instruction from the office about this request - follow it.
- vendor: selected vendor name (add "- L1 OF n" if a comparison of n quotes is shown). terms: max 60 chars, e.g. "GST 18% EXTRA, FREIGHT INCL., 100% ADVANCE".
- equipment: machine name as written (e.g. "EXTRUDER No-36", "SIOPLAS No-2", "FORKLIFT-28"); "LOCATION" if no machine.
- location: shed/area if stated (e.g. "SHED-5", "POLYPARK", "KHARAGPUR"), else "".
- work_type / approval_type / account_posting: pick ONLY from the given lists.
  Spares/consumables to buy -> SPARE PURCHASE...STORE ISSUE + STORE & CONSUMABLES; repair parts -> REPAIR & MAINTENANCE + REP_MAINTENANCE;
  outside vendor service/labour/testing/AMC -> REPAIR MAINTENANCE BY OUT SOURCE + REP_MAINTENANCE; new machine/asset/building -> CAPITAL PURCHASE or PROJECT + CAPITAL;
  only issue/transfer from store, nothing to buy ("STORE ISSUE", "STORE TRANSFER") -> STORE ISSUE; then never put "rate"/"vendor"/"quotation" in missing.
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


def _usage_rows():
    try:
        with (STATE / "gemini_usage.jsonl").open(encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


def _usd(cfg, r):
    """Logged cost, or priced from tokens for older Gemini rows that have no usd."""
    if "usd" in r:
        return r["usd"]
    p = ((cfg or {}).get("claude") or {}).get("price_usd_per_mtok", {}).get(r.get("model") or "gemini-2.5-flash", [0.30, 2.50])
    return ((r.get("in") or 0) * p[0] + (r.get("out") or 0) * p[1]) / 1e6


def cost_today(cfg=None):
    start = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    return sum(_usd(cfg, r) for r in _usage_rows() if r["t"] >= start)


def cost_month_inr(cfg):
    """AI spend of the current calendar month in rupees."""
    start = time.mktime(time.localtime()[:2] + (1, 0, 0, 0, 0, 0, -1))
    b = cfg.get("ai_budget") or {}
    return sum(_usd(cfg, r) for r in _usage_rows() if r["t"] >= start) * b.get("usd_to_inr", 85)


class BudgetHit(Exception):
    """Monthly AI budget (rupees) used up - AI paused until next month or until the limit is raised."""


class CreditOut(LimitHit):
    """AI account out of credit / key refused (Claude and Gemini) - the request waits in the queue, nothing is
    dropped; it is read as soon as credit is added (18-Dec-26: 5 requests were lost as NOT READ)."""


def extract(cfg, unit, group_name, bundle, media):
    """Cached: a bundle that is retried after an error is never sent to Gemini twice."""
    import hashlib                       # files / office notes are part of the key: a re-run with new reading is not served stale
    sig = hashlib.sha1(("v2|" + "|".join(m.get("text") or "" for m in bundle) + "|" +
                        "|".join(f"{mt}:{len(d)}" for mt, d in media)).encode("utf-8", "ignore")).hexdigest()[:12]
    key = "|".join(m["id"] for m in bundle) + "#" + sig
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        cache = {}
    if key in cache:
        return cache[key]
    limit = cfg["gemini"].get("max_calls_per_day", 150)
    if calls_today() >= limit:
        raise LimitHit(f"AI daily limit {limit} calls reached - will continue tomorrow")
    b = cfg.get("ai_budget") or {}
    if b.get("monthly_inr") and cost_month_inr(cfg) >= b["monthly_inr"]:
        raise BudgetHit(f"AI paused: this month's AI cost Rs {cost_month_inr(cfg):.0f} reached the limit Rs {b['monthly_inr']}")
    usd = (cfg.get("claude") or {}).get("max_usd_per_day", 2.0)
    if cost_today(cfg) >= usd:
        raise LimitHit(f"AI daily limit ${usd} reached - will continue tomorrow")
    if ai_key().startswith("sk-ant-"):
        x, why = None, []
        for k in claude_keys():                  # 1st Claude key empty -> 2ND_ANTHROPIC_API_KEY -> Gemini -> queue waits
            try:
                x = _extract_claude(cfg, unit, group_name, bundle, media, key=k)
                break
            except CreditOut as e:
                why.append(str(e)[:120])
        if x is None:
            if not os.getenv("GEMINI_API_KEY"):
                raise CreditOut(" | ".join(why))
            x = _extract_gemini_or_pause(cfg, unit, group_name, bundle, media, " | ".join(why))
    else:
        x = _extract_gemini_or_pause(cfg, unit, group_name, bundle, media, "")
    cache[key] = x
    CACHE.write_text(json.dumps(dict(list(cache.items())[-500:])), encoding="utf-8")
    return x


BILLING = re.compile(r"credit balance|billing|spending cap|spend cap|quota|insufficient|payment|"
                     r"invalid x-api-key|authentication|permission", re.I)


def _extract_gemini_or_pause(cfg, unit, group_name, bundle, media, why):
    """Gemini; when its account is out of money / key refused -> CreditOut (the request waits in the queue)."""
    try:
        return _extract(cfg, unit, group_name, bundle, media)
    except requests.HTTPError as e:
        body = e.response.text[:300] if e.response is not None else str(e)
        code = e.response.status_code if e.response is not None else 0
        if code in (401, 402, 403) or (code == 429 and BILLING.search(body)):
            raise CreditOut(((why + " | ") if why else "") + f"Gemini {code}: {body[:150]}")
        raise


def _extract(cfg, unit, group_name, bundle, media):
    """bundle: list of simplified messages; media: list of (mime, bytes)."""
    lines = []
    for m in bundle:
        t = m["text"] or (f"[{m['type']} {m['file']}]" if m["is_media"] else "")
        q = f" (reply to: {m['quoted_text'][:150]})" if m["quoted_text"] else ""
        lines.append(f"{m['date']} {m['push'] or m['sender']}: {t}{q}")
    parts = [{"text": f"Group: {group_name} (unit {unit})\nMessages:\n" + "\n".join(lines)}]
    for mime, data in media:
        if mime.startswith("text/"):          # Excel / CSV cost sheet already turned into text rows
            parts.append({"text": "Attached file content:" + chr(10) + data.decode("utf-8", "ignore")})
            continue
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
            row = {"t": int(time.time()), "msg": bundle[0]["id"], "model": model, "in": usage.get("promptTokenCount"),
                   "out": (usage.get("candidatesTokenCount") or 0) + (usage.get("thoughtsTokenCount") or 0),
                   "end": cand.get("finishReason")}
            row["usd"] = round(_usd(cfg, row), 6)
            f.write(json.dumps(row) + "\n")
        try:
            return finish(json.loads(cand["content"]["parts"][0]["text"]))
        except (json.JSONDecodeError, KeyError):
            continue
    raise BadAnswer(f"Gemini answer not valid JSON (finish {cand.get('finishReason')})")


# ---------------- Claude ----------------
IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}


def json_schema(g):
    """Gemini schema -> JSON schema for Claude structured outputs (objects closed, every field required).
    Claude allows only a few union (nullable) fields, so only real numeric nullables (rate/qty/amount/less/written_total)
    stay nullable; an absent text is "" and an absent list is []."""
    t = g["type"].lower()
    if t == "object":
        props = {k: json_schema(v) for k, v in g["properties"].items()}
        return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    if t == "array":
        return {"type": "array", "items": json_schema(g["items"])}
    out = {"type": t}
    if "enum" in g:
        out["enum"] = g["enum"]
    return {"anyOf": [out, {"type": "null"}]} if g.get("nullable") else out


def _claude_call(client, cfg, model, effort, user_content, schema_):
    c = cfg.get("claude") or {}
    kw = dict(model=model, max_tokens=c.get("max_tokens", 8000), system=SYSTEM,
              messages=[{"role": "user", "content": user_content}],
              output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema_}})
    if model.startswith(("claude-sonnet-5-5", "claude-opus-5-5")):   # refusal -> server-side fallback model
        return client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
    return client.messages.create(**kw)


def claude_keys():
    """ANTHROPIC_API_KEY (or secrets/key.txt) first, then 2ND_ANTHROPIC_API_KEY when the first one's credit is used up."""
    out = [ai_key()]
    k2 = (os.getenv("2ND_ANTHROPIC_API_KEY") or "").strip()
    if k2.startswith("sk-ant-") and k2 not in out:
        out.append(k2)
    return out


def _extract_claude(cfg, unit, group_name, bundle, media, key=None):
    """Cheap model first; the stronger model only when the cheap answer is shaky or the money is big."""
    import anthropic
    c = cfg.get("claude") or {}
    client = anthropic.Anthropic(api_key=key or ai_key(), max_retries=4)
    lines = []
    for m in bundle:
        t = m["text"] or (f"[{m['type']} {m['file']}]" if m["is_media"] else "")
        q = f" (reply to: {m['quoted_text'][:150]})" if m["quoted_text"] else ""
        lines.append(f"{m['date']} {m['push'] or m['sender']}: {t}{q}")
    content = []
    for mime, data in media:
        mime = mime.split(";")[0].lower()
        b64 = base64.b64encode(data).decode()
        if mime in IMAGE_TYPES:
            content.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}})
        elif mime == "application/pdf":
            content.append({"type": "document", "source": {"type": "base64", "media_type": mime, "data": b64}})
        elif mime.startswith("text/"):
            content.append({"type": "text", "text": "Attached file content:" + chr(10) + data.decode("utf-8", "ignore")})
    content.append({"type": "text", "text": f"Group: {group_name} (unit {unit})" + chr(10) + "Messages:" + chr(10) + chr(10).join(lines)})
    sch = json_schema(schema(cfg, unit))
    price = c.get("price_usd_per_mtok", {})

    def run(model, effort):
        try:
            r = _claude_call(client, cfg, model, effort, content, sch)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            raise CreditOut(f"Claude key refused: {str(e.message)[:150]}")
        except anthropic.APIStatusError as e:
            if BILLING.search(str(e.message)) and not isinstance(e, anthropic.RateLimitError) or e.status_code == 402:
                raise CreditOut(f"Claude {e.status_code}: {str(e.message)[:150]}")
            if isinstance(e, anthropic.BadRequestError):
                raise BadAnswer(f"Claude 400: {str(e.message)[:150]}")
            raise
        p = price.get(model, [0, 0])
        usd = (r.usage.input_tokens * p[0] + r.usage.output_tokens * p[1]) / 1e6
        with (STATE / "gemini_usage.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(time.time()), "msg": bundle[0]["id"], "model": model, "in": r.usage.input_tokens,
                                "out": r.usage.output_tokens, "usd": round(usd, 5), "end": r.stop_reason}) + chr(10))
        if r.stop_reason in ("refusal", "max_tokens"):
            return None
        text = next((b.text for b in r.content if b.type == "text"), "")
        try:
            return finish(json.loads(text))
        except (json.JSONDecodeError, KeyError, TypeError):
            return None

    x = run(c.get("model", "claude-haiku-5-5"), c.get("effort", "low"))
    esc = c.get("escalate_model")
    if esc:
        e = c.get("escalate_if", {})
        shaky = (x is None or (x.get("confidence") or 0) < e.get("confidence_below", 0.8)
                 or (e.get("unsure", True) and x.get("unsure"))
                 or (x.get("approved_value") or 0) >= e.get("value_above", 100000))
        if shaky and (x is None or x.get("kind") == "new_request"):
            x = run(esc, c.get("escalate_effort", "medium")) or x
    if x is None:
        raise BadAnswer("Claude answer not usable (refusal / cut / bad JSON)")
    return x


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
    if not x["approved_value"] and wt and not [it for it in x.get("items") or [] if it.get("rate") is not None]:
        x["approved_value"] = round(wt, 2)            # cost estimate / budget sheet: its grand total is the value
        lines.insert(0, f"AS PER COST ESTIMATE / BUDGET - Rs {inr(wt)}")
        x["details"] = chr(10).join(lines)
        x["missing"] = [m for m in x.get("missing") or [] if m.lower() not in ("rate", "quotation", "vendor")]
        x.setdefault("unsure", []).append("value = estimate total (no vendor quote)")
    if wt and x["approved_value"] and abs(wt - x["approved_value"]) > max(2, 0.01 * wt):
        x.setdefault("unsure", []).append(f"total: computed {inr(x['approved_value'])} vs written on quote {inr(wt)}")
    return x
