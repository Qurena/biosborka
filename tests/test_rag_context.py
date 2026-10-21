from experiments.context_policy import token_windows
from experiments.generate_digest import compact_profile, full_news
from experiments.profiles import build_profile
from experiments.vector_store import encoding_identity


class CharTokenizer:
    def encode(self, text, add_special_tokens=True, truncation=False, max_length=None, **kwargs):
        ids = [ord(c) for c in text]
        if truncation:
            ids = ids[: max_length - 2]
        return [1, *ids, 2] if add_special_tokens else ids


def test_native_windows_retain_the_tail_and_repeat_task_prefix():
    text = "".join(chr(i) for i in range(1000, 1200))
    prefix, limit = "task: ", 30
    windows, weights, length = token_windows(CharTokenizer(), text, prefix, limit)
    retained = []
    for window in windows:
        assert len(window) <= limit
        assert window[1 : 1 + len(prefix)] == [ord(c) for c in prefix]
        retained.extend(window[1 + len(prefix) : -1])
    assert retained == [ord(c) for c in text]
    assert sum(weights) == len(text)
    assert length > limit


def test_encoding_contexts_coexist_but_timing_does_not_change_vector_identity():
    old = {"max_length": 512, "pooling": "last", "revision": "fixed"}
    longer = {**old, "max_length": 32768}
    assert encoding_identity("model", old)[0] != encoding_identity("model", longer)[0]
    assert (
        encoding_identity("model", old)[0]
        == encoding_identity("model", {**old, "load_seconds": 200})[0]
    )


def test_digest_receives_long_news_and_all_observed_sectors():
    text = "Начало " + "новость " * 200 + "существенный факт в конце"
    run = {
        "top5": [
            {
                "title": "Событие",
                "text": text,
                "source": "fixture",
                "url": "https://example.test/1",
                "published_at": "2026-10-22",
            }
        ]
    }
    assert full_news(run)[0]["text"] == text
    assert full_news(run)[0]["text_truncated"] is False
    profile = build_profile({"MAINOKVED_NAME": "Производство стали"})
    sectors = [{"industry": str(i), "share": 0.1} for i in range(8)]
    profile["financial_links"] = {
        "incoming": {
            "known_industry_amount_coverage": 0.8,
            "sector_shares_of_all_nonself_flow": sectors,
        }
    }
    assert compact_profile(profile)["financial_links"]["incoming"]["observed_sectors"] == sectors
