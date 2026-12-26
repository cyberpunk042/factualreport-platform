#!/usr/bin/env bash
#
# Install or update the whole FactualReport platform on this computer, and start it: the Engine with
# its daemon, and the web app that people use. Each runs as systemd services under a user of its own.
#
#   deploy/install.sh                    # dry run: print the plan
#   sudo deploy/install.sh --apply       # for this computer alone, on http://127.0.0.1:8080
#   sudo deploy/install.sh https://report.example.org --tunnel --apply   # a site, behind a Cloudflare tunnel
#   sudo deploy/install.sh https://report.example.org --apply            # a site, behind nginx
#   sudo deploy/install.sh --apply       # and to update, whichever it is
#
# `--port 8090` takes another port than 8080, at the first installation.
#
# It never replaces a file in /etc: your settings, your nginx site and your changes to the services
# (`systemctl edit`) stay. For a site you also need an API key of Resend, or a mail server: see docs/TUTORIAL.md.
#
set -euo pipefail
umask 022  # The service must be able to read the program

usage() { echo "usage: $0 [https://your.address] [--tunnel] [--port NUMBER] [--apply]" >&2; exit 2; }
APPLY=0
TUNNEL=0
URL=""
PORT=8080
ALL="$*"
while (( $# )); do
  case "$1" in
    --apply) APPLY=1 ;;
    --tunnel) TUNNEL=1 ;;
    --port) [[ "${2:-}" =~ ^[0-9]{2,5}$ ]] || usage; PORT="$2"; shift ;;
    https://*) URL="${1%/}" ;;
    *) usage ;;
  esac
  shift
done
[[ $TUNNEL -eq 0 || -n "$URL" ]] || usage

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACCOUNT="factualreport-web"
HOME_DIR="/opt/factualreport-web"
VENV="$HOME_DIR/.venv"
CONFIG_DST="/etc/factualreport-web/config.toml"
DAEMON_CONFIG="/etc/factualreport/config.toml"
ENGINE_VENV="/opt/factualreport/.venv"
ENGINE_SOURCE="$HOME_DIR/engine"
ENGINE_URL="https://github.com/cyberpunk042/Narrative-to-Neutral-Report-Transformer.git"
# The Engine that this version is made and tested for
ENGINE="$(sed -n 's/.*Narrative-to-Neutral-Report-Transformer@\([^"]*\)".*/\1/p' "$REPO_ROOT/pyproject.toml")"
SITE_DST="/etc/nginx/sites-available/factualreport"
SITE_LINK="/etc/nginx/sites-enabled/factualreport"
UNIT_DIR="/usr/local/lib/systemd/system"  # Files in /etc/systemd/system win over these
UNITS=(factualreport-web.service factualreport-backup.service factualreport-backup.timer)

say()   { printf '%s\n' "$*"; }
do_it() { if [[ $APPLY -eq 1 ]]; then "$@"; else say "           [dry run] $*"; fi; }
stop()  { say "ERROR: $*" >&2; exit 1; }

# A setting of the app. Nothing if the file cannot be read, or does not have it
setting() {
  python3 -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb")).get("server", {}).get(sys.argv[2], ""))' \
    "$CONFIG_DST" "$1" 2>/dev/null || true
}

say "== FactualReport platform =="
say "from:      $REPO_ROOT"
say "mode:      $([[ $APPLY -eq 1 ]] && echo APPLY || echo 'dry run (pass --apply to change anything)')"
say ""

# 1. What it needs. It installs no system package: that is yours to decide.
python3 -c 'import sys, ensurepip; sys.exit(sys.version_info < (3, 11))' 2>/dev/null \
  || stop "Python 3.11 or later with python3-venv is missing: apt install python3-venv"
command -v git >/dev/null && command -v redis-server >/dev/null \
  || stop "git or Redis is missing: apt install git redis-server"
