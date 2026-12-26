"""The pages. Each is made on the server and works without JavaScript."""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

from flask import Flask, Response, abort, g, make_response, redirect, render_template, request, url_for
from werkzeug.wrappers import Response as BaseResponse

from frplatform import audit, plain, wording
from frplatform.config import Config, Resend
from frplatform.daemon import ENDED, Daemon, DaemonDown, DaemonError, HttpDaemon
from frplatform.mail import AddressRefused, MailDown, Mailer, mailer_for
from frplatform.references import Opened, References, Version
from frplatform.signin import CODE_SECONDS, SignIn, TooMany, Verdict, clean_address

log = logging.getLogger("frplatform")

# The daemon's limit is 100,000 characters; the form may send 12 bytes for one
MAX_BYTES = 2_000_000
ASK_AGAIN_SECONDS = 300  # How long the daemon's rule for old reports is taken as known
NAMES = {"keep": "inline", "separate": "separate"}

NO_CODE = ("We cannot send a code right now. Nothing was sent, and your text is still here. Please try again "
           "in a few minutes, or tell the people who run this site.")

HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
                               "connect-src 'self'; font-src 'self'; form-action 'self'; base-uri 'none'; "
                               "frame-ancestors 'none'",
    # The address of a report is the key to it: no other site and no search engine may learn it
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
}


# Said on the page, on paper and in the text file
VERIFIED = "It restates one person's account. Nothing in it has been verified."
ABOUT = ("“Reporter” is the person who wrote the "
         "account. “Allegedly” means that the writer says so. It expresses neither doubt nor confirmation.")
LABELS = ("Names, places and numbers were replaced by labels. Dates, vehicles and how people look were not, and "
          "can still show who is meant. Names can also be missed. Read the report before you share it.")
LIMITS = ("What this report can miss: if one sentence tells of several acts, some may be missing. Accusations can pass "
          "without being listed. A sentence can stand under several headings, or under a wrong one.")

T = TypeVar("T")


@dataclass(frozen=True)
class View:
    """What somebody looks at: one version of a report, as its writer or as a reader."""

    reference: str
    writer: bool
    version: Version
    versions: list[Version]
    job: dict[str, Any]
    found: Opened
    form: str | None = None  # The writer looks at it as others will: with names (keep) or labels (separate)

    @property
    def number(self) -> int:
        return self.version.number

    @property
    def job_id(self) -> str:
        return self.version.job_id

    @property
    def example(self) -> bool:
        return not self.reference


def if_kept(ask: Callable[[str], T], job_id: str) -> T | None:
    """What the daemon has, or None if it was deleted after a while."""
    try:
        return ask(job_id)
    except DaemonError as e:
        if e.status == 410:
            return None
        raise


def if_there(do: Callable[[str], None], job_id: str) -> None:
    """Do it, unless the daemon knows no such job."""
    try:
        do(job_id)
    except DaemonError as e:
        if e.status != 404:
            raise


