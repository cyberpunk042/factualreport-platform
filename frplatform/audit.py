"""Why a report says what it says, and what changed between two versions.

Everything here comes from the report itself or from the daemon's log. Where they are silent,
this is too: a rule that matched a word is not said to have changed it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from difflib import SequenceMatcher
from itertools import zip_longest
from typing import Any

from frplatform.wording import SECTIONS, STAGES, reworded, sections

# What a remark means to a reader. The sentence it is about follows
REMARKS = {
    "LEGAL_CONCLUSION_DETECTED": "Words of law. They are the writer's claim, not a finding",
    "INTENT_ATTRIBUTION_DETECTED": "Says what somebody wanted or meant, which nobody can see",
    "VAGUE_REFERENCE": "Does not say clearly who is meant",
    "AMBIGUOUS_PRONOUN": "Does not say clearly who is meant",
    "SARCASM_DETECTED": "May not be meant literally",
    "SELF_CONTRADICTION": "Seems to contradict another part of the account",
    "EPISTEMIC_CONSPIRACY_CLAIM": "Tells of a secret agreement. That is the writer's claim, not a finding",
    "V4_SAFETY_SCRUB": "The program took words that judge out of the finished text",
    "PHYSICAL_CONTRADICTION": "Seems to describe something that cannot happen that way",
}
# Said elsewhere on the page, or of no use to a reader
_SAID_ELSEWHERE = {"CLEAN_REPORT", "INPUT_ALREADY_NEUTRAL"}

RULE_GROUPS = {
    "Rules about words that judge or exaggerate": (
        "REMOVE", "STRIP", "REPLACE", "REFRAME", "FLAG", "REFUSE"),
    "Rules about what must stay": ("PRESERVE",),
    "Rules that sort what is told": ("CONTEXT", "GROUP", "DETECT", "DISQUALIFY", "EXTRACT", "CLASSIFY"),
}


@dataclass
class Sentence:
    """One sentence of the account, and what the report made of it: the part, and the line if it says it otherwise."""

    number: int
    text: str
    lines: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Trace:
    """What the report itself tells about how it was made."""

    events: list[dict[str, Any]] = field(default_factory=list)
    # Every sentence. Empty in reports from before Engine format 1.6, which knew them for events only
    sentences: list[Sentence] = field(default_factory=list)
    # Sentence by sentence. In reports from before Engine format 1.5, only some of them
    changed: list[tuple[str, list[dict[str, Any]]]] = field(default_factory=list)
    all_changes: bool = False
    remarks: list[tuple[str, str]] = field(default_factory=list)
    rules: list[tuple[str, list[tuple[str, str]]]] = field(default_factory=list)


def trace(report: dict[str, Any]) -> Trace:
    """Sort what the report says about itself."""
    items = {s["id"]: s["items"] for s in report["sections"]}
    made = Trace(
        events=[i for id in ("observed_events", "unclear_events") for i in items.get(id, []) if i.get("sentence")],
        changed=_by_sentence(items.get("original_wording", []) if report.get("changes") is None else report["changes"]),
        all_changes=report.get("changes") is not None,
        sentences=_sources(report),
    )
    matched: dict[str, Counter[tuple[str, str]]] = {}
    for d in report["diagnostics"]:
        code, message = d["code"], d["message"]
        if code in _SAID_ELSEWHERE:
            continue
        if code.startswith("POLICY_"):
            action = code.removeprefix("POLICY_")
            group = next((g for g, actions in RULE_GROUPS.items() if action in actions), "Other rules")
            # "Strip certainty adverbs: 'completely'"
            rule, _, words = message.partition(": '")
            matched.setdefault(group, Counter())[rule, words.removesuffix("'")] += 1
        elif code == "PHYSICAL_ACTION_DESCRIBED":  # A rule of its own, which keeps a word like "grabbed"
            matched.setdefault("Rules about what must stay", Counter())["Physical act", _in_quotes(message)] += 1
        elif code == "ACTOR_UNRESOLVED" and (count := re.match(r"(\d+) ", message)):
            made.remarks.append(("Statements for which the program could not tell who did it: " + count[1], ""))
        elif code in REMARKS:
            made.remarks.append((REMARKS[code], message.partition(": ")[2].strip("'\"")))
        else:
            made.remarks.append((message, ""))
    order = [*RULE_GROUPS, "Other rules"]
    made.rules = [
        (group, [(rule, words + (f" ({n} times)" if n > 1 else "")) for (rule, words), n in matched[group].items()])
        for group in order if group in matched
    ]
    return made


def _sources(report: dict[str, Any]) -> list[Sentence]:
    """Which lines come from each sentence."""
    found = [Sentence(n, text) for n, text in enumerate(report.get("sentences") or [], 1)]
    for section in sections(report):
        for _, lines in section.groups:
            for line in lines:
                said = f"{line.lead} {line.text}".strip()
                for sentence in (found[n - 1] for n in line.said_in):
                    entry = section.title, "" if said.rstrip(".") == sentence.text.rstrip(".") else said
                    if entry not in sentence.lines:
                        sentence.lines.append(entry)
    return found


def _by_sentence(changes: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """A sentence with three changed words is one entry, not three. The order stays."""
    found: dict[str, list[dict[str, Any]]] = {}
    for change in changes:
        found.setdefault(change.get("sentence") or "", []).append(change)
    return list(found.items())


def _in_quotes(message: str) -> str:
    found = re.search(r"'(.+)'", message)
    return found[1] if found else ""


def could_be_names(report: dict[str, Any]) -> str:
    """Words that stayed in a report with labels, although they could be names."""
    for d in report["diagnostics"]:
        found = re.search(r"These words were kept, but could be names: (.+?)\.(?:\s|$)", d["message"])
        if d["code"] == "CLEAN_REPORT" and found:
            return found[1]
    return ""


# -- the log ------------------------------------------------------------------------

_STATUS = {
    "running": "The work began", "done": "The report was ready", "refused": "The text was not suitable for a report",
    "failed": "The work failed, through a fault on our side", "cancelled": "The work was stopped",
}


def story(log: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """The log in words: when, and what."""
    told, began = [], False
    for e in log:
        what = None
        if e["kind"] == "submitted":
            what = "The text was handed in"
        elif e["kind"] == "deleted":
            what = "The text, the report and the names were deleted"
        elif e["kind"] == "status":
            what = _STATUS.get(e["status"])
            if e["status"] == "running":
                what, began = ("The work began again, after an interruption" if began else what), True
        if what:
            told.append((moment(e["at"]), what))
    return told


def steps(log: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """What the program did, in words, and how long each part took. Only the last run counts."""
    parts: list[tuple[str, int]] = []
    before = 0
    for e in log:
        if e["kind"] == "status" and e["status"] == "running":
            parts, before = [], 0
        elif e["kind"] == "stage":
            name = STAGES.get(e["stage"], e["stage"])
            took, before = e["elapsed_ms"] - before, e["elapsed_ms"]
            if parts and parts[-1][0] == name:
                parts[-1] = (name, parts[-1][1] + took)
            else:
                parts.append((name, took))
    return [(name, f"{ms / 1000:.1f} seconds" if ms >= 100 else "under 0.1 seconds") for name, ms in parts]


def moment(iso: str) -> str:
    """A time for people. In UTC, because nobody here knows where the reader is."""
    at = datetime.fromisoformat(iso)
    return f"{at.day} {at:%B %Y, %H:%M:%S} UTC"


# -- two versions -------------------------------------------------------------------

Words = list[tuple[str, bool]]  # Text, and whether it differs


@dataclass
class Change:
    """One line of the comparison. ``same`` counts lines that do not differ and are not shown."""

    old: Words = field(default_factory=list)
    new: Words = field(default_factory=list)
    same: int = 0


@dataclass
class Difference:
    """What changed in one part."""

    title: str
    changes: list[Change]


def compare_texts(old: str, new: str) -> list[Change]:
    """Sentence by sentence. Empty if nothing differs."""
    return _compare(_sentences(old), _sentences(new))


def beside_the_account(text: str, report: dict[str, Any]) -> list[Change] | None:
    """The writer's text beside the account in the report. None: the report has no such part."""
    if reworded(report):
        return None
    account = [i["text"] for s in report["sections"] if s["id"] == "narrative" for i in s["items"]]
    return compare_texts(text, "\n".join(account)) if account else None


