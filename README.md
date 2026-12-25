# FactualReport Platform

The web app of FactualReport: a person writes what happened and gets a report that says it in neutral words.

It does not verify accounts and does not judge anybody. **It is pre-alpha: a person must compare every report with the original.**

## What works

This is the walking skeleton, bit P1 of [SDD-003](docs/SDD-003-platform-surface.md): write, watch, read, download, and come back
with a reference. Names can be replaced by labels, with a separate list of who they are. All of it works without JavaScript.

There is **no login yet**, so the app serves only the computer it runs on and refuses any other address.

## How it fits together

```
browser ── this app ──HTTP /api/v1── fr web ── queue ── fr serve ── Engine
           (this repo)               └────────── NTNRT repository ─────────┘
```

The app knows the daemon only by its [API](https://github.com/cyberpunk042/Narrative-to-Neutral-Report-Transformer/blob/main/factualexec/schema/api-1.0.json).
Accounts, reports and names are stored by the daemon. The app stores which reference belongs to which job, as a fingerprint.

## Run it

You need Python 3.11 or later and a Redis server.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,daemon]"
```

Start the daemon and its API, each in a terminal of its own:

```bash
fr serve
```

```bash
fr web --port 8732
```

Then the app, on <http://127.0.0.1:8080>:

```bash
frplatform
```

Settings: copy [`config.example.toml`](config.example.toml) and start with `frplatform --config config.toml`. If other people
use the computer, turn on `[auth]` in the daemon's settings and put the same token under `[daemon]` here.

## Check a change

```bash
ruff check . && mypy && REDIS_URL=redis://127.0.0.1:6379/8 pytest
```

Without `REDIS_URL`, the tests against the real daemon are skipped. **They empty nothing, but use a Redis database of their own.**

To move to a newer daemon, change the commit under `daemon` in [`pyproject.toml`](pyproject.toml). `tests/test_real_daemon.py`
says whether the two still fit.

## Good to know

- The address of a report is the key to it. The app writes no access log, and a proxy in front of it must not either.
- The daemon deletes nothing by itself. `fr gc` deletes old reports and accounts.
