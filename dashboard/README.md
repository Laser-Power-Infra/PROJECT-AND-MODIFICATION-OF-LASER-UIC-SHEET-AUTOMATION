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

## Prisma (web)
- Database: the server Postgres, `project-and-modification` (no local database). URL from `DATABASE_URL`, or `PG_URL` + `PG_DB` (+ `PG_HOST` inside Docker on the infra network): `web/lib/dburl.ts`.
- `web/prisma/schema.prisma`: core / equipment tables are introspected (owned by the worker's `db/migrations`); dashboard-own tables (e.g. `core.job_action`) come from Prisma migrations.
- New Prisma migration: add `web/prisma/migrations/<timestamp>_<name>/migration.sql`, then from `web/` run `npx prisma migrate deploy` once (baseline `0_init` is already marked applied). `20261209120000_job_action` was applied on 09-Dec-2026.
- `prisma generate` runs in the Docker build; locally run `npx prisma generate` after a schema change.

## Job board (/jobs/laser, /jobs/uic)
Status per job: CLOSED / CANCELLED (sheet) > STORE ISSUE (no approval) > APPROVED (MD approval TRUE) > last dashboard action (NOT APPROVED / WITH MD SIR) > PENDING.
Buttons: Approve (sets APPROVAL OF MD SIR = TRUE + APPROVAL DATE as a dashboard edit), Not approved (reason required), Move to MD sir, Back to pending, Add note. Stored in `core.job_action`; nothing is written to the Google Sheet or WhatsApp.

## Logins
Own login per person (`core.app_user`, sessions in `core.app_session`, scrypt hashes). Roles: `admin`, `approver` (Shambhu da: approve / not approved / move to MD sir), `md` (MD sir: final approve / not approved), `viewer`.
The name of the login is what WhatsApp shows ("APPROVED by Shambhu da"). New login or forgotten password (prints a ONE-TIME password, must be changed at first login):
`cd dashboard/web && node scripts/user.mjs <login id> "<name>" <role>`
Move to MD sir = message ONLY to MD sir; the group is told only after MD sir approves (button or his WhatsApp reply on that message). While a job is with MD sir, Shambhu da's WhatsApp reply on it is not applied.
