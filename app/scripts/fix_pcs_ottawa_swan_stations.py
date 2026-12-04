"""Put PCS's CWAT-25 to CWAT-28 in the right basins, and fix the stale names
that put them in the wrong ones.

Background. Kat Kieffer spotted CWAT-25, 26 and 27 showing as Maumee River in
the widget while writing PCS's LEBAF section. Kaylah Kislan confirmed on
3 Dec 2026 that 25, 26 and 27 belong to Ottawa River and CWAT-28 to Swan
Creek.

The cause is older than the basins. Airtable was carrying an earlier PCS
roster in which those IDs were different sites - CWAT-25 "S.R. 295" and
CWAT-26 "Waterville Swanton Rd", both genuinely near the Maumee. PCS have
since reused the IDs for Ottawa River sites. Water Reporter's export and
PCS's own 2026 station report agree with each other on every name; only
Airtable is out of date, and the basin simply followed the stale name.

  ID        Airtable held                   Water Reporter / station report
  CWAT-14   Oak Openings: Scout Trail       Highland Park
  CWAT-25   S.R. 295                        Schreiber Ditch at Erie St.
  CWAT-26   Waterville Swanton Rd           Bonniebrook Rd.
  CWAT-27   Blystone Ditch at Monclova Rd.  Central Ave.
  CWAT-28   Central Ave.                    Blystone Ditch at Monclova Rd.

CWAT-27's coordinate (41.677, -83.660) sits beside Wildwood on the Ottawa
River just off Central Avenue, several miles from Monclova Rd, which settles
which of the two names belongs to it.

Basins live in two places and both have to move: the station's own Basin
link, and each reading's Basin-Sample link, which is what the per-basin
rollups are keyed on. Setting only the station leaves the basin figures at
zero.

CWAT-28 gets its basin and name but no readings - it has never been uploaded
to Water Reporter, which is why it shows nowhere.

Dry run by default; pass --write to apply.
"""
import collections, json, re, sys, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path("/Users/robertdawes/Desktop/Lake Erie Volunteer Science Network")
BASE = "appVBC2SUwFcom2p5"
NAME = "Station Name (from station_id)"
SIZE = "StreamSize (from station_id) 2"
ORGF = "Organization (from station_id)"
ORG = "Partners for Clean Streams"

# From PCS's 2026 LEBAF station report, which Water Reporter's export agrees
# with. Kaylah's 3 Dec note is the authority for the basin of each ID; the
# report's own "water body" column says Ten Mile Creek for CWAT-26, which is
# the same stream as the Ottawa River under its upstream name. Raised with
# PCS rather than decided here.
TARGET = {
    "CWAT-14": {"name": "Highland Park",                  "basin": None,           "size": "Streams"},
    "CWAT-25": {"name": "Schreiber Ditch at Erie St.",    "basin": "Ottawa River", "size": "Headwaters"},
    "CWAT-26": {"name": "Bonniebrook Rd.",                "basin": "Ottawa River", "size": "Streams"},
    "CWAT-27": {"name": "Central Ave.",                   "basin": "Ottawa River", "size": "Streams"},
    "CWAT-28": {"name": "Blystone Ditch at Monclova Rd.", "basin": "Swan Creek",   "size": "Headwaters"},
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


def write(table, records, method="PATCH"):
    u = f"https://api.airtable.com/v0/{BASE}/{urllib.parse.quote(table)}"
    for i in range(0, len(records), 10):
        b = records[i:i + 10]
        body = json.dumps({"records": b, "typecast": True}).encode()
        json.load(urllib.request.urlopen(
            urllib.request.Request(u, data=body, headers=H, method=method)))
        print(f"  {table}: {i + len(b)}/{len(records)}")


print("Loading Airtable...")
basin_rec, basin_name = {}, {}
for r in fetch("Basins"):
    n = (r["fields"].get("Basin Name") or "").strip()
    if n:
        basin_rec[n] = r["id"]
        basin_name[r["id"]] = n
for want in {v["basin"] for v in TARGET.values() if v["basin"]}:
    if want not in basin_rec:
        sys.exit(f"STOPPING: no '{want}' record in the Basins table. Nothing written.")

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

st_updates, notes = [], []
for sid, want in TARGET.items():
    f = station[sid]["fields"]
    fields = {}
    if (f.get(NAME) or "").strip() != want["name"]:
        notes.append(f"{sid:9} name       {(f.get(NAME) or '')!r} -> {want['name']!r}")
        fields[NAME] = want["name"]
    if want["size"] and (f.get(SIZE) or "").strip() != want["size"]:
        notes.append(f"{sid:9} streamsize {(f.get(SIZE) or '(blank)')!r} -> {want['size']!r}")
        fields[SIZE] = want["size"]
    if want["basin"]:
        have = [basin_name.get(b, b) for b in (f.get("Basin") or [])]
        if have != [want["basin"]]:
            notes.append(f"{sid:9} basin      {have or '(none)'} -> {want['basin']!r}")
            fields["Basin"] = [basin_rec[want["basin"]]]
    if fields:
        st_updates.append({"id": station[sid]["id"], "fields": fields})

sa_updates = collections.Counter()
seen = collections.Counter()
rows = []
for r in fetch("LEVSN Samples"):
    f = r["fields"]
    L = f.get("station_id") or []
    sid = rec2sid.get(L[0]) if L else None
    want = TARGET.get(sid, {}).get("basin") if sid else None
    if not want:
        continue
    seen[sid] += 1
    have = [basin_name.get(b, b) for b in (f.get("Basin-Sample") or [])]
    if have != [want]:
        sa_updates[(sid, tuple(have) or ("(none)",), want)] += 1
        rows.append({"id": r["id"], "fields": {"Basin-Sample": [basin_rec[want]]}})

print()
print("=" * 72)
print(f"STATION RECORDS TO CHANGE : {len(st_updates)}")
for n in notes:
    print("   " + n)
print(f"\nREADINGS TO RE-POINT      : {len(rows)}")
for (sid, have, want), n in sorted(sa_updates.items()):
    print(f"   {sid:9} {n:4} readings  {'/'.join(have)} -> {want}")

for sid in sorted(TARGET):
    if TARGET[sid]["basin"] and not seen[sid]:
        print(f"   note: {sid} has no readings at all - it has never been "
              f"uploaded to Water Reporter, so it appears nowhere.")

if "--write" not in sys.argv:
    print("\nDRY RUN - nothing written. Re-run with --write to apply.")
    sys.exit()

print("\nWriting...")
if st_updates:
    write("Stations", st_updates)
if rows:
    write("LEVSN Samples", rows)
print(f"\nDone. {len(st_updates)} stations, {len(rows)} readings.")
