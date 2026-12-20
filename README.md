# Paris residential underwriter

Screen a Paris apartment building in five minutes instead of half a day.

**Author:** Kai-Ting (Emma) Fu · MSc Data Sciences & Business Analytics, ESSEC – CentraleSupélec ·
[LinkedIn](https://www.linkedin.com/in/kaitingfu)

**Live demo:** [paris-underwriter-emmafu.streamlit.app](https://paris-underwriter-emmafu.streamlit.app)

Type an address and choose **whole building** or **single flat**. The tool pulls four public datasets, pre-fills an underwriting
model from them, and shows what the deal returns under French rent and energy rules:

| What it fills in | From |
|---|---|
| Coordinates, INSEE code, BAN address ID | IGN Géoplateforme geocoding (Base Adresse Nationale) |
| Nearby flat sales (€/m², trend) and whole-building sales | DVF géolocalisées — DGFiP / Etalab |
| Energy ratings of the building's flats | ADEME — DPE logements existants (since July 2021) |
| Legal rent cap per unit type | Ville de Paris — encadrement des loyers |

Results open with six plain answers: the cash you need, monthly cash flow in year 1, years to get your money
back, total profit at sale, the highest price for your target return, and what the energy rating (DPE) means for
the deal. Behind them, it computes NOI, net initial yield, DSCR, levered and unlevered IRR, equity
multiple, NPV, the **highest price that still meets your target IRR**, and a
price × exit-yield sensitivity grid. Energy rules are built in: rent freeze for
F/G, bans on new leases (G 2025, F 2028, E 2034), and a renovate-to-D scenario.

## Two ways to use it

- **Find my maximum price** (default): pick an investor profile and the tool works out the most you can pay and
  still reach the target return.
- **Test a price I enter**: type the asking price and see the return it gives.

Investor profiles set the inputs that are the investor's own decisions — target IRR, holding period, loan-to-value,
rate and term — from typical market ranges (sources in `underwriter/profiles.py`):

| Profile | Target IRR | Hold | LTV |
|---|---|---|---|
| Private investor | 5 % | 10 y | 80 % (25-year loan) |
| Family office / long-term holder | 6 % | 10 y | 30 % |
| Core-plus fund | 8 % | 7 y | 45 % |
| Value-add fund | 12 % | 5 y | 60 % |

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/check_sources.py "10 rue Saint-Maur, Paris"   # checks each API once
streamlit run app.py
```

No internet? Switch on **Use offline sample data** in the sidebar (synthetic data).
The first live lookup downloads DVF files for the département (tens of MB per year),
cached in `data/cache/`.

## Project layout

```
app.py                     Streamlit interface
underwriter/
  engine.py                cash flows, IRR, max price, sensitivity (matches the Excel model)
  regulation.py            French rental rules, each with its legal source
  geocode.py  dvf.py  dpe.py  rentcap.py   one module per data source
  assumptions.py           turns data into suggested inputs, each with a stated source
  http.py                  requests + disk cache
  sample.py                offline synthetic data in the real APIs' formats
scripts/check_sources.py   live check of every source
tests/test_all.py          engine vs Excel, parsers vs sample responses
```

## Method notes

- **Comparable sales**: DVF rows are grouped by sale; only single-flat sales (cellar allowed)
  within the radius count, with the top and bottom 2 % trimmed. Sales of 5+ flats in one
  transaction within 2 km are shown separately as whole-building comps.
- **Suggested price**: whole building — median flat €/m² × (1 − block discount) × area. The discount is measured
  from DVF: median €/m² of whole-building sales (5+ flats, within 2 km, outliers removed) vs single flats in the
  same area. Around three Paris test addresses it came out at 12–18 %, in line with market reports (~17 % in 2025); single flat — median €/m² of flats 60–160 % of its size × area.
- **Exit yield**: reference rent × 12 ÷ median flat €/m², less ~27 % costs, divided by
  (1 − block discount) for a whole building — entry and exit priced on the same basis, so no yield compression.
- **The flat or building itself**: past single-flat sales at the same street number (DVF) and the energy
  certificates registered at the address (ADEME) are listed, so picking one fills in size, rooms and rating.
  Construction year comes from the certificates; the building's unit mix is estimated from certified flats
  (rooms inferred from surface). Without such records, defaults are shown and marked as defaults.
- **DPE**: most common label among certificates at the exact BAN address. If the address has none, certificates
  of neighbouring buildings (within 25 m) are listed by address for context only and the model defaults to D.
- **Comparable sales** are listed in full and can be unticked one by one; sales far from the median are unticked
  by default. The Excel export includes the list actually used.
- **Energy rating at exit**: a building still rated E–G is valued as if renovated to D, less the works (about
  €150/m² from E, €250 from F, €400 from G — Paris estimates, editable), so not renovating cannot look better
  just because the ban falls after the sale.
- **Data limits**: DVF covers the last 5 years, updated in April and October; sales of company shares (e.g. SCI)
  are not in it, so whole-building comps are a sample, not the full market. No rents, floors or building age.
- **Pre-tax**: results are before income tax; for private landlords tax regimes (micro-foncier, régime réel,
  LMNP) can change the outcome a lot.
- **Not modelled**: tax, lease-by-lease expiries, brown discount at exit, renovation grants.

Rules checked December 2026. Not investment advice.
