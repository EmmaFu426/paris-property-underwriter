"""Paris residential underwriter — Streamlit app.

    streamlit run app.py

Type an address; the app pulls nearby sales (DVF), the building's energy
certificates (ADEME DPE) and the legal rent cap (Ville de Paris), pre-fills the
underwriting inputs from them, and shows the returns.
"""
from __future__ import annotations

from dataclasses import replace

import pandas as pd
import streamlit as st

from underwriter import assumptions, bdnb, dpe, dvf, engine, geocode, regulation, rentcap, report, sample, units
from underwriter.profiles import DEFAULT_FOR_MODE, PROFILES
from underwriter.engine import Property, Scenario
from underwriter.http import SourceError

st.set_page_config(page_title="Paris residential underwriter", page_icon="🏢", layout="wide")


def eur(v, dec=0):
    if v is None or pd.isna(v):
        return "–"
    s = f"€{abs(v):,.{dec}f}"
    return f"−{s}" if v < 0 else s


def pct(v, dec=1):
    return "n/a" if v is None or pd.isna(v) else f"{v * 100:.{dec}f}%"


# ---------------------------------------------------------------- data loading
@st.cache_data(show_spinner=False)
def find_addresses(q: str, use_sample: bool, _schema: int = 2):
    """_schema: bump when the Address fields change, so cached lookups are redone."""
    if use_sample:
        return geocode.parse_features(sample.geocode_json())
    return geocode.search(q)  # schema 2: with housenumber and street


@st.cache_data(show_spinner=False)
def load_sales(dep, years, use_sample):
    return dvf.to_sales(sample.dvf_rows() if use_sample else dvf.load_department(dep, dvf.recent_years(years)))


@st.cache_data(show_spinner=False)
def get_comps(dep, years, use_sample, lat, lon, radius, size_m2=None):
    return dvf.find_comps(load_sales(dep, years, use_sample), lat, lon, radius, size_m2=size_m2)


@st.cache_data(show_spinner=False)
def load_market(lat, lon, ban_id, dep, years, use_sample):
    out, errors = {}, {}
    try:
        out["sales"] = load_sales(dep, years, use_sample)
    except (SourceError, OSError, ValueError, KeyError) as e:
        errors["DVF sales"] = str(e)
    try:
        if use_sample:
            f = dpe.resolve_fields([c["key"] for c in sample.dpe_schema()["schema"]])
            out["dpe"] = dpe.DpeLookup(dpe.to_frame(sample.dpe_lines()["results"], f), "address")
        else:
            out["dpe"] = dpe.lookup(ban_id, lat, lon)
    except (SourceError, KeyError, ValueError) as e:
        errors["ADEME DPE"] = str(e)
    if not use_sample:
        try:
            out["building"] = bdnb.lookup(ban_id)
        except (SourceError, KeyError, ValueError, TypeError) as e:
            errors["BDNB building data"] = str(e)
    try:
        out["caps"] = rentcap.parse(sample.rentcap_json()["results"]) if use_sample else rentcap.lookup(lat, lon)
    except (SourceError, KeyError, ValueError) as e:
        errors["Paris rent caps"] = str(e)
    return out, errors


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("1 · Find the building")
    mode = st.radio("What are you buying?", ["Whole building", "Single flat"], horizontal=True)
    flat_mode = mode == "Single flat"
    names = list(PROFILES)
    profile_name = st.selectbox("Investor profile", names, index=names.index(DEFAULT_FOR_MODE[mode]),
                                help="Sets the starting target return, holding period and financing. All editable.")
    prof = PROFILES[profile_name]
    st.caption(prof.note)
    price_mode = st.radio("Price", ["Find my maximum price", "Test a price I enter"],
                          help="Without a price, the tool works out the most you can pay and still reach your target.")
    find_price = price_mode == "Find my maximum price"
    use_sample = st.toggle("Use offline sample data", value=False,
                           help="Synthetic data shaped like the real sources, for demos without internet.")
    q = st.text_input("Address", value=sample.SAMPLE_ADDRESS if use_sample else "",
                      placeholder="e.g. 10 rue Saint-Maur, Paris")
    radius = st.slider("Comparable sales radius (m)", 200, 1500, 500, 100)
    years = st.slider("Years of sales history", 1, 6, 5)
    st.caption("Sources: DVF géolocalisées (DGFiP/Etalab), ADEME DPE logements existants, "
               "Ville de Paris – encadrement des loyers, IGN Géoplateforme geocoding.")
    st.divider()
    st.markdown("Built by **Kai-Ting (Emma) Fu**  \n"
                "MSc Data Sciences & Business Analytics, ESSEC – CentraleSupélec  \n"
                "[LinkedIn](https://www.linkedin.com/in/kaitingfu) · "
                "[GitHub](https://github.com/EmmaFu426/paris-property-underwriter)")

