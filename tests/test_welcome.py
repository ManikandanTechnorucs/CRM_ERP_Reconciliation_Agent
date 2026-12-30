"""Welcome cards and the direct download of yesterday's workbook. Fixture rows only."""

from datetime import timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

import api
from services.exceptions import DataSourceError
from services.i18n import t
from uat_fixture import AUGUST, forbid_reads, make_context


@pytest.fixture
def context(monkeypatch):
    built = make_context(monkeypatch, AUGUST)
    monkeypatch.setattr(api, "_context", built)
    return built


@pytest.fixture
def client(context):
    # Without "with", the app start-up does not run and this context is used.
    return TestClient(api.app)


@pytest.mark.parametrize(
    ("lang", "labels"),
    [("en", ["Previous day summary", "Download previous day summary"]), ("ar", ["ملخص اليوم السابق", "تنزيل ملخص اليوم السابق"])],
)
def test_the_two_welcome_cards(client, lang, labels):
    cards = client.get("/api/suggestions", params={"lang": lang}).json()["questions"]
    assert [card["label"] for card in cards] == labels
    assert [card["action"] for card in cards] == ["ask", "download"]
    assert all(card["id"] and card["query"] and card["description"] for card in cards)


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_the_card_questions_give_yesterdays_summary(context, client, lang):
    for card in client.get("/api/suggestions", params={"lang": lang}).json()["questions"]:
        result = context.orchestrator.handle(card["id"], card["query"], language=lang)
        assert result.preview["question_kind"] == "summary" and result.download_url


def test_download_builds_the_full_report_when_none_is_stored(client):
    body = client.get("/api/reports/yesterday").json()
    assert body["message"] == ""
    file = client.get(body["download_url"])
    assert file.status_code == 200
    assert 'filename="CRM-ERP-Reconciliation-11 Aug 2026-' in file.headers["content-disposition"]
    assert load_workbook(BytesIO(file.content)).sheetnames == ["Summary", "Variance"]


def test_download_reuses_the_stored_report_in_either_language(monkeypatch, context, client):
    first = client.get("/api/reports/yesterday").json()
    forbid_reads(monkeypatch, context)
    assert client.get("/api/reports/yesterday").json() == first
    assert client.get("/api/reports/yesterday", params={"lang": "ar"}).json() == first


def test_download_does_not_touch_a_conversation(monkeypatch, context, client):
    def blocked(*_args, **_kwargs):
        raise AssertionError("The download used a conversation")

    monkeypatch.setattr(context.orchestrator, "_save", blocked)
    monkeypatch.setattr(context.orchestrator, "_state", blocked)
    assert client.get("/api/reports/yesterday").json()["download_url"]


def test_no_data_gives_a_message_and_no_link(monkeypatch, context, client):
    monkeypatch.setattr(context.orchestrator, "clock", lambda: AUGUST - timedelta(days=100))
    body = client.get("/api/reports/yesterday").json()
    assert body["download_url"] is None
    assert "no CRM or ERP data" in body["message"]


@pytest.mark.parametrize("error", [DataSourceError("down"), RuntimeError("down")])
def test_a_failure_gives_a_message_and_no_link(monkeypatch, client, error):
    def fail(*_args, **_kwargs):
        raise error

    monkeypatch.setattr("services.ai.orchestrator.render_report", fail)
    response = client.get("/api/reports/yesterday", params={"lang": "ar"})
    assert response.status_code == 200
    assert response.json() == {"download_url": None, "message": t("unavailable", "ar")}
