"""The report as a text file, with the same words as the page.

The Engine prints a text of its own. It is made for the command line: it cuts long sentences and
uses terms that nobody here has explained. It stays available inside the JSON file.
"""

from __future__ import annotations

from textwrap import TextWrapper

from frplatform.wording import Section

WIDTH = 78


def text(facts: list[str], notices: list[str], cautions: list[str], sections: list[Section], limits: str,
         made_with: str, body: str | None = None) -> str:
    """Everything the page says about a report, and the report. ``body`` replaces the sections."""
    out = ["REPORT", ""]
    for fact in [*facts, *notices]:
        out += [_fill(fact), ""]
    if cautions:
        out += ["Before you rely on it:", *(_bullet(c) for c in cautions), ""]
    if body is not None:
        out += [body.strip(), ""]
    for section in sections if body is None else []:
        out += ["", section.title.upper(), "-" * len(section.title)]
        if section.note:
            out += [_fill(section.note)]
        out += [""]
        if section.id == "narrative":
            out += ["\n".join(_fill(line) for line in i["text"].splitlines()) for i in section.items]
            continue
        for heading, lines in section.groups:
            if heading:
                out += [f"{heading}:"]
            for line in lines:
                out += [_bullet(f"{line.lead} {line.text}".strip())]
                out += [_fill(f"({why})", "    ", "    ") for why in line.why]
            if heading:
                out += [""]
    return "\n".join([*out, "", "-" * WIDTH, _fill(limits), "", made_with, ""])


def _fill(words: str, first: str = "", rest: str = "") -> str:
    """Broken into lines, but never inside a word: "OL-2023-0447" has to stay findable."""
    return TextWrapper(WIDTH, initial_indent=first, subsequent_indent=rest, break_long_words=False,
                       break_on_hyphens=False).fill(words)


def _bullet(words: str) -> str:
    return _fill(words, "  * ", "    ")
