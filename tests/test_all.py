"""Run with:  python -m pytest -q"""
import pandas as pd
import pytest

from underwriter import dpe, dvf, engine, geocode, rentcap, sample
from underwriter.engine import Property, Scenario


def demo_property():
    # Same building and assumptions as Paris_Underwriting_Demo.xlsx
    return Property(area_m2=400, rent_m2=30, dpe="D", taxe_fonciere=12000, insurance=3000,
                    maintenance=6000, non_recoverable=4000, rent_cap_m2=32)


def test_engine_matches_excel():
    r = engine.run(demo_property(), Scenario(price=3_000_000))
    assert r.levered_irr == pytest.approx(0.0331877, abs=1e-6)     # Excel: Returns!B16
    assert r.unlevered_irr == pytest.approx(0.0348494, abs=1e-6)
    assert r.equity_multiple == pytest.approx(1.173894, abs=1e-5)
    assert r.dscr == pytest.approx(1.209369, abs=1e-5)
    assert r.npv == pytest.approx(-395249.68, abs=1)
    assert r.rows[0].noi == pytest.approx(104902.4, abs=0.1)


def test_max_price_matches_sensitivity_grid():
    s = Scenario(price=3_000_000)
    best = engine.max_price_for_target(demo_property(), s)
    # Excel sensitivity: €2.6m at 3.50 % exit yield gives 8.12 %, so the break-even is just above €2.6m
    assert 2_600_000 < best < 2_620_000


def test_rent_freeze_and_ban():
    p = demo_property()
    p.dpe = "F"
    r = engine.run(p, Scenario(price=3_000_000, hold=5))
    assert r.rent_frozen and r.ban_year == 2028
    assert r.rows[1].gpr == pytest.approx(r.rows[0].gpr)          # no indexation
    assert r.rows[1].vacancy > r.rows[0].vacancy                  # 2028: units cannot be re-let
    r2 = engine.run(p, Scenario(price=3_000_000, renovate=True, reno_cost_m2=450))
    assert r2.rating_used == "D" and r2.capex == 180_000


def test_rent_capped():
    p = demo_property()
    p.rent_m2 = 40
    assert engine.run(p, Scenario(price=3_000_000)).rent_used_m2 == 32


def test_geocode_parse():
    a = geocode.parse_features(sample.geocode_json())[0]
    assert a.citycode == "75111" and a.department == "75" and a.ban_id.startswith("75111_")


def test_dvf_sales_and_comps():
    sales = dvf.to_sales(sample.dvf_rows())
    assert sales["id_mutation"].is_unique
    c = dvf.find_comps(sales, sample.LAT, sample.LON, radius_m=500)
    st = c.stats()
    assert st["n"] > 50 and 8_000 < st["median"] < 12_500
    assert len(c.blocks) >= 1 and (c.blocks["n_apts"] >= 5).all()
    assert (c.flats["dist_m"] <= 500).all()


def test_dpe_fields_and_summary():
    f = dpe.resolve_fields([s["key"] for s in sample.dpe_schema()["schema"]])
    assert f["label"] == "etiquette_dpe" and f["ban_id"] == "identifiant_ban"
    df = dpe.to_frame(sample.dpe_lines()["results"], f)
    s = dpe.DpeLookup(df, "address").summary()
    assert s["n"] >= 1 and s["worst"] in "ABCDEFG"


def test_dpe_fields_old_style_names():
    f = dpe.resolve_fields(["Etiquette_DPE", "Date_établissement_DPE", "Identifiant__BAN", "Adresse_(BAN)"])
    assert f["label"] == "Etiquette_DPE" and f["ban_id"] == "Identifiant__BAN" and f["address"] == "Adresse_(BAN)"


def test_rentcap_parse_and_building_cap():
    t = rentcap.parse(sample.rentcap_json()["results"])
    assert t["annee"].unique().tolist() == [2026]
    cap1 = rentcap.cap_for(t, 1, "Avant 1946")
    assert cap1 and cap1 > rentcap.cap_for(t, 3, "Avant 1946")
    mix = pd.DataFrame([{"rooms": 1, "count": 4, "avg_m2": 25}, {"rooms": 2, "count": 4, "avg_m2": 42},
                        {"rooms": 3, "count": 2, "avg_m2": 66}])
    b = rentcap.building_cap(t, mix, "Avant 1946")
    assert b["area"] == 400 and b["cap_m2"] > b["ref_m2"]


def test_flat_size_filter():
    sales = dvf.to_sales(sample.dvf_rows())
    c = dvf.find_comps(sales, sample.LAT, sample.LON, radius_m=500, size_m2=40)
    assert c.stats()["n"] > 10
    assert c.flats["apt_area"].between(24, 64).all()


def test_single_flat_run():
    p = Property(area_m2=42, rent_m2=31, dpe="D", taxe_fonciere=1300, insurance=150,
                 maintenance=420, non_recoverable=500, rent_cap_m2=37.2)
    r = engine.run(p, Scenario(price=432_000, ltv=0.8, exit_yield=0.0264))
    assert r.dscr < 1 and r.levered_irr is not None


def test_block_discount_measured():
    c = dvf.find_comps(dvf.to_sales(sample.dvf_rows()), sample.LAT, sample.LON, 500, min_block_units=5)
    d = c.block_discount(min_blocks=3)
    assert d is not None and 0.0 < d < 0.4


