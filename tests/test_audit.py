"""The audit view, the two addresses, and versions (SDD-003, P3)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from flask.testing import FlaskClient

from frplatform import audit
from frplatform.daemon import DaemonDown
from frplatform.references import References, for_reading
from tests.conftest import LOG, REPORT, StandIn
from tests.test_pages import send, share, words


def report(**sections: Any) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(json.dumps(REPORT))
    data["sections"] = [{"id": id, "title": id.upper(), "items": items} for id, items in sections.items()]
    return data


def key(address: str) -> str:
    return address.removeprefix("/r/")


def revise(client: FlaskClient, address: str, text: str = "He held my arm.", names: str = "keep") -> Any:
    return client.post("/reports", data={"text": text, "names": names, "revises": key(address)})


# -- two addresses ------------------------------------------------------------------


def test_the_readers_address_shows_the_report_and_no_more(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data["record"]["options"]["details"] = "separate"
    address = send(client, "My own words.", "separate").location
    reader = f"/r/{for_reading(key(address))}"
    assert client.get(reader).status_code == 404  # Nobody asked for it yet
    assert share(client, address, "separate") == reader
    for path in ("", "/1", "/1/how", "/1/report.txt", "/1/report.json"):
        page = client.get(reader + path)
        assert page.status_code == 200, path
        assert key(address) not in page.get_data(as_text=True)
        assert "My own words" not in page.get_data(as_text=True)
    for path in ("/1/text", "/1/names", "/1/names.json", "/revise", "/1/share", "/delete"):
        assert client.get(reader + path).status_code == 404, path
        assert path not in client.get(reader).get_data(as_text=True)
        assert path not in client.get(reader + "/1/how").get_data(as_text=True)


def test_a_reader_cannot_change_the_report(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client).location
    assert revise(client, share(client, address)).status_code == 404
    assert revise(client, "/r/unknown").status_code == 404
    assert len(daemon.sent) == 1


def test_reports_from_before_there_were_versions(tmp_path: Path) -> None:
    from frplatform.references import _fingerprint

    with sqlite3.connect(tmp_path / "references.sqlite") as db:
        db.execute("CREATE TABLE submissions (fingerprint TEXT PRIMARY KEY, job_id TEXT NOT NULL, "
                   "created_at TEXT NOT NULL)")
        db.execute("INSERT INTO submissions VALUES (?, 'job_old', '2026-12-25T10:00:00+00:00')", (_fingerprint("old"),))
    for _ in range(2):  # The second start finds the new tables
        references = References(tmp_path)
    found = references.open("old")
    assert found and found.writer and [(v.number, v.job_id, v.names) for v in found.versions] == [(1, "job_old", None)]
    reader = references.open(for_reading("old"))
    assert reader and not reader.writer and reader.versions == found.versions


# -- coming back --------------------------------------------------------------------


@pytest.mark.parametrize("typed", ["{0}", " {0}\n", "https://report.example.org/r/{0}", "localhost/r/{0}/1/how"])
def test_coming_back(client: FlaskClient, typed: str) -> None:
    address = send(client).location
    answer = client.post("/return", data={"reference": typed.format(key(address))})
    assert answer.status_code == 303 and answer.location == address


@pytest.mark.parametrize("typed", ["", "x", "a" * 24, "job_secret", "//evil.example/r/x", "/r/" + "a" * 25])
def test_coming_back_with_something_else(client: FlaskClient, typed: str) -> None:
    send(client)
    assert client.post("/return", data={"reference": typed}).status_code == 404


# -- versions -----------------------------------------------------------------------


def test_a_new_version_leaves_the_old_one(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client, "\nHe <b>grabbed</b> me.\r\nThen he left.", "separate").location
    form = client.get(f"{address}/revise").get_data(as_text=True)
    assert "\n\nHe &lt;b&gt;grabbed&lt;/b&gt; me.\nThen he left.</textarea>" in form
    assert 'name="names" value="separate"' in form and f'name="revises" value="{key(address)}"' in form
    daemon.jobs["job_secret2"] = ("done", report(observed_events=[{"text": "He held Reporter."}]))
    assert revise(client, address).location == address
    newest, first = words(client.get(address)), words(client.get(f"{address}/1"))
    assert "He held Reporter." in newest and "Version 2 of 2." in newest
    assert "He grabbed Reporter." in first and "There is a newer one." in first
    assert "Version 1 , handed in" in words(client.get(f"{address}/2/how")).replace("Version 1,", "Version 1 ,")
    assert client.get(f"{address}/3").status_code == 404


def test_a_failed_version_does_not_hide_the_report(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client).location
    daemon.jobs["job_secret2"] = ("failed", {})
    revise(client, address)
    page = client.get(address)
    assert "Version 1 of the report is still there." in words(page)
    assert f"{address}/1" in page.get_data(as_text=True)
    # The third is compared with the first: the second has no report
    daemon.jobs["job_secret3"] = ("done", report(observed_events=[{"text": "He held Reporter."}]))
    revise(client, address)
    assert "since version 1" in words(client.get(address))
    assert "Version 1 of" in words(client.get(f"{address}/3/changes"))


def test_the_text_survives_when_a_revision_cannot_be_sent(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client).location
    daemon.problem = DaemonDown("away")
    page = revise(client, address, "He held my arm.").get_data(as_text=True)
    assert "He held my arm." in page and f'name="revises" value="{key(address)}"' in page


def test_a_text_that_is_no_longer_kept(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client).location
    revise(client, address)
    daemon.kept = False
    assert "no longer keep your earlier text" in words(client.get(f"{address}/revise"))
    assert client.get(f"{address}/1/text").status_code == 410
    assert "We no longer keep both texts." in words(client.get(f"{address}/2/changes"))


def test_what_remains_of_a_deleted_report(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client).location
    daemon.report_gone = True
    page = client.get(f"{address}/1/how")
    assert page.status_code == 200
    assert "no longer kept" in words(page) and "The report was ready" in words(page)
    assert client.get(f"{address}/1/text").status_code == 200
    assert client.get(address).status_code == 410


def test_the_comparison(client: FlaskClient, daemon: StandIn, tmp_path: Path) -> None:
    address = send(client, "He grabbed me. He left.").location
    daemon.jobs["job_secret2"] = ("done", report(
        observed_events=[{"text": "He <held> Reporter."}], quotes=[{"text": "Stop.", "speaker": "He"}]))
    revise(client, address, "He held me. He left.")
    page = client.get(f"{address}/2/changes").get_data(as_text=True)
    assert "<del>grabbed</del>" in page and "<ins>held</ins>" in page
    assert "<ins>&lt;held&gt;</ins>" in page and "<held>" not in page
    assert "Not there" in page  # The quote is new
    assert "1 line is the same" in page
    with sqlite3.connect(tmp_path / "references.sqlite") as db:
        db.execute("DELETE FROM sharing")  # As if it was shared before an address opened one version only
    client.get(address)
    reader = client.get(f"/r/{for_reading(key(address))}/2/changes").get_data(as_text=True)
    assert "&lt;held&gt;" in reader and "Your own text" not in reader and "He left" not in reader
    assert client.get(f"{address}/1/changes").status_code == 404


def test_neighbouring_words_are_marked_as_one() -> None:
    [change] = audit.compare_texts(
        "I saw Ann Lee at the big old house today.", "I saw Person 1 at the big old house now.")
    assert [w for w, differs in change.old if differs] == ["Ann Lee", "today."]
    assert "".join(w for w, _ in change.new) == "I saw Person 1 at the big old house now."


def test_the_comparison_says_what_else_can_make_a_difference(client: FlaskClient, daemon: StandIn) -> None:
    address = send(client).location
    other = report(observed_events=[{"text": "He held Reporter."}])
    other["record"]["options"]["details"] = "separate"
    other["record"]["code"] = "sha256:other"
    daemon.jobs["job_secret2"] = ("done", other)
    revise(client, address)
    page = words(client.get(f"{address}/2/changes"))
    assert "One version has labels" in page and "The program was changed" in page


# -- why it says that ---------------------------------------------------------------


def diagnostic(code: str, message: str, level: str = "info") -> dict[str, str]:
    return {"level": level, "code": code, "message": message}


def test_the_audit_view(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data = report(
        observed_events=[{"text": "He grabbed Reporter.", "sentence": "He brutally grabbed me.", "said_in": [1]}],
    )
    daemon.data["changes"] = [{"text": "stole", "replacement": "took", "sentence": "He stole it."},
                              {"text": "damn", "replacement": "", "sentence": "A damn mess."}]
    daemon.data["diagnostics"] = [
        diagnostic("POLICY_STRIP", "Strip certainty adverbs: 'completely'"),
        diagnostic("POLICY_STRIP", "Strip certainty adverbs: 'completely'"),
        diagnostic("POLICY_NEW", "A new kind: 'x'"),
        diagnostic("LEGAL_CONCLUSION_DETECTED", "Segment contains legal conclusion language: It was theft.", "warning"),
        diagnostic("ACTOR_UNRESOLVED", "6 statements have unresolved actors (pronouns without clear antecedent)"),
        diagnostic("PHYSICAL_ACTION_DESCRIBED", "Physical action described - preserving factual content: 'grabbed'"),
        diagnostic("SOMETHING_NEW", "Never heard of", "warning"),
    ]
    page = words(client.get(send(client).location + "/1/how"))
    for said in ("He brutally grabbed me. What happened : He grabbed Reporter.", "stole became took He stole it.",
                 "damn was left out",
                 "Strip certainty adverbs: “completely (2 times)”", "A new kind: “x”", "Never heard of",
                 "Words of law. They are the writer's claim, not a finding It was theft.",
                 "could not tell who did it: 6", "Physical act: “grabbed”",
                 "does not mean that it changed the report", "No AI model wrote on this report",
                 "25 December 2026, 10:00:00 UTC The text was handed in", "Reading what happened: 2.0 seconds"):
        assert said in page, said


def test_every_line_leads_to_its_sentences(client: FlaskClient, daemon: StandIn) -> None:
    said = ["Greg <b>Marsh</b> brutally grabbed me.", "I did not hit him.", "Marsh is corrupt and vile.", "Bye."]
    daemon.data = report(
        parties=[{"text": "Reporter", "said_in": None}, {"text": "Greg <b>Marsh</b>", "said_in": [1, 3]}],
        observed_events=[{"text": "Marsh grabbed Reporter.", "sentence": said[0], "said_in": [1]}],
        denials=[{"text": said[1].rstrip("."), "said_in": [2]}],
        please_check=[{"text": w, "note": "accusation or judgment", "sentence": said[2], "said_in": [3]}
                      for w in ("corrupt", "vile")],
        excerpts=[{"text": said[2], "note": "contains an accusation or a judgment", "said_in": [3]}],
        unresolved_events=[{"text": said[2], "note": "x", "said_in": [3]}],
        narrative=[{"text": "The whole account."}],
    ) | {"sentences": said}
    address = send(client).location
    html = client.get(address).get_data(as_text=True)
    link = f'{address}/1?show=details&amp;line=parties-2#parties-2'
    assert f'<a class="from" href="{link}">From sentences 1, 3</a>' in html
    assert '<li id="parties-2" data-said="1 3">Greg &lt;b&gt;Marsh' in html
    beside = html.partition("<aside")[2]
    assert [beside.count(f'<li id="a{n}"') for n in range(1, 6)] == [1, 1, 1, 1, 0]
    assert html.count("From sentence") == 5  # Not for the Reporter and the whole account
    assert "which sentence each line comes from" in html
    how = client.get(f"{address}/1/how")
    page = words(how).partition("what the report made of it")[2]
    assert "me. People : Greg <b>Marsh</b> What happened : Marsh grabbed Reporter. I did not hit him. " \
        "What the writer says did not happen Marsh is corrupt" in page
    assert page.count("Please check these words") == page.count("What we could not list as an event") == 1
    assert "Bye. Only in the account as a whole." in page
    for number in range(1, 5):
        assert how.get_data(as_text=True).count(f'<li id="s{number}">') == 1
    assert "<b>Marsh" not in html + how.get_data(as_text=True)
    assert "Which sentence each event comes from" not in words(how)


def test_an_older_report_does_not_point_to_sentences(client: FlaskClient, daemon: StandIn) -> None:
    del daemon.data["sentences"], daemon.data["sections"][0]["items"][0]["said_in"]
    address = send(client).location
    assert "From sentence" not in words(client.get(address))
    assert "which sentence each event comes from" in words(client.get(address))
    how = words(client.get(f"{address}/1/how"))
    assert "Which sentence each event comes from" in how and "Every sentence" not in how
    assert "He grabbed Reporter. He brutally grabbed me." in how


def test_other_numbers_are_no_change_in_the_report() -> None:
    old, new = (report(denials=[{"text": "I did not hit him.", "said_in": [n]}]) for n in (2, 5))
    assert audit.compare_reports(old, new) == ([], ["What the writer says did not happen"])


def test_the_writer_knows_that_others_can_read_the_sentences(client: FlaskClient) -> None:
    assert "The report quotes your sentences word for word" in words(client.get(send(client).location + "/1/share"))


def test_every_changed_word_by_sentence(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data = report(original_wording=[{"text": "damn"}])
    daemon.data["changes"] = [
        {"text": "clearly", "replacement": "", "sentence": "He clearly <stole> it."},
        {"text": "<stole>", "replacement": "took", "sentence": "He clearly <stole> it."},
        {"text": "", "replacement": "described as", "sentence": "He is a liar."},
    ]
    address = send(client).location + "/1/how"
    html = client.get(address).get_data(as_text=True)
    page = words(client.get(address))
    assert "clearly was left out, <stole> became took He clearly <stole> it." in page
    assert "described as was added He is a liar." in page
    assert "&lt;stole&gt;" in html and "<stole>" not in html
    assert "every word that the rules changed" in page and "can be incomplete" not in page
    assert "damn" not in page  # The old, shorter list
    assert "AI model changed after that" not in page and "The labels are not listed" not in page


def test_the_list_says_what_it_does_not_cover(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data["changes"] = []
    daemon.data["record"]["options"]["details"] = "separate"
    daemon.data["record"]["writing_models"] = [
        {"step": "ai_review", "provider": "ollama", "model": "m", "outcome": "applied", "on_this_computer": True}]
    page = words(client.get(send(client).location + "/1/how"))
    assert "has the same words as the text" in page
    assert "does not show what the AI model changed after that" in page and "The labels are not listed" in page


@pytest.mark.parametrize("listed", [False, True])
def test_an_older_report_does_not_claim_to_list_every_change(
    client: FlaskClient, daemon: StandIn, listed: bool
) -> None:
    daemon.data = report(original_wording=[{"text": "damn"}]) | {"changes": None}
    if not listed:  # Before format 1.5 there was no such list at all
        del daemon.data["changes"]
    page = words(client.get(send(client).location + "/1/how"))
    assert "damn was left out" in page and "can be incomplete" in page


def test_the_log_after_an_interruption() -> None:
    log = [*LOG[:3], {"at": "2026-12-25T10:05:00+00:00", "kind": "status", "status": "running"}, *LOG[2:],
           {"at": "2026-12-25T10:06:00+00:00", "kind": "a_later_kind"}]
    assert [what for _, what in audit.story(log)] == [
        "The text was handed in", "The work began", "The work began again, after an interruption",
        "The report was ready"]
    assert audit.steps(log) == [("Reading what happened", "2.0 seconds"), ("Writing the report", "under 0.1 seconds")]


def test_words_that_could_be_names(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data["record"]["options"]["details"] = "separate"
    daemon.data["diagnostics"] = [diagnostic(
        "CLEAN_REPORT", "CLEAN REPORT: names were replaced. Check it. These words were kept, but could be names: "
                        "Brook, Alder. Sentences in another language were left out: 1.")]
    assert "could be names: Brook, Alder." in words(client.get(send(client).location))


def test_the_writer_sees_every_word_that_was_dropped(client: FlaskClient, daemon: StandIn) -> None:
    daemon.data = report(narrative=[{"text": "The heating went out. I called him."}])
    page = client.get(send(client, "The heating completely went out.\nI called him.").location + "/1/text")
    assert "<del>completely " in page.get_data(as_text=True)
    assert "1 line is the same" in words(page)


@pytest.mark.parametrize(("old", "new"), [("", "A."), ("A.", ""), ("A. B. C.", "A. C."), ("A b c d.", "X y z w.")])
def test_a_comparison_loses_nothing(old: str, new: str) -> None:
    changes = audit.compare_texts(old, new)
    kept = sum(c.same for c in changes)
    for text, side in ((old, "old"), (new, "new")):
        shown = ["".join(w for w, _ in getattr(c, side)) for c in changes if getattr(c, side)]
        sentences = [s for s in text.replace(". ", ".\n").split("\n") if s]
        assert len(shown) + kept == len(sentences) and all(s in sentences for s in shown)
    assert audit.compare_texts(old, old) == []