def pieces(report: dict[str, Any]) -> list[tuple[str, int | None]] | None:
    """The account in neutral words, cut into its sentences, each with the number of the one it was made from.

    None unless every sentence fits its number: a wrong source would be worse than none.
    """
    said = report.get("sentences") or []
    texts = [i["text"] for s in report["sections"] if s["id"] == "narrative" for i in s["items"]]
    if len(texts) != 1 or not said:
        return None
    parts = re.split(r"((?:(?<=[.!?])|(?<=[.!?][\"”’'\])]))\s+)", texts[0].strip())
    if len(parts[::2]) != len(said):
        return None
    for new, old in zip(parts[::2], said, strict=True):
        if SequenceMatcher(None, new.lower().split(), old.lower().split(), autojunk=False).ratio() < 0.5:
            return None
    return [(part, i // 2 + 1 if i % 2 == 0 else None) for i, part in enumerate(parts)]


def compare_reports(old: dict[str, Any], new: dict[str, Any]) -> tuple[list[Difference], list[str]]:
    """The parts that differ, and the titles of those that do not."""
    if reworded(old) or reworded(new):  # Then the sections do not hold the wording that people read
        changes = _compare(old["text"].splitlines(), new["text"].splitlines())
        return ([Difference("The whole report", changes)], []) if changes else ([], ["The whole report"])
    before = {s.id: s for s in sections(old)}
    after = {s.id: s for s in sections(new)}
    order = [i for i in ("narrative",) if i in before | after]
    order += [i for i in SECTIONS if i in before | after and i not in order]
    order += [i for i in after | before if i not in order]
    found, same = [], []
    for id in order:
        title = (after.get(id) or before[id]).title
        lines = [_lines(id, side[id].items) if id in side else [] for side in (before, after)]
        changes = _compare(*lines)
        if changes:
            found.append(Difference(title, changes))
        else:
            same.append(title)
    return found, same


def _lines(id: str, items: list[dict[str, Any]]) -> list[str]:
    if id == "narrative":
        return [s for i in items for s in _sentences(i["text"])]
    return [i["text"] + (f" → {i['replacement']}" if i.get("replacement") else "")
            + (f" ({i['note']})" if i.get("note") else "") for i in items]


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\s*\n\s*", text.strip()) if s]


def _compare(old: list[str], new: list[str]) -> list[Change]:
    if old == new:
        return []
    made = []
    for kind, a, b, c, d in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if kind == "equal":
            made.append(Change(same=b - a))
        else:
            made += [_words(x, y) for x, y in zip_longest(old[a:b], new[c:d], fillvalue="")]
    return made


def _words(old: str, new: str) -> Change:
    a, b = re.findall(r"\s+|[^\s]+", old), re.findall(r"\s+|[^\s]+", new)
    match = SequenceMatcher(None, a, b, autojunk=False)
    if not old or not new or match.ratio() < 0.4:  # Another line, not a changed one
        return Change([(old, True)] if old else [], [(new, True)] if new else [])
    change = Change()
    codes = match.get_opcodes()
    for n, (kind, i, j, k, m) in enumerate(codes):
        # A space between two changed words belongs to the change
        gap = 0 < n < len(codes) - 1 and not "".join(a[i:j]).strip()
        _add(change.old, "".join(a[i:j]), kind != "equal" or gap)
        _add(change.new, "".join(b[k:m]), kind != "equal" or gap)
    return change


def _add(words: Words, text: str, differs: bool) -> None:
    if words and words[-1][1] == differs:
        words[-1] = (words[-1][0] + text, differs)
    elif text:
        words.append((text, differs))
