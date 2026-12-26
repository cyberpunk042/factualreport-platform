"""What the writer decides: who can open the report, and whether it is there at all."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest
from flask.testing import FlaskClient

from frplatform.app import create_app
from frplatform.config import Config
from frplatform.daemon import DaemonDown, DaemonError, HttpDaemon
from frplatform.references import References, for_reading
from tests.conftest import StandIn
from tests.test_pages import send, words
from tests.test_real_daemon import TEXT, finish

WRONG = {"Sec-Fetch-Site": "cross-site"}


def addresses(client: FlaskClient, page: str) -> list[str]:
    return re.findall(r"<code>http://localhost(/r/[\w-]{24})</code>", client.get(page).get_data(as_text=True))


def for_others(client: FlaskClient, address: str) -> str | None:
    """The address for others, as the writer's page shows it."""
    assert addresses(client, address) == addresses(client, f"{address}/1/save") == [address]
    shown = addresses(client, f"{address}/1/share")
    return shown[0] if shown else None


def share(client: FlaskClient, address: str, what: str, names: str = "keep") -> int:
    return client.post(f"{address}/1/sharing", data={"address": what, "names": names}).status_code


# -- the address for others --------------------------------------------------------


def test_a_closed_address_opens_nothing_and_never_again(client: FlaskClient) -> None:
    address = send(client).location
    assert for_others(client, address) is None  # Nothing is shared by itself
    assert client.get(f"/r/{for_reading(address.removeprefix('/r/'))}").status_code == 404
    assert share(client, address, "new") == 303
    old = [for_others(client, address)]
    for _ in range(3):
        assert client.get(f"{old[-1]}/1/how").status_code == 200
        assert share(client, address, "close") == 303
        assert for_others(client, address) is None  # And looking at the page does not open it again
        assert share(client, address, "new") == 303
        old.append(for_others(client, address))
        for closed in old[:-1]:
            for path in ("", "/1", "/1/how", "/1/report.txt", "/1/report.json"):
                assert client.get(f"{closed}{path}").status_code == 404, path
            assert client.post("/return", data={"reference": closed}).status_code == 404
    assert len(set(old)) == 4
    assert client.get(address).status_code == 200


def test_a_second_click_changes_nothing(client: FlaskClient) -> None:
    address = send(client).location
    share(client, address, "new")
    share(client, address, "close")
    share(client, address, "close")
    share(client, address, "new")
    new = for_others(client, address)
    share(client, address, "new")
    assert for_others(client, address) == new and new
    assert client.get(new).status_code == 200


def test_an_address_from_before_still_works(tmp_path: Path) -> None:
    """Closing came later. What was shared until then must not break by itself."""
    references = References(tmp_path)
    reference = references.add("job_1", "keep")
    with sqlite3.connect(tmp_path / "references.sqlite") as db:
        for table in ("sharing", "shared", "copies"):
            db.execute(f"DROP TABLE {table}")
    references = References(tmp_path)
    found = references.open(reference)
    assert found and found.reader == for_reading(reference)
    reader = references.open(for_reading(reference))
    assert reader and not reader.writer and reader.reader is None
    references.revise(reference, "job_2", "separate")  # It was made to open every version, as each one is
    reader = references.open(for_reading(reference))
    assert reader and [v.job_id for v in reader.versions] == ["job_1", "job_2"]


def test_only_the_writer_decides(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client).location
    share(client, address, "new")
    reader = for_others(client, address)
    assert reader
    for what in ("close", "new"):
        assert share(client, reader, what) == 404
    assert client.get(f"{reader}/delete").status_code == 404
    assert client.post(f"{reader}/delete").status_code == 404
    page = client.get(reader).get_data(as_text=True)
    assert "/sharing" not in page and "/delete" not in page
    assert share(client, address, "nonsense") == 400
    assert share(client, address, "new", "nonsense") == 303  # There is one already, so nothing is looked at
    for path in ("1/sharing", "1/copy", "delete"):  # No other site can do it with the writer's browser
        assert client.post(f"{address}/{path}", data={"address": "close"}, headers=WRONG).status_code == 403
    assert client.get(reader).status_code == 200 and daemon.deleted == []


# -- deleting ----------------------------------------------------------------------


