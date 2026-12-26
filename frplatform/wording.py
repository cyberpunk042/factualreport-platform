"""What the app says about a report and its progress, in plain words.

The Engine's own titles are made for print and for programs. Nothing here may say more
than the Engine does: a section it does not know keeps the Engine's title.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from itertools import count
from typing import Any

# Section id -> title, and what a reader must know about it
SECTIONS: dict[str, tuple[str, str]] = {
    "parties": ("People", ""),
    "reference_data": ("Dates, places and numbers", "As the writer states them."),
    "observed_events": ("What happened", "Acts as the writer tells them. Nobody has verified them."),
    "unclear_events": ("What happened, with an open question",
                       "The account does not make clear who or what is meant."),
    "denials": ("What the writer says did not happen", "In the writer's own words."),
    "reported_claims": ("What others told the writer", "Passed on by the writer. Not verified."),
    "reservations": ("What the writer is not certain of", "In the writer's own words."),
    "follow_up_events": ("What was done afterwards", ""),
    "items_discovered": ("Things the writer says were found", ""),
    "source_derived": ("Results of the writer's research", "In the writer's own words. Not verified."),
    "state_acute": ("What the writer felt at the time", ""),
    "state_injury": ("Injuries the writer reports", ""),
    "state_psychological": ("Emotional effects the writer reports", ""),
    "state_socioeconomic": ("Economic effects the writer reports", ""),
    "state_general": ("Other things the writer reports about themselves", ""),
    "legal_allegations": ("Legal claims by the writer", "These are claims, not established facts."),
    "descriptions": ("How the writer describes people and things", ""),
    "inferences": ("What the writer concludes", "Conclusions, not observations."),
    "interpretations": ("What the writer thinks others meant", "Impressions, not observations."),
    "contested_allegations": ("Claims of a wider problem", "Claims by the writer. Not verified."),
    "medical_findings": ("Medical statements the writer cites", ""),
    "administrative_actions": ("Administrative steps", ""),
    "quotes": ("What people said, according to the writer", ""),
    "quotes_unresolved": ("Quotes without a named speaker", ""),
    "timeline": ("In the order it was told", "Order of the account, not always the order of events."),
    "questions": ("Questions that remain open", ""),
    "please_check": ("Please check these words",
                     "In these sentences the writer states something as fact that we cannot verify. They are listed "
                     "so that nobody repeats it as fact by mistake. This says nothing about who is right."),
    "excerpts": ("What we could not list as an event",
                 "We found no clear event in these sentences, or not all that they tell. Please read them."),
    "not_analyzed": ("Sentences in another language", "We did not work on these. They are word for word."),
    "original_wording": ("Words we replaced or left out",
                         "So that you can see what changed. These are not all changed words."),
    "narrative": ("The whole account in neutral words", "Written automatically. Compare it with what you wrote."),
}

STAGES: dict[str, str] = {
    **dict.fromkeys(("normalize", "segment", "tag_spans", "annotate_context"), "Reading what happened"),
    **dict.fromkeys(("classify_statements", "decompose", "tag_epistemic", "attribute_statements",
                     "classify_atomic", "link_provenance"),
                    "Separating what was seen from what was thought or heard"),
    **dict.fromkeys(("extract_identifiers", "extract_entities", "extract_events", "classify_events",
                     "resolve_quotes", "extract_items", "build_ir"),
                    "Finding people, places and events"),
    **dict.fromkeys(("resolve_coreference", "resolve_actors", "build_enhanced_timeline", "group_statements"),
                    "Working out who did what, and in which order"),
    **dict.fromkeys(("classify_evidence", "evaluate_policy", "find_witnesses", "select", "augment_ir"),
                    "Checking for words that judge"),
    **dict.fromkeys(("render", "render_structured", "safety_scrub", "cleanup_punctuation", "package"),
                    "Writing the report"),
}

PREPARING = "Preparing your report"

# Why a sentence is not listed as an event: the Engine's note -> a heading
GAPS = {
    "NTNRT saw no event in it": "We saw no event in these",
    "NTNRT did not recognize who did what": "We did not recognize who did what",
    "NTNRT was not sure enough to list its event": "We were not sure enough of the event",
    "one act of it is listed, but it tells more": "We listed a part of these, but they tell more",
    "contains an accusation or a judgment": "These accuse or judge, so we do not list them as events",
    "does not say who is meant": "These do not say who is meant",
    "not a full sentence": "These are not full sentences",
    "has no verb": "These have no verb",
}

# Kinds of details that stay in a report with labels, as people call them. The Engine lists them all the same
STAYS = {"date": "Date or time", "description": "How somebody looks", "vehicle": "Vehicle"}
KINDS = {"person": "Person", "place": "Place", "organization": "Organization", "number": "Number",
         "sentence": "Sentence in another language", **STAYS}

CERTAINTY = {
    "uncertain": "the writer is not sure", "believed": "the writer believes this",
    "reported": "the writer was told this", "possible": "the writer calls this possible",
    "intended": "wanted or tried, not said to have happened", "denied": "the writer says this did not happen",
    "asked": "asked, not stated", "unclear": "unclear in the account",
}


@dataclass(frozen=True)
class Line:
    """One entry, as the page and the text file show it."""

    text: str
    lead: str = ""  # When, or who speaks
    why: tuple[str, ...] = ()
    marked: tuple[str, ...] = ()  # The words that the entry is about
    said_in: tuple[int, ...] = ()  # The sentences of the account that it comes from

    @property
    def parts(self) -> list[tuple[str, bool]]:
        """The text in pieces, and whether each is marked."""
        if not self.marked:
            return [(self.text, False)]
        words = "|".join(re.escape(w) for w in sorted(self.marked, key=len, reverse=True))
        pieces = re.split(rf"(?<!\w)({words})(?!\w)", self.text)
        return [(piece, i % 2 == 1) for i, piece in enumerate(pieces) if piece]


# Where a section stands on the page. What is not named here belongs to the report itself
VIEWS: dict[str, tuple[str, tuple[str, ...]]] = {
    "report": ("Report", ()),
    "order": ("In order", ("timeline",)),
    "details": ("People and details", ("parties", "reference_data")),
    "account": ("Whole account", ("narrative", "original_wording")),
}
_DETAILS = {"date": "Dates", "time": "Times", "location": "Places"}
_FIRST = ("observed_events", "unclear_events", "follow_up_events")  # What happened comes first
_LAST = ("please_check", "excerpts", "not_analyzed")  # And what the program could not do last


@dataclass(frozen=True)
class Section:
    """One section, ready to print."""

    id: str
    title: str
    note: str
    items: list[dict[str, Any]]

    @property
    def groups(self) -> list[tuple[str, list[Line]]]:
        """The entries, under a heading of their own where one reason holds for several."""
        if self.id == "please_check":
            return [("", _claims(self.items))]
        if self.id == "reference_data":
            kinds: dict[str, list[Line]] = {}
            for item in self.items:
                kind = item.get("group") or "other"
                line = _line(self.id, item)
                if kind not in _DETAILS and kind != "other" and not line.why:
                    line = replace(line, why=(re.sub(r"_id$", " number", kind).replace("_", " ").capitalize(),))
                kinds.setdefault(_DETAILS.get(kind, "Numbers"), []).append(line)
            return list(kinds.items())
        if self.id != "excerpts":
            return [("", [_line(self.id, item) for item in self.items])]
        found: dict[str, list[Line]] = {}
        for item in self.items:
            why = item.get("engine_note") or ""
            heading = GAPS.get(why, (item["note"] or "").capitalize())
            found.setdefault(heading, []).append(Line(item["text"], said_in=_said_in(item)))
        return list(found.items())

    @property
    def numbered(self) -> list[tuple[str, list[tuple[str, Line]]]]:
        """The groups, and each line with a name of its own on the page."""
        numbers = count(1)
        return [(heading, [(f"{self.id}-{next(numbers)}", line) for line in lines]) for heading, lines in self.groups]


def views(made: list[Section]) -> dict[str, list[Section]]:
    """Which sections each view shows. Views without any are left out."""
    placed = {id: view for view, (_, ids) in VIEWS.items() for id in ids}
    found: dict[str, list[Section]] = {view: [] for view in VIEWS}
    for section in made:
        found[placed.get(section.id, "report")].append(section)
    found["report"].sort(key=lambda s: _FIRST.index(s.id) - 9 if s.id in _FIRST else
                         _LAST.index(s.id) + 1 if s.id in _LAST else 0)
    return {view: shown for view, shown in found.items() if shown}


def sections(report: dict[str, Any]) -> list[Section]:
    """The sections with content, in the Engine's order."""
    given = {s["id"]: s for s in report["sections"] if s["items"]}
    if "excerpts" in given:
        given.pop("unresolved_events", None)  # The same sentences, for programs
    made = []
    for id, section in given.items():
        title, note = SECTIONS.get(id, (section["title"].capitalize(), ""))
        made.append(Section(id, title, note, [_readable(id, item) for item in section["items"]]))
    return made


