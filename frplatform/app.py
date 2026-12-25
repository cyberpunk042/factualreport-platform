"""The pages. Each is made on the server and works without JavaScript."""

from __future__ import annotations

import json
import logging
from typing import Any

from flask import Flask, Response, abort, g, make_response, redirect, render_template, request, url_for
from werkzeug.wrappers import Response as BaseResponse

from frplatform import wording
from frplatform.config import Config
from frplatform.daemon import ENDED, Daemon, DaemonDown, DaemonError, HttpDaemon
from frplatform.mail import AddressRefused, MailDown, Mailer, SmtpMailer
from frplatform.references import References
from frplatform.signin import CODE_SECONDS, SignIn, TooMany, Verdict, clean_address

log = logging.getLogger("frplatform")

# The daemon's limit is 100,000 characters; the form may send 12 bytes for one
MAX_BYTES = 2_000_000
NAMES = {"keep": "inline", "separate": "separate"}

NO_CODE = ("We cannot send a code right now. Nothing was sent, and your text is still here. Please try again "
           "in a few minutes, or tell the people who run this site.")

HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
                               "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    # The address of a report is the key to it: no other site and no search engine may learn it
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
}


def create_app(config: Config, daemon: Daemon | None = None, mailer: Mailer | None = None,
               signin: SignIn | None = None) -> Flask:
    """The web app. Tests may bring parts of their own."""
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=MAX_BYTES, MAX_FORM_MEMORY_SIZE=MAX_BYTES)
    app.jinja_env.globals["CERTAINTY"] = wording.CERTAINTY
    api: Daemon = daemon or HttpDaemon(config.daemon_url, config.daemon_token)
    references = References(config.data_dir)
    if config.email:
        mailer = mailer or SmtpMailer(config.email, config.url)
        signin = signin or SignIn(config.data_dir)
    else:
        signin = None  # Development: everything is open, and only this computer is served
    # The __Host- prefix keeps other sites on the same domain from planting a cookie here
    prefix = "__Host-" if config.behind_proxy else ""
    session_cookie, challenge_cookie = f"{prefix}session", f"{prefix}challenge"

    def set_cookie(response: BaseResponse, name: str, value: str, seconds: int | None = None) -> None:
        response.set_cookie(name, value, max_age=seconds, path="/", secure=config.behind_proxy, httponly=True,
                            samesite="Strict")

    def drop_cookie(response: BaseResponse, name: str) -> None:
        response.delete_cookie(name, path="/", secure=config.behind_proxy, httponly=True, samesite="Strict")

    @app.context_processor
    def shared() -> dict[str, Any]:
        return {"login": signin is not None, "address": g.get("address"), "site": config.url or request.host_url[:-1]}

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

    def job_of(reference: str) -> tuple[str, dict[str, Any]]:
        job_id = references.job_id(reference)
        if job_id is None:
            abort(404)
        return job_id, api.job(job_id)

    def finished(reference: str) -> str:
        job_id, job = job_of(reference)
        if job["status"] != "done":
            abort(404)
        return job_id

    @app.after_request
    def headers(response: Response) -> Response:
        response.headers.update(HEADERS)
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def start() -> str:
        return render_template("start.html", text="", names="keep", problem=None)

    def written() -> dict[str, str]:
        """What the person wrote. Every page on the way to the report carries it on.

        So nobody has to write it twice, and nothing is stored of somebody who did not sign in.
        """
        # Browsers send line ends as CR LF. The narrative should be as it was typed
        text = request.form.get("text", "").replace("\r\n", "\n")
        names = request.form.get("names", "keep")
        if names not in NAMES:
            abort(400)
        return {"text": text, "names": names}

    @app.post("/")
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
        response = redirect(url_for("start"), 303)
        drop_cookie(response, session_cookie)
        return response

    def hand_over(form: dict[str, str]) -> BaseResponse | tuple[str, int]:
        """Give the text to the daemon."""
        text, names = form["text"], form["names"]

        def again(problem: str, status: int) -> tuple[str, int]:
            """The form with everything still in it: nobody should have to write this twice."""
            return render_template("start.html", text=text, names=names, problem=problem), status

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
        return redirect(url_for("report", reference=references.add(job_id)), 303)

    @app.get("/r/<reference>")
    def report(reference: str) -> str:
        job_id, job = job_of(reference)
        if job["status"] not in ENDED:
            return render_template("waiting.html", reference=reference, progress=wording.progress(job))
        if job["status"] != "done":
            return render_template("no_report.html", status=job["status"])
        data = api.report(job_id)
        return render_template(
            "report.html", reference=reference, report=data, job=job,
            sections=wording.sections(data), notes=wording.model_notes(data),
            reworded=wording.reworded(data),
            separate=data["record"]["options"].get("details") == "separate",
        )

    @app.get("/r/<reference>/progress")
    def progress(reference: str) -> str | tuple[str, int]:
        """The moving part of the waiting page, for its script. 204: time to load the report."""
        _, job = job_of(reference)
        if job["status"] in ENDED:
            return "", 204
        return render_template("_progress.html", progress=wording.progress(job))

    @app.get("/r/<reference>/names")
    def names(reference: str) -> str:
        return render_template("names.html", reference=reference, key=api.details(finished(reference)))

    @app.get("/r/<reference>/report.txt")
    def as_text(reference: str) -> Response:
        return _file(api.report(finished(reference))["text"], "text/plain", "report.txt")

    @app.get("/r/<reference>/report.json")
    def as_json(reference: str) -> Response:
        return _file(_json(api.report(finished(reference))), "application/json", "report.json")

    @app.get("/r/<reference>/names.json")
    def names_as_json(reference: str) -> Response:
        return _file(_json(api.details(finished(reference))), "application/json", "names.json")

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


def _json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _file(content: str, kind: str, name: str) -> Response:
    return Response(content, content_type=f"{kind}; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
