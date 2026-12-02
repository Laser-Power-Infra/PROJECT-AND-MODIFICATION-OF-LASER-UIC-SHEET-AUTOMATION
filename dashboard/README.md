# Project & Modification dashboard (LASER / UIC)

Dashboard + Postgres database for the Google Sheet **PROJECT AND MODIFICATION OF LASER/UIC**
(`1QDkqtsd8zgqj-RQxSOQ6YGVWa33THOCGwpYTFP-7u1w`): one page per sheet tab, every cell editable,
equipment master merged and linked to jobs.

The WhatsApp bot (`approval-sheet-sync`) is **not changed**: it keeps filling the sheet. This project
only *reads* the sheet every 2 minutes, so everything the bot (or a person) writes lands in the DB in parallel.

```
WhatsApp groups ─► approval-sheet-sync ─► Google Sheet ──(read every 2 min)──► pmd-worker ─► Postgres "project-and-modification"
                                          (people edit too)                     ERP feed (6 h) ─┘          │
                                                                                                           ▼
                                                                                         pmd-web (Next.js, :3070)  edits ─► same DB
```

## Database `project-and-modification` (192.168.1.190:5432)

| schema | object | what |
|---|---|---|
| core | `sheet_tab` | one row per sheet tab: columns (key, header, letter, detected type), header row, row identity column |
| core | `sheet_row` | one row per sheet row. `data` = sheet value (worker), `overrides` = dashboard edits (web). Effective = `data \|\| overrides` |
| core | `cell_edit` | audit of every dashboard change (edit / revert / add / hide / restore, who, when, old → new) |
| core | `sync_run`, `sync_request` | worker run log; "Sync now" button queue |
| equipment | `machine` | merged master (sheet Equipment Master + ID DUMP + IDs used on jobs + ERP), suggested IDs |
| equipment | `id_conflict`, `erp_eqpt`, `erp_line` | ID conflicts; cached ERP feeds |
| app | `v_job` | typed view of the 4 job registers (date, value, stage, FY, machine link) |
| app | `v_machine` | machine + live job count / spend / last job |

Rules:
- The sheet pull never overwrites a dashboard edit (it only writes `data`). Reverting a cell = drop the override.
- Rows are matched by a key column (JOB NO, Eqpt Id, Item Code, EMP_CODE…, see `worker/pmd/tabs.py`) so inserted/deleted
  sheet rows don't shift data. Rows that leave the sheet are flagged `in_sheet=false`, never deleted.
- Rows added in the dashboard are `origin='dashboard'` (shown as NEW). Hiding is soft (`hidden`).
- Nothing is ever written to the Google Sheet or the ERP.

## Layout

```
db/migrations/NNN_*.sql   tables (applied once, in order, by the worker)
db/views/*.sql            views (re-created on every worker start - edit freely)
worker/pmd/               Python: config, db (migrations), sheets (read-only), tabs (per-tab settings), mirror, equipment, main loop
web/lib/repo/*.ts         all SQL for the web (tabs, rows, jobs, equipment, sync)
web/lib/sections.ts       sidebar groups + which dashboard block a tab gets
web/components/insights/  dashboard blocks (JobRegister, Generic auto-charts)
web/components/DataGrid   editable grid (search, column filters, sort, column picker, add/hide row, revert, CSV)
web/app/                  pages: / (overview), /tabs/[slug], /equipment, /equipment/[key], /sync ; API under /api
```

## Adding a feature

- **New tab in the sheet** → appears automatically (group "Other", generic dashboard). To give it a group/key: add a line in `worker/pmd/tabs.py`.
- **Custom dashboard for a tab** → write `web/components/insights/<Name>.tsx`, add a kind in `web/lib/sections.ts` (`insightsFor`), render it in `app/tabs/[slug]/page.tsx`.
- **New typed view** (e.g. manpower attendance) → add `db/views/020_<name>.sql` + a repo file in `web/lib/repo/`.
- **New table** → `db/migrations/004_<name>.sql` (never edit an applied migration).
- **Write edits back to the sheet** (later, if wanted) → a worker job reading `core.cell_edit` and pushing to the sheet; the data model already keeps sheet value and edit apart.

## Run

Local:
```
cp .env.example .env              # fill PG_URL / DATABASE_URL
copy token.json into worker/secrets/   (same Google token as approval-sheet-sync/secrets/token.json)
cd worker && python -m pmd.main --once --erp     # migrate + one sync
python -m pmd.main                                # loop
cd web && npm install && npm run dev              # http://localhost:3070
```

Server: `docker compose up -d --build` (worker + web on :3070). Health: `GET /api/health` (503 if the last sheet sync is older than 30 min or failed).
Put it behind Cloudflare Access like the other apps; the signed-in email (`cf-access-authenticated-user-email`) is recorded as the editor.
- Deploy: `.github/workflows/dashboard.yml` (self-hosted runner, D:/project-modification-dashboard, repo secret PG_URL).
