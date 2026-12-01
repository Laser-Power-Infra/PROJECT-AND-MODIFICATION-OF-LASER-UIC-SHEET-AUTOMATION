"""Per-tab settings. A tab that is not listed here is still mirrored with the defaults (group 'other', header row 1,
row number as identity) - so a new tab in the sheet shows up in the dashboard automatically.

group     : sidebar section in the dashboard
header    : row number of the header row (rows above it are kept as 'preamble')
key       : column used as row identity (survives inserted/deleted rows in the sheet); None = row number
require   : a row is mirrored only if at least one of these columns is filled (skips pre-numbered blank rows)
"""

JOB_REQUIRE = ["DATE", "WORK DESCRIPTION (SHORT)"]

TABS: dict[str, dict] = {
    "LASER PROJECT/ MODIFICATION":            {"group": "jobs", "sort": 10, "key": "JOB NO", "require": JOB_REQUIRE},
    "LASER STORE ISSUE/OTHER WORK":           {"group": "jobs", "sort": 11, "key": "JOB NO", "require": JOB_REQUIRE},
    "UIC PROJECT/ MODIFICATION":              {"group": "jobs", "sort": 12, "key": "JOB NO", "require": JOB_REQUIRE},
    "UIC STORE ISSUE/OTHER WORK":             {"group": "jobs", "sort": 13, "key": "JOB NO", "require": JOB_REQUIRE},
    "JOB PROGRESS TRACKING PROJECT":          {"group": "jobs", "sort": 14, "key": "JOB NO"},
    "Equipment Master":                       {"group": "masters", "sort": 20, "key": "Eqpt Id"},
    "Item Master":                            {"group": "masters", "sort": 21, "key": "Item Code"},
    "ID DUMP":                                {"group": "masters", "sort": 22},
    "EXECUTION VALUE WISE":                   {"group": "masters", "sort": 23, "key": "ACC_NAME"},
    "From Indent":                            {"group": "masters", "sort": 24},
    "MANPOWER DETAILS":                       {"group": "manpower", "sort": 30, "key": "EMP_CODE"},
    "ELEC. & MECH. MANPOWER WORKING DETAILS": {"group": "manpower", "sort": 31, "key": "EMP_CODE"},
    "ELECTRICAL MANPOWER WORK DETAILS":       {"group": "manpower", "sort": 32, "key": "EMP_CODE"},
    "ELECTRICAL DATA":                        {"group": "manpower", "sort": 33},
    "APPROVAL DATA":                          {"group": "review", "sort": 40, "header": 3},
    "WORK ORDER REVIEW":                      {"group": "review", "sort": 41, "header": 3},
    "MACHINE HISTORY":                        {"group": "review", "sort": 42, "header": 3},
    "PENDING REASONS":                        {"group": "review", "sort": 43, "header": 3, "key": "Job no"},
    "AWAITING RATE":                          {"group": "review", "sort": 44, "header": 2},
    "WA SYNC LOG":                            {"group": "bot", "sort": 50},
    "WA REVIEW QUEUE":                        {"group": "bot", "sort": 51},
    "Copy of PROJECT/ MODIFICATION":          {"group": "archive", "sort": 90},
    "Copy of UIC PROJECT/ MODIFICATION":      {"group": "archive", "sort": 91},
    "YEAR":                                   {"group": "archive", "sort": 92},
}


def settings(title: str) -> dict:
    s = {"group": "other", "sort": 80, "header": 1, "key": None, "require": None}
    s.update(TABS.get(title, {}))
    return s
