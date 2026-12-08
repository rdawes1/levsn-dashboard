"""Withdraw three impossible 2026 conductivity readings for PCS.

Kaylah Kislan reported them on 9 Dec 2026, believing they were mistyped into
the spreadsheet before upload:

  CWAT-9   24 Oct 2026    5.39 uS/cm   (its season otherwise runs 507-617)
  CWAT-11  24 Jul 2026   12.4  uS/cm   (season 365-632)
  CWAT-20  14 Jul 2026    9.4  uS/cm   (season 547-824)

All three are physically impossible for a Lake Erie tributary - distilled
water is about 1 uS/cm and rainwater 5-30 - and each sits roughly two orders
of magnitude below every other reading at its own site. CWAT-9's 5.39 against
a season average near 539 looks like a misplaced decimal point.

The conductivity is cleared rather than the visit deleted, so the dissolved
oxygen, pH and temperature recorded the same day are kept. Clearing it is how
an unrecorded parameter already behaves in this base - CWAT-9 alone has three
other 2026 visits with no conductivity. TDS, Salinity, the exceedance flags
and every sample count are Airtable formulas and follow on their own;
ConductivityBiocondition is a stored copy and has to be cleared here too.

If PCS recover the real figures from their spreadsheet these rows can simply
be filled back in.

Dry run by default; pass --write to apply.
"""
import collections, json, re, statistics, sys, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path("/Users/robertdawes/Desktop/Lake Erie Volunteer Science Network")
BASE = "appVBC2SUwFcom2p5"
ORGF = "Organization (from station_id)"
ORG = "Partners for Clean Streams"
YEAR = 2026
FIELDS = ("Conductivity", "ConductivityBiocondition")

# station_id -> (date, the impossible value we expect to find there)
TARGET = {
    "CWAT-9": ("2026-10-24", 5.39),
    "CWAT-11": ("2026-07-24", 12.4),
    "CWAT-20": ("2026-07-14", 9.4),
}
# No natural fresh water in this watershed is anywhere near this low.
IMPOSSIBLE_BELOW = 50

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


print("Loading Airtable...")
basins = {r["id"]: (r["fields"].get("Basin Name") or "").strip() for r in fetch("Basins")}
rec2sid = {}
for r in fetch("Stations"):
    f = r["fields"]
    sid = (f.get("station_id") or "").strip()
    o = f.get(ORGF)
    o = o[0] if isinstance(o, list) and o else o
    rec2sid[r["id"]] = (sid, (o or "").strip())

samples = fetch("LEVSN Samples")
hits, by_basin = {}, collections.defaultdict(list)
for r in samples:
    f = r["fields"]
    L = f.get("station_id") or []
    sid, org = rec2sid.get(L[0], ("", "")) if L else ("", "")
    if org != ORG or f.get("Sample Run Year") != YEAR:
        continue
    date = (f.get("collection_date") or "")[:10]
    c = f.get("Conductivity")
    b = [basins.get(x, x) for x in (f.get("Basin-Sample") or [])]
    if c is not None:
        by_basin[b[0] if b else "(none)"].append((sid, date, c))
    if sid in TARGET and date == TARGET[sid][0]:
        hits.setdefault(sid, []).append(r)

updates = []
for sid, (date, expect) in TARGET.items():
    pool = hits.get(sid, [])
    if len(pool) != 1:
        sys.exit(f"STOPPING: {sid} {date} matches {len(pool)} readings, expected 1. "
                 f"Nothing written.")
    f = pool[0]["fields"]
    have = f.get("Conductivity")
    if have is None:
        print(f"   {sid} {date} conductivity is already clear - nothing to do.")
        continue
    if abs(have - expect) > 0.011:
        sys.exit(f"STOPPING: {sid} {date} conductivity is {have}, not {expect} as "
                 f"reported. Nothing written.")
    if have >= IMPOSSIBLE_BELOW:
        sys.exit(f"STOPPING: {sid} {date} conductivity {have} is not implausible. "
                 f"Nothing written.")
    updates.append({"id": pool[0]["id"], "fields": {k: None for k in FIELDS}})

print()
print("=" * 72)
print(f"READINGS TO CLEAR : {len(updates)}\n")


def summarise(label, drop):
    print(f"   {label}")
    for b in sorted(by_basin):
        vals = [c for sid, d, c in by_basin[b] if (sid, d) not in drop]
        if not vals:
            continue
        print(f"      {b:16} n={len(vals):4}  mean={statistics.mean(vals):7.1f}  "
              f"min={min(vals):7.1f}")


dropped = {(sid, d) for sid, (d, _) in TARGET.items()}
print("   2026 conductivity by basin, Partners for Clean Streams\n")
summarise("as it stands:", set())
print()
summarise("with the three cleared:", dropped)

if "--write" not in sys.argv:
    print("\nDRY RUN - nothing written. Re-run with --write to apply.")
    sys.exit()

print("\nWriting...")
u = f"https://api.airtable.com/v0/{BASE}/{urllib.parse.quote('LEVSN Samples')}"
for i in range(0, len(updates), 10):
    b = updates[i:i + 10]
    body = json.dumps({"records": b}).encode()
    json.load(urllib.request.urlopen(
        urllib.request.Request(u, data=body, headers=H, method="PATCH")))
    print(f"  cleared {i + len(b)}/{len(updates)}")
print(f"\nDone. Cleared {len(updates)}.")