st.title("Paris residential underwriter")
st.write("Enter a building's address. The tool pulls public data on nearby sales, the building's energy "
         "certificates and the legal rent cap, pre-fills an underwriting model, and shows what the deal returns.")
if use_sample:
    st.info("Sample mode: all market data below is synthetic, for demonstration only.")

if not q:
    st.stop()

try:
    candidates = find_addresses(q, use_sample)
except SourceError as e:
    st.error(f"Address lookup failed: {e}")
    st.stop()

addr = candidates[0]
if len(candidates) > 1:
    labels = [c.label for c in candidates]
    addr = candidates[labels.index(st.selectbox("Did you mean", labels))]

with st.spinner("Loading sales, energy certificates and rent caps… (first run downloads DVF files, ~1 min)"):
    data, errors = load_market(addr.lat, addr.lon, addr.ban_id, addr.department, years, use_sample)

for src, msg in errors.items():
    st.warning(f"{src} unavailable — enter these inputs by hand. ({msg})")

dpe_lk: dpe.DpeLookup | None = data.get("dpe")
sales = data.get("sales")
at_address = dpe_lk is not None and dpe_lk.match == "address"
dpe_records = dpe_lk.records if at_address else pd.DataFrame()
known_sales = units.dvf_flats_at(sales, getattr(addr, "housenumber", ""), getattr(addr, "street", ""),
                                 addr.citycode)
known_dpe = units.dpe_flats(dpe_records)
bld = data.get("building") or {}
yb_tax, yb_dpe = bld.get("year_built"), units.year_built(dpe_records)
yb_found = yb_tax or yb_dpe
yb_source = ("declared to the tax office (BDNB)" if yb_tax else
             f"from {len(dpe_records)} energy certificates" if yb_dpe else None)

flat_rooms, flat_m2, flat_dpe = 2, 42.0, None
if flat_mode:
    st.markdown("**Which flat?**")
    opts = units.flat_options(known_sales, known_dpe)
    labels = [o["label"] for o in opts] + ["Enter size and rooms myself"]
    pick = st.selectbox(f"{len(opts)} flats known at this address" if opts else
                        "No flat recorded at this address — enter size and rooms", labels,
                        help="From past sales at this street number (DVF) and energy certificates (ADEME).")
    chosen = opts[labels.index(pick)] if pick in labels[:-1] else None
    fa, fb = st.columns(2)
    flat_rooms = int(fa.number_input("Rooms (pièces principales)", 1, 8, chosen["rooms"] if chosen else 2,
                                     key=f"rooms_{pick}"))
    flat_m2 = float(fb.number_input("Living area (m², loi Carrez)", 9.0, 400.0,
                                    chosen["m2"] if chosen else 42.0, 1.0, key=f"m2_{pick}",
                                    help="Comparable sales are narrowed to flats of 60–160 % of this size."))
    flat_dpe = chosen["dpe"] if chosen else None
    if not chosen:
        st.caption("Default values — replace them with the listing's figures.")

comps: dvf.Comps | None = None
if sales is not None:
    comps = get_comps(addr.department, years, use_sample, addr.lat, addr.lon, radius,
                      flat_m2 if flat_mode else None)
caps: pd.DataFrame | None = data.get("caps")
dsum = dpe_lk.summary() if dpe_lk else {"n": 0}

# ---------------------------------------------------------------- 2 · what the public data says
st.subheader(addr.label)
c_map, c_info = st.columns([1, 1], gap="large")
info_box = c_info.container()

