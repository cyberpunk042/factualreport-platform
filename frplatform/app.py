"""The pages. Each is made on the server and works without JavaScript."""

from __future__ import annotations

import json
import logging
from typing import Any

from flask import Flask, Response, abort, redirect, render_template, request, url_for
from werkzeug.wrappers import Response as BaseResponse

from frplatform import wording
from frplatform.config import Config
from frplatform.daemon import ENDED, Daemon, DaemonDown, DaemonError, HttpDaemon
from frplatform.references import References

log = logging.getLogger("frplatform")

# The daemon's limit is 100,000 characters; the form may send 12 bytes for one
MAX_BYTES = 2_000_000
NAMES = {"keep": "inline", "separate": "separate"}

HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
                               "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    # The address of a report is the key to it: no other site and no search engine may learn it
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
}


def create_app(config: Config, daemon: Daemon | None = None) -> Flask:
    """The web app. Tests may bring a daemon of their own."""
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=MAX_BYTES, MAX_FORM_MEMORY_SIZE=MAX_BYTES)
    app.jinja_env.globals["CERTAINTY"] = wording.CERTAINTY
    api: Daemon = daemon or HttpDaemon(config.daemon_url, config.daemon_token)
    references = References(config.data_dir)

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

    @app.post("/reports")
    def submit() -> BaseResponse | tuple[str, int]:
        # Browsers send line ends as CR LF. The narrative should be as it was typed
        text = request.form.get("text", "").replace("\r\n", "\n")
        names = request.form.get("names", "keep")
        if names not in NAMES:
            abort(400)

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
