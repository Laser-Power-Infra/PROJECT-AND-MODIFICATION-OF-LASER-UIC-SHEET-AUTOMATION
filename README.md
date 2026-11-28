# Approval Sheet Sync

Copies requests from the 4 WhatsApp approval groups into the PROJECT AND MODIFICATION Google Sheet.
LASER groups go to the LASER tabs and UIC groups go to the UIC tab.

```
Evolution (reminder-bot) ─► sync.py ─┬─ Puja "Approved (dd-Mon-yy)" ─► APPROVAL OF MD SIR = TRUE + date   (regex, no AI)
                                     ├─ "approval pending" / ok / thanks ─► skipped                      (no AI)
                                     └─ request text + quotation photo/PDF ─► Gemini (1 call) ─► new row
                                          ├─ no rate          ─► AWAITING RATE
                                          ├─ LASER store issue ─► LASER STORE ISSUE/OTHER WORK
                                          ├─ already in sheet  ─► skipped (team entered it by hand)
                                          └─ else              ─► LASER / UIC PROJECT/ MODIFICATION
Every action is written to the "WA SYNC LOG" tab.
```

## Files in `secrets/` (never commit them)
| File | What |
|---|---|
| `token.json` | Google OAuth token (Sheets read/write). It is refreshed automatically |
| `credentials.json` | OAuth client (kept for re-login) |
| `key.txt` | Gemini API key |

On the server, put `EVOLUTION_API_KEY=...` in `.env` (see `.env.example`).

## Run
```
# on this PC (test)
pip install -r requirements.txt
python sync.py --once --dry     # prints rows, writes nothing
python sync.py --once           # one real run

# on the server
docker compose up -d --build    # checks the groups every 2 min, runs by itself after a restart
docker compose logs -f
```

## When does a message reach the sheet?
- Every `interval_minutes` (2) the 4 groups are checked for new messages.
- A request is written once its sender has been quiet for `settle_minutes` (10), so text + photo + PDF are read together.
  Usually it appears in the sheet 10-12 minutes after the last message.
- Messages before `start_date` are ignored (the sheet already has them).
- Every cell the system writes is purple (`highlight.color`) and the first one has a note: group, sender, date.

## Changing the sheet
`python set_sheet.py "<new sheet link>"`, then `docker compose restart`.
Columns are matched by header name, not by letter.

## Rules
- Never written: JOB NO and PROJECT NAME (they are formulas or pre-typed), and the master and archive tabs.
- `state/checkpoint.json` holds the last message read for each group. Delete it to re-read from `start_date`.
- `state/gemini_usage.jsonl` holds the tokens used per call.
- Fields Gemini is not sure about go to REMARKS as `AUTO (WhatsApp) - CHECK: …` and to the log's Check column.
- Filled by people, or by ERP later: PO/WO/GRN, stock, job dates, closing.

## Approval routing (MD guide sections 6-8) - OFF until `routing.enabled = true`
Phone numbers are in `secrets/people.json` (not in git): `approver_l1`, `approver_l2`, `md` = `{name, number}`, `alert_numbers` = [].

| Step | What happens |
|---|---|
| New job entered | one message per job to L1 (Shambhu da); chiller = MOST URGENT, also to MD at once |
| Reply on that job message | Approved / Hold / Reject / question -> sheet updated; Approved -> group post "Approved (date) - please proceed with PO: @requester JOB - item" |
| General "Approved" without quoting a job | nothing approved, MD is told |
| 12 h no reply | reminder to L1 on the same message |
| 24 h no reply | same message to L2 (Sanjay ji); first reply wins, the other is told it is closed |
| After decisions / 19:00 | "approved by" list and daily summary to MD |
| AWAITING RATE rows | group follow-up tagging the requester every 24 h until Status changes; closed when the rate arrives |
| AMC <= 5% vs last AMC in sheet / pollution | auto-approved only if `routing.auto_approve = true` |
| Repeat repair (same machine, 12 months) | L2 asked "repair again or buy new?" |
| Last purchase rate | from item codes in DETAILS OF JOB (LASER history); UIC compared with LASER rate -> APPROVE / NEGOTIATE |
| Errors | WhatsApp to `alert_numbers` (max once an hour) |

With `enabled = false` every message is only written to the log as `WOULD SEND`.
Not possible yet: stock check (Power BI/ERP access), approval pack in Drive (folder + template).

## ERP (SFG Data API, read-only) - `erp.enabled`
| ERP table | Used for |
|---|---|
| `oracle_894e5742` STOCK_REPORT | R4: usable stock of the item codes (G0019 and godowns named (OLD) / NON-MOVING / FG / WIP / SCRAP / REJECT left out). All in stock -> no purchase job, pick-up message, row in WA REVIEW QUEUE. Part in stock -> job for the balance qty only |
| `oracle_itx_fy_monthly` GRNI | R9/R10: last 5 purchases (date, vendor, rate) -> APPROVE / NEGOTIATE / CHECK RATE in REMARKS and in the approver message |
| `oracle_itx_recent` GRNI | after entry: GRN NO, GRN date, MATERIAL PO NO, Material Received Status of the job (empty cells only) |
Only ERP item codes (like SM2000007) are used; HSN codes are ignored. Tables are cached for `cache_minutes`.