# The comparable sales, listed so the user can see them and untick any that are not comparable.
comps_used = pd.DataFrame()
if comps is not None and not comps.flats.empty:
    f = comps.flats
    med0 = f["eur_m2"].median()
    table = pd.DataFrame({
        "Use": ~((f["eur_m2"] < 0.6 * med0) | (f["eur_m2"] > 1.6 * med0)),
        "Date": f["date"].dt.date, "Address": f["address"], "m²": f["apt_area"].round(),
        "Rooms": f["rooms"].astype("Int64"), "Price €": f["price"].round(), "€/m²": f["eur_m2"].round(),
        "Distance m": f["dist_m"].round()})
    with st.expander(f"Comparable sales used: {int(table['Use'].sum())} of {len(table)} — untick any that are "
                     "not comparable"):
        st.caption("Single-flat sales in the radius. Sales far from the median price are unticked by default.")
        edited = st.data_editor(table, hide_index=True, width="stretch",
                                disabled=[c for c in table.columns if c != "Use"],
                                key=f"comps_{addr.ban_id}_{radius}_{years}_{flat_m2 if flat_mode else 0}",
                                column_config={"Price €": st.column_config.NumberColumn(format="%d"),
                                               "€/m²": st.column_config.NumberColumn(format="%d")})
    keep = edited["Use"].to_numpy(dtype=bool)
    comps = replace(comps, flats=f[keep].reset_index(drop=True))
    comps_used = edited[keep].drop(columns="Use")
cstats = comps.stats() if comps else {"n": 0}

with c_map:
    pts = [pd.DataFrame({"lat": [addr.lat], "lon": [addr.lon], "color": ["#d7221f"], "size": [40]})]
    if comps is not None and not comps.flats.empty:
        pts.append(comps.flats[["lat", "lon"]].assign(color="#1d2bd8", size=8))
    if comps is not None and not comps.blocks.empty and not flat_mode:
        pts.append(comps.blocks[["lat", "lon"]].assign(color="#eb8235", size=25))
    st.map(pd.concat(pts), latitude="lat", longitude="lon", color="color", size="size", zoom=14)
    st.caption("Red: the building · blue: flat sales in radius · orange: whole-building sales within 2 km")

with info_box:
    st.markdown("**Nearby flat sales (DVF)**")
    if cstats["n"]:
        st.markdown(f"### €{cstats['median']:,.0f}/m²")
        st.caption(f"Median of {cstats['n']} sales ({cstats['first']} to {cstats['last']}). "
                   f"Middle 50 %: €{cstats['p25']:,.0f}–{cstats['p75']:,.0f}/m².")
        if cstats.get("median_12m"):
            st.caption(f"Last 12 months: median {eur(cstats['median_12m'])}/m² on {cstats['n_12m']} sales.")
    else:
        st.write("No comparable sales found.")

    st.markdown("**Energy certificates (ADEME DPE)**")
    if dsum["n"] and dsum["match"] == "nearby":
        st.warning("No certificate is registered for this address. Ratings of neighbouring buildings "
                   "(within ~25 m) are shown for context only — ask the seller for this building's DPE.")
        for a in dsum.get("by_address", [])[:4]:
            st.caption(f"{a['address']}: {a['n']} certificate{'s' if a['n'] != 1 else ''}, mostly {a['typical']}")
    elif dsum["n"]:
        counts = dsum["counts"]
        st.write(" · ".join(f"{k}: {v}" for k, v in counts.items() if v) +
                 f"  —  {dsum['n']} flats, matched by {'exact address' if dsum['match'] == 'address' else 'nearby points'}")
        st.caption(f"Most common rating {dsum['typical']}, worst {dsum['worst']}, "
                   f"{dsum['share_fg']:.0%} of certified flats rated F or G.")
    else:
        st.write("No certificates found for this address.")

    st.markdown("**Rent cap (encadrement des loyers)**")
    if caps is not None:
        st.caption(f"Quartier {caps['nom_quartier'].iloc[0]}, {int(caps['annee'].iloc[0])} values, €/m²/month. "
                   f"Rent control runs to {regulation.RENT_CONTROL_END}.")
    else:
        st.write("Not available (outside Paris, or source down).")