def _readable(section: str, item: dict[str, Any]) -> dict[str, Any]:
    """The item, with a note that a person can read."""
    note = item.get("note")
    if note in ("no_speaker_attribution", "no_speaker_identified"):
        note = "the account does not say who said this"
    elif note and section == "reservations":
        note = f"because of the word “{note}”"
    elif note:  # The Engine calls itself by its name, which means nothing here
        note = note.replace("NTNRT was", "we were").replace("NTNRT", "we")
        note = re.sub(r'speaker given only as "(.+)"', r"the account only says “\1”", note)
    return {**item, "note": note, "engine_note": item.get("note")}


def _line(section: str, item: dict[str, Any]) -> Line:
    when, speaker = item.get("when"), item.get("speaker")
    lead = [when] if when and when not in item["text"] else []
    text = item["text"]
    if item.get("replacement"):
        text += f" → {item['replacement']}"
    elif section == "original_wording":
        text += " (left out)"
    why = [item["note"]] if item.get("note") else []
    if section in ("quotes", "quotes_unresolved"):
        text = f"“{text}”"
        why = [f"in the account: “{item['note']}”"] if section == "quotes" and item.get("note") else why
    if item.get("certainty") and section not in ("denials", "reported_claims"):
        why.append(CERTAINTY.get(item["certainty"], item["certainty"]))
    return Line(text, " ".join([*lead, *([f"{speaker}:"] if speaker else [])]), tuple(why), said_in=_said_in(item))


