"""Underwriting engine: NOI, financing, cash flows and return metrics.

Same logic as the Excel demo model (Paris_Underwriting_Demo.xlsx), so results
can be cross-checked cell by cell. Pre-tax, annual periods.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional

from .regulation import BAN_YEAR, RENO_COST_TO_D, is_rent_frozen

START_YEAR = 2027          # first full year of ownership
TURNOVER = 0.15            # share of units re-let each year (used after a rental ban)
WORKS_VACANCY = 0.10       # extra vacancy in the renovation year


@dataclass
class Property:
    area_m2: float                 # total rentable area
    rent_m2: float                 # in-place rent, €/m²/month (average)
    dpe: str                       # energy rating A–G
    taxe_fonciere: float           # €/year, year 1
    insurance: float               # €/year, year 1
    maintenance: float             # €/year, year 1
    non_recoverable: float         # €/year, year 1
    rent_cap_m2: Optional[float] = None  # legal max, €/m²/month (None = no rent control)


@dataclass
class Scenario:
    price: float
    acq_costs: float = 0.075       # frais de notaire, % of price
    target_irr: float = 0.08
    hold: int = 5
    ltv: float = 0.40
    rate: float = 0.038
    term: int = 20
    rent_growth: float = 0.02      # IRL indexation
    opex_inflation: float = 0.02
    vacancy: float = 0.03
    mgmt_fee: float = 0.07         # % of EGI
    exit_yield: float = 0.035      # on forward NOI
    selling_costs: float = 0.02
    renovate: bool = False
    reno_cost_m2: float = 0.0      # €/m², spent in year 1
    exit_reno_cost_m2: Optional[float] = None  # cost the next buyer deducts if still E–G at exit;
                                               # None = default for the rating


@dataclass
class YearRow:
    year: int
    gpr: float
    vacancy: float
    egi: float
    opex: float
    noi: float
    debt_service: float = 0.0
    capex: float = 0.0
    cf_equity: float = 0.0


@dataclass
class Result:
    rows: list[YearRow]
    loan: float
    debt_service: float
    total_cost: float
    equity: float
    exit_value: float
    loan_balance_exit: float
    brown_discount: float          # amount taken off the exit value for an E–G rating (0 if none)
    capex: float
    rating_used: str
    rent_frozen: bool
    ban_year: Optional[int]
    rent_used_m2: float
    gross_yield: float
    net_initial_yield: float
    dscr: Optional[float]
    cash_on_cash: float
    unlevered_irr: Optional[float]
    levered_irr: Optional[float]
    equity_multiple: float
    npv: float
    levered_cf: list[float] = field(default_factory=list)


def pmt(rate: float, n: int, pv: float) -> float:
    if rate == 0:
        return pv / n
    return pv * rate / (1 - (1 + rate) ** -n)


def loan_balance(loan: float, rate: float, payment: float, t: int) -> float:
    if rate == 0:
        return max(0.0, loan - payment * t)
    return max(0.0, loan * (1 + rate) ** t - payment * ((1 + rate) ** t - 1) / rate)


def npv(rate: float, cfs: list[float]) -> float:
    return sum(c / (1 + rate) ** t for t, c in enumerate(cfs))


def irr(cfs: list[float]) -> Optional[float]:
    """Bisection IRR. Returns None when no sign change exists (e.g. total loss)."""
    lo, hi = -0.99, 1.0
    flo, fhi = npv(lo, cfs), npv(hi, cfs)
    if flo * fhi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = npv(mid, cfs)
        if abs(fm) < 1e-7:
            return mid
        if flo * fm < 0:
            hi = mid
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def run(p: Property, s: Scenario) -> Result:
    renovate = s.renovate and p.dpe in BAN_YEAR
    capex = s.reno_cost_m2 * p.area_m2 if renovate else 0.0
    rating = "D" if renovate else p.dpe
    ban = BAN_YEAR.get(rating)
    frozen = is_rent_frozen(rating)
    rent0 = min(p.rent_m2, p.rent_cap_m2) if p.rent_cap_m2 else p.rent_m2
    growth = 0.0 if frozen else s.rent_growth
    fixed0 = p.taxe_fonciere + p.insurance + p.maintenance + p.non_recoverable

    rows: list[YearRow] = []
    occupied = 1.0
    for t in range(1, s.hold + 2):          # one extra year for the forward NOI at exit
        yr = START_YEAR + t - 1
        if ban and yr >= ban:
            occupied *= 1 - TURNOVER
        gpr = p.area_m2 * rent0 * 12 * (1 + growth) ** (t - 1)
        vac = 1 - (1 - s.vacancy) * occupied
        if renovate and t == 1:
            vac = min(1.0, vac + WORKS_VACANCY)
        egi = gpr * (1 - vac)
        opex = fixed0 * (1 + s.opex_inflation) ** (t - 1) + egi * s.mgmt_fee
        rows.append(YearRow(yr, gpr, vac, egi, opex, egi - opex))

    loan = s.price * s.ltv
    ds = pmt(s.rate, s.term, loan) if loan else 0.0
    cost = s.price * (1 + s.acq_costs)
    equity = cost - loan
    # Exit: a buyer of an E–G building prices it as if renovated to D, then deducts the works.
    # Valuing it on the frozen / emptying NOI instead would count the ban twice.
    brown = 0.0
    if rating in BAN_YEAR:
        egi_d = p.area_m2 * rent0 * 12 * (1 + s.rent_growth) ** s.hold * (1 - s.vacancy)
        noi_d = egi_d - fixed0 * (1 + s.opex_inflation) ** s.hold - egi_d * s.mgmt_fee
        cost_m2 = s.exit_reno_cost_m2 if s.exit_reno_cost_m2 is not None else RENO_COST_TO_D[rating]
        brown = cost_m2 * p.area_m2 * (1 + s.opex_inflation) ** s.hold
        exit_value = max(0.0, noi_d / s.exit_yield - brown)
    else:
        exit_value = rows[s.hold].noi / s.exit_yield
    exit_net = exit_value * (1 - s.selling_costs)
    bal = loan_balance(loan, s.rate, ds, s.hold) if loan else 0.0

    lev, unl = [-equity], [-cost]
    for t in range(1, s.hold + 1):
        r = rows[t - 1]
        r.debt_service = ds if t <= s.term else 0.0
        r.capex = capex if t == 1 else 0.0
        last = t == s.hold
        r.cf_equity = r.noi - r.debt_service - r.capex + (exit_net - bal if last else 0.0)
        lev.append(r.cf_equity)
        unl.append(r.noi - r.capex + (exit_net if last else 0.0))

    r1 = rows[0]
    return Result(
        rows=rows[: s.hold], loan=loan, debt_service=ds, total_cost=cost, equity=equity,
        exit_value=exit_value, loan_balance_exit=bal, brown_discount=brown, capex=capex, rating_used=rating,
        rent_frozen=frozen, ban_year=ban, rent_used_m2=rent0,
        gross_yield=r1.gpr / s.price, net_initial_yield=r1.noi / cost,
        dscr=(r1.noi / ds) if ds else None,
        cash_on_cash=(r1.noi - ds - capex) / equity,
        unlevered_irr=irr(unl), levered_irr=irr(lev),
        equity_multiple=sum(lev[1:]) / equity, npv=npv(s.target_irr, lev), levered_cf=lev,
    )


def max_price_for_target(p: Property, s: Scenario) -> Optional[float]:
    """Highest purchase price at which levered IRR still reaches the target."""
    def gap(price: float) -> float:
        r = run(p, replace(s, price=price)).levered_irr
        return -1.0 if r is None else r - s.target_irr

    lo, hi = s.price * 0.2, s.price * 2.0
    if gap(lo) < 0:
        return None
    if gap(hi) > 0:
        return hi
    for _ in range(60):
        mid = (lo + hi) / 2
        if gap(mid) > 0:
            lo = mid
        else:
            hi = mid
    return lo


def sensitivity(p: Property, s: Scenario, prices: list[float], exit_yields: list[float]):
    """Levered IRR grid: rows = prices, columns = exit yields."""
    return [[run(p, replace(s, price=pr, exit_yield=ey)).levered_irr for ey in exit_yields] for pr in prices]


def payback_years(p: Property, s: Scenario, max_years: int = 30) -> tuple[Optional[int], Optional[int]]:
    """Years until the cash put in comes back.
    with_sale: first year in which selling at year end returns at least what was put in
               (rent, costs, loan payments, sale proceeds and loan payoff included).
    cash_only: first year in which rent left after costs and loan payments alone adds up to the
               cash put in, without selling."""
    with_sale = None
    for k in range(1, max_years + 1):
        if sum(run(p, replace(s, hold=k)).levered_cf) >= 0:
            with_sale = k
            break
    long = run(p, replace(s, hold=max_years))
    cum, cash_only = 0.0, None
    for t, r in enumerate(long.rows, start=1):
        cum += r.noi - r.debt_service - r.capex
        if cum >= long.equity:
            cash_only = t
            break
    return with_sale, cash_only
