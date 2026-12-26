# FactualReport Platform

The web app of FactualReport: a person writes what happened and gets a report that says it in neutral words.

It does not verify accounts and does not judge anybody. **It is pre-alpha: a person must compare every report with the original.**

## What works

Bits P1 to P3 and P5 of [SDD-003](docs/SDD-003-platform-surface.md): write, sign in with a code by email, watch, read, download, and
come back with a reference. See why the report says what it says and which sentence each line comes from, change the text, and compare the versions. Names can be replaced by labels, with a separate list of who they are. The writer can close the address that was shared, and delete everything. All of it works without
JavaScript.

Without a mail server in the settings there is **no login**. This is for development: the app then serves only the computer it
runs on and refuses any other address.

## How it fits together

```
browser ── this app ──HTTP /api/v1── fr web ── queue ── fr serve ── Engine
           (this repo)               └────────── NTNRT repository ─────────┘
```

The app knows the daemon only by its [API](https://github.com/cyberpunk042/Narrative-to-Neutral-Report-Transformer/blob/main/factualexec/schema/api-1.2.json).
Accounts, reports and names are stored by the daemon. The app stores which reference opens which report and its versions, as a fingerprint, and for about a day the addresses that signed in.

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

## Let others in

This needs a mail server and a web server that speaks https in front of the app.

```toml
[server]
url = "https://report.example.org"

[auth.email]
server = "smtp.example.org"
from = "FactualReport <no-reply@example.org>"
user = "..."
password = "..."
```

Keep this file readable for the app's user only. For nginx, inside the `server` block with your certificate:

```nginx
access_log off;             # the address of a report is the key to it
client_max_body_size 2m;
client_body_buffer_size 2m;  # keeps texts out of temporary files
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

If the web server runs on another computer, put its IP address into `[server].proxy`, so that the app believes what it says
about visitors, and make sure that only it can reach the app.

**What the login is:** proof that somebody reads a mailbox. It opens submitting, and no report.
[SDD-003 §0.2](docs/SDD-003-platform-surface.md) has the rules and their limits. To sign everybody out, stop the app and delete
`signin.sqlite` in its data folder.

## Check a change

```bash
ruff check . && mypy && REDIS_URL=redis://127.0.0.1:6379/8 pytest
```

Without `REDIS_URL`, the tests against the real daemon are skipped. **They empty nothing, but use a Redis database of their own.**

To move to a newer daemon, change the version under `daemon` in [`pyproject.toml`](pyproject.toml). `tests/test_real_daemon.py`
says whether the two still fit.

## Good to know

- **A report has two addresses.** The writer's opens everything, their own text and the names included. The other is for
  sharing: it shows the report and how it was made, and changes nothing.
- **Labels do not hide everything.** Dates, vehicles and how people look stay in the report, and names can be missed.
- The address of a report is the key to it. The app writes no access log, and a proxy in front of it must not either.
- **The writer can delete a report** with its text and names, and close the address that was shared. What happened when stays in the
  daemon's log, and so do your backups.
- **The daemon deletes nothing by itself** unless you turn it on in its settings. The pages then say so:

  ```toml
  [store]
  report_retention_days = 30
  delete_automatically = true
  ```
