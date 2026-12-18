"""Address → coordinates with the national address base (BAN), served by IGN's
Géoplateforme. It replaced api-adresse.data.gouv.fr in 2025–26; the response
format is the same GeoJSON."""
from __future__ import annotations

from dataclasses import dataclass

from .http import SourceError, get_json

GEOCODE_URL = "https://data.geopf.fr/geocodage/search"


@dataclass
class Address:
    label: str
    lat: float
    lon: float
    citycode: str        # INSEE code; Paris arrondissements are 75101–75120
    postcode: str
    ban_id: str          # BAN identifier, e.g. 75111_8650_00010
    score: float
    housenumber: str = ""
    street: str = ""

    @property
    def department(self) -> str:
        return self.citycode[:3] if self.citycode.startswith("97") else self.citycode[:2]


def parse_features(data: dict) -> list[Address]:
    out = []
    for f in data.get("features", []):
        p, (lon, lat) = f.get("properties", {}), f["geometry"]["coordinates"]
        out.append(Address(
            label=p.get("label", ""), lat=float(lat), lon=float(lon),
            citycode=str(p.get("citycode", "")), postcode=str(p.get("postcode", "")),
            ban_id=str(p.get("id", "")), score=float(p.get("score", 0)),
            housenumber=str(p.get("housenumber", "")), street=str(p.get("street", "")),
        ))
    return out


def search(query: str, limit: int = 5) -> list[Address]:
    if not query.strip():
        return []
    data = get_json(GEOCODE_URL, {"q": query, "limit": limit, "index": "address"}, max_age_days=90)
    results = parse_features(data)
    if not results:
        raise SourceError(f"No address found for “{query}”.")
    return results