def test_dpe_nearby_lists_addresses():
    f = dpe.resolve_fields([s["key"] for s in sample.dpe_schema()["schema"]])
    lines = sample.dpe_lines()["results"]
    for i, l in enumerate(lines):
        l["adresse_ban"] = "18 Rue Pache 75011 Paris" if i % 2 else "12 Rue Saint-Maur 75011 Paris"
    s = dpe.DpeLookup(dpe.to_frame(lines, f), "nearby").summary()
    assert {a["address"] for a in s["by_address"]} == {"18 Rue Pache 75011 Paris", "12 Rue Saint-Maur 75011 Paris"}


def test_profiles_sane():
    from underwriter.profiles import PROFILES, DEFAULT_FOR_MODE
    for p in PROFILES.values():
        assert 0 < p.target_irr < 0.3 and 1 <= p.hold <= 10 and 0 <= p.ltv <= 1 and p.term <= 25
    assert set(DEFAULT_FOR_MODE.values()) <= set(PROFILES)


def test_units_at_address():
    from underwriter import units
    sales = dvf.to_sales(sample.dvf_rows())
    a = geocode.parse_features(sample.geocode_json())[0]
    f = units.dvf_flats_at(sales, a.housenumber, a.street, a.citycode)
    assert len(f) == 3 and set(f["apt_area"]) == {41, 27, 63}
    fields = dpe.resolve_fields([c["key"] for c in sample.dpe_schema()["schema"]])
    recs = dpe.to_frame(sample.dpe_lines()["results"], fields)
    assert units.year_built(recs) == 1910
    mix = units.unit_mix_from_dpe(recs)
    assert mix["count"].sum() == len(units.dpe_flats(recs))
    opts = units.flat_options(f, units.dpe_flats(recs))
    assert opts and all(o["m2"] > 0 and o["rooms"] >= 1 for o in opts)


def test_street_normalisation():
    from underwriter.units import norm_street
    assert norm_street("Rue Saint-Maur") == norm_street("RUE ST MAUR")
    assert norm_street("Boulevard de Grenelle") == norm_street("BD DE GRENELLE")
    assert norm_street("Rue d'Avron") == norm_street("RUE D AVRON")
    assert norm_street("Rue des Cévennes") == norm_street("RUE DES CEVENNES")


def test_bdnb_parse():
    from underwriter import bdnb
    rows = [{"batiment_groupe_id": "a", "ffo_bat_annee_construction": 1905, "ffo_bat_nb_log": 12, "ffo_bat_nb_niveau": 6},
            {"batiment_groupe_id": "b", "annee_construction": "1930", "nb_log": 3, "nb_niveau": 2}]
    r = bdnb.parse(rows)
    assert r["year_built"] == 1905 and r["dwellings"] == 15 and r["levels"] == 6
    assert bdnb.parse([])["year_built"] is None


def test_brown_exit_and_renovation_order():
    from underwriter.regulation import RENO_COST_TO_D
    for dpe_, worse in (("F", True), ("G", True)):
        p = demo_property(); p.dpe = dpe_
        no = engine.run(p, Scenario(price=2_600_000))
        yes = engine.run(p, Scenario(price=2_600_000, renovate=True, reno_cost_m2=RENO_COST_TO_D[dpe_]))
        assert no.brown_discount > 0 and yes.brown_discount == 0
        assert (no.levered_irr or -1) < yes.levered_irr      # leaving F/G unrenovated must not look better
    assert engine.run(demo_property(), Scenario(price=3_000_000)).brown_discount == 0


def test_excel_report_builds():
    import io
    from openpyxl import load_workbook
    from underwriter import report
    cf = pd.DataFrame({"Year": [2027], "NOI": [100.0], "Vacancy": [0.03]})
    sens = pd.DataFrame([[0.05]], index=["€1"], columns=["3.00%"])
    b = report.build("x", "Whole building", "p", {"Price": (1.0, report.EUR)}, {"IRR": (0.05, report.PCT)},
                     cf, sens, pd.DataFrame({"Price €": [1.0]}), ["note"])
    wb = load_workbook(io.BytesIO(b))
    assert wb.sheetnames == ["Summary", "Cash flow", "Sensitivity", "Comparable sales", "Sources & limits"]


def test_payback_years():
    from underwriter.engine import Property, Scenario, payback_years, run
    p = Property(area_m2=50, rent_m2=30, dpe="D", taxe_fonciere=1000, insurance=300, maintenance=500, non_recoverable=500)
    s = Scenario(price=500_000, ltv=0.6, rate=0.035, term=20, hold=10, exit_yield=0.035)
    with_sale, cash_only = payback_years(p, s)
    assert with_sale is not None
    assert sum(run(p, s.__class__(**{**s.__dict__, "hold": with_sale})).levered_cf) >= 0
    if with_sale > 1:
        assert sum(run(p, s.__class__(**{**s.__dict__, "hold": with_sale - 1})).levered_cf) < 0
    assert cash_only is None or cash_only >= 1


def test_no_debt_service_after_term():
    from underwriter.engine import Property, Scenario, run
    p = Property(area_m2=50, rent_m2=30, dpe="D", taxe_fonciere=1000, insurance=300, maintenance=500, non_recoverable=500)
    r = run(p, Scenario(price=500_000, ltv=0.6, rate=0.035, term=5, hold=8, exit_yield=0.035))
    assert r.rows[4].debt_service > 0 and r.rows[5].debt_service == 0
