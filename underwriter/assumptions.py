"""Turn the looked-up data into suggested underwriting inputs.

Every suggestion carries a short note on where it came from, so the app can
show the user why a field was pre-filled with that value.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Suggestion:
    value: float | str | None
    source: str


def implied_yields(rent_ref_m2: float | None, price_m2: float | None, opex_ratio: float = 0.27,
                   block_discount: float = 0.15) -> dict:
    """Market gross yield ≈ reference rent × 12 ÷ median price per m² of nearby
    flat sales. Net ≈ gross × (1 − opex ratio). A rough anchor for the exit
    yield, not a valuation: flats sell at a premium to whole buildings."""
    if not rent_ref_m2 or not price_m2:
        return {"gross": None, "net": None, "block_net": None}
    gross = rent_ref_m2 * 12 / price_m2
    net = gross * (1 - opex_ratio)
    # a building bought at a discount to flat prices yields more; using the same
    # discount on entry and exit avoids assuming yield compression by default
    return {"gross": gross, "net": net, "block_net": net / (1 - block_discount)}


def default_opex(area_m2: float, rent_m2: float) -> dict[str, Suggestion]:
    """Rule-of-thumb operating costs when the seller's figures are not in yet.
    Replace with the actual taxe foncière and charges from the data room."""
    gpr = area_m2 * rent_m2 * 12
    return {
        "taxe_fonciere": Suggestion(round(gpr * 0.08, -2), "≈ 8 % of rent (rule of thumb, replace with tax notice)"),
        "insurance": Suggestion(round(area_m2 * 7, -2), "≈ €7/m²/yr landlord insurance (PNO)"),
        "maintenance": Suggestion(round(area_m2 * 15, -2), "≈ €15/m²/yr upkeep"),
        "non_recoverable": Suggestion(round(gpr * 0.03, -2), "≈ 3 % of rent, non-recoverable charges"),
    }


def suggested_price(price_m2_flats: float | None, area_m2: float, block_discount: float = 0.15) -> Suggestion:
    """Whole buildings usually trade below the sum of flat prices (no break-up
    risk and work for the buyer). Default discount 15 %, editable."""
    if not price_m2_flats:
        return Suggestion(None, "no comps")
    v = price_m2_flats * (1 - block_discount) * area_m2
    return Suggestion(round(v, -4), f"median flat €/m² × (1 − {block_discount:.0%} block discount) × area")


def default_opex_flat(area_m2: float, rent_m2: float) -> dict[str, Suggestion]:
    """Single flat owned in a copropriété: costs are smaller and mostly charges."""
    gpr = area_m2 * rent_m2 * 12
    return {
        "taxe_fonciere": Suggestion(round(gpr / 12, -1), "≈ one month of rent (rule of thumb, replace with tax notice)"),
        "insurance": Suggestion(150.0, "landlord insurance (PNO) for one flat"),
        "maintenance": Suggestion(round(area_m2 * 10, -1), "≈ €10/m²/yr upkeep inside the flat"),
        "non_recoverable": Suggestion(round(area_m2 * 12, -1),
                                      "≈ €12/m²/yr non-recoverable copropriété charges (syndic, big repairs fund)"),
    }
