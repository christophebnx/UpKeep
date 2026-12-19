"""`web/requests`: what a route reads from the application state of a request."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

from upkeep.services.aiport_settings import AiportRuntime
from upkeep.web import requests

BRUSSELS = ZoneInfo("Europe/Brussels")


class FakeLlm:
    model = "fast"

    def run(self, messages: object) -> object:
        raise NotImplementedError


class FakeCatalog:
    def text(self, key: str, **params: object) -> str:
        return f"{key}:{sorted(params.items())}"


def request_at(instant: datetime, **state: Any) -> Any:
    settings = SimpleNamespace(calendar=SimpleNamespace(tz=BRUSSELS))
    app_state = SimpleNamespace(clock=lambda: instant, settings=settings, catalog=FakeCatalog(), **state)
    return SimpleNamespace(app=SimpleNamespace(state=app_state))


def test_today_is_the_local_date_of_the_injected_clock() -> None:
    # 23:30 UTC on 31 December is already 1 January in Brussels.
    request = request_at(datetime(2026, 12, 31, 23, 30, tzinfo=UTC))
    assert requests.local_today(request) == "2027-01-01"
    assert requests.today(request) == date(2027, 1, 1)


def test_now_and_local_now_read_the_injected_clock() -> None:
    instant = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    request = request_at(instant)
    assert requests.now(request) == instant
    local = requests.local_now(request)
    assert local == instant and local.utcoffset() is not None and local.hour == 12


def test_engine_llm_and_text_come_from_the_app_state() -> None:
    engine, llm = object(), FakeLlm()
    runtime = AiportRuntime.fixed(llm)
    request = request_at(datetime(2026, 6, 1, tzinfo=UTC), engine=engine, aiport=runtime)
    request.state = SimpleNamespace(device=SimpleNamespace(user_id=1))
    assert requests.engine(request) is engine
    assert requests.aiport(request) is runtime
    assert requests.llm(request) is llm
    assert requests.ai_enabled(request) is True
    assert requests.text(request, "a.key", n=2) == "a.key:[('n', 2)]"


def test_llm_is_none_without_an_adapter_or_without_a_paired_device() -> None:
    request = request_at(datetime(2026, 6, 1, tzinfo=UTC), aiport=AiportRuntime.fixed(None))
    request.state = SimpleNamespace(device=SimpleNamespace(user_id=1))
    assert requests.llm(request) is None and requests.ai_enabled(request) is False
    unpaired = request_at(datetime(2026, 6, 1, tzinfo=UTC), aiport=AiportRuntime.fixed(FakeLlm()))
    unpaired.state = SimpleNamespace()
    assert requests.llm(unpaired) is None and requests.ai_enabled(unpaired) is False


def test_tz_is_the_configured_zone() -> None:
    assert requests.tz(request_at(datetime(2026, 6, 1, tzinfo=UTC))) is BRUSSELS