command -v systemctl >/dev/null || stop "systemd is missing"
[[ $APPLY -eq 0 || $EUID -eq 0 ]] || stop "--apply needs root: sudo $0 $ALL"
if [[ ! -e "$(dirname "$CONFIG_DST")" ]]; then  # The first time
  python3 -c 'import socket, sys; socket.create_server(("127.0.0.1", int(sys.argv[1]))).close()' "$PORT" 2>/dev/null \
    || stop "Another program uses port $PORT. Take a free one: $0 $ALL --port 8090"
fi
DOMAIN="${URL#https://}"
[[ -z "$URL" || "$DOMAIN" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] \
  || stop "The address must be a name alone, without a port or a path: $URL"

# 2. The Engine and its daemon, from their own repository, with their own installer.
version_in() { sed -n 's/^__version__ = "\([^"]*\)".*/\1/p' "$1" 2>/dev/null; }
say "engine:    will get $ENGINE and install it, unless this version or a later one is here"
if [[ $APPLY -eq 1 ]]; then
  mkdir -p "$HOME_DIR"
  [[ -d "$ENGINE_SOURCE/.git" ]] || git clone --quiet "$ENGINE_URL" "$ENGINE_SOURCE"
  git -C "$ENGINE_SOURCE" fetch --quiet --tags origin
  git -C "$ENGINE_SOURCE" -c advice.detachedHead=false checkout --quiet "$ENGINE"
  WANTED="$(version_in "$ENGINE_SOURCE/ntnrt/__init__.py")"
  HERE="$("$ENGINE_VENV/bin/python" -c 'import ntnrt; print(ntnrt.__version__)' 2>/dev/null || true)"
  if [[ -n "$HERE" && -f "$DAEMON_CONFIG" && "$(printf '%s\n' "$HERE" "$WANTED" | sort -V | tail -n 1)" == "$HERE" ]]; then
    say "           $HERE is here, that is recent enough"
  elif [[ -n "$HERE" ]]; then
    "$ENGINE_SOURCE/scripts/install_platform.sh" --apply | sed 's/^/           | /'
  else
    "$ENGINE_SOURCE/scripts/install_platform.sh" --python 3.14 --apply | sed 's/^/           | /'
  fi
fi

# 3. A user that can do nothing but run the app. It is not the daemon's: the web app cannot open the
#    daemon's files.
if id "$ACCOUNT" >/dev/null 2>&1; then
  say "user:      $ACCOUNT is there"
else
  say "user:      will create $ACCOUNT, without a login"
  do_it useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$ACCOUNT"
fi

# 4. The app. It belongs to root, so the service cannot change it.
say "program:   will install this version into $VENV"
if [[ ! -x "$VENV/bin/pip" ]]; then
  do_it mkdir -p "$HOME_DIR"
  do_it python3 -m venv "$VENV"
fi
do_it "$VENV/bin/pip" install --quiet --disable-pip-version-check "$REPO_ROOT"
do_it install -m 0644 "$REPO_ROOT/deploy/backup.py" "$HOME_DIR/backup.py"

# 5. The settings. Never replace them. The ones for this computer alone step aside for a site.
if [[ -n "$URL" && -r "$CONFIG_DST" && -z "$(setting url)" ]]; then
  KNOWN="$(setting port)"
  PORT="${KNOWN:-$PORT}"
  say "settings:  will move the ones for this computer alone to $CONFIG_DST.local"
  do_it mv "$CONFIG_DST" "$CONFIG_DST.local"
fi
if [[ -f "$CONFIG_DST" ]]; then
  say "settings:  $CONFIG_DST already exists — leaving it untouched"
  if [[ $TUNNEL -eq 1 ]] && ! grep -Eq '^ *through *= *"[^"]' "$CONFIG_DST" 2>/dev/null; then
    say "           Add this under [server], so that the pages tell people: through = \"Cloudflare\""
  fi
else
  say "settings:  will write $CONFIG_DST, with the token from $DAEMON_CONFIG"
  if [[ $APPLY -eq 1 ]]; then
    TOKEN="$(python3 -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb")).get("auth", {}).get("token", ""))' "$DAEMON_CONFIG")"
    [[ "$TOKEN" != *[\"\\]* ]] || stop "The token in $DAEMON_CONFIG has a quotation mark or a backslash. Write $CONFIG_DST by hand"
    KEY=""
    FROM=""
    if [[ -n "$URL" && -t 0 ]]; then
      say "           The codes to sign in go out by email, with Resend. Empty: fill it in later."
      read -rsp "           API key of Resend (it does not show): " KEY; say ""
      [[ -z "$KEY" || "$KEY" =~ ^re_[A-Za-z0-9_]+$ ]] || stop "That is no key of Resend. They begin with re_"
      if [[ -n "$KEY" ]]; then
        read -rp "           Sender, in a domain verified there [no-reply@$DOMAIN]: " FROM
        FROM="${FROM:-no-reply@$DOMAIN}"
        [[ "$FROM" =~ ^[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+$ ]] || stop "That is not an address: $FROM"
      fi
    fi
    install -d -m 0750 -o root -g "$ACCOUNT" "$(dirname "$CONFIG_DST")"
    install -m 0640 -o root -g "$ACCOUNT" /dev/null "$CONFIG_DST"
    {
      printf '[server]\nport = %s\n' "$PORT"
      if [[ -n "$URL" ]]; then
        printf 'url = "%s"\n' "$URL"
        [[ $TUNNEL -eq 0 ]] || printf 'through = "Cloudflare"   # it passes on every text, and the pages say so\n'
      else
        printf '# No url and no [auth.email]: the app serves this computer alone, without a login\n'
      fi
      printf '\n[daemon]\nurl = "http://127.0.0.1:8732"\ntoken = "%s"\n' "$TOKEN"
      printf '\n[store]\ndata_dir = "/var/lib/factualreport-web"\n'
      [[ -z "$KEY" ]] || printf '\n[auth.email]\nresend_key = "%s"\nfrom = "FactualReport <%s>"\n' "$KEY" "$FROM"
      [[ -z "$URL" || -n "$KEY" ]] || cat <<EOF

# Who sends the sign-in codes. Fill this in: the service does not start without it.
# With another mail server than Resend, see config.example.toml.
# [auth.email]
# resend_key = ""   # an API key of https://resend.com. "Sending access" is enough
# from = "FactualReport <no-reply@$DOMAIN>"   # in a domain that is verified there
EOF
    } > "$CONFIG_DST"
  fi
fi

# 6. nginx, for a site only. It needs its certificate first, or nginx would not start.
if [[ -z "$DOMAIN" && -r "$CONFIG_DST" ]]; then
  DOMAIN="$(setting url)"
  DOMAIN="${DOMAIN#https://}"
  DOMAIN="${DOMAIN%/}"
fi
if [[ $TUNNEL -eq 0 && -r "$CONFIG_DST" ]] && grep -Eq '^ *through *= *"[^"]' "$CONFIG_DST"; then
  TUNNEL=1
fi
KNOWN="$(setting port)"
PORT="${KNOWN:-$PORT}"
if [[ -z "$DOMAIN" ]]; then
  say "address:   http://127.0.0.1:$PORT, for this computer alone"
elif [[ $TUNNEL -eq 1 ]]; then
  # The address of a report is the key to it. cloudflared writes it into its log as an error if a
  # visitor leaves early, at every level but this one.
  say "tunnel:    will keep the addresses of reports out of cloudflared's log"
  QUIET="$UNIT_DIR/cloudflared.service.d/factualreport.conf"
  if [[ $APPLY -eq 1 ]]; then
    if [[ ! -e "$QUIET" ]]; then
      install -d -m 0755 "$(dirname "$QUIET")"
      printf '[Service]\nEnvironment=TUNNEL_LOGLEVEL=fatal\n' > "$QUIET"
      systemctl daemon-reload
      if systemctl is-active --quiet cloudflared; then
        say "restart:   cloudflared"
        systemctl restart cloudflared
      fi
    fi
  fi
elif [[ -e "$SITE_DST" ]]; then
  say "nginx:     $SITE_DST already exists — leaving it untouched"
elif [[ ! -d /etc/nginx/sites-available ]]; then
  say "nginx:     not here. Take deploy/nginx.conf as a pattern for your web server"
elif [[ -z "$DOMAIN" || ! -e "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]]; then
  say "nginx:     no certificate for ${DOMAIN:-your address} yet. Get one, then run this again:"
  say "           certbot certonly --nginx -d ${DOMAIN:-report.example.org} --deploy-hook 'systemctl reload nginx'"
else
  say "nginx:     will write $SITE_DST and turn it on"
  if [[ $APPLY -eq 1 ]]; then
    sed "s/@DOMAIN@/$DOMAIN/g; s/127\.0\.0\.1:8080/127.0.0.1:$PORT/g" "$REPO_ROOT/deploy/nginx.conf" > "$SITE_DST"
    [[ -e /proc/net/if_inet6 ]] || sed -i '/listen \[::\]/d' "$SITE_DST"  # nginx refuses it without IPv6
    ln -s "$SITE_DST" "$SITE_LINK"
    if ! nginx -t -q; then
      unlink "$SITE_LINK"  # Else nginx would not start after the next boot
      say "           nginx does not accept its settings with this site, so the site is off. When that"
      say "           is mended: ln -s $SITE_DST $SITE_LINK"
    elif systemctl is-active --quiet nginx; then
      systemctl reload nginx
    fi
  fi
fi

# 7. The services. Ours stand apart from yours.
for unit in "${UNITS[@]}"; do
  if [[ -f "/etc/systemd/system/$unit" ]]; then
    say "service:   /etc/systemd/system/$unit already exists — leaving it untouched. It wins over"
    say "           the new one: compare it with $UNIT_DIR/$unit, then remove it"
  fi
  say "service:   will install $UNIT_DIR/$unit"
  do_it install -D -m 0644 "$REPO_ROOT/deploy/$unit" "$UNIT_DIR/$unit"
done
do_it systemctl daemon-reload

if [[ $APPLY -eq 0 ]]; then
  say "start:     will start everything, now and after every boot"
  say ""
  say "Nothing was changed. Run it again with --apply to do this."
  exit 0
fi

# 8. Start it, and see whether it works. A site cannot start before it can send codes.
systemctl enable --quiet --now redis-server fr-platform fr-web
say ""
if [[ -n "$DOMAIN" ]] && ! grep -Eq '^\[auth\.email\]' "$CONFIG_DST"; then
  systemctl stop factualreport-web 2>/dev/null || true
  say "Installed, but the site is NOT running yet: somebody has to send the codes to sign in."
  say "  1. sudo nano $CONFIG_DST     fill in [auth.email] at the end, without the # signs"
  say "  2. sudo systemctl enable --now factualreport-web"
  say "  3. sudo -u $ACCOUNT $VENV/bin/frplatform --config $CONFIG_DST --check --mail-to you@example.org"
  say "The other steps are in docs/TUTORIAL.md."
  exit 0
fi
systemctl enable --quiet factualreport-web
systemctl restart factualreport-web
if [[ -n "$DOMAIN" ]]; then
  [[ $TUNNEL -eq 0 ]] || say "In Cloudflare, let the tunnel lead $DOMAIN to http://127.0.0.1:$PORT"
  say "Installed, and running. Is everything right? This also sends you a message:"
  say "  sudo -u $ACCOUNT $VENV/bin/frplatform --config $CONFIG_DST --check --mail-to you@example.org"
  exit 0
fi
say "Trying it: this makes a report from an invented case, and deletes it."
for _ in {1..30}; do
  python3 -c 'import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=2)' "http://127.0.0.1:$PORT/" 2>/dev/null && break
  sleep 1
done
sudo -u "$ACCOUNT" "$VENV/bin/frplatform" --config "$CONFIG_DST" --check \
  || stop "It does not work yet. The reason is above, and in: journalctl -u factualreport-web -u fr-platform -u fr-web"
say ""
say "THE PLATFORM IS RUNNING:  http://127.0.0.1:$PORT"
say "From another computer:    ssh -L $PORT:127.0.0.1:$PORT $(hostname)   and then the same address"
say "Make it a public site:    docs/TUTORIAL.md"
