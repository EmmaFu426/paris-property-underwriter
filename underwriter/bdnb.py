"""Construction year and number of dwellings from the national building database
(BDNB, CSTB), open API. The year is the one declared to the tax office.

The API is PostgREST-style. Address → building groups goes through the BAN
interoperability key (the same ID as geocode.Address.ban_id). Field names are
matched by pattern, and two request shapes are tried, so a renamed table or
column shows up as "not found" instead of a crash.
"""
from __future__ import annotations

import re

from .http import SourceError, get_json

BASE = "https://api.bdnb.io/v1/bdnb/donnees"


def _pick(row: dict, pattern: str):
    for k, v in row.items():
        if re.search(pattern, k) and v not in (None, ""):
            return v
    return None


def parse(rows: list[dict]) -> dict:
    """Summarise the building groups served by one address."""
    years, dwellings, levels = [], [], []
    for r in rows:
        y = _pick(r, r"annee_construction")
        if y is not None:
            m = re.search(r"(1[5-9]\d\d|20\d\d)", str(y))
            if m:
                years.append(int(m.group(1)))
        n = _pick(r, r"(^|_)nb_log")
        if n is not None:
            try:
                dwellings.append(int(float(n)))
            except ValueError:
                pass
        lv = _pick(r, r"nb_niveau")
        if lv is not None:
            try:
                levels.append(int(float(lv)))
            except ValueError:
                pass
    return {"year_built": min(years) if years else None,      # oldest part of the building
            "dwellings": sum(dwellings) if dwellings else None,
            "levels": max(levels) if levels else None,
            "n_groups": len(rows)}


def lookup(ban_id: str) -> dict:
    if not ban_id:
        return parse([])
    key = f"eq.{ban_id}"
    # 1) one call: building groups joined to the address
    try:
        rows = get_json(f"{BASE}/batiment_groupe_complet/adresse", {"cle_interop_adr": key, "limit": 20},
                        max_age_days=180)
        if isinstance(rows, list) and rows:
            return parse(rows)
    except SourceError:
        pass
    # 2) two calls: address → building group IDs → building groups
    links = get_json(f"{BASE}/rel_batiment_groupe_adresse",
                     {"cle_interop_adr": key, "select": "batiment_groupe_id", "limit": 20}, max_age_days=180)
    ids = [r.get("batiment_groupe_id") for r in links if isinstance(r, dict) and r.get("batiment_groupe_id")]
    if not ids:
        return parse([])
    rows = get_json(f"{BASE}/batiment_groupe_complet",
                    {"batiment_groupe_id": f"in.({','.join(ids)})", "limit": 20}, max_age_days=180)
    return parse(rows if isinstance(rows, list) else [])
