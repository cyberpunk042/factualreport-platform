#!/usr/bin/env bash
#
# Install or update the FactualReport web app on this computer, as a systemd service under a user
# of its own. The daemon must be here already: see docs/SERVER.md.
#
# Without --apply it only says what it would do. It never replaces a file in /etc: your settings,
# your nginx site and your changes to the services (`systemctl edit`) stay.
#
#   deploy/install.sh https://report.example.org                 # dry run: print the plan
#   sudo deploy/install.sh https://report.example.org --apply
#   sudo deploy/install.sh https://report.example.org --tunnel --apply   # behind a Cloudflare tunnel
#   sudo deploy/install.sh --apply                               # update: the address is known
#
set -euo pipefail
umask 022  # The service must be able to read the program

usage() { echo "usage: $0 [https://your.address] [--tunnel] [--apply]" >&2; exit 2; }
APPLY=0
TUNNEL=0
URL=""
for word in "$@"; do
  case "$word" in
    --apply) APPLY=1 ;;
    --tunnel) TUNNEL=1 ;;
    https://*) URL="${word%/}" ;;
    *) usage ;;
  esac
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACCOUNT="factualreport-web"
HOME_DIR="/opt/factualreport-web"
VENV="$HOME_DIR/.venv"
CONFIG_DST="/etc/factualreport-web/config.toml"
DAEMON_CONFIG="/etc/factualreport/config.toml"
SITE_DST="/etc/nginx/sites-available/factualreport"
SITE_LINK="/etc/nginx/sites-enabled/factualreport"
UNIT_DIR="/usr/local/lib/systemd/system"  # Files in /etc/systemd/system win over these
UNITS=(factualreport-web.service factualreport-backup.service factualreport-backup.timer)

say()   { printf '%s\n' "$*"; }
do_it() { if [[ $APPLY -eq 1 ]]; then "$@"; else say "           [dry run] $*"; fi; }
stop()  { say "ERROR: $*" >&2; exit 1; }

say "== FactualReport web app =="
say "from:      $REPO_ROOT"
say "mode:      $([[ $APPLY -eq 1 ]] && echo APPLY || echo 'dry run (pass --apply to change anything)')"
say ""

# 1. What it needs. It installs no system package: that is yours to decide.
python3 -c 'import sys, ensurepip; sys.exit(sys.version_info < (3, 11))' 2>/dev/null \
  || stop "Python 3.11 or later with python3-venv is missing: apt install python3-venv"
command -v systemctl >/dev/null || stop "systemd is missing"
[[ $APPLY -eq 0 || $EUID -eq 0 ]] || stop "--apply needs root: sudo $0 $*"
[[ -e "$(dirname "$DAEMON_CONFIG")" ]] || stop "The daemon is not installed here ($DAEMON_CONFIG is missing). See docs/SERVER.md"
[[ -f "$CONFIG_DST" || -n "$URL" ]] || { [[ $EUID -ne 0 ]] && [[ -d "$(dirname "$CONFIG_DST")" ]]; } \
  || stop "Say under which address people will find it: $0 https://report.example.org"
