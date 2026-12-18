"""Energy ratings (DPE) from ADEME's open data, dataset "DPE Logements existants
(depuis juillet 2021)", served by data-fair.

Field names have changed between dataset versions, so the code reads the
dataset schema first and picks the columns it needs by name pattern.
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

import pandas as pd

from .http import SourceError, get_json

BASE = "https://data.ademe.fr/data-fair/api/v1/datasets"
DATASET = "dpe03existant"

# logical name → patterns tried in order against normalised field keys
WANTED = {
    "label": [r"^etiquette_dpe$", r"etiquette.*dpe"],
    "ges": [r"^etiquette_ges$", r"etiquette.*ges"],
    "date": [r"date_etablissement_dpe", r"date.*etablissement"],
    "ban_id": [r"^identifiant_ban$", r"identifiant.*ban"],
    "address": [r"^adresse_ban$", r"adresse.*ban", r"adresse_brut"],
    "surface": [r"surface_habitable_logement", r"surface_habitable"],
    "kind": [r"^type_batiment$", r"type.*batiment"],
    "dpe_id": [r"^numero_dpe$", r"n.*dpe$"],
    "energy": [r"conso_5_usages_par_m2_ep", r"conso.*5.*usages.*m2.*ep"],
    "year_built": [r"annee_construction", r"periode_construction"],
    "floor": [r"numero_etage_appartement", r"etage"],
    "geo": [r"^_geopoint$"],
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def resolve_fields(schema_keys: list[str]) -> dict[str, str]:
    normed = {_norm(k): k for k in schema_keys}
    found = {}
    for name, patterns in WANTED.items():
        for pat in patterns:
            hit = next((orig for n, orig in normed.items() if re.search(pat, n)), None)
            if hit:
                found[name] = hit
                break
    return found


_fields_cache: dict[str, str] | None = None


def fields() -> dict[str, str]:
    global _fields_cache
    if _fields_cache is None:
        meta = get_json(f"{BASE}/{DATASET}", max_age_days=30)
        keys = [c["key"] for c in meta.get("schema", [])]
        _fields_cache = resolve_fields(keys)
        if "label" not in _fields_cache:
            raise SourceError("ADEME DPE dataset schema changed: no energy-label field found.")
    return _fields_cache


@dataclass
class DpeLookup:
    records: pd.DataFrame      # DPE certificates found for the building
    match: str                 # how they were found: "address" or "nearby"

    def summary(self) -> dict:
        r = self.records
        if r.empty or "label" not in r:
            return {"n": 0}
        counts = r["label"].value_counts().reindex(list("ABCDEFG"), fill_value=0)
        worst = next((l for l in "GFEDCBA" if counts[l] > 0), None)
        typical = r["label"].mode().iloc[0]
        out = {"n": len(r), "counts": counts.to_dict(), "worst": worst, "typical": typical,
               "share_fg": float((counts["F"] + counts["G"]) / counts.sum()), "match": self.match}
        if self.match == "nearby" and "address" in r:
            # certificates of neighbouring buildings: list them per address, never as this building's
            g = r.groupby("address")["label"]
            out["by_address"] = [{"address": a, "n": int(len(v)), "typical": v.mode().iloc[0]}
                                 for a, v in sorted(g, key=lambda kv: -len(kv[1]))]
        return out


def to_frame(lines: list[dict], f: dict[str, str]) -> pd.DataFrame:
    rows = [{name: line.get(key) for name, key in f.items()} for line in lines]
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    if "date" in df:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.sort_values("date", ascending=False)
    # keep the latest certificate per flat (same address + surface) — older ones are superseded
    keys = [k for k in ("address", "surface") if k in df]
    if keys:
        df = df.drop_duplicates(subset=keys, keep="first")
    return df.reset_index(drop=True)


def lookup(ban_id: str, lat: float, lon: float, radius_m: int = 25, size: int = 200) -> DpeLookup:
    f = fields()
    select = ",".join(f.values())
    # 1) exact building: certificates geocoded to the same BAN address
    if ban_id and "ban_id" in f:
        data = get_json(f"{BASE}/{DATASET}/lines",
                        {"qs": f'{f["ban_id"]}:"{ban_id}"', "size": size, "select": select})
        df = to_frame(data.get("results", []), f)
        if not df.empty:
            return DpeLookup(df, "address")
    # 2) fallback: certificates within a small box around the point
    dlat = radius_m / 111_320
    dlon = radius_m / (111_320 * math.cos(math.radians(lat)))
    data = get_json(f"{BASE}/{DATASET}/lines",
                    {"bbox": f"{lon - dlon},{lat - dlat},{lon + dlon},{lat + dlat}", "size": size, "select": select})
    return DpeLookup(to_frame(data.get("results", []), f), "nearby")
