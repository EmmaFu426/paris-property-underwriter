"""French residential rental rules used by the model.

Keep every rule here with its source, so a change in law is a one-line edit.
Checked December 2026; verify before relying on it.
"""
from __future__ import annotations


# Ban on new leases by DPE rating (mainland France), Loi Climat et Résilience,
# art. 6 of loi du 6 juillet 1989. G+ (> 450 kWh/m²/yr final energy) banned since 2023.
BAN_YEAR = {"G": 2025, "F": 2028, "E": 2034}

# Rent freeze for F and G: no increase at renewal or re-letting since 24 Aug 2022
# (décret n° 2022-1079).
FROZEN_RATINGS = {"F", "G"}

# Paris rent control (encadrement des loyers): extended to 24 Nov 2028 by
# loi n° 2026-1072 du 21 novembre 2026, same communes.
RENT_CONTROL_END = "2028-11-24"

# Typical acquisition costs for existing housing ("frais de notaire"), about 7–8 %
# of price in 2026. Exact DMTO rate depends on the département: check notaires.fr.
DEFAULT_ACQ_COSTS = 0.075

# Typical cost to bring a Paris flat up to DPE D, €/m² of living area (2026).
# F/G → D averages about €230/m² in a study of 17,000 Paris flats (Optimmo, Nov 2026); national
# whole-flat energy renovations run €200–450/m²; G → D in Paris quoted at €400–800/m².
# Rounded defaults by starting rating; always editable in the app.
RENO_COST_TO_D = {"E": 150, "F": 250, "G": 400}

DPE_COLORS = {"A": "#009c6d", "B": "#52b153", "C": "#a5cc74", "D": "#f4e70f",
              "E": "#f0b50f", "F": "#eb8235", "G": "#d7221f"}


def is_rent_frozen(rating: str) -> bool:
    return rating in FROZEN_RATINGS


def construction_era(year_built: int | None) -> str:
    """Map a construction year to the era bands used by Paris rent control."""
    if year_built is None:
        return "Avant 1946"
    if year_built < 1946:
        return "Avant 1946"
    if year_built <= 1970:
        return "1946-1970"
    if year_built <= 1990:
        return "1971-1990"
    return "Apres 1990"


def dpe_summary(rating: str | None) -> dict:
    if not rating:
        return {"rating": None, "frozen": False, "ban_year": None}
    return {"rating": rating, "frozen": is_rent_frozen(rating), "ban_year": BAN_YEAR.get(rating)}
