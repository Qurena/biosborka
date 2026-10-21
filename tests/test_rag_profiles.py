import pytest

from experiments.payment_context import payment_context
from experiments.profiles import build_profile, profile_text


def test_unknown_person_role_and_geography_do_not_become_business_intent():
    company = {"SYNTHETIC_U": "fixture-a", "MAINOKVED_NAME": "Производство стали"}
    first = build_profile(company, {"SYNTHETIC_F": "person-a", "CityName": "Москва"})
    second = build_profile(company, {"SYNTHETIC_F": "person-b", "CityName": "Омск"})
    assert first["recipient_role"] is None
    assert profile_text(first) == profile_text(second)
    with pytest.raises(ValueError, match="explicit selection"):
        build_profile(company, role="Собственник")


def test_technical_ids_products_and_revenue_do_not_pollute_retrieval():
    first = build_profile({"MAINOKVED_NAME": "Производство стали", "REVENUE_COMPANY": "1000"})
    second = build_profile(
        {
            "MAINOKVED_NAME": "Производство стали",
            "SYNTHETIC_U": "changed-id",
            "REVENUE_COMPANY": "16000000000",
            "GROUP_ID": "group-a",
            "CL_PRODUCT_LOA_MARK": "1",
        }
    )
    assert first["revenue_2025_rub"] is None
    assert second["revenue_2025_rub"] == 16_000_000_000
    assert second["known_products"] == ["кредитование"]
    assert profile_text(first) == profile_text(second)


def test_no_industry_no_invented_profile_and_service_location_is_explicit():
    assert profile_text(build_profile({"SYNTHETIC_U": "empty"})) == ""
    profile = build_profile({"MAINOKVED_NAME": "Производство стали", "CityName": "Москва"})
    assert "банковского обслуживания" in profile_text(profile, "business")


def test_self_transfers_and_missing_counterparties_do_not_inflate_sector_exposure():
    rows = [
        {"PAYER": "a", "BENEFICIARY": "a", "PAY_AMT": "820", "PAY_CNT": "3"},
        {"PAYER": "a", "BENEFICIARY": "b", "PAY_AMT": "120", "PAY_CNT": "40"},
        {"PAYER": "a", "BENEFICIARY": "unknown", "PAY_AMT": "60", "PAY_CNT": "57"},
    ]
    context = payment_context(rows, ["a"], {"b": {"MAINOKVED_NAME": "Производство стали"}})["a"]
    outgoing = context["outgoing"]
    assert context["self_transfer_rub"] == 820
    assert outgoing["nonself_total_rub"] == 180
    assert outgoing["known_industry_amount_coverage"] == pytest.approx(2 / 3)
    assert outgoing["sector_shares_of_all_nonself_flow"][0]["share"] == pytest.approx(2 / 3)
    assert context["incoming"]["known_industry_amount_coverage"] is None
    with pytest.raises(ValueError, match="Duplicate"):
        payment_context(rows + [rows[1]], ["a"], {})


def test_actual_csv_float_flags_and_registration_are_preserved_without_trade_intent():
    profile = build_profile(
        {
            "MAINOKVED_NAME": "Торговля оптовая металлами и металлическими рудами",
            "CL_PRODUCT_RKO_MARK": "1.0",
            "CL_PRODUCT_LOA_MARK": "0.0",
            "CITY": "г. Москва",
            "REGION": "Москва",
            "FTS_FLAG": "1.0",
            "FTS_COUNTRY_NAME": "АЛЖИР, ЛИВАН",
        }
    )
    assert profile["known_products"] == ["РКО"]
    assert profile["company_city"] == "г. Москва"
    assert profile["customs_countries"] == ["АЛЖИР", "ЛИВАН"]
    assert profile_text(profile, "core") == "металлами и металлическими рудами"
    assert "экспорт" not in profile_text(profile, "countries")


def test_explicit_recipient_roles_are_separate_from_company_retrieval():
    row = {"MAINOKVED_NAME": "Торговля оптовая металлами и металлическими рудами"}
    ceo = build_profile(row, role="генеральный директор", role_source="explicit_demo_selection")
    cfo = build_profile(row, role="финансовый директор", role_source="explicit_demo_selection")
    assert ceo["recipient_role"] != cfo["recipient_role"]
    assert ceo["recipient_role_source"] == cfo["recipient_role_source"] == "explicit_demo_selection"
    assert profile_text(ceo) == profile_text(cfo)


def test_factual_profile_does_not_turn_customs_or_products_into_invented_exposure():
    profile = build_profile(
        {
            "MAINOKVED_NAME": "Производство стали",
            "CL_PRODUCT_LOA_MARK": "1.0",
            "FTS_FLAG": "0.0",
            "FTS_COUNTRY_NAME": "КИТАЙ",
        }
    )
    text = profile_text(profile, "facts")
    assert "кредитование" in text
    assert "КИТАЙ" not in text
    assert "потребность в новом продукте" in text
    profile["customs_flag"] = 1
    text = profile_text(profile, "facts")
    assert "КИТАЙ" in text
    assert "Направления торговли и валюты расчётов неизвестны" in text
