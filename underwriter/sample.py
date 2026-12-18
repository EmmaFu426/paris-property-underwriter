"""Offline sample data, shaped exactly like the real API responses.

Used by the tests and by the app's "sample data" switch, so the tool can be
demonstrated without internet. All values are synthetic.
"""
from __future__ import annotations

import io
import gzip
from pathlib import Path

import numpy as np
import pandas as pd

FIX = Path(__file__).resolve().parent.parent / "tests" / "fixtures"

SAMPLE_ADDRESS = "10 Rue Saint-Maur 75011 Paris"
LAT, LON, CITY, BAN_ID = 48.8606, 2.3790, "75111", "75111_8650_00010"


def geocode_json() -> dict:
    return {"type": "FeatureCollection", "features": [{
        "type": "Feature", "geometry": {"type": "Point", "coordinates": [LON, LAT]},
        "properties": {"label": SAMPLE_ADDRESS, "score": 0.97, "id": BAN_ID, "citycode": CITY,
                       "postcode": "75011", "city": "Paris", "type": "housenumber",
                       "housenumber": "10", "street": "Rue Saint-Maur"}}]}


def dvf_rows(seed: int = 7) -> pd.DataFrame:
    """Synthetic DVF unit rows: ~400 flat sales within ~900 m, some with a cellar
    ('Dépendance') row, plus a few whole-building sales."""
    rng = np.random.default_rng(seed)
    rows, mid = [], 0
    for _ in range(420):
        mid += 1
        d = pd.Timestamp("2021-07-01") + pd.Timedelta(days=int(rng.integers(0, 1950)))
        area = float(np.clip(rng.lognormal(3.75, 0.45), 12, 160))
        trend = 1 + 0.01 * ((d.year - 2021) - 2) * -1            # mild decline after 2022
        eur_m2 = rng.normal(10_400, 1_300) * trend * (1.06 if area < 25 else 1.0)
        lat, lon = LAT + rng.normal(0, 0.0045), LON + rng.normal(0, 0.0065)
        base = dict(id_mutation=f"2024-{mid}", date_mutation=d.date().isoformat(), nature_mutation="Vente",
                    valeur_fonciere=round(area * eur_m2, -2), adresse_numero=int(rng.integers(1, 120)),
                    adresse_nom_voie="RUE EXEMPLE", code_commune=CITY, id_parcelle=f"75111000AB{mid:04d}",
                    longitude=lon, latitude=lat)
        rows.append({**base, "type_local": "Appartement", "surface_reelle_bati": round(area),
                     "nombre_pieces_principales": max(1, round(area / 22))})
        if rng.random() < 0.3:
            rows.append({**base, "type_local": "Dépendance", "surface_reelle_bati": np.nan,
                         "nombre_pieces_principales": 0})
    for k, (area, rooms, eur) in enumerate([(41, 2, 10_150), (27, 1, 10_900), (63, 3, 9_800)]):  # at the address
        mid += 1
        rows.append(dict(id_mutation=f"2024-{mid}", date_mutation=f"202{3 + k % 2}-0{3 + k}-12",
                         nature_mutation="Vente", valeur_fonciere=round(area * eur, -2), adresse_numero=10,
                         adresse_nom_voie="RUE ST MAUR", code_commune=CITY, id_parcelle="75111000AB9999",
                         type_local="Appartement", surface_reelle_bati=area, nombre_pieces_principales=rooms,
                         longitude=LON, latitude=LAT))
    for k in range(6):                                               # whole-building sales
        mid += 1
        n = int(rng.integers(6, 22))
        areas = rng.normal(42, 12, n).clip(15, 90)
        d = pd.Timestamp("2022-01-01") + pd.Timedelta(days=int(rng.integers(0, 1500)))
        lat, lon = LAT + rng.normal(0, 0.008), LON + rng.normal(0, 0.011)
        price = round(areas.sum() * rng.normal(8_300, 700), -3)
        for a in areas:
            rows.append(dict(id_mutation=f"2024-{mid}", date_mutation=d.date().isoformat(), nature_mutation="Vente",
                             valeur_fonciere=price, adresse_numero=int(rng.integers(1, 90)),
                             adresse_nom_voie="BOULEVARD EXEMPLE", code_commune=CITY,
                             id_parcelle=f"75111000CD{mid:04d}", type_local="Appartement",
                             surface_reelle_bati=round(a), nombre_pieces_principales=max(1, round(a / 22)),
                             longitude=lon, latitude=lat))
    return pd.DataFrame(rows)


def dpe_schema() -> dict:
    keys = ["numero_dpe", "date_etablissement_dpe", "etiquette_dpe", "etiquette_ges", "type_batiment",
            "surface_habitable_logement", "adresse_ban", "identifiant_ban", "conso_5_usages_par_m2_ep",
            "annee_construction", "_geopoint"]
    return {"id": "dpe03existant", "schema": [{"key": k} for k in keys]}


def dpe_lines(seed: int = 3) -> dict:
    rng = np.random.default_rng(seed)
    labels = rng.choice(list("CDEF"), p=[0.1, 0.5, 0.3, 0.1], size=9)
    res = []
    for i, l in enumerate(labels):
        res.append({"numero_dpe": f"2475E{100000 + i}", "date_etablissement_dpe": f"202{3 + i % 3}-0{1 + i % 8}-15",
                    "etiquette_dpe": str(l), "etiquette_ges": str(l), "type_batiment": "appartement",
                    "surface_habitable_logement": float(round(rng.uniform(25, 70))),
                    "adresse_ban": SAMPLE_ADDRESS, "identifiant_ban": BAN_ID,
                    "conso_5_usages_par_m2_ep": float(round(rng.uniform(140, 300))), "annee_construction": 1910,
                    "_geopoint": f"{LAT},{LON}"})
    return {"total": len(res), "results": res}


def rentcap_json() -> dict:
    # synthetic values in the range of central-east Paris
    base = {"Avant 1946": 31.0, "1946-1970": 28.4, "1971-1990": 26.9, "Apres 1990": 28.0}
    room_adj = {1: 1.12, 2: 1.0, 3: 0.93, 4: 0.9}
    res = []
    for year in (2025, 2026):
        for era, b in base.items():
            for p, adj in room_adj.items():
                for meuble in ("non meublé", "meublé"):
                    ref = round(b * adj * (1.13 if meuble == "meublé" else 1) * (1.015 if year == 2026 else 1), 1)
                    res.append({"annee": str(year), "nom_quartier": "Folie-Méricourt", "id_quartier": 42,
                                "piece": p, "epoque": era, "meuble_txt": meuble,
                                "ref": ref, "max": round(ref * 1.2, 1), "min": round(ref * 0.7, 1)})
    return {"total_count": len(res), "results": res}
