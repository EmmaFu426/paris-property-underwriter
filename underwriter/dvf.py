"""Comparable sales from DVF géolocalisées (Etalab / DGFiP).

Files: https://files.data.gouv.fr/geo-dvf/latest/csv/{year}/departements/{dep}.csv.gz
One row per property unit ("local") in a sale; one sale (id_mutation) can span
several rows and repeats the total price on each, so rows are grouped by sale.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from .http import SourceError, get_file

DVF_URL = "https://files.data.gouv.fr/geo-dvf/latest/csv/{year}/departements/{dep}.csv.gz"
COLS = ["id_mutation", "date_mutation", "nature_mutation", "valeur_fonciere",
        "adresse_numero", "adresse_nom_voie", "code_commune", "id_parcelle",
        "type_local", "surface_reelle_bati", "nombre_pieces_principales",
        "longitude", "latitude"]


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6_371_000
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


def load_department(dep: str, years: list[int]) -> pd.DataFrame:
    frames = []
    failed = []
    for y in years:
        try:
            path = get_file(DVF_URL.format(year=y, dep=dep), ".csv.gz")
        except SourceError as e:  # keep going with the years already downloaded
            failed.append(str(e))
            continue
        if path is None:          # year not published yet
            continue
        frames.append(pd.read_csv(path, usecols=lambda c: c in COLS, dtype={"code_commune": str, "id_parcelle": str},
                                  low_memory=False))
    if not frames:
        if failed:
            raise SourceError(failed[0])
        return pd.DataFrame(columns=COLS)
    return pd.concat(frames, ignore_index=True)


def to_sales(rows: pd.DataFrame) -> pd.DataFrame:
    """Collapse unit rows into one row per sale (only 'Vente')."""
    df = rows[rows["nature_mutation"] == "Vente"].copy()
    if df.empty:
        return pd.DataFrame()
    df["is_apt"] = df["type_local"].eq("Appartement")
    df["is_house"] = df["type_local"].eq("Maison")
    df["is_comm"] = df["type_local"].eq("Local industriel. commercial ou assimilé")
    df["apt_area"] = df["surface_reelle_bati"].where(df["is_apt"], 0).fillna(0)
    g = df.groupby("id_mutation")
    sales = pd.DataFrame({
        "date": g["date_mutation"].first(),
        "price": g["valeur_fonciere"].first(),
        "n_apts": g["is_apt"].sum(),
        "n_houses": g["is_house"].sum(),
        "n_commercial": g["is_comm"].sum(),
        "apt_area": g["apt_area"].sum(),
        "rooms": g["nombre_pieces_principales"].sum(),
        "num": g["adresse_numero"].first(),
        "street": g["adresse_nom_voie"].first(),
        "parcel": g["id_parcelle"].first(),
        "code_commune": g["code_commune"].first(),
        "lat": g["latitude"].mean(),
        "lon": g["longitude"].mean(),
    }).reset_index()
    num = pd.to_numeric(sales["num"], errors="coerce")
    street = sales["street"].fillna("").astype(str)
    sales["address"] = (num.map(lambda v: f"{v:.0f} " if pd.notna(v) else "") + street).str.strip()
    sales["date"] = pd.to_datetime(sales["date"])
    sales["eur_m2"] = sales["price"] / sales["apt_area"].replace(0, np.nan)
    return sales


@dataclass
class Comps:
    flats: pd.DataFrame        # single-apartment sales near the address
    blocks: pd.DataFrame       # whole-building sales (many flats in one sale)
    radius_m: int
    flat_median_wide: float | None = None   # flat €/m² median over the block radius

    def block_discount(self, min_blocks: int = 8) -> float | None:
        """How much cheaper per m² whole buildings sold than single flats in the
        same area: 1 − median block €/m² ÷ median flat €/m². None if too few blocks."""
        if self.blocks.empty or len(self.blocks) < min_blocks or not self.flat_median_wide:
            return None
        return float(1 - self.blocks["eur_m2"].median() / self.flat_median_wide)

    def stats(self) -> dict:
        f = self.flats
        if f.empty:
            return {"n": 0}
        q = f["eur_m2"].quantile([0.25, 0.5, 0.75])
        recent = f[f["date"] >= f["date"].max() - pd.DateOffset(months=12)]
        return {"n": len(f), "p25": q[0.25], "median": q[0.5], "p75": q[0.75],
                "median_12m": recent["eur_m2"].median() if len(recent) >= 5 else None,
                "n_12m": len(recent), "first": f["date"].min().date(), "last": f["date"].max().date()}

    def by_year(self) -> pd.DataFrame:
        if self.flats.empty:
            return pd.DataFrame(columns=["year", "median_eur_m2", "sales"])
        t = self.flats.assign(year=self.flats["date"].dt.year).groupby("year")["eur_m2"]
        return pd.DataFrame({"median_eur_m2": t.median(), "sales": t.size()}).reset_index()


def find_comps(sales: pd.DataFrame, lat: float, lon: float, radius_m: int = 500,
               block_radius_m: int = 2000, min_block_units: int = 5,
               size_m2: float | None = None) -> Comps:
    """size_m2: for a single flat, keep only sales between 60 % and 160 % of its area."""
    if sales.empty:
        return Comps(pd.DataFrame(), pd.DataFrame(), radius_m)
    s = sales.dropna(subset=["lat", "lon"]).copy()
    s["dist_m"] = haversine_m(lat, lon, s["lat"].values, s["lon"].values)

    flats = s[(s["n_apts"] == 1) & (s["n_houses"] == 0) & (s["n_commercial"] == 0)
              & (s["apt_area"] >= 9) & (s["dist_m"] <= radius_m)]
    flats = flats[flats["eur_m2"].between(1_000, 40_000)]
    if size_m2:
        flats = flats[flats["apt_area"].between(0.6 * size_m2, 1.6 * size_m2)]
    # trim extreme 2 % on each side: data-entry errors, family sales, etc.
    if len(flats) > 20:
        lo, hi = flats["eur_m2"].quantile([0.02, 0.98])
        flats = flats[flats["eur_m2"].between(lo, hi)]

    wide = s[(s["n_apts"] == 1) & (s["n_houses"] == 0) & (s["n_commercial"] == 0) & (s["apt_area"] >= 9)
             & (s["dist_m"] <= block_radius_m) & s["eur_m2"].between(1_000, 40_000)]
    wide_med = float(wide["eur_m2"].median()) if len(wide) else None
    blocks = s[(s["n_apts"] >= min_block_units) & (s["dist_m"] <= block_radius_m) & (s["apt_area"] > 0)]
    # drop non-market or mis-recorded block sales: social-housing transfers, sales where DVF
    # only lists part of the surface (it keeps the Carrez area of the first lots only), etc.
    if wide_med:
        blocks = blocks[blocks["eur_m2"].between(0.35 * wide_med, 1.6 * wide_med)]
    else:
        blocks = blocks[blocks["eur_m2"].between(500, 40_000)]
    cols = ["date", "address", "price", "n_apts", "apt_area", "rooms", "eur_m2", "dist_m", "lat", "lon"]
    return Comps(flats.sort_values("date", ascending=False)[cols].reset_index(drop=True),
                 blocks.sort_values("date", ascending=False)[cols].reset_index(drop=True), radius_m, wide_med)


def recent_years(n: int = 5, today: date | None = None) -> list[int]:
    y = (today or date.today()).year
    return list(range(y - n, y + 1))       # missing years are skipped at download


def comps_for(lat: float, lon: float, department: str, radius_m: int = 500, years: int = 5) -> Comps:
    rows = load_department(department, recent_years(years))
    return find_comps(to_sales(rows), lat, lon, radius_m)
