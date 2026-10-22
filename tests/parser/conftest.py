import urllib.request

import pytest


@pytest.fixture(autouse=True)
def forbid_real_network(monkeypatch):
    """Тесты парсеров не ходят в сеть; тест, которому нужен urlopen, подменяет его сам."""

    def blocked(*args, **kwargs):
        raise AssertionError("Тест обратился к реальной сети")

    monkeypatch.setattr(urllib.request, "urlopen", blocked)