def _said_in(*items: dict[str, Any]) -> tuple[int, ...]:
    """Empty in reports from before Engine format 1.6."""
    return tuple(sorted({n for item in items for n in item.get("said_in") or []}))


def _claims(items: list[dict[str, Any]]) -> list[Line]:
    """The sentences to check, each once, with the words that counted."""
    found: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        found.setdefault(item.get("sentence") or item["text"], []).append(item)
    kinds = {"accusation or judgment": "can accuse or judge",
             "motive or state of mind": "says what somebody wanted or felt"}
    return [
        Line(sentence, "", tuple(f"“{i['text']}” {kinds[i['note']]}" if i.get("note") in kinds
                                 else f"“{i['text']}”" + (f": {i['note']}" if i.get("note") else "") for i in about),
             tuple(i["text"] for i in about), _said_in(*about))
        for sentence, about in found.items()
    ]


def caution(made: list[Section]) -> list[tuple[str, str]]:
    """What a reader should know before relying on the report: a section, and what is in it."""
    by_id = {s.id: s for s in made}
    told = []
    for id, one, many in (
        ("excerpts", "1 sentence could not be listed as an event, or not in full",
         "{} sentences could not be listed as events, or not in full"),
        ("please_check", "1 sentence states something that we cannot verify",
         "{} sentences state something that we cannot verify"),
        ("unclear_events", "1 event leaves open who or what is meant", "{} events leave open who or what is meant"),
        ("not_analyzed", "1 sentence is in another language, and we did not work on it",
         "{} sentences are in another language, and we did not work on them"),
    ):
        if id in by_id:
            n = sum(len(lines) for _, lines in by_id[id].groups)
            told.append((id, one if n == 1 else many.format(n)))
    return told