# ---------------------------------------------------------------- 3 · the building
st.divider()
st.header("2 · The flat" if flat_mode else "2 · The building")
b1, b2, b3 = st.columns([1, 1.3, 1])
with b1:
    year_built = st.number_input("Year built", 1700, 2026, yb_found or 1910, 1,
                                 help=(f"Year {yb_source}." if yb_found else
                                       "Default value — no public record found; take it from the listing."))
    st.caption((f"Year {yb_source}" + (f" · {bld['dwellings']} dwellings, {bld['levels']} levels"
                                       if bld.get("dwellings") and bld.get("levels") else ""))
               if yb_found else "Default — check the listing")
    era = regulation.construction_era(int(year_built))
    furnished = st.checkbox("Let furnished", False)
    dpe_default = flat_dpe or (dsum.get("typical") if dsum["n"] and dsum["match"] == "address" else "D")
    dpe_choice = st.selectbox("DPE rating used in the model", list("ABCDEFG"), index="ABCDEFG".index(dpe_default),
                              help=("Building certificates suggest this; use the flat's own DPE." if flat_mode else
                                    "Pre-filled with the most common rating among the building's certificates."))
with b2:
  if flat_mode:
    mix = pd.DataFrame([{"rooms": flat_rooms, "count": 1, "avg_m2": flat_m2}])
    st.markdown(f"**Flat**  \n{flat_rooms} rooms · {flat_m2:,.0f} m²")
    area, units = flat_m2, 1
  else:
    est_mix = units.unit_mix_from_dpe(dpe_records)
    st.markdown("Unit mix")
    st.caption(f"Estimated from {len(known_dpe)} certified flats at this address (rooms from surface) — "
               "check against the rent roll." if est_mix is not None else
               "Example mix — replace with the seller's rent roll.")
    mix = st.data_editor(est_mix if est_mix is not None else
                         pd.DataFrame([{"rooms": 1, "count": 4, "avg_m2": 25}, {"rooms": 2, "count": 4, "avg_m2": 42},
                                       {"rooms": 3, "count": 2, "avg_m2": 66}]),
                         num_rows="dynamic", hide_index=True, key=f"mix_{addr.ban_id}",
                         column_config={"rooms": st.column_config.NumberColumn("Rooms", min_value=1, max_value=8),
                                        "count": st.column_config.NumberColumn("Units", min_value=0),
                                        "avg_m2": st.column_config.NumberColumn("Avg m²", min_value=5)},
                         width="stretch")
    mix = mix.dropna()
    area = float((mix["count"] * mix["avg_m2"]).sum())
    units = int(mix["count"].sum())
    st.caption(f"{units} units · {area:,.0f} m²")
with b3:
    bc = rentcap.building_cap(caps, mix, era, furnished) if caps is not None and area else {"cap_m2": None}
    if bc.get("cap_m2"):
        st.metric("Legal max rent" + ("" if flat_mode else " (area-weighted)"), f"€{bc['cap_m2']:.2f}/m²",
                  help="Sum of each unit's cap (loyer de référence majoré × m²) ÷ total area.")
        st.caption(f"Reference rent €{bc['ref_m2']:.2f}/m² · max €{bc['max_monthly_rent']:,.0f}/month "
                   f"{'for this flat, excl. charges' if flat_mode else 'for the building'}")
    rent_default = round(bc["ref_m2"], 2) if bc.get("ref_m2") else 30.0
    rent_m2 = st.number_input("In-place rent (€/m²/month, average)", 5.0, 80.0, float(rent_default), 0.5,
                              help="From the seller's rent roll. Pre-filled with the reference rent.")
    if bc.get("cap_m2") and rent_m2 > bc["cap_m2"]:
        st.error(f"Above the legal cap: the model cuts rent to €{bc['cap_m2']:.2f}/m².")

if bc.get("lines"):
    with st.expander("Rent cap by unit type"):
        st.dataframe(pd.DataFrame(bc["lines"]).rename(columns={
            "rooms": "Rooms", "units": "Units", "avg_m2": "Avg m²", "ref_eur_m2": "Ref €/m²",
            "cap_eur_m2": "Cap €/m²", "max_rent_per_unit": "Max rent/unit €"}), hide_index=True)

ox = (assumptions.default_opex_flat if flat_mode else assumptions.default_opex)(area or 1, rent_m2)
opex_box = st.expander(f"Operating costs, year 1: about {eur(sum(x.value for x in ox.values()))} "
                       "(rules of thumb — open to replace with the seller's figures)")
o1, o2, o3, o4 = opex_box.columns(4)
tf = o1.number_input("Taxe foncière €", 0.0, value=float(ox["taxe_fonciere"].value), step=500.0, help=ox["taxe_fonciere"].source)
ins = o2.number_input("Insurance €", 0.0, value=float(ox["insurance"].value), step=100.0, help=ox["insurance"].source)
mnt = o3.number_input("Maintenance €", 0.0, value=float(ox["maintenance"].value), step=500.0, help=ox["maintenance"].source)
nrc = o4.number_input("Non-recoverable charges €", 0.0, value=float(ox["non_recoverable"].value), step=500.0,
                      help=ox["non_recoverable"].source)

