"""Read adapters against actual PostgreSQL, in a private disposable test schema."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.ml.backend import load_profile

pytestmark = pytest.mark.integration


@pytest.fixture
def ml_connection():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires a separate PostgreSQL test database")
    if not make_url(url).database.endswith("_test"):
        raise ValueError("ML integration tests only use a separate *_test database")
    schema = "test_ml_" + uuid4().hex
    engine = create_engine(url)
    with engine.connect() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        connection.execute(text(f'SET search_path TO "{schema}"'))
        connection.execute(
            text("""
            CREATE TABLE companies (
              synthetic_u text PRIMARY KEY, group_id text, cl_type text,
              mainokved_code text, mainokved_name text, revenue_company numeric(20,2),
              city text DEFAULT '', region text DEFAULT '', fts_flag bool DEFAULT false,
              fts_country_name text);
        """)
        )
        connection.execute(
            text("""
            CREATE TABLE payments (payer text, beneficiary text, pay_amt numeric(20,2),
                                   pay_cnt integer, PRIMARY KEY(payer,beneficiary));
        """)
        )
        connection.execute(
            text("""
            INSERT INTO companies
              (synthetic_u,group_id,cl_type,mainokved_code,mainokved_name,revenue_company)
            VALUES ('U_1','g','CLIENT','1','Fixture A',14000000000),
                   ('U_2','g','CLOSE_CLIENT','2','Fixture B',1100000000),
                   ('U_3','other','PROSPECT','3','Fixture C',1000);
        """)
        )
        connection.execute(
            text("""
            INSERT INTO payments VALUES
              ('U_1','U_1',100,1),('U_1','U_2',70,2),('U_2','U_1',10,1),
              ('U_1','U_3',30,3),('U_1','U_9999',20,1),('U_3','U_1',50,2),
              ('U_2','U_3',500,5);
        """)
        )
        connection.commit()
        try:
            yield connection
        finally:
            connection.rollback()
            connection.execute(text("SET search_path TO public"))
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            connection.commit()
    engine.dispose()


def test_group_profile_does_not_count_internal_flows_as_external_or_infer_roles(ml_connection):
    profile = load_profile(ml_connection, "U_1", "CEO")
    assert profile["group"]["large_business"] == "yes"
    assert profile["group"]["company_count"] == 2
    flows = profile["financial_links"]
    assert flows["covered_company_ids"] == ["U_1"]
    assert flows["self_transfer_rub"] == "100.00"
    assert flows["intragroup_rub"] == "80.00"
    assert flows["outgoing"]["amount_rub"] == "50.00"
    assert flows["outgoing"]["unknown_counterparty_amount_rub"] == "20.00"
    assert flows["incoming"]["amount_rub"] == "50.00"
    assert profile["profile_hash"] == load_profile(ml_connection, "U_1", "CFO")["profile_hash"]
    for identifier in ("U_2", "U_3", "U_9999", "U_428697"):
        with pytest.raises(ValueError):
            load_profile(ml_connection, identifier, "CEO")