DOMAIN="${URL#https://}"
[[ -z "$URL" || "$DOMAIN" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] \
  || stop "The address must be a name alone, without a port or a path: $URL"

# 2. A user that can do nothing but run this. It is not the daemon's: the web app cannot open the
#    daemon's files.
if id "$ACCOUNT" >/dev/null 2>&1; then
  say "user:      $ACCOUNT is there"
else
  say "user:      will create $ACCOUNT, without a login"
  do_it useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$ACCOUNT"
fi

# 3. The program. It belongs to root, so the service cannot change it.
say "program:   will install this version into $VENV"
if [[ ! -x "$VENV/bin/pip" ]]; then
  do_it mkdir -p "$HOME_DIR"
  do_it python3 -m venv "$VENV"
fi
do_it "$VENV/bin/pip" install --quiet --disable-pip-version-check "$REPO_ROOT"
do_it install -m 0644 "$REPO_ROOT/deploy/backup.py" "$HOME_DIR/backup.py"

# 4. The settings. Never replace them.
if [[ -f "$CONFIG_DST" ]]; then
  say "settings:  $CONFIG_DST already exists — leaving it untouched"
  if [[ $TUNNEL -eq 1 ]] && ! grep -Eq '^ *through *= *"[^"]' "$CONFIG_DST" 2>/dev/null; then
    say "           Add this under [server], so that the pages tell people: through = \"Cloudflare\""
  fi
elif [[ -n "$URL" ]]; then
  say "settings:  will write $CONFIG_DST, with the token from $DAEMON_CONFIG"
  if [[ $APPLY -eq 1 ]]; then
    TOKEN="$(python3 -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb")).get("auth", {}).get("token", ""))' "$DAEMON_CONFIG")"
    [[ "$TOKEN" != *[\"\\]* ]] || stop "The token in $DAEMON_CONFIG has a quotation mark or a backslash. Write $CONFIG_DST by hand"
    install -d -m 0750 -o root -g "$ACCOUNT" "$(dirname "$CONFIG_DST")"
    install -m 0640 -o root -g "$ACCOUNT" /dev/null "$CONFIG_DST"
    cat > "$CONFIG_DST" <<EOF
[server]
url = "$URL"$([[ $TUNNEL -eq 0 ]] || printf '\nthrough = "Cloudflare"   # it passes on every text, and the pages say so')

[daemon]
url = "http://127.0.0.1:8732"
token = "$TOKEN"

[store]
data_dir = "/var/lib/factualreport-web"

# The mail server that sends the sign-in codes. Fill this in: the service does not start without it.
# [auth.email]
# server = "smtp.example.org"
# from = "FactualReport <no-reply@$DOMAIN>"
# port = 587
# security = "starttls"   # or "tls" (port 465)
# user = ""
# password = ""
EOF
  fi
fi

# 5. nginx. The site needs its certificate first, or nginx would not start.
if [[ -z "$DOMAIN" && -r "$CONFIG_DST" ]]; then
  DOMAIN="$(python3 -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb")).get("server", {}).get("url", "").removeprefix("https://").strip("/"))' "$CONFIG_DST")"
fi
if [[ $TUNNEL -eq 0 && -r "$CONFIG_DST" ]] && grep -Eq '^ *through *= *"[^"]' "$CONFIG_DST"; then
  TUNNEL=1
fi
if [[ $TUNNEL -eq 1 ]]; then
  say "tunnel:    no nginx site needed. Point the tunnel to http://127.0.0.1:8080, see docs/SERVER.md"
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
    sed "s/@DOMAIN@/$DOMAIN/g" "$REPO_ROOT/deploy/nginx.conf" > "$SITE_DST"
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

# 6. The services. Ours stand apart from yours.
for unit in "${UNITS[@]}"; do
  if [[ -f "/etc/systemd/system/$unit" ]]; then
    say "service:   /etc/systemd/system/$unit already exists — leaving it untouched. It wins over"
    say "           the new one: compare it with $UNIT_DIR/$unit, then remove it"
  fi
  say "service:   will install $UNIT_DIR/$unit"
  do_it install -D -m 0644 "$REPO_ROOT/deploy/$unit" "$UNIT_DIR/$unit"
done
do_it systemctl daemon-reload

# 7. After an update, the running service needs the new program.
if systemctl is-active --quiet factualreport-web 2>/dev/null; then
  say "restart:   factualreport-web"
  do_it systemctl restart factualreport-web
fi

say ""
if [[ $APPLY -eq 1 ]]; then
  say "Installed: $("$VENV/bin/pip" --disable-pip-version-check list 2>/dev/null | grep factualreport-platform)"
  say "Is everything right? This also sends you a message:"
  say "  sudo -u $ACCOUNT $VENV/bin/frplatform --config $CONFIG_DST --check --mail-to you@example.org"
  say "The other steps are in docs/SERVER.md."
else
  say "Nothing was changed. Run it again with --apply to do this."
fi
