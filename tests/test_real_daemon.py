"""The app and the real daemon together. If this breaks, the two no longer fit."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from flask.testing import FlaskClient

from frplatform import wording
from frplatform.app import create_app
from frplatform.check import check
from frplatform.config import Config
from frplatform.daemon import API, DaemonDown, HttpDaemon
from tests.conftest import LOG, PROGRESS, REPORT
from tests.test_pages import send, share, words

TEXT = (
    "Officer Greg Hanson, badge number 4821, grabbed me on Elm Street on Monday. "
    "I did not resist. He is a liar. He clearly saw me."
)


@pytest.fixture()
def site(real: HttpDaemon, tmp_path: Path) -> FlaskClient:
    return create_app(Config(data_dir=tmp_path), real).test_client()


def finish(site: FlaskClient, address: str) -> str:
    for _ in range(150):
        page = site.get(address)
        if 'id="progress"' not in page.get_data(as_text=True):
            return words(page)
        time.sleep(0.2)
    raise AssertionError("The report was not made in 30 seconds")


def test_from_account_to_report(site: FlaskClient) -> None:
    address = send(site, TEXT, "separate").location
    page = finish(site, address)
    assert "Officer 1 grabbed Reporter on Place 1 on Monday." in page
    assert "I did not resist." in page
    assert "NTNRT" not in page
    for name in ("Hanson", "4821", "Elm Street"):
        assert name not in page
        assert name not in site.get(f"{address}/1/report.json").get_data(as_text=True)
        assert name not in words(site.get(f"{address}/1/how"))
        assert name in words(site.get(f"{address}/1/names"))
    file = site.get(f"{address}/1/report.txt").get_data(as_text=True)
    assert "WHAT HAPPENED" in file and "Officer 1" in file
    for name in ("Hanson", "4821", "Elm Street", "NTNRT", "CAMERA"):
        assert name not in file


def test_the_audit_and_a_revision(site: FlaskClient) -> None:
    address = send(site, TEXT, "separate").location
    finish(site, address)
    how = words(site.get(f"{address}/1/how"))
    assert "Officer 1, [Badge 1], grabbed me on Place 1 on Monday." in how or "grabbed me on Place 1" in how
    assert "described as was added He is a liar." in how and "clearly was left out He clearly saw me." in how
    assert "every word that the rules changed" in how
    assert "The text was handed in" in how and "The report was ready" in how
    assert "NTNRT" not in how
    assert "I did not resist. What the writer says did not happen" in how
    assert "He is a liar." in how.partition("what the report made of it")[2]
    lines = site.get(address).get_data(as_text=True)
    assert lines.count("From sentence") >= 5 and ">From sentence 2</a>" in lines
    form = site.get(f"{address}/revise").get_data(as_text=True)
    assert TEXT in form and 'name="names" value="separate"' in form
    changed = TEXT.replace("grabbed me", "held me")
    data = {"text": changed, "names": "separate", "revises": address.removeprefix("/r/")}
    assert site.post("/reports", data=data).location == address
    finish(site, address)
    changes = site.get(f"{address}/2/changes").get_data(as_text=True)
    assert "<del>grabbed</del>" in changes and "<ins>held</ins>" in changes
    reader = share(site, address, "separate", 2)
    assert site.get(f"{reader}/1").status_code == 404
    for page in (reader, f"{reader}/2", f"{reader}/2/how", f"{reader}/2/report.json", f"{reader}/2/save"):
        answer = site.get(page)
        assert answer.status_code == 200, page
        shown = answer.get_data(as_text=True)
        for name in ("Hanson", "4821", "Elm Street", address):
            assert name not in shown, (page, name)


def test_a_report_with_names_is_shared_with_labels(site: FlaskClient) -> None:
    address = send(site, TEXT).location
    assert "Hanson" in finish(site, address)
    reader = share(site, address, "separate")
    page = finish(site, reader)  # The second run
    assert "Officer 1 grabbed Reporter on Place 1 on Monday." in page
    for path in ("", "/1", "/1/how", "/1/report.txt", "/1/report.json", "/1/save", "?show=details", "?show=account"):
        answer = site.get(reader + path)
        assert answer.status_code == 200, path
        for name in ("Hanson", "4821", "Elm Street", address):
            assert name not in answer.get_data(as_text=True), (path, name)
    assert "Hanson" in words(site.get(f"{address}/1/names"))  # And the writer can look up who it is
    assert "Hanson" in words(site.get(address))


def test_names_stay_if_asked(site: FlaskClient) -> None:
    address = send(site, TEXT).location
    assert "Hanson" in finish(site, address)
    assert site.get(f"{address}/1/names").status_code == 410


def test_other_languages_are_refused_at_once(site: FlaskClient) -> None:
    answer = send(site, "Der Beamte hat mich am Montag auf der Strasse festgehalten und geschlagen.")
    assert answer.status_code == 422
    assert "Der Beamte" in words(answer)


def test_a_wrong_token_is_our_problem_not_the_persons(real: HttpDaemon, tmp_path: Path) -> None:
    with pytest.raises(DaemonDown):
        HttpDaemon("http://127.0.0.1:18732", "wrong").submit(TEXT, "inline")


def test_the_stand_in_is_like_the_real_one(real: HttpDaemon, site: FlaskClient) -> None:
    """Else the other tests prove nothing."""
    job_id = real.submit(TEXT, "inline")
    while real.job(job_id)["status"] in ("queued", "accepted", "running"):
        time.sleep(0.2)
    assert set(real.job(job_id)["progress"]) == set(PROGRESS)
    report = real.report(job_id)
    assert set(report) == set(REPORT)
    assert set(report["record"]) == set(REPORT["record"])
    log = real.log(job_id)
    assert {(e["kind"], *sorted(e)) for e in log} == {(e["kind"], *sorted(e)) for e in LOG}
    assert real.text(job_id) == TEXT
    assert real.version() >= API


def test_the_reasons_for_a_gap_have_words() -> None:
    from ntnrt.render.structured_v2 import _NOT_RECOGNIZED, _WHY_NO_EVENT

    assert {_NOT_RECOGNIZED, *_WHY_NO_EVENT.values()} == set(wording.GAPS)


def test_every_section_and_stage_has_words(real: HttpDaemon) -> None:
    import factualreport
    from factualreport.result import FORMAT_VERSION

    file = Path(factualreport.__file__).parent / "schema" / f"result-{FORMAT_VERSION}.json"
    known = set(json.loads(file.read_text(encoding="utf-8"))["x-sections"])
    assert known - set(wording.SECTIONS) == {"unresolved_events"}  # Shown as "excerpts"
    job_id = real.submit(TEXT, "inline")
    while real.job(job_id)["status"] in ("queued", "accepted", "running"):
        time.sleep(0.2)
    assert set(real.report(job_id)["record"]["steps"]) <= set(wording.STAGES)


def test_the_check_makes_a_real_report(real: HttpDaemon, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    check(Config(data_dir=tmp_path), real, None)
    assert "ok      report: made one in" in capsys.readouterr().out
