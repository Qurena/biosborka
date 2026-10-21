import pytest

from experiments.generate_digest import validate


def test_changed_number_or_unknown_source_cannot_pass_as_a_quote():
    source = "Вместо ожидавшегося сокращения на 7% потребление может снизиться на 0,5%."
    news = [{"evidence_id": "N1", "title": "Прогноз спроса", "text": source}]
    card = {
        "news_ids": ["N1"],
        "company_fields": ["industry"],
        "source_quote": source,
        "relevance": "conditional",
        "possible_effect": "Возможное изменение спроса.",
        "check": "Сверить структуру продаж.",
    }
    answer = {"cards": [card], "bank_position": None}
    validate(answer, {"industry": "Торговля металлами"}, news)
    card["source_quote"] = source.replace("0,5%", "5%")
    with pytest.raises(AssertionError, match="Quote not in source"):
        validate(answer, {"industry": "Торговля металлами"}, news)
    card["source_quote"] = source
    card["news_ids"] = ["N9"]
    with pytest.raises(AssertionError):
        validate(answer, {"industry": "Торговля металлами"}, news)
