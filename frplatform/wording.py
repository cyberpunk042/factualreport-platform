"""What the app says about a report and its progress, in plain words.

The Engine's own titles are made for print and for programs. Nothing here may say more
than the Engine does: a section it does not know keeps the Engine's title.
"""

from __future__ import annotations

from dataclasses import dataclass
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
                     "The writer states these as fact, and we cannot verify them. They are listed so that "
                     "nobody repeats them as fact by mistake. This is no judgment of anybody."),
    "excerpts": ("What we could not list as an event",
                 "We found no clear event in these sentences. They may still hold one, so please read them."),
    "not_analyzed": ("Sentences in another language", "We did not work on these. They are word for word."),
    "original_wording": ("Words we replaced or left out", "So that you can see what changed."),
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

CERTAINTY = {
    "uncertain": "the writer is not sure", "believed": "the writer believes this",
    "reported": "the writer was told this", "possible": "the writer calls this possible",
    "intended": "wanted or tried, not said to have happened", "denied": "the writer says this did not happen",
    "asked": "asked, not stated", "unclear": "unclear in the account",
}


@dataclass(frozen=True)
class Section:
    """One section, ready to print."""

    id: str
    title: str
    note: str
    items: list[dict[str, Any]]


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
    if note == "no_speaker_attribution":
        note = "the account does not say who said this"
    elif note and section == "reservations":
        note = f"because of the word “{note}”"
    elif note:  # The Engine calls itself by its name, which means nothing here
        note = note.replace("NTNRT", "we")
    return {**item, "note": note}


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
    p = job["progress"]
    if job["status"] in ("queued", "accepted"):
        ahead = (p["position"] or 1) - 1
        line = "Your report is next." if not ahead else (
            f"{ahead} report{'s are' if ahead > 1 else ' is'} ahead of yours.")
        return {"line": line, "step": None, "total": None, "left": _about(p["wait_ms"])}
    return {
        "line": STAGES.get(p["stage_name"] or "", "Preparing your report"),
        "step": p["stage_index"], "total": p["stage_total"], "left": _about(p["remaining_ms"]),
    }


def _about(ms: float | None) -> str | None:
    """The daemon's estimate. It is the time that recent reports took, whatever their length."""
    if ms is None:
        return None
    seconds = round(ms / 1000)
    if seconds < 5:
        return "a few seconds, more for a long text"
    length = f"{seconds} seconds" if seconds < 90 else f"{round(seconds / 60)} minutes"
    return f"about {length}, more for a long text"