if not flat_mode and bld.get("dwellings") and units and abs(units - bld["dwellings"]) > 0.2 * bld["dwellings"]:
    st.warning(f"The national building database records {bld['dwellings']} dwellings at this address; "
               f"your unit mix has {units}. Check the rent roll — or whether the address covers several buildings.")

prop = Property(area_m2=area or 1, rent_m2=rent_m2, dpe=dpe_choice, taxe_fonciere=tf, insurance=ins,
                maintenance=mnt, non_recoverable=nrc, rent_cap_m2=bc.get("cap_m2"))

# ---------------------------------------------------------------- 4 · scenario
st.divider()
st.header("3 · Your scenario")
data_disc = comps.block_discount() if comps is not None else None
if flat_mode:
    disc = 0.0
else:
    disc = st.slider("Block discount vs flat prices %", 0, 40,
                     int(round(min(max(data_disc, 0.05), 0.35) * 100)) if data_disc is not None else 15,
                     help=("Measured here: whole buildings within 2 km sold "
                           f"{data_disc:.0%} below single flats." if data_disc is not None else
                           "Too few whole-building sales nearby to measure it; market reports put it at 15–25 % in Paris.")) / 100
iy = assumptions.implied_yields(bc.get("ref_m2"), cstats.get("median"), block_discount=disc)
sp = assumptions.suggested_price(cstats.get("median"), area, block_discount=disc)
ey_default = round(iy["block_net"] * 100, 2) if iy["block_net"] else 3.5

pk = profile_name  # widget keys include the profile, so switching profile resets these inputs
s1, s2, s3, s4 = st.columns(4)
if find_price:
    price = float(sp.value or 3_000_000)
    s1.text_input("Purchase price €", "worked out below", disabled=True,
                  help="Switch the sidebar to “Test a price I enter” to type one.")
else:
    price = s1.number_input("Purchase price €", 10_000.0, 100_000_000.0, float(sp.value or 3_000_000), 10_000.0,
                            help=f"Suggested: {sp.source}")
target = s2.number_input("Target IRR %", 0.0, 30.0, prof.target_irr * 100, 0.5, key=f"tg_{pk}") / 100
hold = s3.number_input("Holding period (years)", 1, 10, prof.hold, key=f"hd_{pk}")
ey = s4.number_input("Exit yield %", 1.0, 10.0, float(ey_default), 0.05,
                     help=("Pre-filled with the implied net yield for a whole building: reference rent × 12 ÷ median "
                           "flat €/m², less ~27 % costs, adjusted for the block discount — so no yield "
                           "compression is assumed" if iy["net"] else "No market data: default 3.5 %")) / 100
s5, s6, s7, s8 = st.columns(4)
ltv = s5.number_input("Loan-to-value %", 0.0, 100.0, prof.ltv * 100, 5.0, key=f"lv_{pk}") / 100
rate = s6.number_input("Interest rate %", 0.0, 15.0, prof.rate * 100, 0.1, key=f"rt_{pk}") / 100
term = s7.number_input("Loan term (years)", 5, 30, prof.term, key=f"tm_{pk}")
growth = s8.number_input("Rent growth (IRL) %", -5.0, 10.0, 2.0, 0.25) / 100
with st.expander("More assumptions"):
    m1, m2, m3, m4 = st.columns(4)
    vac = m1.number_input("Vacancy & credit loss %", 0.0, 50.0, 3.0, 0.5) / 100
    acq = m2.number_input("Acquisition costs %", 0.0, 15.0, regulation.DEFAULT_ACQ_COSTS * 100, 0.1) / 100
    sell = m3.number_input("Selling costs %", 0.0, 10.0, 2.0, 0.5) / 100
    mgmt = m4.number_input("Management fee % of EGI", 0.0, 20.0, 7.0, 0.5) / 100
