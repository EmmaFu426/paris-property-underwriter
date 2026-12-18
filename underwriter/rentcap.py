"""Paris rent caps (encadrement des loyers) from Paris open data.

Dataset "logement-encadrement-des-loyers": one row per year × quartier ×
rooms (1–4, 4 = 4+) × construction era × furnished, with reference rent (ref),
cap (max = ref + 20 %) and floor (min = ref − 30 %), in €/m²/month.
"""
from __future__ import annotations

import unicodedata

import pandas as pd

from .http import SourceError, get_json

URL = ("https://opendata.paris.fr/api/explore/v2.1/catalog/datasets/"
       "logement-encadrement-des-loyers/records")


def _plain(s) -> str:
    return unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower().strip()


def lookup(lat: float, lon: float) -> pd.DataFrame:
    """All reference rents for the quartier containing the point, latest year only."""
    params = {"where": f"intersects(geo_shape, geom'POINT({lon} {lat})')",
              "select": "annee,nom_quartier,id_quartier,piece,epoque,meuble_txt,ref,max,min",
              "limit": 100, "order_by": "annee desc"}
    data = get_json(URL, params, max_age_days=30)
    return parse(data.get("results", []))


def parse(results: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(results)
    if df.empty:
        raise SourceError("No Paris rent-control zone found here (address outside Paris?).")
    df["annee"] = pd.to_numeric(df["annee"], errors="coerce")
    df = df[df["annee"] == df["annee"].max()].copy()
    df["piece"] = pd.to_numeric(df["piece"], errors="coerce").astype("Int64")
    df["furnished"] = ~df["meuble_txt"].map(_plain).str.startswith("non")
    df["era"] = df["epoque"].map(_plain)
    return df.reset_index(drop=True)


def cap_for(table: pd.DataFrame, rooms: int, era: str, furnished: bool = False) -> float | None:
    """Legal max rent €/m²/month for one flat type."""
    rooms = min(max(int(rooms), 1), 4)
    m = table[(table["piece"] == rooms) & (table["era"] == _plain(era)) & (table["furnished"] == furnished)]
    return float(m["max"].iloc[0]) if len(m) else None


def building_cap(table: pd.DataFrame, unit_mix: pd.DataFrame, era: str, furnished: bool = False) -> dict:
    """unit_mix: columns rooms, count, avg_m2. Returns total legal max rent and the
    area-weighted cap per m², plus the reference (median) rent for comparison."""
    total_max = total_ref = area = 0.0
    lines = []
    for _, u in unit_mix.iterrows():
        n, m2, rooms = float(u["count"]), float(u["avg_m2"]), int(u["rooms"])
        if n <= 0 or m2 <= 0:
            continue
        sel = table[(table["piece"] == min(max(rooms, 1), 4)) & (table["era"] == _plain(era))
                    & (table["furnished"] == furnished)]
        if sel.empty:
            continue
        cap, ref = float(sel["max"].iloc[0]), float(sel["ref"].iloc[0])
        total_max += cap * m2 * n
        total_ref += ref * m2 * n
        area += m2 * n
        lines.append({"rooms": rooms, "units": int(n), "avg_m2": m2, "ref_eur_m2": ref, "cap_eur_m2": cap,
                      "max_rent_per_unit": cap * m2})
    if area == 0:
        return {"cap_m2": None, "ref_m2": None, "lines": []}
    return {"cap_m2": total_max / area, "ref_m2": total_ref / area, "area": area,
            "max_monthly_rent": total_max, "lines": lines,
            "quartier": table["nom_quartier"].iloc[0], "year": int(table["annee"].iloc[0])}
