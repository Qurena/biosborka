"""Обогащение открытыми данными (ChEMBL, Europe PMC, Orange Book) — без сети, на подменённых
ответах. Проверяем разбор, выбор кандидатов и влияние на оценку."""

import io
import zipfile
from collections import Counter

from app.radar import enrich, scoring
from app.radar.models import Candidate
from app.radar.sources import chembl, europepmc, orangebook


def cand(
    cid="X1",
    name="testinib",
    aliases=("testinib", "TX-101"),
    modality="unknown",
    sponsor_classes=("INDUSTRY",),
    priority=50,
):
    return Candidate(
        id=cid,
        name=name,
        aliases=list(aliases),
        modality=modality,
        areas=["oncology"],
        conditions=["Cancer"],
        sponsors=["Acme"],
        sponsor_classes=list(sponsor_classes),
        countries=["US"],
        max_phase="Phase 2",
        trial_ids=[],
        event_ids=[],
        merge_evidence=[],
    )


def fake_fetch(routes):
    """routes: [(подстрока URL, ответ)] — первый совпавший ответ."""
    calls = []

    def fetch(url, cache=None):
        calls.append(url)
        for key, body in routes:
            if key in url:
                return body, "2026-11-30T10:00:00+00:00"
        return {}, "2026-11-30T10:00:00+00:00"

    fetch.calls = calls
    return fetch


MOL = {
    "molecules": [
        {
            "molecule_chembl_id": "CHEMBL1",
            "pref_name": "TESTINIB",
            "molecule_type": "Small molecule",
            "max_phase": "2.0",
            "first_approval": None,
            "molecule_synonyms": [{"molecule_synonym": "TX-101"}],
            "cross_references": [],
        }
    ]
}
MECH = {
    "mechanisms": [
        {
            "mechanism_of_action": "Kinase X inhibitor",
            "action_type": "INHIBITOR",
            "target_chembl_id": "CHEMBL_T",
            "molecule_chembl_id": "CHEMBL1",
        }
    ]
}
SAME = {"mechanisms": [{"molecule_chembl_id": i} for i in ("CHEMBL1", "C2", "C3", "C4")]}


def _mol(cid, name, phase, approved=None):
    return {
        "molecule_chembl_id": cid,
        "pref_name": name,
        "max_phase": phase,
        "first_approval": approved,
    }


OTHERS = {
    "molecules": [
        _mol("C2", "ALPHANIB", "4.0", 2015),
        _mol("C3", "BETANIB", "3.0"),
        _mol("C4", "GAMMANIB", "1.0"),
    ]
}
IN = "molecule.json?molecule_chembl_id__in"
BY_TEXT = [
    ("molecule/search", {"molecules": []}),
    ("mechanism_of_action__icontains", SAME),
    (IN, OTHERS),
]
PUBS = {
    "hitCount": 42,
    "resultList": {
        "result": [
            {
                "title": "Testinib in cancer",
                "journalTitle": "J Onc",
                "firstPublicationDate": "2026-10-01",
                "source": "MED",
                "id": "123",
            }
        ]
    },
}

ROUTES = [
    ("molecule/search", MOL),
    ("mechanism.json?molecule_chembl_id", MECH),
    ("mechanism.json?target_chembl_id", SAME),
    (IN, OTHERS),
    (
        "drug_indication",
        {"drug_indications": [{"mesh_heading": "Neoplasms", "max_phase_for_ind": "2.0"}]},
    ),
    ("europepmc", PUBS),
]


def test_find_molecule_matches_synonym_exactly():
    f = fake_fetch(ROUTES)
    assert chembl.find_molecule(["tx-101"], None, f)["molecule_chembl_id"] == "CHEMBL1"
    assert chembl.find_molecule(["other-999"], None, f) is None


def test_enrich_candidate_full_record():
    r = enrich.enrich_candidate(cand(), None, fake_fetch(ROUTES))
    assert r["chembl"]["modality"] == "small_molecule" and r["chembl"]["max_phase"] == 2.0
    comp = r["competitors"]
    assert comp["n_total"] == 3 and comp["n_late"] == 2 and comp["n_approved"] == 1
    assert [x["name"] for x in comp["top"]] == ["ALPHANIB", "BETANIB"]
    assert r["publications"]["count"] == 42
    assert r["publications"]["items"][0]["url"] == "https://europepmc.org/article/MED/123"
    assert r["indications"][0]["name"] == "Neoplasms"
    assert {s["name"] for s in r["sources"]} == {"ChEMBL", "Europe PMC"}
    assert not r["errors"]


def test_source_errors_are_recorded_not_raised():
    def broken(url, cache=None):
        raise TimeoutError("нет сети")

    r = enrich.enrich_candidate(cand(), None, broken)
    assert r["chembl"] is None and r["errors"]


def test_mechanism_from_inn_stem_when_chembl_has_none():
    r = enrich.enrich_candidate(
        cand(name="examplofexor", aliases=("examplofexor",)), None, fake_fetch(BY_TEXT)
    )
    assert r["competitors"]["from_text"] and r["competitors"]["moa"] == "агонист FXR"
    assert r["mechanisms"][0]["basis"].startswith("основа названия")


def test_mechanism_mined_from_trial_text():
    f = fake_fetch(BY_TEXT)
    r = enrich.enrich_candidate(
        cand(name="zz-777", aliases=("ZZ-777",)),
        None,
        f,
        texts=["ZZ-777 is an oral, selective PLK1 inhibitor"],
    )
    assert r["competitors"]["moa"] == "PLK1 inhibitor"
    assert any("icontains=PLK1" in u for u in f.calls)


