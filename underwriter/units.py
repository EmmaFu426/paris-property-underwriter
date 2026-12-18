"""What is known about the flats inside one building: past sales at the same
address (DVF) and energy certificates registered there (ADEME). Used to
pre-fill the flat's size, rooms, rating and the building's construction year.
"""
from __future__ import annotations

import re
import unicodedata

import pandas as pd

# DVF writes street types abbreviated (FANTOIR); the address base writes them in full
STREET_TYPES = {"BOULEVARD": "BD", "AVENUE": "AV", "PLACE": "PL", "PASSAGE": "PAS", "IMPASSE": "IMP",
                "ALLEE": "ALL", "SQUARE": "SQ", "COURS": "CRS", "CHEMIN": "CHE", "VILLA": "VLA",
                "ROUTE": "RTE", "FAUBOURG": "FG", "CHAUSSEE": "CHS", "SENTIER": "SEN", "HAMEAU": "HAM",
                "SAINT": "ST", "SAINTE": "STE"}


def norm_street(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"[^A-Z0-9]+", " ", s).strip()
    return " ".join(STREET_TYPES.get(w, w) for w in s.split())


def rooms_from_area(m2: float) -> int:
    """Rough rooms estimate when only the surface is known (Paris flats)."""
    return 1 if m2 <= 30 else 2 if m2 <= 50 else 3 if m2 <= 75 else 4


def dvf_flats_at(sales: pd.DataFrame, housenumber: str, street: str, citycode: str) -> pd.DataFrame:
    """Single-flat sales recorded at this exact street number, newest first."""
    if sales is None or sales.empty or "num" not in sales or not housenumber:
        return pd.DataFrame()
    num = pd.to_numeric(re.sub(r"\D.*$", "", str(housenumber)) or None, errors="coerce")
    if pd.isna(num):
        return pd.DataFrame()
    key = norm_street(street)
    m = sales[(pd.to_numeric(sales["num"], errors="coerce") == num) & (sales["n_apts"] == 1)]
    if "code_commune" in m and citycode:
        m = m[m["code_commune"].astype(str) == str(citycode)]
    m = m[m["street"].map(norm_street) == key].copy()
    # flag prices far from the local market: family sales, life annuities (viager), part shares…
    local = sales[(sales["n_apts"] == 1) & (sales["code_commune"].astype(str) == str(citycode))]["eur_m2"]
    med = local.median() if len(local) else None
    m["unusual"] = (~m["eur_m2"].between(0.5 * med, 1.8 * med)) if med else False
    cols = ["date", "apt_area", "rooms", "price", "eur_m2", "unusual"]
    return m.sort_values("date", ascending=False)[cols].reset_index(drop=True)


def year_built(records: pd.DataFrame) -> int | None:
    """Construction year from the energy certificates at this address (median)."""
    if records is None or records.empty or "year_built" not in records:
        return None
    years = []
    for v in records["year_built"].dropna():
        found = re.findall(r"(1[6-9]\d\d|20\d\d)", str(v))
        if not found:
            continue
        y = int(found[0])
        years.append(y - 1 if "avant" in str(v).lower() else y)
    return int(pd.Series(years).median()) if years else None


def dpe_flats(records: pd.DataFrame) -> pd.DataFrame:
    """One row per certified flat: surface, rating, date, floor if known."""
    if records is None or records.empty or "surface" not in records:
        return pd.DataFrame()
    r = records.copy()
    r["surface"] = pd.to_numeric(r["surface"], errors="coerce")
    r = r.dropna(subset=["surface"])
    keep = [c for c in ("surface", "label", "date", "floor") if c in r]
    return r[keep].sort_values("surface").reset_index(drop=True)


def unit_mix_from_dpe(records: pd.DataFrame, min_flats: int = 3) -> pd.DataFrame | None:
    """Estimated unit mix of the building from its certified flats."""
    f = dpe_flats(records)
    if len(f) < min_flats:
        return None
    f["rooms"] = f["surface"].map(rooms_from_area)
    g = f.groupby("rooms")["surface"]
    return pd.DataFrame({"rooms": g.size().index, "count": g.size().values,
                         "avg_m2": g.mean().round().values})


def flat_options(dvf_flats: pd.DataFrame, dpe_f: pd.DataFrame) -> list[dict]:
    """Choices shown to the user: each known flat with where it comes from."""
    opts = []
    for r in dvf_flats.itertuples():
        rooms = int(r.rooms) if pd.notna(r.rooms) and r.rooms > 0 else rooms_from_area(r.apt_area)
        opts.append({"m2": float(r.apt_area), "rooms": rooms, "dpe": None,
                     "label": f"{r.apt_area:.0f} m² · {rooms} room{'s' if rooms > 1 else ''} · sold {r.date:%b %Y} for €{r.price:,.0f} "
                              f"(€{r.eur_m2:,.0f}/m²{' — unusual price, likely not a market sale' if r.unusual else ''}) — DVF"})
    for r in dpe_f.itertuples():
        floor = getattr(r, "floor", None)
        fl = f" · floor {int(floor)}" if floor is not None and pd.notna(floor) and str(floor).isdigit() else ""
        when = f" · certified {r.date:%b %Y}" if hasattr(r, "date") and pd.notna(r.date) else ""
        opts.append({"m2": float(r.surface), "rooms": rooms_from_area(r.surface), "dpe": getattr(r, "label", None),
                     "label": f"{r.surface:.0f} m² · DPE {getattr(r, 'label', '?')}{fl}{when} "
                              f"(rooms estimated) — ADEME"})
    return opts
