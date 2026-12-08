"""Give Water Rangers' two misfiled Ontario sites their own basins.

Background. Gabrielle Parent-Doliner reported on 7 Dec 2026 that Beaver Dam
Drain was grouped under Grand River and Kraft Drain under Welland Canal,
neither of which they are on. She is right, and the problem is confined to
those two: checking all twelve Water Rangers sites against their coordinates,

  - the eight "-GR" sites sit in a clean downstream line along the Grand,
    from Paris (75 km above the mouth) to Port Maitland (at it);
  - WC - PC is at the Lake Erie entrance to the Welland Canal;
  - PB-PA is Poverty Bay off Point Abino, open Lake Erie;
  - BDD-LB is 30 km from the Grand River mouth, and
  - KD-FT is 24 km from the Welland Canal.

Both are small drains running straight into Lake Erie's north shore, so under
the LEBAF convention - which treats a small direct tributary the same as a
large river - each takes its own basin, as Swan Creek and Mills Creek do.
Water Rangers' own station report gives "Kraft Drain" as the water body for
KD-FT, and the station name gives Beaver Dam Drain for BDD-LB.

This is separate from what Gabi sees inside Water Reporter, which auto-assigns
a US HUC-12 ("Lacarpe Creek-Frontal Lake Erie", in Michigan) to Canadian
coordinates. We never read that field; our basins come from Airtable.

Basins live in two places and both have to move: the station's Basin link and
each reading's Basin-Sample link, which the per-basin rollups are keyed on.

Dry run by default; pass --write to apply.
"""
import json, re, sys, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path("/Users/robertdawes/Desktop/Lake Erie Volunteer Science Network")
BASE = "appVBC2SUwFcom2p5"
ORGF = "Organization (from station_id)"
ORG = "Water Rangers"

# station_id -> (basin it should be in, basin it is in now)
TARGET = {
    "BDD-LB": ("Beaver Dam Drain", "Grand River"),
    "KD-FT": ("Kraft Drain", "Welland Canal"),
}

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


def send(table, records, method="PATCH"):
    u = f"https://api.airtable.com/v0/{BASE}/{urllib.parse.quote(table)}"
    out = []
    for i in range(0, len(records), 10):
        b = records[i:i + 10]
        body = json.dumps({"records": b, "typecast": True}).encode()
        r = json.load(urllib.request.urlopen(
            urllib.request.Request(u, data=body, headers=H, method=method)))
        out += r["records"]
        print(f"  {table}: {i + len(b)}/{len(records)}")
    return out


print("Loading Airtable...")
basin_rec, basin_name = {}, {}
for r in fetch("Basins"):
    n = (r["fields"].get("Basin Name") or "").strip()
    if n:
        basin_rec[n] = r["id"]
        basin_name[r["id"]] = n

rec2sid, station = {}, {}
for r in fetch("Stations"):
    f = r["fields"]
    sid = (f.get("station_id") or "").strip()
    rec2sid[r["id"]] = sid
    if sid in TARGET:
        o = f.get(ORGF)
        o = o[0] if isinstance(o, list) and o else o
        if (o or "").strip() != ORG:
            sys.exit(f"STOPPING: {sid} belongs to {o!r}, not {ORG}. Nothing written.")
        station[sid] = r
missing = [s for s in TARGET if s not in station]
if missing:
    sys.exit(f"STOPPING: station(s) {missing} not in Airtable. Nothing written.")

# Refuse to move a station that is not where we think it is - the report we
# are acting on describes today's state, not some other day's.
for sid, (want, expect) in TARGET.items():
    have = [basin_name.get(b, b) for b in (station[sid]["fields"].get("Basin") or [])]
    if have not in ([expect], [want]):
        sys.exit(f"STOPPING: {sid} is in {have or '(none)'}, not {expect!r} as reported "
                 f"nor {want!r} as intended. Nothing written.")

to_create = sorted({w for w, _ in TARGET.values()} - set(basin_rec))
rows, counts = [], {}
samples = fetch("LEVSN Samples")
for sid, (want, _) in TARGET.items():
    counts[sid] = 0
for r in samples:
    f = r["fields"]
    L = f.get("station_id") or []
    sid = rec2sid.get(L[0]) if L else None
    if sid not in TARGET:
        continue
    counts[sid] += 1
    want = TARGET[sid][0]
    have = [basin_name.get(b, b) for b in (f.get("Basin-Sample") or [])]
    if have != [want]:
        rows.append({"_sid": sid, "_have": have, "id": r["id"]})

print()
print("=" * 72)
print(f"BASINS TO CREATE : {len(to_create)}  {to_create}")
print(f"\nSTATIONS TO MOVE :")
for sid, (want, _) in sorted(TARGET.items()):
    have = [basin_name.get(b, b) for b in (station[sid]["fields"].get("Basin") or [])]
    n = sum(1 for r in rows if r["_sid"] == sid)
    mark = "" if have != [want] else "   (already there)"
    print(f"   {sid:8} {', '.join(have) or '(none)':16} -> {want:18} "
          f"{counts[sid]:3} readings, {n} to re-point{mark}")

if "--write" not in sys.argv:
    print("\nDRY RUN - nothing written. Re-run with --write to apply.")
    sys.exit()

print("\nWriting...")
if to_create:
    made = send("Basins", [{"fields": {"Basin Name": n}} for n in to_create], method="POST")
    for r in made:
        basin_rec[(r["fields"].get("Basin Name") or "").strip()] = r["id"]

st_updates = []
for sid, (want, _) in TARGET.items():
    have = [basin_name.get(b, b) for b in (station[sid]["fields"].get("Basin") or [])]
    if have != [want]:
        st_updates.append({"id": station[sid]["id"], "fields": {"Basin": [basin_rec[want]]}})
if st_updates:
    send("Stations", st_updates)
if rows:
    send("LEVSN Samples",
         [{"id": r["id"], "fields": {"Basin-Sample": [basin_rec[TARGET[r["_sid"]][0]]]}} for r in rows])
print(f"\nDone. {len(to_create)} basins, {len(st_updates)} stations, {len(rows)} readings.")
