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
