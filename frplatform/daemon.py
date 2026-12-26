"""The daemon's HTTP API, version 1. The promise is its OpenAPI file, ``api-1.2.json``."""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from typing import Any, Protocol
from urllib.parse import quote

API = (1, 2)  # The oldest version of the API that will do
ENDED = ("done", "refused", "failed", "cancelled")


class DaemonError(Exception):
    """The daemon answered with an error it names."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{status} {code}")
        self.status = status
        self.code = code
        self.message = message


class DaemonDown(Exception):
    """No usable answer: it does not run, or it does not know our token."""


class Daemon(Protocol):
    """What the app needs from the daemon."""

    def submit(self, text: str, details: str) -> str: ...
    def job(self, job_id: str) -> dict[str, Any]: ...
    def report(self, job_id: str) -> dict[str, Any]: ...
    def details(self, job_id: str) -> dict[str, Any]: ...
    def text(self, job_id: str) -> str: ...
    def log(self, job_id: str) -> list[dict[str, Any]]: ...
    def delete(self, job_id: str) -> None: ...
    def deletes_after(self) -> int | None: ...
    def version(self) -> tuple[int, int]: ...


class HttpDaemon:
    """The real one."""

    def __init__(self, url: str, token: str, timeout: float = 10) -> None:
        self._base = url.rstrip("/") + "/api/v1"
        self._token = token
        self._timeout = timeout
        # No proxy from the environment: a narrative goes to the daemon and nowhere else
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def submit(self, text: str, details: str) -> str:
        """Send a narrative. Returns the job's id."""
        return str(self._call("/jobs", {"text": text, "details": details})["job_id"])

    def job(self, job_id: str) -> dict[str, Any]:
        """How far a job is."""
        return self._call(f"/jobs/{quote(job_id, safe='')}")

    def report(self, job_id: str) -> dict[str, Any]:
        """The Engine's result."""
        return self._call(f"/jobs/{quote(job_id, safe='')}/report")

    def details(self, job_id: str) -> dict[str, Any]:
        """Who and what the labels stand for."""
        return self._call(f"/jobs/{quote(job_id, safe='')}/details")

    def text(self, job_id: str) -> str:
        """The narrative as it was handed in, names included."""
        return str(self._call(f"/jobs/{quote(job_id, safe='')}/text")["text"])

    def log(self, job_id: str) -> list[dict[str, Any]]:
        """What happened to a job, in order."""
        return list(self._call(f"/jobs/{quote(job_id, safe='')}/events")["events"])

    def delete(self, job_id: str) -> None:
        """Delete the narrative, the report and the names. What happened when stays."""
        self._call(f"/jobs/{quote(job_id, safe='')}", method="DELETE")

    def deletes_after(self) -> int | None:
        """After how many days reports are deleted by themselves. None: they are not."""
        days = self._call("/health")["deletes_after_days"]
        return None if days is None else int(days)

    def version(self) -> tuple[int, int]:
        """The version of the API that the daemon speaks."""
        major, minor = str(self._call("/health")["api_version"]).split(".")
        return int(major), int(minor)

    def _call(self, path: str, body: dict[str, Any] | None = None, method: str | None = None) -> dict[str, Any]:
        request = urllib.request.Request(  # noqa: S310 - config.py allows http and https only
            self._base + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self._token}"},
            method=method,
        )
        try:
            with self._opener.open(request, timeout=self._timeout) as answer:
                data = json.load(answer)
        except urllib.error.HTTPError as e:
            raise _named(e) from None
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise DaemonDown(type(e).__name__) from e
        if not isinstance(data, dict):
            raise DaemonDown("The answer is not an object")
        return data


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        """Never follow: the token would go along."""


def _named(answer: urllib.error.HTTPError) -> Exception:
    try:
        error = json.load(answer)["error"]
        code, message = str(error["code"]), str(error["message"])
    except (OSError, ValueError, KeyError, TypeError):
        return DaemonDown(f"HTTP {answer.code}")
    if answer.code == 401:
        return DaemonDown("The daemon refuses [daemon].token")
    return DaemonError(answer.code, code, message)
