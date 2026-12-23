#!/usr/bin/env bash
# HardForge on one Ubuntu 24.04 server: Docker image + Caddy (HTTPS) + nightly backup.
#
#   sudo deploy/server.sh install <domain>     first installation (asks for the OpenRouter key and a trial password)
#   sudo deploy/server.sh update               after "git pull": build, swap the container, roll back if it is not healthy
#   sudo deploy/server.sh backup               write /var/backups/hardforge/<date>.tgz (also runs every night, 14 kept)
#   sudo deploy/server.sh status
#
# Secrets go to /etc/hardforge.env (root only), never to the command line or the repository.
set -euo pipefail
PFX="${HF_PREFIX:-}"                             # tests install under a scratch directory
ENV_FILE="$PFX/etc/hardforge.env"
CADDYFILE="$PFX/etc/caddy/Caddyfile"
CRON="$PFX/etc/cron.d/hardforge"
BACKUPS="$PFX/var/backups/hardforge"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TRIES="${HF_HEALTH_TRIES:-45}"

say() { printf '\n== %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

run_image() {      # $1: image tag
  docker rm -f hardforge >/dev/null 2>&1 || true
  docker run -d --restart unless-stopped --name hardforge -p 127.0.0.1:8080:8080 \
    -v hf-data:/data --env-file "$ENV_FILE" "$1" >/dev/null
}

healthy() {
  for _ in $(seq "$TRIES"); do
    curl -fs http://127.0.0.1:8080/api/health >/dev/null 2>&1 && return 0
    sleep 2
  done
  return 1
}

build_and_swap() {
  docker image inspect hardforge:latest >/dev/null 2>&1 && docker tag hardforge:latest hardforge:previous
  say "Building the image (about 20 minutes the first time)"
  docker build -t hardforge:latest "$SRC"
  run_image hardforge:latest
  if healthy; then say "Service is up"; return; fi
  docker logs --tail 40 hardforge >&2 || true
  if docker image inspect hardforge:previous >/dev/null 2>&1; then
    docker tag hardforge:previous hardforge:latest
    run_image hardforge:latest
    healthy || die "the new version did not start, and the previous one does not answer either"
    die "the new version did not start; the previous one is running again"
  fi
  die "the service did not start (log above)"
}

install() {
  local domain="${1:-}" key pw hash
  [[ "$domain" =~ ^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] || die "usage: install <domain>, e.g. install app.example.com"
  say "Packages"
  command -v docker >/dev/null || { apt-get update -q; apt-get install -y -q docker.io; }
  command -v caddy >/dev/null || { apt-get update -q; apt-get install -y -q caddy; }
  mkdir -p "$(dirname "$ENV_FILE")" "$(dirname "$CADDYFILE")" "$(dirname "$CRON")"
  if [ ! -f "$ENV_FILE" ]; then
    read -rsp "OpenRouter API key (empty: no AI Architect): " key; echo
    ( umask 077; printf 'OPENROUTER_API_KEY=%s\nHF_ARCHITECT_DAILY=100\nHF_WORKERS=1\n' "$key" > "$ENV_FILE" )
  fi
  read -rsp "Trial password, asked before the site opens (empty: open to everyone): " pw; echo
  if [ -f "$CADDYFILE" ] && ! grep -q '^# HardForge' "$CADDYFILE"; then cp "$CADDYFILE" "$CADDYFILE.before-hardforge"; fi
  {
    echo "# HardForge (written by deploy/server.sh)"
    echo "$domain {"
    if [ -n "$pw" ]; then
      hash="$(printf '%s\n%s\n' "$pw" "$pw" | caddy hash-password 2>/dev/null | tail -1)"
      [[ "$hash" == '$2'* ]] || die "caddy could not hash the trial password"
      printf '    basicauth {\n        deneme %s\n    }\n' "$hash"
    fi
    echo "    reverse_proxy 127.0.0.1:8080"
    echo "}"
  } > "$CADDYFILE.new"
  caddy validate --adapter caddyfile --config "$CADDYFILE.new" >/dev/null 2>&1 || die "invalid $CADDYFILE.new"
  build_and_swap
  mv "$CADDYFILE.new" "$CADDYFILE"
  systemctl reload caddy || systemctl restart caddy
  echo "17 3 * * * root $SRC/deploy/server.sh backup >/dev/null" > "$CRON"
  say "Done: https://$domain"
  if [ -n "$pw" ]; then echo "Trial user name: deneme"; fi
}

backup() {
  local name; name="$(date +%Y-%m-%d_%H%M%S)"
  mkdir -p "$BACKUPS"; chmod 700 "$BACKUPS"
  # SQLite's own copy of each database (accounts, studio): archiving a live file could catch it in mid-write.
  # Archived as <name>.sqlite.copy; to restore, drop ".copy".
  docker exec -i hardforge python3 - <<'PY'
import glob
import sqlite3
for f in glob.glob("/data/*.sqlite"):
    a, b = sqlite3.connect(f), sqlite3.connect(f + ".copy")
    a.backup(b)
    b.close()
PY
  docker exec hardforge tar czf - -C /data --exclude='./*.sqlite' --exclude='./*.sqlite-*' . \
    > "$BACKUPS/$name.tgz.part"
  tar tzf "$BACKUPS/$name.tgz.part" >/dev/null
  mv "$BACKUPS/$name.tgz.part" "$BACKUPS/$name.tgz"
  find "$BACKUPS" -name '20*.tgz' -printf '%f\n' | sort -r | tail -n +15 | while read -r f; do rm -f "$BACKUPS/$f"; done
  echo "$BACKUPS/$name.tgz"
}

[ -n "$PFX" ] || [ "$(id -u)" = 0 ] || die "run with sudo"
case "${1:-}" in
  install) install "${2:-}" ;;
  update)  [ -f "$ENV_FILE" ] || die "not installed yet"; backup || die "backup failed, nothing changed"; build_and_swap ;;
  backup)  backup ;;
  status)  docker ps --filter name=hardforge; curl -fs http://127.0.0.1:8080/api/health || die "no answer"; echo ;;
  *)       sed -n '2,10p' "${BASH_SOURCE[0]}"; exit 2 ;;
esac