def create_app(config: Config, daemon: Daemon | None = None, mailer: Mailer | None = None,
               signin: SignIn | None = None) -> Flask:
    """The web app. Tests may bring parts of their own."""
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=MAX_BYTES, MAX_FORM_MEMORY_SIZE=MAX_BYTES)
    app.jinja_env.filters["moment"] = audit.moment
    api: Daemon = daemon or HttpDaemon(config.daemon_url, config.daemon_token)
    references = References(config.data_dir)
    if config.email:
        mailer = mailer or mailer_for(config.email, config.url)
        signin = signin or SignIn(config.data_dir)
    else:
        signin = None  # Development: everything is open, and only this computer is served
    # The __Host- prefix keeps other sites on the same domain from planting a cookie here
    prefix = "__Host-" if config.behind_proxy else ""
    session_cookie, challenge_cookie = f"{prefix}session", f"{prefix}challenge"
    told_cookie = f"{prefix}told"  # "What to expect" was read and accepted. Gone when the browser closes

    def set_cookie(response: BaseResponse, name: str, value: str, seconds: int | None = None) -> None:
        response.set_cookie(name, value, max_age=seconds, path="/", secure=config.behind_proxy, httponly=True,
                            samesite="Strict")

    def drop_cookie(response: BaseResponse, name: str) -> None:
        response.delete_cookie(name, path="/", secure=config.behind_proxy, httponly=True, samesite="Strict")

    rule: tuple[int | None, float] = (None, 0.0)  # After how many days, and until when that is taken as known

    def deletes_after() -> int | None:
        """After how many days reports go by themselves. None if they do not, or if the daemon does not say."""
        nonlocal rule
        if time.monotonic() >= rule[1]:
            try:
                days = api.deletes_after()
            except (DaemonDown, DaemonError) as e:
                log.warning("The daemon does not say when it deletes reports: %s", e)
                days = None
            rule = (days, time.monotonic() + ASK_AGAIN_SECONDS)
        return rule[0]

    def goes_on(job: dict[str, Any]) -> str | None:
        """The day on which this version is deleted by itself."""
        days = deletes_after()
        if days is None or not job["finished_at"]:
            return None
        day = datetime.fromisoformat(job["finished_at"]) + timedelta(days=days)
        return f"{day.day} {day:%B %Y}"

    app.jinja_env.globals.update(deletes_after=deletes_after, goes_on=goes_on, to=_to, leave_to=config.leave_to)

    @app.context_processor
    def shared() -> dict[str, Any]:
        return {"login": signin is not None, "address": g.get("address"), "told": told_cookie in request.cookies,
                "through": config.through,
                "mailed_by": "Resend" if isinstance(config.email, Resend) else "",
                "site": config.url or request.host_url[:-1]}

    @app.before_request
    def only_by_https() -> BaseResponse | None:
        """nginx sees to this by itself. A tunnel hands plain http on, and says so."""
        if config.behind_proxy and request.headers.get("X-Forwarded-Proto") == "http":
            return redirect(config.url + request.full_path.removesuffix("?"), 301)
        return None

    @app.before_request
    def only_from_our_own_pages() -> None:
        """No other site may send a form here. The cookies' SameSite guards the older browsers."""
        if request.method == "POST":
            if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
                abort(403)

    @app.before_request
    def who() -> None:
        token = request.cookies.get(session_cookie)
        if signin and token and request.endpoint != "static":
            # The waiting page asks by itself, which does not mean that somebody is there
            g.address = signin.address(token, active=request.endpoint != "progress")

    def client() -> str | None:
        """Who asks, or None if the proxy does not tell."""
        if config.behind_proxy and request.remote_addr == config.proxy:
            log.warning("The proxy sends no X-Forwarded-For, so codes cannot be counted for each visitor")
            return None
        return request.remote_addr

    def opened(reference: str, writer: bool = False) -> Opened:
        found = references.open(reference)
        if found is None or (writer and not found.writer):
            abort(404)
        return found

    def look(reference: str, number: int | None, writer: bool = False) -> View:
        """One version of a report, the newest if none is named."""
        found = opened(reference, writer)
        version = found.versions[-1] if number is None else next(
            (v for v in found.versions if v.number == number), None)
        if version is None:
            abort(404)
        form = request.args.get("as")
        if form is None:
            return View(reference, found.writer, version, found.versions, api.job(version.job_id), found)
        job_id = found.job(version, form) if found.writer and not writer else None
        if job_id is None:
            abort(404)
        version = replace(version, job_id=job_id, names=form)
        return View(reference, False, version, [version], api.job(job_id), found, form)

    def labelled(reference: str, number: int) -> View:
        """The version with labels, for the list of what they stand for."""
        view = finished(reference, number, writer=True)
        job_id = view.found.job(view.version, "separate") or view.job_id
        view = replace(view, version=replace(view.version, job_id=job_id), job=api.job(job_id))
        if view.job["status"] != "done":
            abort(404)
        return view

    def make_copy(view: View, names: str) -> None:
        """See to it that this version is there with names or with labels, as wanted."""
        if names not in NAMES:
            abort(400)
        there = view.found.job(view.version, names)
        if there and api.job(there)["status"] not in ("refused", "failed", "cancelled"):
            return
        job_id = api.submit(api.text(view.job_id), NAMES[names])
        kept = references.copy(view.reference, view.number, names, job_id, instead_of=there)
        if kept != job_id:  # A second click, or the report was deleted at this very moment
            api.delete(job_id)
        elif there:  # It came to nothing, but it holds the text
            if_there(api.delete, there)
        if kept is None:
            abort(404)

    def finished(reference: str, number: int | None, writer: bool = False) -> View:
        view = look(reference, number, writer)
        if view.job["status"] != "done":
            abort(404)
        return view

    def version_before(view: View) -> Version | None:
        """The last version before this one that has a report."""
        for version in reversed(view.versions):
            if version.number < view.number and api.job(version.job_id)["status"] == "done":
                return version
        return None

    @app.after_request
    def headers(response: Response) -> Response:
        response.headers.update(HEADERS)
        if config.behind_proxy:  # From now on this browser takes no address here without https
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.endpoint != "static":
            # no-transform: else Cloudflare turns each email address in a report into “[email protected]”
            response.headers["Cache-Control"] = "no-store, no-transform"
        return response

    @app.get("/")
    def home() -> str:
        return render_template("home.html")

    example: dict[str, Any] = json.loads(Path(app.root_path, "example.json").read_text(encoding="utf-8"))["report"]

    @app.get("/example")
    def show_example() -> str:
        """A report about an invented case, so that nobody has to write first to see what comes out."""
        version = Version(1, "", example["record"]["made_at"], "keep")
        view = View("", False, version, [version], {"status": "done", "finished_at": None}, Opened(False, [version]))
        return render_template("report.html", view=view, before=None, **shown(view, example),
                               **looked_at(view, example))

    @app.get("/write")
    def start() -> str:
        return render_template("start.html", text="", names="keep", revises="", problem=None)

    def written() -> dict[str, str]:
        """What the person wrote. Every page on the way to the report carries it on.

        So nobody has to write it twice, and nothing is stored of somebody who did not sign in.
        """
        # Browsers send line ends as CR LF. The narrative should be as it was typed
        text = request.form.get("text", "").replace("\r\n", "\n")
        names = request.form.get("names", "keep")
        if names not in NAMES:
            abort(400)
        revises = request.form.get("revises", "")
        if revises:
            opened(revises, writer=True)
        return {"text": text, "names": names, "revises": revises}

    @app.post("/write")
    def edit() -> str:
        """Back from signing in to the text."""
        return render_template("start.html", **written(), problem=None)

    @app.post("/reports")
    def submit() -> BaseResponse | tuple[str, int]:
        form = written()
        if signin and not g.get("address") and form["text"].strip():
            return render_template("sign_in.html", **form, email="", problem=None), 200
        return hand_over(form)

    @app.post("/code")
    def code() -> BaseResponse | tuple[str, int]:
        """Send a code."""
        form = written()
        if signin is None or mailer is None:
            abort(404)
        if g.get("address"):
            return hand_over(form)
        email = request.form.get("email", "")

        def again(problem: str, status: int) -> tuple[str, int]:
            return render_template("sign_in.html", **form, email=email, problem=problem), status

        to = clean_address(email)
        if to is None:
            return again("This does not look like an email address. Please check it.", 422)
        try:
            asked = signin.ask(to, client())
        except TooMany as e:
            if e.client:
                return again("Too many codes were asked for from your connection. Please try again in an hour.", 429)
            log.error("No code was sent: the limit for all addresses together is reached")
            return again(NO_CODE, 503)
        try:
            mailer.send(to if asked.send else None, asked.code)
        except MailDown as e:
            signin.forget(asked.challenge)
            if isinstance(e, AddressRefused):
                return again("Our mail server cannot send to this address. Please check it.", 422)
            return again(NO_CODE, 503)
        response = make_response(render_template("code.html", **form, email=to, problem=None))
        set_cookie(response, challenge_cookie, asked.challenge, CODE_SECONDS)
        return response

    @app.post("/sign-in")
    def sign_in() -> BaseResponse | tuple[str, int]:
        """Check the code, then go on with what the person wrote."""
        form = written()
        if signin is None:
            abort(404)
        if g.get("address"):  # A second click on the button
            return hand_over(form)
        email = request.form.get("email", "")
        verdict, token = signin.check(request.cookies.get(challenge_cookie, ""), request.form.get("code", ""))
        if verdict is Verdict.WRONG:
            return render_template("code.html", **form, email=email, problem="This is not the code we sent. If you "
                                   "asked more than once, please use the newest message."), 422
        if verdict is Verdict.OVER:
            return render_template("sign_in.html", **form, email=email,
                                   problem="This code can no longer be used. Please ask for a new one."), 422
        g.address = signin.address(token, active=True)
        response = make_response(hand_over(form))
        set_cookie(response, session_cookie, token)
        drop_cookie(response, challenge_cookie)
        return response

    @app.post("/session")
    def stay() -> tuple[str, int]:
        """The start page tells that somebody is writing. `who` did the rest."""
        return "", 204

    @app.post("/sign-out")
    def sign_out() -> BaseResponse:
        if signin:
            signin.end(request.cookies.get(session_cookie, ""))
        response = redirect(url_for("home"), 303)
        drop_cookie(response, session_cookie)
        return response

    def hand_over(form: dict[str, str]) -> BaseResponse | tuple[str, int]:
        """Give the text to the daemon."""
        text, names = form["text"], form["names"]

        def again(problem: str, status: int) -> tuple[str, int]:
            """The form with everything still in it: nobody should have to write this twice."""
            return render_template("start.html", **form, problem=problem), status

        if not text.strip():
            return again("Please write what happened first.", 422)
        try:
            job_id = api.submit(text, NAMES[names])
        except DaemonError as e:
            return again(e.message, 422)
        except DaemonDown as e:
            log.error("The daemon did not take a narrative: %s", e)
            return again("We cannot take your report right now. Nothing was sent, and your text is still "
                         "here. Please try again in a moment.", 503)
        reference = form["revises"]
        if reference:
            if not references.revise(reference, job_id, names):  # Deleted at this very moment
                api.delete(job_id)
                abort(404)
        else:
            reference = references.add(job_id, names)
        response = redirect(url_for("report", reference=reference), 303)
        set_cookie(response, told_cookie, "1")
        return response

    @app.get("/reports")
    @app.get("/return")
    def mine() -> str:
        """The list is made in the browser, from what only the browser knows."""
        return render_template("mine.html")

    @app.post("/return")
    def find() -> BaseResponse:
        """Take a reference, or the whole address with it."""
        typed = request.form.get("reference", "").strip()
        match = re.search(r"/r/([\w-]{24})(?![\w-])", typed) or re.fullmatch(r"([\w-]{24})", typed)
        if match is None or references.open(match[1]) is None:
            abort(404)
        return redirect(url_for("report", reference=match[1]), 303)

    @app.get("/r/<reference>")
    @app.get("/r/<reference>/<int:number>")
    def report(reference: str, number: int | None = None) -> str:
        view = look(reference, number)
        if view.job["status"] not in ENDED:
            return render_template("waiting.html", view=view, progress=wording.progress(view.job))
        if view.job["status"] != "done":
            return render_template("no_report.html", view=view, before=version_before(view))
        data = api.report(view.job_id)
        return render_template("report.html", view=view, before=version_before(view), **shown(view, data),
                               **looked_at(view, data))

    def looked_at(view: View, data: dict[str, Any]) -> dict[str, Any]:
        """The parts of the report in this view, and what is marked in them and in the account beside them."""
        pages = wording.views(wording.sections(data))
        show = request.args.get("show", "report")
        if show not in pages:
            show = next(iter(pages), "report")
        line, sentence = request.args.get("line", ""), request.args.get("sentence", type=int)
        lines = {id: made.said_in for page in pages.values() for section in page
                 for _, group in section.numbered for id, made in group}
        if line in lines:
            marked, said = {line}, set(lines[line])
        else:
            marked, said = {id for id, numbers in lines.items() if sentence in numbers}, {sentence or 0}
        return {
            "pages": pages, "show": show, "marked": marked, "said": said, "account": data.get("sentences") or [],
            "pieces": audit.pieces(data), "tabs": tabs(view, show, data),
        }

    def tabs(view: View, current: str, data: dict[str, Any] | None) -> list[tuple[str, str, bool]]:
        """Name, address and whether it is the page that is open."""
        pages = wording.views(wording.sections(data)) if data and not wording.reworded(data) else {}
        shows = [show for show in wording.VIEWS if show in pages] or ["report"]
        made = [(wording.VIEWS[s][0], _to(view, "report", **({} if s == "report" else {"show": s})), s == current)
                for s in shows]
        if view.example:
            return made
        if version_before(view):
            made.append(("What changed", _to(view, "changes"), current == "changes"))
        return [*made, ("How it was made", _to(view, "how"), current == "how")]

    def shown(view: View, data: dict[str, Any]) -> dict[str, Any]:
        """A report as people read it: on the page, on paper and as a text file."""
        # In the order of the page, on which what happened comes first
        made = [section for page in wording.views(wording.sections(data)).values() for section in page]
        return {
            "report": data, "sections": made, "caution": wording.caution(made), "notes": wording.model_notes(data),
            "whole": data["text"] if wording.reworded(data) or not made else None,
            "kept": audit.could_be_names(data), "LIMITS": LIMITS, "LABELS": LABELS, "ABOUT": ABOUT,
            "VERIFIED": VERIFIED,
            "separate": data["record"]["options"].get("details") == "separate",
        }

    @app.get("/r/<reference>/<int:number>/progress")
    def progress(reference: str, number: int) -> str | tuple[str, int]:
        """The moving part of the waiting page, for its script. 204: time to load the report."""
        view = look(reference, number)
        if view.job["status"] in ENDED:
            return "", 204
        return render_template("_progress.html", progress=wording.progress(view.job))

    @app.get("/r/<reference>/<int:number>/how")
    def how(reference: str, number: int) -> str:
        """The audit view: why the report says what it says."""
        view = look(reference, number)
        if view.job["status"] not in ENDED:
            abort(404)
        # The log outlives the report
        data = if_kept(api.report, view.job_id) if view.job["status"] == "done" else None
        log_ = api.log(view.job_id)
        return render_template(
            "how.html", view=view, report=data, trace=audit.trace(data) if data else None,
            notes=wording.model_notes(data) if data else [], reworded=wording.reworded(data) if data else False,
            story=audit.story(log_), steps=audit.steps(log_),
            states={v.number: api.job(v.job_id)["status"] for v in view.versions}, before=version_before(view),
            tabs=tabs(view, "how", data),
        )

    @app.get("/r/<reference>/<int:number>/changes")
    def changes(reference: str, number: int) -> str:
        """This version beside the one before it."""
        view = finished(reference, number)
        before = version_before(view)
        if before is None:
            abort(404)
        old, new = api.report(before.job_id), api.report(view.job_id)
        texts = None
        if view.writer:
            was, now = if_kept(api.text, before.job_id), if_kept(api.text, view.job_id)
            texts = audit.compare_texts(was, now) if was is not None and now is not None else None
        found, same = audit.compare_reports(old, new)
        return render_template(
            "changes.html", view=view, before=before, texts=texts, found=found, same=same,
            labels={r["record"]["options"].get("details") == "separate" for r in (old, new)},
            programs={r["record"]["code"] + r["record"]["rules"]["fingerprint"] for r in (old, new)},
            tabs=tabs(view, "changes", new),
        )

    @app.get("/r/<reference>/<int:number>/text")
    def text(reference: str, number: int) -> str:
        """The writer's own text, and what the report made of it."""
        view = look(reference, number, writer=True)
        own = api.text(view.job_id)
        data = if_kept(api.report, view.job_id) if view.job["status"] == "done" else None
        beside = audit.beside_the_account(own, data) if data else None
        return render_template("text.html", view=view, text=own, beside=beside)

    @app.get("/r/<reference>/revise")
    def revise(reference: str) -> str:
        """The newest text again, to change it. This makes a new version; the old ones stay."""
        view = look(reference, None, writer=True)
        text = if_kept(api.text, view.job_id)
        note = None if text is not None else (
            "We no longer keep your earlier text. If you have a copy, you can paste it here.")
        # If the choice is not known, the one that shows less
        return render_template("start.html", text=text or "", names=view.version.names or "separate",
                               revises=reference, problem=note)

    @app.get("/r/<reference>/<int:number>/save")
    def save(reference: str, number: int) -> str:
        """Every way to keep it, the writer's address, and the way to delete it."""
        view = finished(reference, number)
        labels = view.found.job(view.version, "separate") if view.writer else None
        return render_template("save.html", view=view,
                               labels=labels is not None and api.job(labels)["status"] == "done")

    @app.get("/r/<reference>/<int:number>/share")
    def share(reference: str, number: int) -> str:
        view = finished(reference, number, writer=True)
        names = request.args.get("names", "separate")
        gone = None
        if view.found.shared:  # The copy has a day of its own
            of = next(v for v in view.versions if v.number == view.found.shared[0])
            job_id = view.found.job(of, view.found.shared[1])
            gone = goes_on(api.job(job_id)) if job_id else None
        return render_template("share.html", view=view, names=names if names in NAMES else "separate", gone=gone)

    @app.post("/r/<reference>/<int:number>/copy")
    def look_as_others(reference: str, number: int) -> BaseResponse:
        """Before anything is shared, the writer sees what others would see."""
        view = finished(reference, number, writer=True)
        names = request.form.get("names", "")
        make_copy(view, names)
        return redirect(url_for("report", reference=reference, number=number, **dict[str, Any]({"as": names})), 303)

    @app.post("/r/<reference>/<int:number>/sharing")
    def sharing(reference: str, number: int) -> BaseResponse:
        """Close the address for others, or make one that opens this version."""
        wanted, names = request.form.get("address"), request.form.get("names", "")
        view = finished(reference, number, writer=True)
        if wanted == "new" and view.found.reader is None:
            make_copy(view, names)
            references.share(reference, (number, names))
        elif wanted == "close":
            references.share(reference, None)
        elif wanted != "new":
            abort(400)
        return redirect(url_for("share", reference=reference, number=number, _anchor="others"), 303)

    @app.get("/r/<reference>/delete")
    def ask_to_delete(reference: str) -> str:
        return render_template("delete.html", reference=reference, versions=opened(reference, writer=True).versions)

    @app.post("/r/<reference>/delete")
    def delete(reference: str) -> BaseResponse | tuple[str, int]:
        """Delete every version. The addresses go last, so that a failure can be tried again."""
        while True:
            jobs = opened(reference, writer=True).jobs
            try:
                for job_id in jobs:
                    if_there(api.delete, job_id)
            except DaemonDown as e:
                log.error("The daemon did not delete a report: %s", e)
                return problem(503, "Your report is not deleted yet", "We could not delete all of it right now. "
                               "Your address still works. Please open it and try again in a moment.")
            if references.remove(reference, len(jobs)):  # Else a new version or copy came in between
                return redirect(url_for("deleted"), 303)

    @app.get("/deleted")
    def deleted() -> str:
        return render_template("deleted.html")

    @app.get("/r/<reference>/<int:number>/names")
    def names(reference: str, number: int) -> str:
        view = labelled(reference, number)
        return render_template("names.html", view=view, **wording.labels(api.details(view.job_id)["details"]))

    @app.get("/r/<reference>/<int:number>/report.txt")
    def as_text(reference: str, number: int) -> Response:
        view = finished(reference, number)
        it = shown(view, api.report(view.job_id))
        record = it["report"]["record"]
        version = f"Version {view.number} of {len(view.versions)}. " if len(view.versions) > 1 else ""
        return _file(plain.text(
            facts=[f"{version}Made on {audit.moment(record['made_at'])}.", f"{VERIFIED} {ABOUT}"],
            notices=[*([LABELS] if it["separate"] else []),
                     *([f"These words stayed, but could be names: {it['kept']}."] if it["kept"] else []), *it["notes"]],
            cautions=[words for _, words in it["caution"]], sections=it["sections"], limits=LIMITS, body=it["whole"],
            made_with=f"FactualReport, program {record['versions']['ntnrt']}, {record['code']}",
        ), "text/plain", _name(view, record, "report", "txt"))

    @app.get("/r/<reference>/<int:number>/report.json")
    def as_json(reference: str, number: int) -> Response:
        view = finished(reference, number)
        data = api.report(view.job_id)
        return _file(_json(data), "application/json", _name(view, data["record"], "report", "json"))

    @app.get("/r/<reference>/<int:number>/names.json")
    def names_as_json(reference: str, number: int) -> Response:
        view = labelled(reference, number)
        record = api.report(view.job_id)["record"]
        return _file(_json(api.details(view.job_id)), "application/json", _name(view, record, "names", "json"))

    def problem(status: int, title: str, text: str) -> tuple[str, int]:
        return render_template("problem.html", title=title, text=text), status

    @app.errorhandler(403)
    def foreign(_e: Any) -> tuple[str, int]:
        return problem(403, "This did not come from our page", "Please open the start page and send it from there.")

    @app.errorhandler(404)
    def missing(_e: Any) -> tuple[str, int]:
        return problem(404, "There is nothing here",
                       "If you followed a reference, please check that you copied all of it.")

    @app.errorhandler(413)
    def too_long(_e: Any) -> tuple[str, int]:
        return problem(413, "This text is too long",
                       "We can take up to 100,000 characters. Go back in your browser: "
                       "your text should still be there.")

    @app.errorhandler(DaemonError)
    def refused(e: DaemonError) -> tuple[str, int]:
        if e.status == 410:
            return problem(410, "This is no longer kept", "Reports are deleted after a while. "
                           "If you saved a copy, that is now the only one.")
        return missing(e)

    @app.errorhandler(DaemonDown)
    def down(e: DaemonDown) -> tuple[str, int]:
        log.error("The daemon does not answer: %s", e)
        return problem(503, "We cannot reach your report right now",
                       "It is not lost. Keep your reference and try again in a moment.")

    return app


def _to(view: View, endpoint: str, **more: Any) -> str:
    """The address of a page about this version. Whoever looks as others will keeps doing so."""
    more = {key: value for key, value in more.items() if value is not None}
    if view.example:
        return url_for("show_example", **more)
    if view.form:
        more["as"] = view.form
    return url_for(endpoint, reference=view.reference, number=view.number, **more)


def _json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _name(view: View, record: dict[str, Any], what: str, ending: str) -> str:
    """A name that tells one saved file from another, and nothing about what is in it."""
    return f"{what}-{record['made_at'][:10]}-version-{view.number}.{ending}"


def _file(content: str, kind: str, name: str) -> Response:
    return Response(content, content_type=f"{kind}; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
