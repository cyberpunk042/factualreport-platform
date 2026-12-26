# FactualReport Platform

The web app of FactualReport: a person writes what happened and gets a report that says it in neutral words.

![A report beside the account it was made from. The line "The heating went out on January 19th, 2024" is chosen, and the sentence it comes from is marked](docs/images/report.png)

It does not verify accounts and does not judge anybody. **It is pre-alpha: a person must compare every report with the original.**

## What works

Bits P1 to P3 and P5 of [SDD-003](docs/SDD-003-platform-surface.md), with the screens of [SDD-004](docs/SDD-004-ui-ux.md): write, sign in with a code by email, watch, read, download, and
come back with a reference. The report stands beside the account: choose a line and see its sentences, or the other way round. See why the report says what it says, change the text, and compare the versions.

Nothing is shared until the writer makes an address for others. It opens one version, with labels in place of names or with the names, and the writer can look at it first, close it, and delete everything.

All of this works without JavaScript. Only the drafts and the list "My reports" need it: they are kept in the browser, and only if the person ticks a box.

Without a mail server in the settings there is **no login**. This is for development: the app then serves only the computer it
runs on and refuses any other address.

| The first page | On a phone |
|---|---|
| ![The first page: "Write what happened. Get it back in neutral words."](docs/images/home.png) | <img src="docs/images/phone.png" alt="A report on a phone" width="260"> |

The case in the pictures is invented. `scripts/captures.py` takes them, from the real app.

## How fast it is

A report of one page is there in less than half a second, and a page of the site in 1 to 15 milliseconds. [docs/BENCHMARKS.md](docs/BENCHMARKS.md) has the numbers, what they mean, and how to measure your own computer.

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

## Install it on a server

```bash
sudo deploy/install.sh --apply
```

This installs the whole platform, the Engine included, starts it on <http://127.0.0.1:8080>, and makes a report to prove it. With an address, `https://report.example.org --tunnel`, it becomes a site behind a Cloudflare tunnel.

**New to this? Follow [the tutorial](docs/TUTORIAL.md),** which also shows the command line and the live view of the daemon.

**[docs/SERVER.md](docs/SERVER.md) is the reference.** It takes you from an empty server to a site with https (behind nginx or a Cloudflare tunnel), codes by mail, backups and updates. The parts are in [`deploy/`](deploy/).

If your web server runs on another computer, put its IP address into `[server].proxy`, so that the app believes what it says
about visitors, and make sure that only it can reach the app. Take [`deploy/nginx.conf`](deploy/nginx.conf) as a pattern: **both logs must be off.**

**What the login is:** proof that somebody reads a mailbox. It opens submitting, and no report.
[SDD-003 §0.2](docs/SDD-003-platform-surface.md) has the rules and their limits.

## Check a change

```bash
ruff check . && mypy && REDIS_URL=redis://127.0.0.1:6379/8 pytest
```

What the scripts do in a browser is tested on request. The first command is needed once:

```bash
playwright install chromium
```

```bash
BROWSER=chromium pytest tests/test_browser.py
```

Without `REDIS_URL`, the tests against the real daemon are skipped. **They empty nothing, but use a Redis database of their own.**

To move to a newer daemon, change the version under `daemon` in [`pyproject.toml`](pyproject.toml). `tests/test_real_daemon.py`
says whether the two still fit.

## Good to know

- **A report has up to two addresses.** The writer's opens everything, their own text and the names included. The other is for
  sharing: it shows the version that was shared and how it was made, and changes nothing. Addresses from before 0.9.0 still open every version.
- **A copy with labels is a second run of the Engine**, so some lines can be worded a little differently.
- **Labels do not hide everything.** Dates, vehicles and how people look stay in the report, and names can be missed.
- The address of a report is the key to it. The app keeps it out of its log, and a proxy in front of it must too, in its error log as well.
- **The writer can delete a report** with its text and names, and close the address that was shared. What happened when stays in the
  daemon's log, and so do your backups.
- **The daemon deletes nothing by itself** unless you turn it on in its settings. The pages then say so:

  ```toml
  [store]
  report_retention_days = 30
  delete_automatically = true
  ```
- The fonts, Public Sans and Source Serif 4, are under the SIL Open Font License. It lies beside them in `frplatform/static/fonts`.
