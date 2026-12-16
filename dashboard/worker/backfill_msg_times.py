"""One-time: exact WhatsApp time of the requests already in WA SYNC LOG -> trace.wa_msg (reads messages only, sends nothing).
Run from the repo root on a PC that has the bot's .env / secrets:  python dashboard/worker/backfill_msg_times.py"""
import pathlib
import sys

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[2]), str(pathlib.Path(__file__).resolve().parent)]
from common import load_config  # noqa: E402
from pmd import db  # noqa: E402
from wa import Evolution  # noqa: E402

con = db.connect()
with con, con.cursor() as c:
    c.execute("""SELECT DISTINCT unnest(string_to_array(r.data->>'Msg ids', ' ')) FROM core.sheet_row r
                 JOIN core.sheet_tab t ON t.id = r.tab_id WHERE t.title = 'WA SYNC LOG'""")
    want = {r[0] for r in c.fetchall() if r[0]}
cfg = load_config()
evo, got = Evolution(cfg), {}
for gid in cfg["groups"]:
    for m in evo.messages(gid, 1793000000):          # Oct 2026
        if m["id"] in want:
            got[m["id"]] = m["ts"]
with con, con.cursor() as c:
    c.executemany("INSERT INTO trace.wa_msg (msg_id, sent_at) VALUES (%s, to_timestamp(%s)) ON CONFLICT DO NOTHING", list(got.items()))
print(f"{len(got)} of {len(want)} message times saved")
