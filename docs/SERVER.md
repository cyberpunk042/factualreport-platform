# FactualReport on a server

From an empty server to a site with https, sign-in codes by mail and a backup every night. Plan about an hour. Most of it goes to the DNS entries.

**Is this your first time?** [The tutorial](TUTORIAL.md) takes one path from start to end, with the command line and the live view. This page is the reference.

**Before you let people in:** it is pre-alpha, and a person must compare every report with the original narrative. What people write here can harm them if it gets out. You are responsible for it, by law too in most places.

## What runs where

```
              :443            :8080                 :8732
visitor ───── nginx ───────── factualreport-web ─── fr-web ─── Redis ─── fr-platform
              https           this repository       └──────── NTNRT repository ────┘
```

Only nginx can be reached from outside. Everything else listens on this computer alone.

With a **Cloudflare tunnel**, `cloudflared` stands where nginx is. It opens a connection from this computer to Cloudflare, so no port has to be open, and the server can stand at home:

```
          https               tunnel                      :8080
visitor ───────── Cloudflare ───────── cloudflared ────── factualreport-web ─── …
```

**What the tunnel costs:** the https of your visitors ends at Cloudflare. That company could read every text, report and sign-in code that people send or see. With nginx, only this computer can. The pages tell people so.

| | Web app | Daemon and its API |
|---|---|---|
| Services | `factualreport-web` | `fr-platform`, `fr-web` |
| User | `factualreport-web` | `factualreport` |
| Program (root's) | `/opt/factualreport-web` | `/opt/factualreport` |
| Settings | `/etc/factualreport-web/config.toml` | `/etc/factualreport/config.toml` |
| Data | `/var/lib/factualreport-web`: which address opens which report | `/var/lib/factualreport`: texts, reports, names |

There are two users for a reason. The web app is what strangers talk to, and it cannot open the daemon's files. The daemon's services in turn cannot reach any other computer, so no narrative leaves this one.

## What you need

- **A server with Ubuntu 24.04** and root access. All of this was tried on that system. Others with systemd and Python 3.11 or later should work, but have not been tried.
- **2 GB of memory.** At rest, everything together takes about 0.6 GB. After two texts of 40,000 characters at the same time, it was about 1 GB.
- **A domain name**, such as `report.example.org`.
  - With nginx, it points to the server, and ports 80 and 443 are open.
  - With a tunnel, the domain is in your Cloudflare account. Take a name with one part before the domain: Cloudflare's free certificate covers `report.example.org`, but not `my.report.example.org`.
- **Somebody who sends the codes to sign in.** Either [Resend](https://resend.com), where you need a verified domain and an API key with *Sending access*, or a mail server with its name, port, user and password.

In the commands below, replace `report.example.org` and `you@example.org` with yours.

**Is it a computer that does other work too,** such as a workstation with AI models? Then make sure that port 8080 is free (`ss -ltn | grep 8080` prints nothing), that it does not go to sleep, and that nobody else has an account who should not read reports. Another port goes into `[server].port` in `/etc/factualreport-web/config.toml`, and into the tunnel or the nginx site.

## 1. System packages

```bash
sudo apt update && sudo apt install git python3-venv redis-server
```

With nginx, also:

```bash
sudo apt install nginx certbot python3-certbot-nginx
```

## 2. The platform

This repository is private, so the server needs a key that can read it and nothing else:

```bash
sudo ssh-keygen -t ed25519 -N "" -f /root/.ssh/factualreport && sudo cat /root/.ssh/factualreport.pub
```

Add the line that it prints on GitHub, in this repository under *Settings → Deploy keys*, without write access. Then:

```bash
sudo git clone -c core.sshCommand="ssh -i /root/.ssh/factualreport" git@github.com:cyberpunk042/factualreport-platform.git /opt/src/factualreport-platform
```

One installer brings everything: the Engine with its daemon, in the version that fits, and the web app. It only says what it would do until you add `--apply`. Take one of these:

| | |
|---|---|
| For this computer alone, without mail and login | `sudo /opt/src/factualreport-platform/deploy/install.sh --apply` |
| A site behind a Cloudflare tunnel | `sudo /opt/src/factualreport-platform/deploy/install.sh https://report.example.org --tunnel --apply` |
| A site behind nginx | `sudo /opt/src/factualreport-platform/deploy/install.sh https://report.example.org --apply` |

You can begin with the first and give it an address later. `--port 8090` takes another port than 8080. The daemon gets one worker for each core but one ([why](https://github.com/cyberpunk042/Narrative-to-Neutral-Report-Transformer/blob/main/docs/PERFORMANCE.md)); an existing `workers = 2` in `/etc/factualreport/config.toml` stays until you change it.

**Decide where “Leave quickly” leads.** Every page but the first has this button. It opens Wikipedia unless you name another everyday page under `[server]` in `/etc/factualreport-web/config.toml`, for example `leave_to = "https://weather.example.org/"`.

**Decide now how long reports stay.** By default they stay until their writers delete them. To delete them by themselves, set `delete_automatically = true` and the number of days in `/etc/factualreport/config.toml`, then run `sudo systemctl restart fr-platform fr-web`. The pages tell people so.

## 3. https

Do **either** A or B.

### A. With a Cloudflare tunnel

**The addresses of reports stay out of cloudflared's log.** The address of a report is the key to it. If a visitor leaves early or the app restarts, cloudflared writes the full address into its log as an error. Only the level `fatal` leaves it out, and the installer sets it for the service `cloudflared`. It then counts for everything in that tunnel. If yours runs in another way, set `TUNNEL_LOGLEVEL=fatal` yourself.

If cloudflared does not run on this computer yet, install it as [Cloudflare describes](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/). In the dashboard, *Networking → Tunnels* creates the tunnel and shows the command that installs the service. If it runs already, use that tunnel.

**Then point the tunnel to the app.** In the dashboard, open the tunnel, then *Routes → Add route → Published application*: your name, and `http://127.0.0.1:8080` as the service URL. If your tunnel has a file `/etc/cloudflared/config.yml` instead, add this above the last rule under `ingress`:

```yaml
  - hostname: report.example.org
    service: http://127.0.0.1:8080
```

Then run `sudo cloudflared tunnel route dns YOUR-TUNNEL report.example.org` and restart cloudflared.

- **To let in only yourself at first,** put a [Cloudflare Access application](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) in front of the name. The part “site” of the check in step 5 then fails, because Cloudflare asks it to sign in too.
- **You need to change nothing else at Cloudflare.** The app itself leads plain http to https. It also forbids Cloudflare to change its pages. Otherwise each email address in a report would become “[email protected]”.
- **Your Cloudflare account is now a key too.** Its live log can show the addresses of reports. Protect it with a second factor.

### B. With nginx

Get the certificate. It renews itself.

```bash
sudo certbot certonly --nginx -d report.example.org --deploy-hook "systemctl reload nginx"
```

Run the installer again. Now that there is a certificate, it writes the nginx site and turns it on:

```bash
sudo /opt/src/factualreport-platform/deploy/install.sh --apply
```

> [!IMPORTANT]
> **Use `certonly`, and keep both logs of the nginx site off.** The address of a report is the key to it, and nginx writes addresses into its access log *and* its error log. `certbot --nginx` without `certonly` adds a block of its own that logs them.

## 4. Mail

With **Resend**, the installer has asked for the API key, and there is nothing to do. To fill it in later or change it, edit `/etc/factualreport-web/config.toml`:

```toml
[auth.email]
resend_key = "re_..."
from = "FactualReport <no-reply@report.example.org>"
```

Resend sees the address of everybody who signs in and keeps the messages for about 30 days. It sees no text and no report. The page tells people so.

With a **mail server** of your own, [`config.example.toml`](../config.example.toml) shows the settings. Then start the app:

```bash
sudo systemctl enable --now factualreport-web
```

Codes that land under spam lock people out. Your domain should have SPF and DKIM entries for whoever sends. Resend shows them when you add the domain. A mail provider says which.

## 5. Is it ready?

This makes a report and deletes it, sends you a message, and visits your site the way people do:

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

The last line comes only with a tunnel. If “site” fails with nginx on a server at home, try your site with a phone outside your network: some routers do not lead back in.

Then open your site and go through it once yourself, up to the report.

## 6. Backups

```bash
sudo systemctl enable --now factualreport-backup.timer
```

Every night, one file lands in `/var/backups/factualreport`, and the last 7 stay. It holds texts, reports, names, the web app's list of addresses and both settings files. It leaves out the certificate, which certbot can get again, and the email addresses of those who signed in. To make one now:

```bash
sudo systemctl start factualreport-backup
```

**Know these two things:**

- **A copy on the same server does not help if the server is lost.** Take it elsewhere, and encrypt it first: it holds everything, passwords included. For example with [age](https://age-encryption.org) (`apt install age`), whose secret key stays off the server:

  ```bash
  sudo age -r age1yourpublickey -o /root/latest.age "$(sudo python3 /opt/factualreport-web/backup.py list | tail -1 | cut -d' ' -f1)"
  ```

- **A deleted report stays in the backups** until the last one that has it is gone, here after 7 nights. If people may expect deletion to be complete sooner, keep fewer. A restore also brings back what was deleted since.

### Restore

On a new server, do steps 1 to 4 first. Then, or on the old one:

```bash
sudo systemctl stop factualreport-web fr-web fr-platform
```

```bash
sudo python3 /opt/factualreport-web/backup.py restore /var/backups/factualreport/FILE.tar.gz
```

```bash
sudo systemctl start fr-platform fr-web factualreport-web
```

What was there before is kept beside it, and the command says where. Delete that when all is well. **Try a restore once before you need it.**

## 7. Updates

Make a backup, then update:

```bash
sudo systemctl start factualreport-backup
```

```bash
cd /opt/src/factualreport-platform && sudo git pull && sudo deploy/install.sh --apply
```

This brings the Engine that fits, too. The installer restarts what runs, and people see “try again” for some seconds. A report that was being made is made again. Your settings, your nginx site and your `systemctl edit` changes stay. Then run the check of step 5. To go back, check out the version before and run the installer again.

Ubuntu keeps nginx, Redis and Python safe by itself if `unattended-upgrades` is on: `systemctl status unattended-upgrades`.

## When something is wrong

| What you see | Look here |
|---|---|
| Anything | the check of step 5, and `systemctl --failed` |
| A service does not start | `journalctl -u factualreport-web -n 20`, or `-u fr-web`, `-u fr-platform`. If the settings are wrong, the last line says which one, and the service waits for you |
| “502 Bad Gateway” | The web app is down: `systemctl status factualreport-web`. The logs of nginx and cloudflared are empty on purpose |
| Cloudflare's “Error 1033” | The tunnel is down: `systemctl status cloudflared`. To see why, run `sudo systemctl stop cloudflared` and start it by hand with the command that `systemctl cat cloudflared` shows. Its messages then go to your screen, not into the log |
| “Your report is being prepared” does not end | `systemctl status fr-platform redis-server` |
| No code arrives | `journalctl -u factualreport-web` has “No code was sent” and the kind of error. If it has not, look under spam and in your mail provider's log |

No log holds the address of a report, a text or an email address. So you can show the logs to others.

**To be told when it is down,** let a service elsewhere fetch `https://report.example.org/` every few minutes. It should never get the address of a report.

**To sign everybody out:** stop `factualreport-web`, delete `/var/lib/factualreport-web/signin.sqlite`, and start it again.

## What this does not do

- **It is one server.** If it is down, the site is down.
- **Disks are not encrypted** by this. Whoever gets the disk reads everything. Turn encryption on when you set the server up, or with your provider.
- **Whoever is root reads everything,** and so can your hosting provider. With a tunnel, Cloudflare could too.
- **Anybody with a mailbox can sign in** and send texts. There is no list of who may.