renovate, reno_cost = False, 0.0
if dpe_choice in regulation.BAN_YEAR:
    r1, r2 = st.columns([1, 1])
    renovate = r1.checkbox(f"Renovate from {dpe_choice} to D in year 1")
    reno_cost = r2.number_input("Renovation cost to D, €/m²", 0.0, 2000.0,
                                float(regulation.RENO_COST_TO_D[dpe_choice]), 25.0, key=f"reno_{dpe_choice}",
                                help="Typical Paris costs to reach D: about €150/m² from E, €250 from F, €400 from G. "
                                     "If you do not renovate, the next buyer deducts this at exit.")

scn = Scenario(price=price, acq_costs=acq, target_irr=target, hold=int(hold), ltv=ltv, rate=rate, term=int(term),
               rent_growth=growth, vacancy=vac, mgmt_fee=mgmt, exit_yield=ey, selling_costs=sell,
               renovate=renovate, reno_cost_m2=reno_cost,
               exit_reno_cost_m2=reno_cost if dpe_choice in regulation.BAN_YEAR else None)
best = engine.max_price_for_target(prop, scn)
if find_price and best:
    price = best
    scn = replace(scn, price=best)
res = engine.run(prop, scn)

# ---------------------------------------------------------------- 5 · results
def card(col, title: str, value: str, sub: str = "", color: str | None = None) -> None:
    with col.container(border=True):
        st.caption(title)
        st.markdown(f"### :{color}[{value}]" if color else f"### {value}")
        if sub:
            st.markdown(sub)


def years_txt(n) -> str:
    return "not within 30 years" if n is None else f"{n} year{'s' if n != 1 else ''}"


def signed(v) -> str:
    return ("+" if v >= 0 else "") + eur(v)


st.divider()
st.header("4 · The answers")
r1 = res.rows[0]
cash_in = res.equity + res.capex
monthly = (r1.noi - res.debt_service) / 12
principal_m = (res.debt_service - res.loan * rate) / 12 if res.loan else 0.0
profit = sum(res.levered_cf)
back_sale, back_cash = engine.payback_years(prop, scn)
meets = res.levered_irr is not None and res.levered_irr >= target

if find_price and best:
    lead = (f"To earn {pct(target)} a year, pay at most **{eur(best)}** ({eur(best / area)}/m²). At that price you "
            f"need **{eur(cash_in)}** in cash")
elif find_price:
    lead = (f"No price reaches a {pct(target)} return: the rent cannot carry it. At the market price of "
            f"**{eur(price)}** you need **{eur(cash_in)}** in cash")
else:
    lead = f"At **{eur(price)}** you need **{eur(cash_in)}** in cash"
st.info(f"{lead}. Year 1 brings **{signed(monthly)} a month**, and you get your money back in "
        f"**{years_txt(back_sale)}** (selling). Selling after {int(hold)} years makes **{signed(profit)}** in total "
        f"({pct(res.levered_irr)} a year, {'meeting' if meets else 'below'} your {pct(target)} target). Pre-tax.")

k = st.columns(3)
card(k[0], "① Cash you need", eur(cash_in),
     f"Down payment and notary fees {eur(res.equity)}" + (f" + works {eur(res.capex)}" if res.capex else ""))
card(k[1], "② Monthly cash flow, year 1", signed(monthly),
     f"Rent collected {eur(r1.egi / 12)} − loan {eur(res.debt_service / 12)} − costs {eur(r1.opex / 12)}."
     + (f" About {eur(principal_m)} of the loan payment repays principal, which you get back when you sell."
        if principal_m > 0 else ""),
     "green" if monthly >= 0 else "red")
card(k[2], "③ Years to get your money back", years_txt(back_sale),
     f"Selling in that year returns more than you put in. From rent alone, without selling: {years_txt(back_cash)}. "
     f"Value at sale assumed from a {pct(ey, 2)} exit yield: {eur(res.exit_value)} after {int(hold)} years.")
k = st.columns(3)
card(k[0], f"④ Total profit if you sell after {int(hold)} years", signed(profit),
     f"After the cash you put in, loan, costs and the sale. {pct(res.levered_irr)} a year "
     f"(target {pct(target)}).", "green" if profit >= 0 else "red")
if best:
    gap_txt = (f"Your price is {pct(price / best - 1)} {'above' if price > best else 'below'} it."
               if not find_price else "This is the price used on this page.")
    vs_mkt = f" Nearby flats sell at {eur(cstats['median'])}/m²." if cstats["n"] else ""
    card(k[1], f"⑤ Highest price for a {pct(target)} return", eur(best),
         f"{eur(best / area)}/m². {gap_txt}{vs_mkt}", "green" if price <= best else "red")
