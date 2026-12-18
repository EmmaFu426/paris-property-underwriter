"""Check that each public data source answers and has the expected fields.

    python scripts/check_sources.py "10 rue Saint-Maur, Paris"

Run this first on a new machine, or when the app shows a source warning.
It prints what each API returned, so a changed field name is easy to spot.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from underwriter import bdnb, dpe, dvf, geocode, rentcap  # noqa: E402

query = sys.argv[1] if len(sys.argv) > 1 else "10 rue Saint-Maur, Paris"
ok = True


def step(name, fn):
    global ok
    print(f"\n== {name}")
    try:
        fn()
        print("   OK")
    except Exception as e:  # report every failure, keep going
        ok = False
        print(f"   FAILED: {type(e).__name__}: {e}")


addr = None


def geo():
    global addr
    addr = geocode.search(query)[0]
    print(f"   {addr.label} | lat {addr.lat:.5f} lon {addr.lon:.5f} | INSEE {addr.citycode} | BAN {addr.ban_id}")


def dpe_check():
    f = dpe.fields()
    print(f"   fields found: {f}")
    missing = [k for k in ("label", "date", "ban_id", "address") if k not in f]
    if missing:
        print(f"   missing logical fields: {missing} — edit WANTED patterns in underwriter/dpe.py")
    lk = dpe.lookup(addr.ban_id, addr.lat, addr.lon)
    print(f"   {len(lk.records)} certificates ({lk.match}); summary: {lk.summary()}")


def caps():
    t = rentcap.lookup(addr.lat, addr.lon)
    print(f"   quartier {t['nom_quartier'].iloc[0]}, year {int(t['annee'].iloc[0])}, {len(t)} rows")
    print(f"   eras: {sorted(t['era'].unique())}")
    print(f"   cap 2 rooms, before 1946, unfurnished: {rentcap.cap_for(t, 2, 'Avant 1946')} €/m²")


def sales():
    years = dvf.recent_years(2)
    rows = dvf.load_department(addr.department, years)
    print(f"   {len(rows):,} rows for département {addr.department}, years tried {years}")
    c = dvf.find_comps(dvf.to_sales(rows), addr.lat, addr.lon, 500)
    print(f"   comps within 500 m: {c.stats()} | whole-building sales within 2 km: {len(c.blocks)}")


def building():
    import json
    from underwriter.http import get_json
    raw = get_json(f"{bdnb.BASE}/batiment_groupe_complet/adresse", {"cle_interop_adr": f"eq.{addr.ban_id}", "limit": 2})
    print("   raw keys:", sorted(raw[0].keys())[:60] if isinstance(raw, list) and raw else raw)
    print(f"   summary: {bdnb.lookup(addr.ban_id)}")


step("Geocoding (IGN Géoplateforme)", geo)
if addr:
    step("Building data (BDNB)", building)
    step("Energy certificates (ADEME)", dpe_check)
    step("Rent caps (Ville de Paris)", caps)
    step("Sales (DVF géolocalisées) — downloads ~20–40 MB the first time", sales)
print("\nAll sources OK." if ok else "\nSome sources failed — see above.")
