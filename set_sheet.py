"""Sheet link badlo:  python set_sheet.py "https://docs.google.com/spreadsheets/d/<ID>/edit..." """
import json, re, sys, pathlib
cfg_path = pathlib.Path(__file__).with_name("config.json")
if len(sys.argv) != 2:
    sys.exit(__doc__)
m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]{20,})", sys.argv[1]) or re.fullmatch(r"([A-Za-z0-9_-]{20,})", sys.argv[1])
if not m:
    sys.exit("Link mein sheet ID nahi mila")
cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
old = cfg.get("sheet_id")
cfg["sheet_url"], cfg["sheet_id"] = sys.argv[1], m.group(1)
cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"sheet_id: {old or '(none)'} -> {cfg['sheet_id']}")
