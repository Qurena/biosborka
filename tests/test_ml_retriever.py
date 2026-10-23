"""Recipient identity controls actual retrieval even when group industries differ."""

import pytest

np = pytest.importorskip("numpy", reason="Requires the optional ML dependencies")

from app.ml.retriever import retrieve  # noqa: E402


class FixtureEncoder:
    fingerprint = "fixture"
    configuration = {"test": True}

    def __init__(self):
        self.queries = []

    def encode(self, texts, query=False):
        if query:
            self.queries.extend(texts)
        values = np.zeros((len(texts), 1024), dtype=np.float32)
        values[:, 0] = 1
        return values, [1] * len(texts)


def test_group_industry_cannot_substitute_selected_company_industry(tmp_path):
    profile = {
        "profile_hash": "fixture",
        "selected_company_id": "U_1",
        "companies": [{"synthetic_u": "U_1", "industry": "Торговля топливом"}],
        "group": {"industries": [{"name": "Зерно", "company_ids": ["U_2"]}]},
    }
    news = [{"id": "test-news", "title": "Тестовая новость", "text": "Полный текст."}]
    encoder = FixtureEncoder()
    result = retrieve(profile, news, encoder, tmp_path)
    assert encoder.queries == ["Вид деятельности компании: Торговля топливом."]
    assert result["items"][0]["matched_company_ids"] == ["U_1"]
    assert result["items"][0]["profile_evidence_paths"] == ["/companies/0/industry"]
    profile["companies"][0]["industry"] = None
    empty = retrieve(profile, news, encoder, tmp_path)
    assert empty["status"] == "empty" and empty["reason"] == "PROFILE_HAS_NO_INDUSTRY"
    assert len(encoder.queries) == 1


def test_whole_corpus_is_available_unless_shortlist_is_explicit(tmp_path):
    profile = {
        "profile_hash": "fixture",
        "selected_company_id": "U_1",
        "companies": [{"synthetic_u": "U_1", "industry": "Топливо"}],
    }
    news = [{"id": f"news-{i:03}", "title": f"Заголовок {i}", "text": "Тест"} for i in range(31)]
    encoder = FixtureEncoder()
    full = retrieve(profile, news, encoder, tmp_path)
    assert len(full["candidates"]) == 31 and len(full["items"]) == 5
    assert full["candidate_policy"]["method"] == "all_available"
    short = retrieve(profile, news, encoder, tmp_path, candidate_count=20)
    assert len(short["candidates"]) == 20 and short["candidate_policy"]["used"] == 20
    small = retrieve(profile, news[:2], encoder, tmp_path, candidate_count=1)
    assert len(small["items"]) == 1
    with pytest.raises(ValueError):
        retrieve(profile, news, encoder, tmp_path, candidate_count=0)
