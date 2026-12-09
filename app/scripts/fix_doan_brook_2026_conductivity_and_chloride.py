"""Correct two Doan Brook conductivity readings and load the 2026 chloride.

Alex Kirchner wrote on 9 Dec 2026 with two problems in Doan Brook Watershed
Partnership's 2026 season, and attached the partnership's own spreadsheet.

1. Two conductivity values went in with the decimal point a hundredfold out:

       R1 "Rock 1"  15 Aug 2026   7.83 stored, 783 correct
       G3 "Gorge 3" 27 Aug 2026   6.15 stored, 615 correct

   Both stored values are impossible - distilled water sits near 1 uS/cm -
   and both fall below the 412 uS/cm biological condition benchmark, so each
   one is currently suppressing an exceedance. Neither reaches the 1,500
   uS/cm water quality standard either before or after, so what the fix
   restores is two Conductivity Biocondition exceedances, not two
   Conductivity ones. Conductivity and ConductivityBiocondition are both
   stored fields and both have to be set; TDS, Salinity and every _Ex flag
   are formulas and recompute themselves.

2. His Water Reporter upload was formatted such that the chloride column was
   dropped, so none of the 20 chloride readings reached us - the same thing
   that happened to HRWC in November. The values are taken straight from the
   spreadsheet here rather than waiting on a re-upload.

Nothing else differs. Every one of the 103 rows in the spreadsheet matches an
Airtable row one-for-one, and dissolved oxygen, pH and water temperature
agree on all of them, which is why a full re-upload is not needed.

The script refuses to write unless Airtable holds exactly the values Alex
reported, and it checks every chloride reading against the same-day
conductivity for physical plausibility.

Dry run by default; pass --write to apply.
"""
import csv, json, re, sys, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path("/Users/robertdawes/Desktop/Lake Erie Volunteer Science Network")
SRC = ROOT / "2026 Data" / "DoanBrook-2026-12-09.csv"
BASE = "appVBC2SUwFcom2p5"
YEAR = 2026
ORG = "Doan Brook Watershed Partnership"
ORGF = "Organization (from station_id)"

# station_id, date -> (value Airtable holds now, value it should hold)
CONDUCTIVITY = {
    ("R1", "2026-08-15"): (7.83, 783.0),
    ("G3", "2026-08-27"): (6.15, 615.0),
}
CONDUCTIVITY_FIELDS = ("Conductivity", "ConductivityBiocondition")
BIOCONDITION = 412          # uS/cm, the benchmark the partners report against
STANDARD = 1500             # uS/cm, the water quality standard
PLAUSIBLE_CL = (0, 5000)
RATIO_CEILING = 0.30        # Cl / conductivity, even as pure NaCl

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
rec2sid, mine = {}, set()
for r in fetch("Stations"):
    f = r["fields"]
    sid = (f.get("station_id") or "").strip()
    rec2sid[r["id"]] = sid
    o = f.get(ORGF)
    o = o[0] if isinstance(o, list) and o else o
    if (o or "").strip() == ORG:
        mine.add(sid)
if not mine:
    sys.exit(f"STOPPING: no stations found for {ORG}. Nothing written.")

at = {}
for r in fetch("LEVSN Samples", filterByFormula=f"{{Sample Run Year}}={YEAR}"):
    f = r["fields"]
    L = f.get("station_id") or []
    sid = rec2sid.get(L[0]) if L else None
    if sid not in mine:
        continue
    k = (sid, (f.get("collection_date") or "")[:10])
    if k in at:
        sys.exit(f"STOPPING: {k[0]} {k[1]} has more than one Airtable row. Nothing written.")
    at[k] = r

# ---------------------------------------------------------------- conductivity
cond_updates = []
for k, (reported, correct) in CONDUCTIVITY.items():
    rec = at.get(k)
    if rec is None:
        sys.exit(f"STOPPING: no {YEAR} row for {k[0]} on {k[1]}. Nothing written.")
    for field in CONDUCTIVITY_FIELDS:
        have = rec["fields"].get(field)
        if have is None or abs(have - reported) > 0.011:
            sys.exit(f"STOPPING: {k[0]} {k[1]} {field} is {have} in Airtable, not the "
                     f"{reported} Alex reported. Nothing written.")
    if correct < BIOCONDITION:
        sys.exit(f"STOPPING: the corrected value {correct} for {k[0]} {k[1]} is still below "
                 f"the {BIOCONDITION} uS/cm benchmark, so it cannot be the exceedance "
                 f"Alex describes. Nothing written.")
    cond_updates.append({"id": rec["id"],
                         "fields": {f: correct for f in CONDUCTIVITY_FIELDS},
                         "_k": k, "_from": reported, "_to": correct})

