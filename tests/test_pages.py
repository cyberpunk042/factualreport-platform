"""What a person sees."""

from __future__ import annotations

import html
import re
import sqlite3
from pathlib import Path

import pytest
from flask.testing import FlaskClient
from werkzeug.test import TestResponse

from frplatform.daemon import DaemonDown, DaemonError
from tests.conftest import StandIn


def send(client: FlaskClient, text: str = "He grabbed my arm.", names: str = "keep") -> TestResponse:
    return client.post("/reports", data={"text": text, "names": names})


def share(client: FlaskClient, address: str, names: str = "keep", number: int = 1) -> str:
    """Make the address for others, and return it."""
    client.post(f"{address}/{number}/sharing", data={"address": "new", "names": names})
    shown = re.findall(r"<code>http://localhost(/r/[\w-]{24})</code>",
                       client.get(f"{address}/{number}/share").get_data(as_text=True))
    assert len(shown) == 1 and shown[0] != address
    return str(shown[0])


def words(answer: TestResponse) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", answer.get_data(as_text=True))).split())


def test_submitting_leads_to_an_address_of_its_own(client: FlaskClient, daemon: StandIn) -> None:
    one, two = send(client, "One\r\ntwo.", "separate"), send(client)
    assert one.status_code == 303
    assert one.location != two.location
    assert re.fullmatch(r"/r/[\w-]{24}", one.location)
    assert daemon.sent == [("One\ntwo.", "separate"), ("He grabbed my arm.", "inline")]
    assert "He grabbed Reporter." in words(client.get(one.location))


def test_the_job_id_opens_nothing_and_is_not_shown(client: FlaskClient) -> None:
    address = send(client).location
    assert client.get("/r/job_secret").status_code == 404
    assert "job_secret" not in client.get(address).get_data(as_text=True)


def test_the_reference_itself_is_not_stored(client: FlaskClient, tmp_path: Path) -> None:
    reference = send(client).location.removeprefix("/r/")
    with sqlite3.connect(tmp_path / "references.sqlite") as db:
        assert reference not in str([db.execute(f"SELECT * FROM {t}").fetchall() for t in ("versions", "readers")])


@pytest.mark.parametrize(("problem", "status"), [
    (DaemonError(422, "not_english", "This text is not in English."), 422), (DaemonDown("away"), 503),
])
def test_nobody_loses_what_they_wrote(client: FlaskClient, daemon: StandIn, problem: DaemonDown, status: int) -> None:
    daemon.problem = problem
    text = "\nFirst line <b>\nsecond"
    answer = send(client, text, "separate")
    assert answer.status_code == status
    page = answer.get_data(as_text=True)
    kept = re.search(r"<textarea[^>]*>\n(.*?)</textarea>", page, re.DOTALL)
    assert kept and html.unescape(kept[1]) == text
    assert 'name="names" value="separate"' in page
    assert 'role="alert"' in page


def test_an_empty_text_is_not_sent(client: FlaskClient, daemon: StandIn) -> None:
    assert send(client, " \n").status_code == 422
    assert daemon.sent == []


def test_the_longest_text_fits(client: FlaskClient, daemon: StandIn) -> None:
    assert send(client, "€" * 100_000).status_code == 303
    assert send(client, "€" * 400_000).status_code == 413


def test_waiting(client: FlaskClient, daemon: StandIn) -> None:
    daemon.status = "queued"
    daemon.progress.update(position=3, wait_ms=None)
    address = send(client).location
    page = client.get(address)
    assert "2 reports are ahead of yours." in words(page)
    assert "It starts in" not in words(page)  # Not known, so not guessed
    assert '<noscript><meta http-equiv="refresh"' in page.get_data(as_text=True)
    daemon.progress["wait_ms"] = 200_000
    assert "It starts in about 3 minutes." in words(client.get(address))
    daemon.status = "running"
    daemon.progress.update(position=None, wait_ms=None, remaining_ms=37_000)
    assert "About 37 seconds left" in words(client.get(f"{address}/1/progress"))  # Before the first step is done
    daemon.progress.update(position=None, stage_name="extract_events", stage_index=13, stage_total=31)
    daemon.progress["remaining_ms"] = 9000
    now = words(client.get(f"{address}/1/progress"))
    assert "Finding people, places and events" in now
    assert "Step 13 of 31 · about 9 seconds left" in now
    daemon.status = "done"
    assert client.get(f"{address}/1/progress").status_code == 204


@pytest.mark.parametrize(("status", "said"), [
    ("refused", "in English"), ("failed", "a fault on our side"), ("cancelled", "was stopped"),
])
def test_no_report(client: FlaskClient, daemon: StandIn, status: str, said: str) -> None:
    daemon.status = status
    address = send(client).location
    assert said in words(client.get(address))
    for file in ("report.txt", "report.json", "names", "changes"):
        assert client.get(f"{address}/1/{file}").status_code == 404
    assert client.get(f"{address}/1/how").status_code == 200


def test_a_rejected_ai_wording_is_told(client: FlaskClient, daemon: StandIn) -> None:
    model = {"step": "ai_review", "provider": "ollama", "model": "m1", "outcome": "rejected", "on_this_computer": True}
    daemon.data["record"]["writing_models"] = [model]
    page = words(client.get(send(client).location))
    assert "suggested a wording that did not keep the facts, so we did not use it" in page
    assert "He grabbed Reporter." in page


def test_an_applied_ai_wording_is_what_is_shown(client: FlaskClient, daemon: StandIn) -> None:
    model = {"step": "ai_review", "provider": "claude", "model": "m1", "outcome": "applied", "on_this_computer": False}
    daemon.data["record"]["writing_models"] = [model]
    page = words(client.get(send(client).location))
    assert "THE TEXT" in page and "He grabbed Reporter." not in page
    assert "It ran outside this computer." in page


def test_a_section_we_do_not_know_is_shown_too(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data["sections"].append({"id": "new", "title": "NEW THINGS", "items": [{"text": "<script>x</script>"}]})
    page = client.get(send(client).location).get_data(as_text=True)
    assert "New things" in page
    assert "&lt;script&gt;x" in page and "<script>x" not in page


def test_a_deleted_report(client: FlaskClient, daemon: StandIn) -> None:
    answer = client.get(send(client).location + "/1/names")
    assert answer.status_code == 410
    assert "no longer kept" in words(answer)


def test_the_daemon_is_away(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client).location
    daemon.problem = DaemonDown("away")
    answer = client.get(address)
    assert answer.status_code == 503
    assert "It is not lost." in words(answer)


def test_no_page_tells_others_its_address_or_is_kept(client: FlaskClient) -> None:
    address = send(client).location
    for path in ("/", "/write", "/example", address, f"{address}/1/share", f"{address}/1/save",
                 f"{address}/1/report.txt", f"{address}/1/text", "/return", "/r/unknown"):
        headers = client.get(path).headers
        assert headers["Referrer-Policy"] == "no-referrer"
        assert headers["Cache-Control"] == "no-store, no-transform"  # Cloudflare would rewrite addresses
        assert "default-src 'none'" in headers["Content-Security-Policy"]