else:
    card(k[1], f"⑤ Highest price for a {pct(target)} return", "none",
         "No price in the tested range reaches the target with this rent.", "red")
if res.rating_used in regulation.BAN_YEAR:
    rules_txt = ("Rent is frozen (no indexation). " if res.rent_frozen else "") + \
                (f"New leases are banned from {res.ban_year}." if res.ban_year else "")
    if renovate:
        dpe_sub = f"Renovating from {dpe_choice} to D in year 1 costs {eur(res.capex)}."
    else:
        dpe_sub = (f"{rules_txt} Renovating to D would cost about {eur(reno_cost * area)} today; "
                   f"a buyer at exit deducts {eur(res.brown_discount)} for it.")
    card(k[2], "⑥ Energy rating (DPE)", f"{res.rating_used}" if not renovate else f"{dpe_choice} → D", dpe_sub,
         None if renovate else "orange")
else:
    card(k[2], "⑥ Energy rating (DPE)", res.rating_used,
         "No rent freeze or letting ban applies to this rating." + (f" (Renovated from {dpe_choice}.)" if renovate else ""),
         "green")
if profile_name == "Private investor":
    st.caption("Before income tax. For a private landlord, tax on rent (micro-foncier, régime réel, LMNP…) can "
               "change the result a lot; it is not modelled here.")

with st.expander("Professional metrics: IRR, NPV, DSCR, yearly cash flow and sensitivity"):
    k = st.columns(4)
    k[0].metric("Gross yield", pct(res.gross_yield, 2))
    k[1].metric("Net initial yield", pct(res.net_initial_yield, 2),
                "below cost of debt" if res.net_initial_yield < rate else "above cost of debt",
                delta_color="inverse" if res.net_initial_yield < rate else "normal")
    k[2].metric("DSCR year 1", f"{res.dscr:.2f}x" if res.dscr else "no debt", help="Banks usually want ≥ 1.20x")
    k[3].metric("Cash-on-cash year 1", pct(res.cash_on_cash))
    k = st.columns(4)
    k[0].metric("Unlevered IRR", pct(res.unlevered_irr))
    k[1].metric("Levered IRR", pct(res.levered_irr))
    k[2].metric("Equity multiple", f"{res.equity_multiple:.2f}x")
    k[3].metric(f"NPV at {pct(target)}", f"{'−' if res.npv < 0 else ''}€{abs(res.npv) / 1000:,.0f}k")
    if cstats["n"] and iy["gross"]:
        st.caption(f"Your price is {eur(price / area)}/m² vs a nearby flat median of {eur(cstats['median'])}/m² "
                   f"({pct(price / area / cstats['median'] - 1)}). Implied market gross yield "
                   f"{pct(iy['gross'], 2)}, net {pct(iy['net'], 2)}.")
    cf = pd.DataFrame([{"Year": r.year, "Rent (GPR)": r.gpr, "Vacancy": r.vacancy, "Opex": -r.opex, "NOI": r.noi,
                        "Debt service": -r.debt_service, "CapEx": -r.capex, "To equity": r.cf_equity}
                       for r in res.rows])
    st.dataframe(cf.style.format({c: (lambda v: eur(v) if abs(v) >= 0.5 else "–") for c in cf.columns
                                  if c not in ("Year", "Vacancy")} | {"Vacancy": "{:.1%}", "Year": "{}"}),
                 hide_index=True, width="stretch")
    st.caption(f"Equity in {eur(res.equity)} · loan {eur(res.loan)} · exit value {eur(res.exit_value)}"
               + (f" (after {eur(res.brown_discount)} of works the next buyer deducts for DPE {res.rating_used})"
                  if res.brown_discount else "")
               + f" · loan repaid at exit {eur(res.loan_balance_exit)}. Pre-tax, annual payments.")
    st.markdown("**Sensitivity: levered IRR by price and exit yield**")
    prices = [round(price * f, -4) for f in (0.85, 0.9, 0.95, 1.0, 1.05)]
    eys = [round(ey + d, 4) for d in (-0.005, -0.0025, 0, 0.0025, 0.005)]
    grid = pd.DataFrame(engine.sensitivity(prop, scn, prices, eys), index=[eur(p) for p in prices],
                        columns=[pct(e, 2) for e in eys])
    st.dataframe(grid.style.format(lambda v: pct(v)).map(
        lambda v: f"background-color: {'#c6efce' if v is not None and v >= target else '#ffc7ce'}"), width="stretch")

