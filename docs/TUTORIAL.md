# Tutorial: your own FactualReport server

From a computer with Ubuntu 24.04 to a site behind a Cloudflare tunnel, and how to watch it with the command line and the live view in the terminal. Plan about an hour.

This is one path, start to end, with something to check after each step. [SERVER.md](SERVER.md) is the reference: it has nginx in place of the tunnel, backups, restoring and what to do when something is wrong.

**You need:** root access. For the site also a domain in your Cloudflare account, and an account at [Resend](https://resend.com), which sends the codes to sign in. Write `report.example.org` and `you@example.org` as yours everywhere below.

| Step | What you have afterwards |
|---|---|
| [1](#1-install-the-platform) | The whole platform, running on this computer |
| [2](#2-talk-to-it-the-command-line) | A report, from the command line |
| [3](#3-watch-it-live-the-tui) | A live view of what it does |
| [4](#4-give-it-its-address) | The platform, ready for its address |
| [5](#5-the-tunnel) | The site, for you alone, from anywhere |
| [6](#6-open-it) | The site, for everybody |
| [7](#7-every-day) | What to look at from time to time |

## 1. Install the platform

```bash
sudo apt update && sudo apt install git python3-venv redis-server
```

This repository is private, so the server needs a key that can read it and nothing else:

```bash
sudo ssh-keygen -t ed25519 -N "" -f /root/.ssh/factualreport && sudo cat /root/.ssh/factualreport.pub
```

Add the line that it prints on GitHub, in this repository under *Settings → Deploy keys*, without write access. Then:

```bash
sudo git clone -c core.sshCommand="ssh -i /root/.ssh/factualreport" git@github.com:cyberpunk042/factualreport-platform.git /opt/src/factualreport-platform
```

One command installs everything and starts it: the Engine with its daemon, and the web app.

```bash
sudo /opt/src/factualreport-platform/deploy/install.sh --apply
```

At the end it makes a report from an invented case, deletes it, and says `THE PLATFORM IS RUNNING`.

**Check:** open <http://127.0.0.1:8080> on that computer. From another one, run `ssh -L 8080:127.0.0.1:8080 your-server` first. You see "Write what happened". Nobody else can reach it yet.

- **Is port 8080 taken?** The installer says so. Add `--port 8090`, and write 8090 for 8080 below.
- **Port 8732 is not the platform.** It is the Engine's own page, for you as the operator. People never see it.
- **Did you install the Engine by itself before?** That is fine. The installer finds it and adds what is missing.

## 2. Talk to it: the command line

The daemon's command is `fr`. It must run as the daemon's own user, because nobody else may open its files, and with the daemon's settings. This makes a short name for that, for the terminal that you are in. To keep it, put it into your `~/.bashrc`:

```bash
fr() { sudo -u factualreport /opt/factualreport/.venv/bin/fr --config /etc/factualreport/config.toml "$@"; }
```

How is it?

```bash
fr status
```

```
redis: up  queued: 0
```

Make a report. **Take an invented text:** what you type here stays in the history of your shell.

```bash
fr submit --wait "Officer Greg Hanson grabbed my arm on Monday."
```

```
job_b4330b31c201
done
```

The first one takes some seconds, because the language model is loaded. See how it went, with the number that you got:

```bash
fr watch job_b4330b31c201
```

```
  …
  NTNRT  stage 30/31  cleanup_punctuation
  NTNRT  stage 31/31  package
  -> done
  done in 2456ms
```

Then delete it again:

```bash
fr delete job_b4330b31c201
```

```
job_b4330b31c201: removed 1 report file(s) and 1 narrative(s)
```

It stays in the list, without a word of the text: what happened when is never deleted.

### The commands you will use

| Command | What it does |
|---|---|
| `fr status` | Is the queue up, how many wait, and the last ten |
| `fr history -n 50` | The last 50, with their time and any error |
| `fr watch JOB` | One report, stage by stage, while it is made |
| `fr cancel JOB` | Stops one that is not finished |
| `fr delete JOB` | Deletes the report, the names and the text of one, at once |
| `fr gc --days 30` | Deletes all that are older than 30 days, at once. The writers are not asked |
| `fr config get` | The settings that count. It leaves out the token |
| `fr tui` | The live view, see below |

A number like `job_b4330b31c201` is not the address of a report. It opens nothing on the site.

To change a setting, edit `/etc/factualreport/config.toml` with `sudo`, then run `sudo systemctl restart fr-platform fr-web`.

**There is an AI step, and it is off.** Leave it off: it makes each report wait for many seconds, and [in our last test it changed none of 26](BENCHMARKS.md#the-ai-step).

## 3. Watch it live: the TUI

```bash
fr tui
```

![The live view in a terminal: a list of jobs, one of them running, and below it a progress bar with the stages it has gone through](images/tui.png)

Above are the reports, the newest first: green is done, yellow waits or runs, red failed. Below is the one that you chose, with its stages. The view looks again every second.

| Key | |
|---|---|
| <kbd>j</kbd> <kbd>k</kbd> or the arrows | Down and up |
| <kbd>g</kbd> <kbd>G</kbd> | To the first, to the last |
| <kbd>r</kbd> | Look again now |
| <kbd>q</kbd> | Leave |

It only looks. It changes nothing, and it shows no text and no name. So you can leave it open while others see your screen.

**Try it:** leave it open, and run `fr submit "I waited at the front desk. Nobody came."` in a second terminal, where you need the short name of step 2 too.

## 4. Give it its address

**First, Resend.** Add your domain there and set the DNS entries that it shows, until it says that the domain is verified. Then create an API key with *Sending access*.

```bash
sudo /opt/src/factualreport-platform/deploy/install.sh https://report.example.org --tunnel --apply
```

It asks for that key, which does not show while you paste it, and for the sender. Both go into `/etc/factualreport-web/config.toml`, which only root and the app can read. It also keeps the addresses of reports out of cloudflared's log: such an address is the key to its report.

Resend keeps each message, with the address it went to, for about 30 days. The page tells people so. A code is worthless after 10 minutes.

**Check:** `systemctl is-active factualreport-web` says `active`. If not, `journalctl -u factualreport-web -n 20` names the reason.

## 5. The tunnel

**First a door that only you can open.** In the Cloudflare dashboard, make an [Access application](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) for `report.example.org` that lets in your own email address. Do this before the next step, so that the site is never open by accident.

**Then the tunnel itself.** If cloudflared does not run on this computer yet, create a tunnel under *Networking → Tunnels* and run the command that the dashboard shows.

In the dashboard, open the tunnel, then *Routes → Add route → Published application*: your name, and `http://127.0.0.1:8080` as the service URL. For a tunnel with a `config.yml`, see [SERVER.md](SERVER.md#a-with-a-cloudflare-tunnel).

**Check:** open `https://report.example.org` on your phone, without your Wi-Fi. Cloudflare asks who you are, then the site is there. Leave `fr tui` open, send the invented text through the site, and watch it arrive.

## 6. Open it

Before you do: it is pre-alpha, and what people write here can harm them if it gets out. You are responsible for it. Decide how long reports stay, and turn on the backups. Both are in SERVER.md, in [step 2](SERVER.md#2-the-platform) and [step 6](SERVER.md#6-backups).

Take the Access application away. Then let the app check itself, from the outside too:

```bash
sudo -u factualreport-web /opt/factualreport-web/.venv/bin/frplatform --config /etc/factualreport-web/config.toml --check --mail-to you@example.org
```

```
ok      storage: /var/lib/factualreport-web
ok      daemon: reports stay until their writers delete them
ok      report: made one in 4.0 seconds, and deleted it
ok      mail: Resend took a message to you@example.org. Look whether it arrived, and not under spam
ok      site: https://report.example.org shows the app, and plain http leads there
ok      tunnel: cloudflared keeps the addresses of reports out of its log
```

All six must say `ok`. **To close the site at any time,** run `sudo systemctl stop factualreport-web`. Nothing is lost.

## 7. Every day

| How often | What | How |
|---|---|---|
| When you like | Does it work, does something wait? | `fr status` or `fr tui` |
| Every week | Did reports fail? | `fr history -n 100`, and look for `failed` |
| Every week | Is there a backup of last night? | `sudo ls -l /var/backups/factualreport` |
| After an update | Does everything still fit? | The check of step 6 |

To update, run `sudo git -C /opt/src/factualreport-platform pull`, then `sudo /opt/src/factualreport-platform/deploy/install.sh --apply`. It brings the Engine that fits. Restoring a backup is in [SERVER.md](SERVER.md).