# -------------------------------------------------------------------- chloride
rows = [r for r in csv.DictReader(SRC.open()) if r["station_id"].strip()]
cl_updates, already, skipped, flags, seen = [], [], [], [], set()
agree_checked = 0
for r in rows:
    sid, date = r["station_id"].strip(), r["collection_date"].strip()
    if (sid, date) in seen:
        sys.exit(f"STOPPING: {sid} {date} appears twice in the spreadsheet. Nothing written.")
    seen.add((sid, date))
    rec = at.get((sid, date))
    if rec is None:
        sys.exit(f"STOPPING: {sid} {date} is in the spreadsheet but not in Airtable. "
                 f"Nothing written.")

    # Everything the spreadsheet and Airtable share must agree, or this is not
    # the same visit. Conductivity is exempt only for the two rows being fixed.
    for c, t in (("domgl", "Dissolved Oxygen"), ("ph", "pH"),
                 ("tempc", "Water Temperature"), ("spcuscm", "Conductivity")):
        v, a = num(r[c]), rec["fields"].get(t)
        if t == "Conductivity" and (sid, date) in CONDUCTIVITY:
            continue
        if v is not None and a is not None and abs(a - v) > 0.011:
            sys.exit(f"STOPPING: {sid} {date} {t} is {a} in Airtable but {v} in the "
                     f"spreadsheet. Nothing written.")
        agree_checked += 1

    cl = num(r["chloridemgl"])
    if cl is None:
        continue
    if not (PLAUSIBLE_CL[0] <= cl <= PLAUSIBLE_CL[1]):
        sys.exit(f"STOPPING: {sid} {date} chloride {cl} is outside "
                 f"{PLAUSIBLE_CL[0]}-{PLAUSIBLE_CL[1]} mg/L. Nothing written.")

    # Check against the conductivity as it will stand after the fix above.
    cond = CONDUCTIVITY.get((sid, date), (None, None))[1] or num(r["spcuscm"])
    if cond and cl / cond > RATIO_CEILING:
        flags.append((date, sid, cl, cond, cl / cond))

    have = rec["fields"].get("Chloride")
    if have is not None:
        (already if abs(have - cl) <= 0.011 else skipped).append((sid, date, have, cl))
        continue
    cl_updates.append({"id": rec["id"], "fields": {"Chloride": round(cl, 2)}})

print()
print("=" * 74)
print(f"SPREADSHEET ROWS CHECKED AGAINST AIRTABLE : {len(rows)}  "
      f"({agree_checked} field comparisons, all agreeing)")
print()
print(f"CONDUCTIVITY CORRECTIONS : {len(cond_updates)}")
for u in cond_updates:
    sid, date = u["_k"]
    a, b = u["_from"], u["_to"]
    print(f"   {sid:4} {date}   {a:>7} -> {b:<8} "
          f"biocondition {'YES' if a >= BIOCONDITION else 'no'} -> "
          f"{'YES' if b >= BIOCONDITION else 'no'}   "
          f"standard {'YES' if b >= STANDARD else 'no'}")
print()
print(f"CHLORIDE VALUES TO WRITE : {len(cl_updates)}")
print(f"ALREADY CORRECT, SKIPPED : {len(already)}")
print(f"DIFFERENT VALUE IN AIRTABLE, LEFT ALONE : {len(skipped)}")
for sid, date, have, cl in skipped:
    print(f"   {sid:4} {date}  Airtable {have}  spreadsheet {cl}")
print()
print(f"READINGS FLAGGED FOR DOAN BROOK : {len(flags)}")
for date, sid, cl, cond, ratio in flags:
    print(f"   {sid:4} {date}  chloride {cl:.0f} mg/L against conductivity {cond:.1f} uS/cm "
          f"(ratio {ratio:.2f}; above ~{RATIO_CEILING} is not physically possible)")

if "--write" not in sys.argv:
    print("\nDRY RUN - nothing written. Re-run with --write to apply.")
    sys.exit()

print("\nWriting...")
u = f"https://api.airtable.com/v0/{BASE}/{urllib.parse.quote('LEVSN Samples')}"
batch = [{"id": x["id"], "fields": x["fields"]} for x in cond_updates] + cl_updates
for i in range(0, len(batch), 10):
    b = batch[i:i + 10]
    body = json.dumps({"records": b}).encode()
    json.load(urllib.request.urlopen(urllib.request.Request(u, data=body, headers=H, method="PATCH")))
    print(f"  {i + len(b)}/{len(batch)}")
print(f"\nDone. Corrected {len(cond_updates)} conductivity readings, "
      f"set Chloride on {len(cl_updates)}.")