if comps is not None and not comps.blocks.empty and not flat_mode:
    st.subheader("Whole-building sales nearby")
    st.dataframe(comps.blocks.drop(columns=["lat", "lon"]).rename(columns={
        "date": "Date", "address": "Address", "price": "Price €", "n_apts": "Flats", "apt_area": "m²",
        "eur_m2": "€/m²", "dist_m": "Distance m"}).style.format(
        {"Price €": "{:,.0f}", "m²": "{:,.0f}", "€/m²": "{:,.0f}", "Distance m": "{:,.0f}", "Date": "{:%Y-%m-%d}"}),
        hide_index=True, width="stretch")

with st.expander("How the inputs were pre-filled, and limits"):
    st.markdown(f"""
- **Price** — {sp.source}.
- **Exit yield** — net yield implied by reference rent and flat prices, adjusted by the same block discount as
  the price, so entry and exit are priced on the same basis.
- **DPE** — most common rating among certificates registered at this address since July 2021; a collective DPE
  for the whole building, if one exists, should replace it.
- **Rent cap** — Ville de Paris reference rents for the quartier, unit type and construction era ({era}).
- **Operating costs** — rules of thumb until the seller's tax notice and service-charge accounts are in.
- **Energy rating at exit** — a building still rated E–G is valued as if renovated to D, less the works.
- **Not modelled** — income tax, unit-by-unit lease expiries, MaPrimeRénov' aid.
- Rules as of December 2026: ban on new leases G 2025 / F 2028 / E 2034; F–G rent freeze; rent control to {regulation.RENT_CONTROL_END}.
""")

# ---------------------------------------------------------------- export
inputs = {"Purchase price": (price, report.EUR), "Area m²": (area, "#,##0"), "Units": (units, "0"),
          "Year built": (int(year_built), "0"), "DPE rating": (dpe_choice, None),
          "In-place rent €/m²/month": (rent_m2, "0.00"), "Legal max rent €/m²/month": (bc.get("cap_m2"), "0.00"),
          "Target IRR": (target, report.PCT), "Holding period (years)": (int(hold), "0"),
          "Loan-to-value": (ltv, report.PCT), "Interest rate": (rate, report.PCT), "Loan term": (int(term), "0"),
          "Rent growth": (growth, report.PCT), "Vacancy": (vac, report.PCT), "Exit yield": (ey, report.PCT),
          "Acquisition costs": (acq, report.PCT), "Selling costs": (sell, report.PCT),
          "Renovate in year 1": ("yes" if renovate else "no", None)}
results = {"Maximum price for target": (best, report.EUR), "Gross yield": (res.gross_yield, report.PCT),
           "Net initial yield": (res.net_initial_yield, report.PCT), "DSCR year 1": (res.dscr, "0.00x"),
           "Cash-on-cash year 1": (res.cash_on_cash, report.PCT), "Unlevered IRR": (res.unlevered_irr, report.PCT),
           "Levered IRR": (res.levered_irr, report.PCT), "Equity multiple": (res.equity_multiple, "0.00x"),
           "NPV at target": (res.npv, report.EUR), "Exit value": (res.exit_value, report.EUR),
           "Nearby flat median €/m²": (cstats.get("median"), report.EUR)}
notes = ["Sources: DVF géolocalisées (DGFiP/Etalab); ADEME DPE logements existants; Ville de Paris – encadrement "
         "des loyers; BDNB (CSTB); IGN Géoplateforme geocoding.",
         "Pre-tax, annual periods. Operating costs are rules of thumb unless replaced with the seller's figures.",
         "DVF covers the last five years and excludes sales of company shares; whole-building sales are a sample.",
         f"Rules as of December 2026: new leases banned G 2025 / F 2028 / E 2034; F–G rent freeze; rent control "
         f"to {regulation.RENT_CONTROL_END}."]
xlsx = report.build(addr.label, mode, profile_name, inputs, results, cf,
                    grid.rename(columns=lambda c: c), comps_used, notes)
st.download_button("Download this analysis (Excel)", xlsx, file_name="underwriting.xlsx",
                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
