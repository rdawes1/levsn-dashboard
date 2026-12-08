"""Load Erie Soil & Water Conservation District's 2026 chloride readings.

Background. Cody Benesh read Quantab chloride strips at the Erie SWCD sites
through the April-October 2026 season and sent the results on 8 Dec 2026,
after Water Reporter's submission window had closed. Max Herzog confirmed it
was not too late to include them, so the values are loaded here straight from
Cody's spreadsheet rather than through a Water Reporter upload - the same
route taken for Summit SWCD (import_2026_summit_topup.py) and HRWC
(import_2026_hrwc_chloride.py).

Non-detects. A Quantab strip that reads below 1.4 units means chloride below
the strip's lowest calibration point, 30 mg/L. Cody marks those with "<" in a
"Delimneter" column and writes 30 in the value column, on John's advice to
keep the number column numeric. Airtable's Chloride field is a plain number
with nowhere to record the qualifier, so a non-detect is stored at the
reporting limit, 30 mg/L. That is an upper bound on the true value, it is the
figure Cody himself wrote, and it is well clear of the 150 mg/L exceedance
rule, so no exceedance flag turns on a substituted value. 24 of the 200
readings are non-detects; a further 28 read exactly 30 without the qualifier.

Bogart Rd. PC_1 has chloride for all seven 2026 visits but no 2026 row in
Airtable at all - its conductivity, DO, pH and temperature for the season
were never uploaded, though 2022-2025 are all present. Those seven rows are
created here carrying chloride only, and the gap is raised with Cody.

Chloride is a plain number field; Chloride_Ex is a formula (> 150 mg/L) and
fills itself in once the value lands.

Dry run by default; pass --write to apply.
"""
import collections, csv, datetime, json, re, sys, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path("/Users/robertdawes/Desktop/Lake Erie Volunteer Science Network")
SRC = ROOT / "2026 Data" / "ErieSWCD-Chloride-12-08-26.csv"
BASE = "appVBC2SUwFcom2p5"
YEAR = 2026
ORG = "Erie Soil and Water Conservation District"
ORGF = "Organization (from station_id)"
PLAUSIBLE = (0, 5000)
REPORTING_LIMIT = 30.0          # Quantab strips read no lower than this.

tok = re.search(r"pat[A-Za-z0-9.]+",
                (ROOT / "Token" / "::LEVSN Airtable Token").read_text()).group(0)
H = {"Authorization": "Bearer " + tok, "Content-Type": "application/json"}


def fetch(table, **q):
    out, off = [], None
    while True:
        p = dict(q, pageSize=100)
        if off:
            p["offset"] = off
        u = f"https://api.airtable.com/v0/{BASE}/{urllib.parse.quote(table)}?{urllib.parse.urlencode(p)}"
        d = json.load(urllib.request.urlopen(urllib.request.Request(u, headers=H)))
        out += d["records"]
        off = d.get("offset")
        if not off:
            return out


def num(v):
    try:
        return float(str(v).strip())
    except Exception:
        return None


print("Loading Airtable...")
rec2sid, mine = {}, {}
for r in fetch("Stations"):
    f = r["fields"]
    sid = (f.get("station_id") or "").strip()
    rec2sid[r["id"]] = sid
    o = f.get(ORGF)
    o = o[0] if isinstance(o, list) and o else o
    if (o or "").strip() == ORG:
        mine[sid] = {"rec": r["id"], "basin": (f.get("Basin") or [None])[0]}
if not mine:
    sys.exit(f"STOPPING: no stations found for {ORG}. Nothing written.")

at = collections.defaultdict(list)
for r in fetch("LEVSN Samples", filterByFormula=f"{{Sample Run Year}}={YEAR}"):
    f = r["fields"]
    L = f.get("station_id") or []
    sid = rec2sid.get(L[0]) if L else None
    if sid in mine:
        at[(sid, (f.get("collection_date") or "")[:10])].append(r)

rows = [r for r in csv.DictReader(SRC.open()) if (r.get("Station_ID") or "").strip()]
DELIM = next(k for k in rows[0] if k.strip().lower().startswith("delim"))
VALUE = next(k for k in rows[0] if "Chloride" in k)

updates, creates, already, flags, skipped = [], [], [], [], []
nondetect, seen = 0, set()

