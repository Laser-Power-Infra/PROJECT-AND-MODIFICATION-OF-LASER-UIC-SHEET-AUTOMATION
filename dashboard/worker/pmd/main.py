"""Worker loop: migrations -> sheet mirror every SYNC_INTERVAL_MIN (or when 'Sync now' is pressed) -> equipment merge;
ERP equipment feed every ERP_EVERY_HOURS. A failed step is logged in core.sync_run and retried next round; it never
touches the Google Sheet or the WhatsApp bot (approval-sheet-sync), which keep working exactly as before.

    python -m pmd.main            run forever
    python -m pmd.main --once     one sheet sync + equipment merge (+ ERP if --erp)
"""
import sys
import time
import traceback

from . import config, db, equipment, items, mirror


def _run(con, kind, trigger, fn):
    with con, con.cursor() as c:
        c.execute("INSERT INTO core.sync_run (kind, trigger) VALUES (%s,%s) RETURNING id", (kind, trigger))
        run_id = c.fetchone()[0]
    t0 = time.time()
    try:
        s = fn()
        ok, msg = True, ", ".join(f"{k} {v}" for k, v in s.items())
    except Exception as e:                          # noqa: BLE001 - logged, loop continues
        con.rollback()
        s, ok, msg = {}, False, f"{type(e).__name__}: {e}"[:2000]
        traceback.print_exc()
    with con, con.cursor() as c:
        c.execute("""UPDATE core.sync_run SET finished_at=now(), ok=%s, tabs=%s, rows_new=%s, rows_changed=%s, rows_gone=%s,
                     message=%s WHERE id=%s""",
                  (ok, s.get("tabs"), s.get("new"), s.get("changed"), s.get("gone"), msg, run_id))
    print(f"[{time.strftime('%d-%b %H:%M:%S')}] {kind} ({trigger}) {'OK' if ok else 'FAILED'} {time.time() - t0:.1f}s - {msg}", flush=True)
    return ok


def _pending_request(con, kind):
    with con, con.cursor() as c:
        c.execute("""UPDATE core.sync_request SET picked_at=now() WHERE picked_at IS NULL AND kind=%s RETURNING id""", (kind,))
        return bool(c.fetchall())


def cycle(con, trigger, with_erp=False):
    ok = _run(con, "sheet", trigger, lambda: mirror.sync(con))
    if with_erp:
        _run(con, "erp", trigger, lambda: equipment.refresh_erp(con))
        _run(con, "erp-items", trigger, lambda: items.refresh_erp(con))
    if ok or with_erp:
        _run(con, "equipment", trigger, lambda: equipment.build(con))
        _run(con, "job-items", trigger, lambda: items.parse_jobs(con))


def main():
    db.migrate()
    con = db.connect()
    if "--once" in sys.argv:
        cycle(con, "manual", with_erp="--erp" in sys.argv)
        return
    last_sheet, last_erp = 0.0, 0.0
    first = True
    while True:
        try:
            if con.closed:
                con = db.connect()
            now = time.time()
            erp_due = now - last_erp >= config.ERP_EVERY_HOURS * 3600 or _pending_request(con, "erp")
            manual = _pending_request(con, "sheet")
            if manual or erp_due or now - last_sheet >= config.SYNC_INTERVAL_MIN * 60:
                cycle(con, "startup" if first else ("manual" if manual else "schedule"), with_erp=erp_due)
                last_sheet = time.time()
                if erp_due:
                    last_erp = time.time()
                first = False
        except Exception:                           # noqa: BLE001 - DB down etc.: wait and retry
            traceback.print_exc()
            try:
                con.close()
            except Exception:                       # noqa: BLE001
                pass
            time.sleep(30)
        time.sleep(10)


if __name__ == "__main__":
    main()
