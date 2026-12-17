"""A2a edges the route tests leave: unpaired access, each probe check failing alone, the grouped
navigation marking the current section and its group on every page."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_ai_connection_routes import FORM, HTMX, NOW, PAGE, TEXT, Rig, bare, make_rig  # noqa: F401

from upkeep.config import Settings
from upkeep.domain.ai_connection import AiConnection
from upkeep.services.aiport import AiportProbe, ProbeCheck, ProbeReport
from upkeep.web.app import create_app


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/reglages/aiport"),
        ("PATCH", "/reglages/aiport"),
        ("POST", "/reglages/aiport/test"),
        ("GET", "/reglages/aiport/reinitialisation"),
        ("DELETE", "/reglages/aiport"),
    ],
)
def test_the_connection_routes_need_a_paired_device(
    settings: Settings, migrated_engine: Engine, method: str, path: str
) -> None:
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False)
    with TestClient(app, follow_redirects=False) as client:
        response = client.request(method, path, json=FORM if method in ("PATCH", "POST") else {})
        assert response.status_code in (303, 401, 403)
        assert "aip_typed" not in response.text


@pytest.mark.parametrize("failing", ["models", "run", "stt"])
def test_each_check_fails_alone(settings: Settings, migrated_engine: Engine, failing: str) -> None:
    ok = {
        "models": ProbeCheck("models", True, None, {"model": "fast"}),
        "run": ProbeCheck("run", True),
        "stt": ProbeCheck("stt", True, None, {"profile": "d", "size": "25", "types": "audio/mp4"}),
    }

    class One:
        def run(self) -> ProbeReport:
            return ProbeReport(
                tuple(
                    ProbeCheck(name, False, "ai_unreachable") if name == failing else ok[name]
                    for name in ("models", "run", "stt")
                )
            )

    def factory(connection: AiConnection) -> AiportProbe:
        del connection
        return One()  # type: ignore[return-value]

    for rig in make_rig(settings, migrated_engine, None, factory):
        done = rig.client.post("/reglages/aiport/test", json={**FORM, "stt_profile": "d"}, headers=HTMX)
        assert done.status_code == 200
        assert done.text.count(TEXT("ai.error.ai_unreachable")) == 1
        assert TEXT("aiport.test_done", ok=2, total=3) in done.text


@pytest.mark.parametrize(
    ("path", "group"),
    [
        ("/historique", None),
        ("/corps", None),
        ("/exercices", "nav.group_training"),
        ("/nutrition", "nav.group_nutrition"),
        ("/plans", "nav.group_nutrition"),
        ("/reglages", "nav.group_settings"),
        ("/reglages/aiport", "nav.group_settings"),
    ],
)
def test_the_nav_marks_the_current_page_and_its_group(bare: Rig, path: str, group: str | None) -> None:  # noqa: F811
    html = bare.client.get(path, headers=PAGE).text
    assert html.count('aria-current="page"') >= 1
    summaries = [s for s in html.split("<summary")[1:] if 'aria-current="true"' in s.split(">")[0]]
    if group is None:
        assert summaries == []
    else:
        assert len(summaries) == 1 and TEXT(group) in summaries[0]
    assert "<details" in html and " open" not in html.split("<details")[1].split(">")[0]