for r in rows:
    sid = r["Station_ID"].strip()
    raw = r["Date Collected"].strip()
    date = datetime.datetime.strptime(raw.split(" ")[0], "%m/%d/%Y").date().isoformat()
    if sid not in mine:
        sys.exit(f"STOPPING: {sid} is not an {ORG} station in Airtable. Nothing written.")
    if (sid, date) in seen:
        sys.exit(f"STOPPING: {sid} {date} appears twice in the spreadsheet. Nothing written.")
    seen.add((sid, date))

    cl = num(r.get(VALUE))
    if cl is None:
        continue
    if not (PLAUSIBLE[0] <= cl <= PLAUSIBLE[1]):
        sys.exit(f"STOPPING: {sid} {date} chloride {cl} is outside "
                 f"{PLAUSIBLE[0]}-{PLAUSIBLE[1]} mg/L. Nothing written.")

    d = (r.get(DELIM) or "").strip()
    if d == "<":
        # Below the strip's range. Stored at the reporting limit; see the
        # note at the top of this file.
        nondetect += 1
        if abs(cl - REPORTING_LIMIT) > 0.011:
            sys.exit(f"STOPPING: {sid} {date} is marked '<' but carries {cl}, not the "
                     f"{REPORTING_LIMIT} mg/L reporting limit. Nothing written.")
    elif d not in ("", ">"):
        sys.exit(f"STOPPING: {sid} {date} has an unrecognised delimiter {d!r}. Nothing written.")
    elif d == ">":
        # Above the strip's range: the true value is higher than what is
        # written, so storing the number would understate it.
        sys.exit(f"STOPPING: {sid} {date} is marked '>' ({cl} mg/L). A value above the "
                 f"strip's range cannot be stored as a plain number. Nothing written.")

    pool = at.get((sid, date), [])
    if len(pool) > 1:
        sys.exit(f"STOPPING: {sid} {date} matches {len(pool)} Airtable rows. Nothing written.")

    if not pool:
        # A visit with no instrument readings in Airtable - every PC_1 visit
        # of 2026 - where a chloride strip was still read.
        fields = {"station_id": [mine[sid]["rec"]], "Sample Run Year": YEAR,
                  "collection_date": date, "Chloride": round(cl, 2)}
        if mine[sid]["basin"]:
            fields["Basin-Sample"] = [mine[sid]["basin"]]
        creates.append({"_sid": sid, "_date": date, "fields": fields})
        continue

    rec = pool[0]
    # Chloride above about 0.30 x conductivity is more chloride than the
    # measured conductivity can physically carry, even as pure NaCl.
    cond = rec["fields"].get("Conductivity")
    if cond and cl / cond > 0.30:
        flags.append((sid, date, f"chloride {cl} mg/L against conductivity {cond} uS/cm "
                                 f"(ratio {cl / cond:.2f}; above ~0.30 is not physically possible)"))

    have = rec["fields"].get("Chloride")
    if have is not None:
        if abs(have - cl) <= 0.011:
            already.append((sid, date))
        else:
            skipped.append((sid, date, have, cl))
        continue
    updates.append({"id": rec["id"], "fields": {"Chloride": round(cl, 2)}})

missing = sorted(k for k in at if k not in seen)

print()
print("=" * 72)
print(f"SPREADSHEET ROWS          : {len(rows)}")
print(f"  of which non-detect '<' : {nondetect}   (stored at {REPORTING_LIMIT:g} mg/L)")
print(f"CHLORIDE VALUES TO WRITE  : {len(updates)}")
print(f"ROWS TO CREATE            : {len(creates)}   (visit has no Airtable row at all)")
for c in creates:
    print(f"   {c['_sid']:16} {c['_date']}  chloride={c['fields']['Chloride']}")
print(f"ALREADY CORRECT, SKIPPED  : {len(already)}")
print(f"DIFFERENT VALUE IN AIRTABLE, LEFT ALONE : {len(skipped)}")
for sid, date, have, cl in skipped:
    print(f"   {sid:16} {date}  Airtable {have}  spreadsheet {cl}")
print(f"READINGS FLAGGED FOR ERIE SWCD : {len(flags)}")
for sid, date, msg in flags:
    print(f"   {sid:16} {date}  {msg}")
print(f"AIRTABLE VISITS WITH NO CHLORIDE IN THE SPREADSHEET : {len(missing)}")
for sid, date in missing:
    print(f"   {sid:16} {date}")

if "--write" not in sys.argv:
    print("\nDRY RUN - nothing written. Re-run with --write to apply.")
    sys.exit()

print("\nWriting...")
u = f"https://api.airtable.com/v0/{BASE}/{urllib.parse.quote('LEVSN Samples')}"
for i in range(0, len(updates), 10):
    b = updates[i:i + 10]
    body = json.dumps({"records": b}).encode()
    json.load(urllib.request.urlopen(urllib.request.Request(u, data=body, headers=H, method="PATCH")))
    print(f"  chloride {i + len(b)}/{len(updates)}")
for i in range(0, len(creates), 10):
    b = creates[i:i + 10]
    body = json.dumps({"records": [{"fields": c["fields"]} for c in b]}).encode()
    json.load(urllib.request.urlopen(urllib.request.Request(u, data=body, headers=H, method="POST")))
    print(f"  created {i + len(b)}/{len(creates)}")
print(f"\nDone. Set Chloride on {len(updates)}, created {len(creates)}.")
