"""What a reader can rely on, and what not (SDD-003, P5)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from flask.testing import FlaskClient

import frplatform
from tests.conftest import StandIn
from tests.test_audit import report
from tests.test_pages import send, words

CHECK = "He <stole> it, the corrupt cop."
FULL = {
    "observed_events": [{"text": "He grabbed Reporter."}],
    "timeline": [{"text": "It began.", "when": "May 1"}],
    "original_wording": [{"text": "stole", "replacement": "took"}, {"text": "damn"}],
    "quotes": [{"text": "Stop.", "speaker": "Officer 1", "note": "said"}],
    "quotes_unresolved": [{"text": "Go.", "note": 'speaker given only as "he"'}],
    "reservations": [{"text": "He left", "note": "heard", "certainty": "reported"}],
    "please_check": [{"text": "corrupt", "note": "accusation or judgment", "sentence": CHECK},
                     {"text": "<stole>", "note": "accusation or judgment", "sentence": CHECK},
                     {"text": "wanted", "note": "motive or state of mind", "sentence": "He wanted it."}],
    "excerpts": [{"text": "It was cold.", "note": "NTNRT saw no event in it"},
                 {"text": "Lies.", "note": "contains an accusation or a judgment"},
                 {"text": "It was " + "very " * 40 + "late.", "note": "NTNRT saw no event in it"},
                 {"text": "Case OL-2023-0447.", "note": "a reason from a later version"}],
    "narrative": [{"text": "The whole account."}],
}


def test_the_gaps_come_before_the_report(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data = report(**FULL)
    page = client.get(send(client).location)
    said = words(page)
    assert said.index("4 sentences could not be listed as events, or not in full") < said.index("He grabbed Reporter.")
    assert "2 sentences state something that we cannot verify" in said
    for id in re.findall(r'<li><a href="#(\w+)">', page.get_data(as_text=True)):
        assert f'<section id="{id}" class="card">' in page.get_data(as_text=True)
    assert said.count("We saw no event in these") == 1
    assert "A reason from a later version" in said


def test_a_report_without_gaps_does_not_claim_to_be_complete(client: FlaskClient) -> None:
    said = words(client.get(send(client).location))
    assert "Before you rely on it" not in said
    assert "What this report can miss" in said


def test_a_claim_is_shown_in_its_sentence(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data = report(**FULL)
    page = client.get(send(client).location).get_data(as_text=True)
    assert 'He <b class="word">&lt;stole&gt;</b> it, the <b class="word">corrupt</b> cop.' in page
    assert page.count("cop.") == 1  # Two words, one sentence
    assert "“corrupt” can accuse or judge" in page and "“wanted” says what somebody wanted or felt" in page
    assert "says nothing about who is right" in page


def test_the_text_file_says_what_the_page_says(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data = report(**FULL)
    daemon.data["record"]["options"]["details"] = "separate"
    address = send(client).location
    file = client.get(f"{address}/1/report.txt")
    page = words(client.get(address))
    text = " ".join(file.get_data(as_text=True).replace("  * ", " ").split())
    for said in ("Nothing in it has been verified", "can still show who is meant", "4 sentences could not be listed",
                 "We saw no event in these", "What this report can miss", "very " * 40 + "late.",
                 "He <stole> it, the corrupt cop.", "“damn (left out)”".strip("“”"), "stole → took",
                 "Officer 1: “Stop.”", "the account only says “he”", "the writer was told this", "May 1 It began."):
        assert said in text, said
        assert said in page, said
    assert "NTNRT" not in text
    assert max(map(len, file.get_data(as_text=True).splitlines())) <= 90


def test_the_wording_of_a_model_is_the_report_in_the_file_too(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data = report(**FULL)
    daemon.data["text"] = "THE MODEL'S OWN WORDING"
    daemon.data["record"]["writing_models"] = [
        {"model": "m", "outcome": "applied", "on_this_computer": False}]
    address = send(client).location
    page, file = client.get(address), client.get(f"{address}/1/report.txt").get_data(as_text=True)
    for shown in (words(page), " ".join(file.split())):
        assert "THE MODEL'S OWN WORDING" in shown and "ran outside this computer" in shown
        assert "He grabbed Reporter." not in shown
    assert 'href="#excerpts"' not in page.get_data(as_text=True)  # There is no such place on this page


def test_saved_files_can_be_told_apart_and_do_not_give_the_address_away(client: FlaskClient,
                                                                        daemon: StandIn) -> None:
    daemon.key = {"details": []}
    address = send(client).location
    for kind, named in (("report.txt", "report-2026-12-25-version-1.txt"),
                        ("report.json", "report-2026-12-25-version-1.json"),
                        ("names.json", "names-2026-12-25-version-1.json")):
        answer = client.get(f"{address}/1/{kind}")
        assert f'filename="{named}"' in answer.headers["Content-Disposition"]
        assert address.removeprefix("/r/") not in answer.get_data(as_text=True)


def test_the_page_warns_that_a_browser_prints_the_address(client: FlaskClient) -> None:
    address = send(client).location
    assert "Headers and footers" in words(client.get(address + "/1/save"))
    assert "lets others change the report" in words(client.get(address + "/1/save"))


def test_the_names_page_says_what_was_not_replaced(client: FlaskClient, daemon: StandIn) -> None:
    daemon.key = {"details": [
        {"label": "Officer 1", "kind": "person", "said": ["Hanson"], "title": "Officer"},
        {"label": "[Badge 1]", "kind": "number", "said": ["4821"], "type": "badge", "of": "Officer 1"},
        {"label": "[Description 1]", "kind": "description", "said": ["tall blond"], "type": "looks"},
        {"label": "Vehicle 1", "kind": "vehicle", "said": ["a blue Honda"], "type": "vehicle"},
        {"label": "[Sentence 1]", "kind": "sentence", "said": ["Hola."], "type": "es"},
        {"label": "Person 1", "kind": "person", "said": ["Laura"]},
        {"label": "New 1", "kind": "novelty", "said": ["x"]},
    ]}
    said = words(client.get(send(client).location + "/1/names"))
    replaced, rest = said.split("These stay in the report")
    stayed, left_out = rest.split("These were left out of the report")
    assert "Officer 1 Person (Officer) Hanson" in replaced and "Number (badge), belongs to Officer 1 4821" in replaced
    assert "Person 1 Laura" in replaced and "New 1 Novelty x" in replaced
    assert "How somebody looks tall blond" in stayed and "Vehicle a blue Honda" in stayed
    assert "[Description 1]" not in said and "Hola." in left_out


def test_what_to_expect_is_said_once(client: FlaskClient) -> None:
    first = client.get("/write").get_data(as_text=True)
    assert '<section class="expect">' in first and "you accept what is said" in first
    said = words(client.get("/write"))
    for promise in ("tone and your wording will not be kept", "the program makes mistakes", "change your text",
                    "do not check, confirm or support"):  # FactualReport.md §6
        assert promise in said
    send(client)
    later = client.get("/write").get_data(as_text=True)
    assert '<details class="expect"><summary>What to expect</summary>' in later
    assert "you accept what is said" in later


def test_the_last_part_of_the_wait_is_not_hidden(client: FlaskClient, daemon: StandIn) -> None:
    daemon.status = "running"
    daemon.progress.update(stage_index=31, stage_total=31, stage_name="package", remaining_ms=0)
    said = words(client.get(send(client).location))
    assert "Finishing the report." in said and "31 of 31" not in said and "seconds" not in said


def test_what_the_pages_must_not_be() -> None:
    """SDD §4.5, as far as a program can tell. The rest is in the review, §0.4."""
    root = Path(frplatform.__file__).parent
    files: list[Any] = [*root.glob("templates/*"), *root.glob("static/*.js"), *root.glob("static/*.css")]
    assert len(files) > 15
    for file in files:
        code = file.read_text(encoding="utf-8")
        for never in ("beforeunload", "Approve", "Reject", "analytics", "assistant", "http://",
                      "//cdn"):
            assert never not in code, (file.name, never)
        # One file may remember, and only for those who tick the box. See SDD-004
        assert ("localStorage" in code) == (file.name == "memory.js"), file.name