def test_deleting_takes_every_version_and_both_addresses(
    client: FlaskClient, daemon: StandIn, tmp_path: Path,
) -> None:
    address, other = send(client).location, send(client).location
    client.post("/reports", data={"text": "Again.", "names": "keep", "revises": address.removeprefix("/r/")})
    share(client, address, "new", "separate")
    reader = for_others(client, address)
    ask = words(client.get(f"{address}/delete"))
    assert "All 2 versions" in ask and "cannot be undone" in ask
    assert daemon.deleted == []  # Asking deletes nothing

    answer = client.post(f"{address}/delete")

    assert answer.status_code == 303 and "/r/" not in answer.location
    assert "Your report was deleted" in words(client.get(answer.location))
    assert daemon.deleted == ["job_secret", "job_secret3", "job_secret4"]  # The copy with labels too
    for gone in (address, reader, f"{address}/1/how", f"{address}/revise", f"{address}/delete"):
        assert client.get(str(gone)).status_code == 404, gone
    assert client.get(other).status_code == 200
    with sqlite3.connect(tmp_path / "references.sqlite") as db:
        counts = [db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("versions", "readers", "sharing", "shared", "copies")]
    assert counts == [1, 0, 1, 0, 0]


@pytest.mark.parametrize("status", ["running", "refused", "failed"])
def test_a_text_without_a_report_can_be_deleted_too(client: FlaskClient, daemon: StandIn, status: str) -> None:
    address = send(client).location
    daemon.status = status
    assert f"{address}/delete" in client.get(address).get_data(as_text=True)
    assert client.post(f"{address}/delete").status_code == 303
    assert daemon.deleted == ["job_secret"]


def test_a_daemon_that_is_away_can_be_asked_again(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client).location
    daemon.problem = DaemonDown("away")
    answer = client.post(f"{address}/delete")
    assert answer.status_code == 503 and "not deleted yet" in words(answer)
    daemon.problem = None
    assert client.get(address).status_code == 200
    assert client.post(f"{address}/delete").status_code == 303


def test_a_job_the_daemon_does_not_know_is_no_obstacle(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client).location
    daemon.problem = DaemonError(404, "no_job", "There is no such job")
    assert client.post(f"{address}/delete").status_code == 303


def test_a_version_that_comes_in_while_deleting_goes_too(
    client: FlaskClient, daemon: StandIn, monkeypatch: pytest.MonkeyPatch,
) -> None:
    address = send(client).location
    delete = daemon.delete

    def slow(job_id: str) -> None:
        delete(job_id)
        if len(daemon.sent) == 1:
            client.post("/reports", data={"text": "New.", "names": "keep", "revises": address.removeprefix("/r/")})

    monkeypatch.setattr(daemon, "delete", slow)
    assert client.post(f"{address}/delete").status_code == 303
    assert set(daemon.deleted) == {"job_secret", "job_secret2"}
    assert client.get(address).status_code == 404


def test_a_version_that_comes_in_after_deleting_is_not_kept(
    client: FlaskClient, daemon: StandIn, monkeypatch: pytest.MonkeyPatch,
) -> None:
    address = send(client).location
    submit = daemon.submit

    def slow(text: str, details: str) -> str:
        job_id = submit(text, details)
        client.post(f"{address}/delete")
        return job_id

    monkeypatch.setattr(daemon, "submit", slow)
    data = {"text": "New.", "names": "keep", "revises": address.removeprefix("/r/")}
    assert client.post("/reports", data=data).status_code == 404
    assert daemon.deleted == ["job_secret", "job_secret2"]
    assert client.get(address).status_code == 404


# -- by itself ---------------------------------------------------------------------


@pytest.mark.parametrize(("days", "start", "report"), [
    (30, "After 30 days we delete them by ourselves", "around 24 January 2027"),
    (1, "After 1 day we delete them by ourselves", "around 26 December 2026"),
])
def test_the_pages_say_when_a_report_goes(
    client: FlaskClient, daemon: StandIn, days: int, start: str, report: str,
) -> None:
    daemon.days = days
    assert start in words(client.get("/"))
    assert report in words(client.get(send(client).location))  # The stand-in ended it on 25 December 2026


def test_nothing_is_promised_that_is_not_known(client: FlaskClient, daemon: StandIn) -> None:
    daemon.problem = DaemonDown("away")
    page = client.get("/")
    assert page.status_code == 200
    assert "You can delete them at any time." in words(page) and "by ourselves" not in words(page)


# -- with the real daemon ----------------------------------------------------------


def test_nothing_is_left_in_the_real_daemon(real: HttpDaemon, tmp_path: Path) -> None:
    client = create_app(Config(data_dir=tmp_path), real).test_client()
    address = send(client, TEXT, "separate").location
    finish(client, address)
    found = References(tmp_path).open(address.removeprefix("/r/"))
    assert found
    job_id = found.versions[0].job_id
    assert "Hanson" in real.text(job_id)
    assert client.post(f"{address}/delete").status_code == 303
    for part in (real.text, real.report, real.details):
        with pytest.raises(DaemonError) as e:
            part(job_id)
        assert e.value.status == 410
    assert real.log(job_id)[-1]["kind"] == "deleted"
    assert client.get(address).status_code == 404
    assert real.deletes_after() is None
