"""Investor profiles: starting values for the inputs that are the investor's own
decisions (target return, holding period, financing). Typical ranges, not rules;
every value stays editable in the app.

Sources (checked December 2026):
- Fund strategies: core IRR ~5–8 %, core-plus ~7–10 %, value-add ~10–15 %
  (alpha-maven.com, "Introduction to Real Estate Fund Strategies"); value-add
  leverage 50–70 % and hold 3–10 years (Preqin Academy); core and core-plus held
  7–10+ years, value-add 5–7 years (Goldman Sachs AM, "What is private real estate").
- French households: HCSF caps debt-service at 35 % of income and loan term at
  25 years; average down payment 25–28 % of the loan in 2025; 25-year rates around
  3.2–3.4 % in mid-2026 (investissement-locatif.com, empruntis.com).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    name: str
    target_irr: float
    hold: int
    ltv: float
    rate: float
    term: int
    note: str


PROFILES = {
    "Private investor": Profile("Private investor", 0.05, 10, 0.80, 0.034, 25,
                                "Household buying to let: high loan, long hold, modest target; "
                                "bank rules cap loans at 25 years and 35 % of income."),
    "Family office / long-term holder": Profile("Family office / long-term holder", 0.06, 10, 0.30, 0.038, 20,
                                                "Own capital, low debt, steady income over a long hold."),
    "Core-plus fund": Profile("Core-plus fund", 0.08, 7, 0.45, 0.038, 20,
                              "Stable buildings with light improvements; moderate debt."),
    "Value-add fund": Profile("Value-add fund", 0.12, 5, 0.60, 0.040, 20,
                              "Buy, renovate, re-let and sell within about five years; higher debt and target."),
}

DEFAULT_FOR_MODE = {"Single flat": "Private investor", "Whole building": "Family office / long-term holder"}
