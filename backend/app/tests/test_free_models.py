"""One failed lookup of the free AI models must not turn them off for good."""

from threading import Thread

import httpx
import pytest

from app.services import ai_service as ai

FIRST = "small/model:free"
SECOND = "large/model:free"


class Provider:
    """Answers with the next of the given results, and counts the questions."""

    def __init__(self, *results):
        self.results = list(results)
        self.asked = 0

    def get(self, url, timeout):
        self.asked += 1
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        models = [{"id": name} for name in result]
        return httpx.Response(
            200, json={"data": models}, request=httpx.Request("GET", url)
        )


class Clock:
    now = 1000.0

    def monotonic(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(ai, "time", clock)
    return clock


@pytest.fixture
def ask(monkeypatch):
    monkeypatch.setattr(ai.settings, "OPENROUTER_USE_FREE_FALLBACKS", True)

    def start(*results):
        provider = Provider(*results)
        monkeypatch.setattr(ai.httpx, "get", provider.get)
        return provider, ai._FreeModels()

    return start


def test_a_failed_lookup_is_repeated_after_a_minute(ask, clock):
    provider, models = ask(httpx.ConnectError("offline"), [FIRST, "paid/model"])

    assert models.names() == ()
    clock.now += ai.FREE_MODELS_RETRY_SECONDS - 1
    assert models.names() == ()
    assert provider.asked == 1

    clock.now += 1
    assert models.names() == (FIRST,)
    assert provider.asked == 2


def test_an_empty_list_is_asked_for_again_as_well(ask, clock):
    _, models = ask([], [FIRST])

    assert models.names() == ()
    clock.now += ai.FREE_MODELS_RETRY_SECONDS
    assert models.names() == (FIRST,)


def test_the_list_is_kept_for_hours_and_then_renewed(ask, clock):
    provider, models = ask([FIRST], [SECOND])

    models.names()
    clock.now += ai.FREE_MODELS_KEPT_SECONDS - 1
    assert models.names() == (FIRST,)
    assert provider.asked == 1

    clock.now += 1
    assert models.names() == (SECOND,)


def test_known_models_stay_when_a_later_lookup_fails(ask, clock):
    _, models = ask([FIRST], httpx.ReadTimeout("slow"))

    models.names()
    clock.now += ai.FREE_MODELS_KEPT_SECONDS

    assert models.names() == (FIRST,)


def test_requests_at_the_same_time_share_one_lookup(ask):
    provider, models = ask([FIRST])
    answers = []
    threads = [Thread(target=lambda: answers.append(models.names())) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert answers == [(FIRST,)] * 8
    assert provider.asked == 1


def test_nothing_is_asked_when_free_models_are_off(ask, monkeypatch):
    provider, models = ask()
    monkeypatch.setattr(ai.settings, "OPENROUTER_USE_FREE_FALLBACKS", False)

    assert models.names() == ()
    assert provider.asked == 0


def test_the_chosen_models_come_before_the_free_ones(ask, monkeypatch):
    _, models = ask([FIRST, "chosen/model"])
    monkeypatch.setattr(ai, "_free_models", models)
    monkeypatch.setattr(ai.settings, "OPENROUTER_MODEL", "chosen/model")
    monkeypatch.setattr(ai.settings, "OPENROUTER_FALLBACK_MODELS", "spare/model")

    assert ai._openrouter_model_candidates() == ["chosen/model", "spare/model", FIRST]
