"""The screens of SDD-004: what is beside what, what others get, and what works without a script."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from flask.testing import FlaskClient

import frplatform
from frplatform import audit, wording
from frplatform.app import create_app
from frplatform.config import Config, ConfigError
from frplatform.daemon import DaemonDown, DaemonError
from tests.conftest import StandIn
from tests.test_audit import key, report, revise
from tests.test_pages import send, share, words

SAID = ["Dunphy came at noon.", "He took my bag.", "I called him."]


def with_labels(daemon: StandIn, number: int = 2) -> None:
    """The next job holds the copy with labels."""
    copy = report(observed_events=[{"text": "Person 1 took a bag.", "said_in": [2]}])
    copy["sentences"] = ["Person 1 came at noon.", "He took my bag.", "I called him."]
    copy["record"]["options"]["details"] = "separate"
    daemon.jobs[f"job_secret{number}"] = ("done", copy)


def named(daemon: StandIn) -> None:
    daemon.data = report(
        excerpts=[{"text": SAID[0], "note": "x", "said_in": [1]}],
        denials=[{"text": "Dunphy did not ask.", "said_in": [1, 3]}],
        observed_events=[{"text": "Dunphy took a bag.", "said_in": [2]}],
        timeline=[{"text": SAID[0], "said_in": [1]}],
        parties=[{"text": "Dunphy", "said_in": [1, 2]}],
        narrative=[{"text": " ".join(SAID)}],
    ) | {"sentences": SAID}


# -- sharing -----------------------------------------------------------------------


def test_others_get_the_copy_and_nothing_else(client: FlaskClient, daemon: StandIn) -> None:
    named(daemon)
    with_labels(daemon)
    address = send(client).location
    reader = share(client, address, "separate")
    assert daemon.sent == [("He grabbed my arm.", "inline"), ("He grabbed my arm.", "separate")]
    assert "Dunphy took a bag." in words(client.get(address))  # The writer's own report stays as it was
    for path in ("", "/1", "/1/how", "/1/save", "/1/report.txt", "/1/report.json", "?show=account", "?as=nonsense"):
        answer = client.get(reader + path)
        assert "Dunphy" not in answer.get_data(as_text=True) and key(address) not in answer.get_data(as_text=True)
        assert answer.status_code == (404 if "as=" in path else 200), path
    assert client.get(f"{reader}?as=keep").status_code == 404
    revise(client, address)
    assert client.get(f"{reader}/2").status_code == 404  # What comes later is not shared by itself
    assert "Person 1 took a bag." in words(client.get(reader))
    assert "There is a newer version." in words(client.get(f"{address}/2/share"))


def test_the_writer_looks_first(client: FlaskClient, daemon: StandIn) -> None:
    named(daemon)
    with_labels(daemon)
    address = send(client).location
    answer = client.post(f"{address}/1/copy", data={"names": "separate"})
    assert answer.location == f"{address}/1?as=separate"
    page = client.get(answer.location).get_data(as_text=True)
    assert "Person 1 took a bag." in page and "Dunphy" not in page
    assert "So far nobody but you can see it." in page and "/revise" not in page
    links = re.findall(rf'href="({address}/1[^"]*)"', page)
    assert links and all("as=separate" in link or "/share?" in link for link in links)  # No way out by accident
    share(client, address, "separate")
    assert len(daemon.sent) == 2  # The copy that was looked at is the one that is shared
    assert client.post(f"{address}/1/copy", data={"names": "x"}).status_code == 400


def test_the_same_form_needs_no_second_run(client: FlaskClient, daemon: StandIn) -> None:
    share(client, send(client).location, "keep")
    assert len(daemon.sent) == 1


def test_a_copy_that_failed_is_made_again(client: FlaskClient, daemon: StandIn) -> None:
    daemon.jobs["job_secret2"] = ("failed", {})
    address = send(client).location
    client.post(f"{address}/1/copy", data={"names": "separate"})
    assert "Back to sharing, to try it again" in words(client.get(f"{address}/1?as=separate"))
    with_labels(daemon, 3)
    client.post(f"{address}/1/copy", data={"names": "separate"})
    assert "Person 1 took a bag." in words(client.get(f"{address}/1?as=separate"))
    assert daemon.deleted == ["job_secret2"]  # It held the text too


def test_a_copy_in_the_making_shows_no_names(client: FlaskClient, daemon: StandIn) -> None:
    named(daemon)
    daemon.jobs["job_secret2"] = ("running", {})
    address = send(client).location
    page = client.get(share(client, address, "separate"))
    assert 'id="progress"' in page.get_data(as_text=True) and "Dunphy" not in words(page)


@pytest.mark.parametrize("problem", [DaemonDown("away"), DaemonError(410, "gone", "")])
def test_nothing_is_shared_without_its_copy(
    client: FlaskClient, daemon: StandIn, monkeypatch: pytest.MonkeyPatch, problem: Exception,
) -> None:
    address = send(client).location

    def fail(job_id: str) -> str:
        raise problem

    monkeypatch.setattr(daemon, "text", fail)
    client.post(f"{address}/1/sharing", data={"address": "new", "names": "separate"})
    assert "Nobody but you can open the report." in words(client.get(f"{address}/1/share"))


def test_a_report_with_labels_can_be_shared_with_names(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client, names="separate").location
    share(client, address, "keep")
    assert [details for _, details in daemon.sent] == ["separate", "inline"]


# -- the report --------------------------------------------------------------------


def test_what_happened_comes_first_and_gaps_last(client: FlaskClient, daemon: StandIn) -> None:
    named(daemon)
    html = client.get(send(client).location).get_data(as_text=True)
    assert re.findall(r'<section id="(\w+)" class="card">', html) == [
        "observed_events", "denials", "excerpts", "timeline", "parties", "narrative"]
    # Paper has all of it, the page one view at a time
    assert re.findall(r'<div class="view( off)?">', html) == ["", " off", " off", " off"]


def test_a_line_and_its_sentences_without_a_script(client: FlaskClient, daemon: StandIn) -> None:
    named(daemon)
    address = send(client).location

    def marked(question: str) -> list[tuple[str, str]]:
        html = client.get(f"{address}/1?{question}").get_data(as_text=True)
        return re.findall(r'<li id="([\w-]+)" class="on"|<li id="([\w-]+)" data-said="[\d ]+" class="on"', html)

    assert marked("line=denials-1") == [("denials-1", ""), ("", "a1"), ("", "a3")]
    assert marked("sentence=2") == [("observed_events-1", ""), ("parties-1", ""), ("", "a2")]
    assert marked("line=nonsense&sentence=99&show=nonsense") == []
    page = words(client.get(f"{address}/1?line=denials-1"))
    assert f"From the account {SAID[0]} {SAID[2]}" in page


def test_the_account_leads_to_its_sentences_only_if_they_fit() -> None:
    data = report(narrative=[{"text": "He took “it.” I left. At 5 p.m. he came."}])
    data["sentences"] = ["He took “it.”", "I left.", "At 5 p.m. he came."]
    # "p.m." looks like the end of a sentence. A wrong number would be worse than none
    assert audit.pieces(data) is None
    data["sentences"] = ["He took “it.”", "I left."]
    data["sections"][0]["items"][0]["text"] = "He took “it.”\n\nI left."
    assert audit.pieces(data) == [("He took “it.”", 1), ("\n\n", None), ("I left.", 2)]
    data["sentences"] = ["I left.", "He took “it.”"]
    assert audit.pieces(data) is None


def test_the_steps_of_the_wait() -> None:
    def states(**progress: object) -> list[str]:
        job = {"status": "running", "progress": dict.fromkeys(
            ("position", "wait_ms", "stage_index", "stage_total", "stage_name", "remaining_ms")) | progress}
        return [state for _, state in wording.progress(job)["parts"]]

    assert states() == [""] * 6
    assert states(stage_name="extract_events", stage_index=13, stage_total=31) == ["Done", "Done", "Now", "", "", ""]
    assert states(stage_name="of a later version", stage_index=13, stage_total=31) == [""] * 6
    assert states(stage_name="package", stage_index=31, stage_total=31) == ["Done"] * 6


# -- the other pages ---------------------------------------------------------------


def test_the_example_is_a_report_and_belongs_to_nobody(client: FlaskClient, daemon: StandIn) -> None:
    daemon.problem = DaemonDown("away")
    for path in ("/example", "/example?show=order", "/example?line=observed_events-1"):
        answer = client.get(path)
        html = answer.get_data(as_text=True)
        assert answer.status_code == 200 and "are invented" in html and "/r/" not in html
        for link in re.findall(r'href="(/[^"#]+)', html):
            assert client.get(link.replace("&amp;", "&")).status_code == 200, link


def test_every_page_but_the_first_can_be_left_quickly(daemon: StandIn, tmp_path: Path) -> None:
    client = create_app(Config(data_dir=tmp_path, leave_to="https://weather.example/"), daemon).test_client()
    address = send(client).location
    leave = 'id="leave" rel="noreferrer" href="https://weather.example/"'
    assert leave not in client.get("/").get_data(as_text=True)
    for path in ("/write", "/reports", "/example", address, f"{address}/1/how", f"{address}/1/share",
                 f"{address}/1/save", f"{address}/1/text", f"{address}/delete", "/r/unknown", "/deleted"):
        assert leave in client.get(path).get_data(as_text=True), path
    assert "It cannot clear the history of your browser." in words(client.get("/write"))
    for wrong in ("http://weather.example/", "javascript:alert(1)", "/", ""):
        with pytest.raises(ConfigError):
            Config(leave_to=wrong)


def test_nothing_comes_from_another_site() -> None:
    root = Path(frplatform.__file__).parent
    css = (root / "static/style.css").read_text(encoding="utf-8")
    fonts = re.findall(r"url\(([^)]+)\)", css)
    assert len(fonts) == 4 and all((root / "static" / font).is_file() for font in fonts)
    for file in root.glob("templates/*"):
        code = file.read_text(encoding="utf-8")
        assert "https://" not in code and " style=" not in code and "onclick" not in code, file.name  # The CSP