def test_mine_mechanism_patterns():
    assert chembl.mine_mechanism(["a potent PLK1 inhibitor"]) == ("PLK1", "inhibitor")
    assert chembl.mine_mechanism(["an anti-CD20 antibody"]) == ("CD20", "antibody")
    assert chembl.mine_mechanism(["Phase 2 study of DNA damage"]) is None


def test_stem_mechanism():
    assert chembl.stem_mechanism("linafexor")[1] == "агонист FXR"
    assert chembl.stem_mechanism("ivarmacitinib")[1] == "ингибитор JAK"
    assert chembl.stem_mechanism("fexor") is None  # само окончание без основы
    assert chembl.stem_mechanism("zelicapavir") is None


def test_europepmc_query_skips_short_and_cyrillic():
    q = europepmc.query_for(["ab", "testinib", "тестиниб", "TX-101"])
    assert q == '"testinib" OR "TX-101"'
    assert europepmc.publications(["ab"], None, fake_fetch([]))["count"] == 0


def _orange_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "products.txt",
            "Ingredient~DF;Route~Trade_Name~Applicant~Strength~Appl_Type~"
            "Appl_No~Product_No\nTESTINIB~TABLET;ORAL~TESTIX~ACME~10MG~N~012345~001\n",
        )
        z.writestr(
            "patent.txt",
            "Appl_Type~Appl_No~Product_No~Patent_No~Patent_Expire_Date_Text~"
            "Drug_Substance_Flag~Drug_Product_Flag\n"
            "N~012345~001~1111111~Jan 1, 2031~Y~N\nN~012345~001~2222222~Jun 1, 2038~~Y\n",
        )
    return buf.getvalue()


def test_orange_book_parse_and_lookup():
    idx = orangebook.parse(_orange_zip())
    r = orangebook.lookup(idx, ["Testinib"])
    assert r["n_patents"] == 2 and r["last_expiry"] == "2038-06-01" and r["substance_patent"]
    assert r["trade_names"] == ["TESTIX"]
    assert orangebook.lookup(idx, ["nothing"]) is None


def test_select_takes_top_and_always():
    a, b, c = cand("A"), cand("B"), cand("C")
    scores = {"A": {"priority": 10}, "B": {"priority": 90}, "C": {"priority": 50}}
    ids = {x.id for x in enrich.select([a, b, c], scores, top_n=1, always={"A"})}
    assert ids == {"B", "A"}


def _score(c, enr):
    return scoring.score_candidate(
        c, [], scoring.load_profile(), Counter({("oncology", c.modality): 1}), {"enrichment": enr}
    )


def test_enrichment_fills_axes_with_plain_reasons():
    r = enrich.enrich_candidate(cand(modality="small_molecule"), None, fake_fetch(ROUTES))
    sc = _score(cand(modality="small_molecule"), r)
    ax = sc["axes"]
    assert ax["rf_need"]["value"] == 0.45 and ax["rf_need"]["basis"] == "proxy"
    assert "alphanib" in ax["rf_need"]["why"]
    assert ax["competition"]["basis"] == "fact" and "2 препаратов" in ax["competition"]["why"]
    assert ax["rights"]["value"] == 0.4  # компания-спонсор: свежие патенты, нужна лицензия
    assert "42 публикаций" in ax["clinical"]["why"]


def test_first_in_class_has_higher_need():
    enr = {
        "competitors": {
            "moa": "X",
            "n_total": 1,
            "n_late": 0,
            "n_approved": 0,
            "top": [{"name": "OTHER", "id": "C9", "phase": 1.0}],
        }
    }
    sc = _score(cand(modality="small_molecule"), enr)
    assert sc["axes"]["rf_need"]["value"] == 0.75
    assert "первым в своём классе" in sc["axes"]["competition"]["why"]


def test_orange_book_patents_drive_rights():
    late = {"orange_book": {"last_expiry": "2038-06-01", "substance_patent": True}}
    soon = {"orange_book": {"last_expiry": "2028-01-01", "substance_patent": False}}
    c = cand(modality="small_molecule")
    assert _score(c, late)["axes"]["rights"]["value"] == 0.3
    assert _score(c, soon)["axes"]["rights"]["value"] == 0.8


def test_manual_context_beats_enrichment():
    c = cand(modality="small_molecule")
    sc = scoring.score_candidate(
        c,
        [],
        scoring.load_profile(),
        Counter(),
        {
            "unmet_need": 0.2,
            "unmet_need_why": "врач",
            "enrichment": {
                "competitors": {"n_approved": 0, "n_late": 0, "n_total": 0, "top": [], "moa": "X"}
            },
        },
    )
    assert sc["axes"]["rf_need"]["value"] == 0.2 and sc["axes"]["rf_need"]["basis"] == "manual"


def test_enrich_runs_in_parallel_and_reports_stats():
    cands = [cand(f"C{i}") for i in range(5)]
    scores = {c.id: {"priority": i} for i, c in enumerate(cands)}
    out, stats = enrich.enrich(
        cands,
        scores,
        None,
        top_n=3,
        fetch=fake_fetch(ROUTES),
        with_orange_book=False,
        log=lambda m: None,
    )
    assert len(out) == 3 and stats["chembl_found"] == 3 and stats["errors"] == 0