def labels(details: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """What was replaced by a label, what stays in the report as it is, and what was left out of it."""
    def named(d: dict[str, Any]) -> dict[str, Any]:
        what = d.get("title") or d.get("type")
        kind = KINDS.get(d["kind"], d["kind"].capitalize())
        if what and d["kind"] not in STAYS and what != d["kind"]:
            kind = f"{kind} ({what})"
        # "Person" under "Person 1" says nothing
        return {**d, "what": "" if d["kind"] not in STAYS and d["label"].startswith(f"{kind} ") else kind}

    made: dict[str, list[dict[str, Any]]] = {"replaced": [], "stayed": [], "left_out": []}
    for d in details:
        group = "stayed" if d["kind"] in STAYS else "left_out" if d["kind"] == "sentence" else "replaced"
        made[group].append(named(d))
    return made


def model_notes(report: dict[str, Any]) -> list[str]:
    """What an AI model did or did not change. Never silent about it."""
    notes = []
    for model in report["record"]["writing_models"]:
        name = f"An AI model ({model['model']})"
        where = "" if model["on_this_computer"] else " It ran outside this computer."
        notes.append({
            "applied": f"{name} finished the wording of this report, and an automatic check compared the facts. "
                       "The check can miss changes.",
            "rejected": f"{name} suggested a wording that did not keep the facts, so we did not use it.",
            "no_change": f"{name} read this report and changed nothing.",
        }.get(model["outcome"], f"{name} was asked to finish the wording, but did not deliver.") + where)
    return notes


def reworded(report: dict[str, Any]) -> bool:
    """Whether a model's wording is the report. The sections then hold the older one."""
    return any(model["outcome"] == "applied" for model in report["record"]["writing_models"])


def progress(job: dict[str, Any]) -> dict[str, Any]:
    """How far a job is, for a person. What is not known is left out, never guessed."""
    told = _progress(job)
    parts = list(dict.fromkeys(STAGES.values()))
    if job["status"] in ("queued", "accepted") or told["line"] == PREPARING:
        now = None  # Waiting, or at a step from a later version
    else:
        now = parts.index(told["line"]) if told["line"] in parts else len(parts)
    states = [("" if now is None else "Done" if i < now else "Now" if i == now else "") for i in range(len(parts))]
    return {**told, "parts": list(zip(parts, states, strict=True))}


def _progress(job: dict[str, Any]) -> dict[str, Any]:
    p = job["progress"]
    if job["status"] in ("queued", "accepted"):
        ahead = (p["position"] or 1) - 1
        line = "Your report is next." if not ahead else (
            f"{ahead} report{'s are' if ahead > 1 else ' is'} ahead of yours.")
        return {"line": line, "step": None, "total": None, "starts": _about(p["wait_ms"]), "left": None}
    if p["stage_total"] and p["stage_index"] == p["stage_total"]:
        # The rules are done, but the job is not. The daemon does not tell more, so neither does this
        return {"line": "Finishing the report. If an AI model is asked to look at the wording, that happens now "
                        "and can take minutes.", "step": None, "total": None, "left": None}
    return {
        "line": STAGES.get(p["stage_name"] or "", PREPARING),
        "step": p["stage_index"], "total": p["stage_total"], "left": _about(p["remaining_ms"]),
    }


def _about(ms: float | None) -> str | None:
    """The daemon's estimate, from the length of the texts (since NTNRT 0.11.1)."""
    if ms is None:
        return None
    seconds = round(ms / 1000)
    if seconds < 5:
        return "a few seconds"
    length = f"{seconds} seconds" if seconds < 90 else f"{round(seconds / 60)} minutes"
    return f"about {length}"
