#!/bin/bash
set -e

# Deployment Script for RedWire Platform
#
# Usage:
#   ./deploy_server.sh                # online: docker compose build (pulls + builds)
#   ./deploy_server.sh --offline      # offline: docker load redwire_images.tar, no build
#   ./deploy_server.sh --rollback     # back to the images + database from before the
#                                     # last successful deploy's upgrade (--yes: no prompt)
#
# The whole script is one function, called on the last line. A zip deploy
# extracts a new copy of this file over the one running; bash has read the
# function in full by then, so the swap can't change what runs mid-deploy.

# Images deploys build or load (docker-compose.yml `image:`), and where the
# rollback point lives: their :previous tags plus a hard link to the matching
# pre-deploy database snapshot (kept out of the snapshot pruning).
APP_IMAGES="redwire-backend redwire-frontend redwire-mcp-server"
ROLLBACK_DIR="backups/rollback"
DEPLOY_OK_MARK="backups/.last-deploy-ok"
# Present from when this script generates an at-rest key for an existing
# install until the re-key (step 7b) succeeds, so a run that fails in
# between still re-keys on the next one (the key is in .env by then).
REKEY_MARK="backups/.needs-rekey"

# Export the variables in .env. Read as data, never sourced: docker
# compose's .env syntax isn't shell, and the old `export $(grep | xargs)`
# aborted the deploy on an inline comment or a value with spaces.
# Handles KEY=value, optional `export `, "double"/'single' quoted values
# (quotes removed) and ` # comment` after an unquoted value; skips blank,
# comment and malformed lines.
load_env() {
    local line key val
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"
        line="${line#"${line%%[![:space:]]*}"}"
        case "$line" in ''|'#'*) continue ;; esac
        line="${line#export }"
        case "$line" in *=*) ;; *) continue ;; esac
        key="${line%%=*}"; key="${key%"${key##*[![:space:]]}"}"
        val="${line#*=}"; val="${val#"${val%%[![:space:]]*}"}"
        [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
        if [[ "$val" =~ ^\"(.*)\"[[:space:]]*(#.*)?$ ]] || [[ "$val" =~ ^\'(.*)\'[[:space:]]*(#.*)?$ ]]; then
            val="${BASH_REMATCH[1]}"
        else
            val="${val%%[[:space:]]#*}"
            val="${val%"${val##*[![:space:]]}"}"
        fi
        export "$key=$val"
    done < "${1:-.env}"
}

backup_script() {
    if [ -f backup.sh ]; then echo backup.sh; elif [ -f scripts/backup.sh ]; then echo scripts/backup.sh; fi
}

# Start (or restart) the stack and wait until every service with a
# healthcheck is healthy; nginx is recreated so edits to its bind-mounted
# config and templates take effect (up -d alone leaves it running as is).
start_stack() {
    if ! docker compose up -d --wait --wait-timeout "${DEPLOY_WAIT_TIMEOUT:-600}" "$@"; then
        echo -e "${RED}Services did not become healthy:${NC}"
        docker compose ps
        docker compose logs --tail 40 backend
        echo -e "${RED}Fix the cause and rerun, or go back with: ./deploy_server.sh --rollback${NC}"
        exit 1
    fi
    docker compose up -d --no-deps --force-recreate nginx
}

# 2.0.0 moved object storage from MinIO to SeaweedFS. On an install that
# still has MinIO data, copy it (and the profile photos from backend/uploads)
# into the new store once, before the new backend starts serving, and stop
# if anything is missing afterwards. backend/migrate_storage.py compares
# object counts and sizes; nothing is deleted on either side, so the
# minio_data volume stays as the way back until you remove it by hand.
STORAGE_MARK="backups/.storage-migrated-seaweedfs"
migrate_storage_once() {
    [ -f "$STORAGE_MARK" ] && return 0
    local project vol
    project=$(docker compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')
    vol=$(docker volume ls -q --filter "label=com.docker.compose.project=$project" --filter "label=com.docker.compose.volume=minio_data")
    if [ -z "$vol" ]; then
        if [ -n "$(ls -A backend/uploads/profile_photos 2>/dev/null)" ]; then
            echo -e "\n${BLUE}[6a] Moving profile photos into the object store...${NC}"
            docker compose up -d --wait seaweedfs
            docker compose run --rm --no-deps backend python migrate_storage.py --no-minio || {
                echo -e "${RED}Profile photo copy incomplete (see above); rerun the deploy.${NC}"; exit 1; }
        fi
        mkdir -p backups && touch "$STORAGE_MARK"
        return 0
    fi
    echo -e "\n${BLUE}[6a] Copying MinIO objects into SeaweedFS (one-off)...${NC}"
    # The old minio container (pre-2.0.0 compose) must not run beside the
    # copy's own MinIO on the same volume.
    docker rm -f redwire-minio >/dev/null 2>&1 || true
    if ! docker image inspect minio/minio:latest >/dev/null 2>&1; then
        echo -e "${RED}minio/minio:latest isn't on this host and can no longer be pulled, so the old data can't be read here.${NC}"
        echo "  Load the image from another host (docker save/load) and rerun the deploy."
        exit 1
    fi
    docker compose up -d --wait seaweedfs
    docker compose --profile migrate-storage up -d --no-deps minio-legacy
    for _ in $(seq 1 30); do
        docker compose --profile migrate-storage exec -T minio-legacy curl -sf http://localhost:9000/minio/health/ready >/dev/null 2>&1 && break
        sleep 2
    done
    if docker compose run --rm --no-deps -e MINIO_ROOT_USER -e MINIO_ROOT_PASSWORD -e MINIO_BUCKET backend python migrate_storage.py; then
        docker compose --profile migrate-storage rm -sf minio-legacy
        mkdir -p backups && touch "$STORAGE_MARK"
        echo -e "${GREEN}Object storage moved to SeaweedFS. The old minio_data volume is kept; remove it once you're satisfied:${NC}"
        echo "  docker volume rm $vol"
    else
        docker compose --profile migrate-storage rm -sf minio-legacy
        echo -e "${RED}The copy is incomplete (see above). Nothing was deleted; rerun the deploy, or ./deploy_server.sh --rollback.${NC}"
        exit 1
    fi
}

rollback() {
    if [ ! -f "$ROLLBACK_DIR/db.dump" ]; then
        echo -e "${RED}No rollback point ($ROLLBACK_DIR/db.dump). One is recorded by each deploy that starts from a healthy install.${NC}"
        exit 1
    fi
    for img in $APP_IMAGES; do
        docker image inspect "$img:previous" >/dev/null 2>&1 || {
            echo -e "${RED}Missing image $img:previous — cannot roll back the images.${NC}"; exit 1; }
    done
    BK="$(backup_script)"
    [ -n "$BK" ] || { echo -e "${RED}backup.sh not found next to this script.${NC}"; exit 1; }
    echo -e "${BLUE}Rollback point: $(cat "$ROLLBACK_DIR/taken_at" 2>/dev/null || echo unknown), schema $(cat "$ROLLBACK_DIR/alembic_version.txt" 2>/dev/null || echo unknown)${NC}"
    echo -e "${RED}The database goes back to that snapshot: anything written since is removed from it${NC}"
    echo -e "${RED}(a dump of the current database is saved first).${NC}"
    if [ "$ASSUME_YES" -ne 1 ]; then
        read -p "Roll back? (y/N): " ok
        [[ "$ok" =~ ^[Yy]$ ]] || { echo "Aborted."; exit 1; }
    fi
    PG_U="$(grep -E '^POSTGRES_USER=' .env 2>/dev/null | cut -d= -f2-)"; PG_U="${PG_U:-redwire}"
    PG_D="$(grep -E '^POSTGRES_DB=' .env 2>/dev/null | cut -d= -f2-)"; PG_D="${PG_D:-redwire}"
    KEEP="backups/$(date -u +%Y%m%dT%H%M%SZ)-prerollback"
    mkdir -p "$KEEP" && chmod 700 "$KEEP"
    ( umask 077; docker exec redwire-db pg_dump -U "$PG_U" -d "$PG_D" -Fc > "$KEEP/db.dump" )
    echo "  Current database saved to $KEEP/db.dump"
    bash "$BK" --restore-db "$ROLLBACK_DIR/db.dump"
    for img in $APP_IMAGES; do
        docker tag "$img:previous" "$img:latest"
    done
    start_stack --no-build
    rm -f "$DEPLOY_OK_MARK"
    echo -e "${GREEN}Rolled back. The source tree on disk is still the new release; redeploy a${NC}"
    echo -e "${GREEN}package to move forward again.${NC}"
}

# Tag what is running now as :previous and keep its pre-deploy snapshot, but
# only when the last deploy finished (or no rollback point exists yet): after
# a failed deploy the running images and database are the broken ones.
record_rollback_point() {
    local snap="$1"
    if [ -f "$ROLLBACK_DIR/db.dump" ] && [ ! -f "$DEPLOY_OK_MARK" ]; then
        echo "  The last deploy didn't finish — keeping the existing rollback point."
        return
    fi
    for img in $APP_IMAGES; do
        local cname="${img/redwire-mcp-server/redwire-mcp}"
        local id
        id="$(docker inspect -f '{{.Image}}' "$cname" 2>/dev/null || true)"
        if [ -n "$id" ]; then docker tag "$id" "$img:previous"; fi
    done
    if [ -n "$snap" ] && [ -f "$snap/db.dump" ]; then
        mkdir -p "$ROLLBACK_DIR" && chmod 700 "$ROLLBACK_DIR"
        ln -f "$snap/db.dump" "$ROLLBACK_DIR/db.dump" 2>/dev/null || cp "$snap/db.dump" "$ROLLBACK_DIR/db.dump"
        cp -f "$snap/alembic_version.txt" "$ROLLBACK_DIR/" 2>/dev/null || true
        date -u +%Y-%m-%dT%H:%M:%SZ > "$ROLLBACK_DIR/taken_at"
        echo "  Rollback point recorded (images tagged :previous, snapshot $snap)."
    fi
}

main() {
# Parse flags
OFFLINE=0
ROLLBACK=0
ASSUME_YES=0
for arg in "$@"; do
    case "$arg" in
        --offline) OFFLINE=1 ;;
        --rollback) ROLLBACK=1 ;;
        --yes|-y) ASSUME_YES=1 ;;
        -h|--help)
            sed -n '4,11p' "$0"
            exit 0
            ;;
        *)
            echo "Unknown argument: $arg" >&2
            exit 2
            ;;
    esac
done

# Colors
GREEN='\033[0;32m'
BLUE='\033[0;34m'
RED='\033[0;31m'
NC='\033[0m' # No Color

echo -e "${BLUE}=== RedWire Platform Deployment ===${NC}"
if [ "$ROLLBACK" -eq 1 ]; then
    [ -f .env ] || { echo -e "${RED}No .env here — run from the install directory.${NC}"; exit 1; }
    rollback
    return 0
fi
if [ "$OFFLINE" -eq 1 ]; then
    echo -e "${BLUE}Mode: OFFLINE (loading images from redwire_images.tar, no build)${NC}"
fi

# 1. Prerequisites Check
echo -e "\n${BLUE}[1/8] Checking Prerequisites...${NC}"
if ! command -v docker &> /dev/null; then
    echo -e "${RED}Error: Docker is not installed and/or available in PATH.${NC}"
    echo "Please install Docker manually (e.g., curl -fsSL https://get.docker.com | sh) and try again."
    exit 1
fi
echo "Docker is installed."

# 2. Environment Setup
echo -e "\n${BLUE}[2/8] Configuring Environment...${NC}"

# Fernet keys must be 32 url-safe-base64 bytes — NOT hex. Generate with the
# stdlib so no extra Python package is required on the deploy host.
FERNET_GEN='import os,base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'
# Set when we generate an at-rest key on an EXISTING install, so existing data
# (still under the legacy JWT_SECRET-derived key) gets re-keyed after startup.
NEEDS_ROTATION=0

if [ -f .env ]; then
    echo ".env file already exists. Loading configuration..."
    load_env .env

    # The backend fails closed if either at-rest encryption key is missing
    # (GHSA-pg99). For an existing .env from before these keys existed, generate
    # them now AND flag a re-key: existing vault/TOTP data is still encrypted
    # under the legacy JWT-derived key, so generating without rotating would
    # silently corrupt it. The rotation step (post-startup) migrates the data.
    if [ -z "${VAULT_ENCRYPTION_KEY:-}" ]; then
        VAULT_ENCRYPTION_KEY=$(python3 -c "$FERNET_GEN")
        echo "VAULT_ENCRYPTION_KEY=${VAULT_ENCRYPTION_KEY}" >> .env
        export VAULT_ENCRYPTION_KEY
        echo -e "${BLUE}Generated a new VAULT_ENCRYPTION_KEY and added it to .env.${NC}"
        NEEDS_ROTATION=1
    fi
    if [ -z "${TOTP_ENCRYPTION_KEY:-}" ]; then
        TOTP_ENCRYPTION_KEY=$(python3 -c "$FERNET_GEN")
        echo "TOTP_ENCRYPTION_KEY=${TOTP_ENCRYPTION_KEY}" >> .env
        export TOTP_ENCRYPTION_KEY
        echo -e "${BLUE}Generated a new TOTP_ENCRYPTION_KEY and added it to .env.${NC}"
        NEEDS_ROTATION=1
    fi
    # 2.0.0 moved object storage from MinIO to SeaweedFS, which takes its
    # key from S3_ACCESS_KEY / S3_SECRET_KEY. The MinIO password stays in .env
    # for the one-off copy (migrate_storage_once below).
    if [ -z "${S3_SECRET_KEY:-}" ]; then
        S3_SECRET_KEY=$(openssl rand -hex 32)
        printf 'S3_ACCESS_KEY=redwire\nS3_SECRET_KEY=%s\n' "$S3_SECRET_KEY" >> .env
        export S3_ACCESS_KEY=redwire S3_SECRET_KEY
        echo -e "${BLUE}Generated S3_SECRET_KEY for the SeaweedFS object store and added it to .env.${NC}"
    fi
    if [ "$NEEDS_ROTATION" -eq 1 ]; then
        mkdir -p backups && touch "$REKEY_MARK"
    elif [ -f "$REKEY_MARK" ]; then
        echo -e "${BLUE}A previous deploy generated an encryption key but didn't finish re-keying; it runs this time.${NC}"
        NEEDS_ROTATION=1
    fi
    if [ "$NEEDS_ROTATION" -eq 1 ]; then
        echo -e "${RED}IMPORTANT: a new encryption key was generated. Back up Postgres + the object store${NC}"
        echo -e "${RED}and save the new key(s) from .env. Do NOT change JWT_SECRET until the${NC}"
        echo -e "${RED}re-key step below completes, or existing vault/TOTP data is lost.${NC}"
    fi
    # GHSA-f6pp-m653-9r8r #1: enforce owner-only perms whether we appended
    # new keys or not — an existing .env from a prior deploy could have been
    # written before this chmod landed.
    chmod 600 .env
else
    echo "This script will help you create a secure configuration."
    
    read -p "Enter Domain Name (e.g., app.example.com): " DOMAIN_NAME
    
    read -p "Admin email [admin@redwire.local]: " ADMIN_EMAIL
    ADMIN_EMAIL=${ADMIN_EMAIL:-admin@redwire.local}
    read -sp "Admin password (leave blank for random): " ADMIN_PASSWORD
    echo
    ADMIN_PASSWORD=${ADMIN_PASSWORD:-$(openssl rand -hex 16)}
    read -p "Admin username [admin]: " ADMIN_USERNAME
    ADMIN_USERNAME=${ADMIN_USERNAME:-admin}
    
    echo "Generating secure passwords..."
    POSTGRES_PASSWORD=$(openssl rand -hex 32)
    REDIS_PASSWORD=$(openssl rand -hex 32)
    S3_SECRET_KEY=$(openssl rand -hex 32)
    JWT_SECRET=$(openssl rand -hex 32)
    # FERNET_GEN defined above. Fresh install has no data, so no rotation needed.
    VAULT_ENCRYPTION_KEY=$(python3 -c "$FERNET_GEN")
    TOTP_ENCRYPTION_KEY=$(python3 -c "$FERNET_GEN")

    # Save formatted .env
    cat <<EOF > .env
DOMAIN_NAME=${DOMAIN_NAME}
POSTGRES_USER=redwire
POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
POSTGRES_DB=redwire
REDIS_PASSWORD=${REDIS_PASSWORD}
S3_ACCESS_KEY=redwire
S3_SECRET_KEY=${S3_SECRET_KEY}
JWT_SECRET=${JWT_SECRET}
NEXT_PUBLIC_API_URL=https://${DOMAIN_NAME}/api
CORS_ORIGINS=https://${DOMAIN_NAME}
ADMIN_EMAIL=${ADMIN_EMAIL}
ADMIN_PASSWORD=${ADMIN_PASSWORD}
ADMIN_USERNAME=${ADMIN_USERNAME}
VAULT_ENCRYPTION_KEY=${VAULT_ENCRYPTION_KEY}
TOTP_ENCRYPTION_KEY=${TOTP_ENCRYPTION_KEY}
EOF

    # Save credentials for the user
    cat <<EOF > credentials_DO_NOT_SHARE.txt
=== RedWire Platform Credentials ===
Domain: ${DOMAIN_NAME}
Date: $(date)

Admin Username:       ${ADMIN_USERNAME}
Admin Email:          ${ADMIN_EMAIL}
Admin Password:       ${ADMIN_PASSWORD}

Postgres DB Password: ${POSTGRES_PASSWORD}
Redis Password:       ${REDIS_PASSWORD}
Object store key:     ${S3_SECRET_KEY}
JWT Secret:           ${JWT_SECRET}
Vault Encryption Key: ${VAULT_ENCRYPTION_KEY}
TOTP Encryption Key:  ${TOTP_ENCRYPTION_KEY}

KEEP THIS FILE SAFE!
EOF

    # GHSA-f6pp-m653-9r8r #1: restrict both secret-bearing files to owner-only
    # BEFORE printing the "created successfully" banner so any operator
    # reading the output sees the perm state that shipped. Default umask
    # (022) would otherwise leave both world-readable.
    chmod 600 .env credentials_DO_NOT_SHARE.txt

    echo -e "${GREEN}.env file created successfully!${NC}"
    echo -e "${GREEN}Credentials saved to 'credentials_DO_NOT_SHARE.txt'.${NC}"
fi

# 2b. Pre-deploy database snapshot. Starting the new backend runs its
# migrations, so this is the last moment the old schema can be captured.
# Inline (not backup.sh) because the backup script on disk may be the old
# one, or absent, until the zip is extracted below. SKIP_BACKUP=1 skips it.
if [ "${SKIP_BACKUP:-0}" != "1" ] && docker inspect -f '{{.State.Running}}' redwire-db 2>/dev/null | grep -q true; then
    echo -e "\n${BLUE}[2b] Snapshotting the database before upgrading...${NC}"
    mkdir -p backups && chmod 700 backups
    PG_U="$(grep -E '^POSTGRES_USER=' .env 2>/dev/null | cut -d= -f2-)"; PG_U="${PG_U:-redwire}"
    PG_D="$(grep -E '^POSTGRES_DB=' .env 2>/dev/null | cut -d= -f2-)"; PG_D="${PG_D:-redwire}"
    DB_BYTES=$(docker exec redwire-db psql -U "$PG_U" -d "$PG_D" -Atc "select pg_database_size(current_database())")
    FREE_BYTES=$(( $(df -Pk backups | awk 'NR==2 {print $4}') * 1024 ))
    NEED_BYTES=$(( DB_BYTES * 3 / 2 + 1073741824 ))
    if [ "$FREE_BYTES" -lt "$NEED_BYTES" ]; then
        echo -e "${RED}Only $(( FREE_BYTES / 1048576 )) MB free, need ~$(( NEED_BYTES / 1048576 )) MB for the snapshot — aborting before touching anything.${NC}"
        echo "Free some space (old backups/ entries, docker image prune) or rerun with SKIP_BACKUP=1."
        exit 1
    fi
    SNAP="backups/$(date -u +%Y%m%dT%H%M%SZ)-predeploy"
    # Written as <snap>.partial and renamed once complete, so a failed dump
    # never counts toward the snapshots kept below (backup.sh does the same).
    mkdir -p "$SNAP.partial" && chmod 700 "$SNAP.partial"
    if ! ( umask 077; docker exec redwire-db pg_dump -U "$PG_U" -d "$PG_D" -Fc > "$SNAP.partial/db.dump" \
           && docker exec -i redwire-db pg_restore -l < "$SNAP.partial/db.dump" > /dev/null ); then
        rm -rf "$SNAP.partial"
        echo -e "${RED}pg_dump failed — aborting before touching anything.${NC}"
        exit 1
    fi
    docker exec redwire-db psql -U "$PG_U" -d "$PG_D" -Atc "select version_num from alembic_version" > "$SNAP.partial/alembic_version.txt" 2>/dev/null || true
    mv "$SNAP.partial" "$SNAP"
    echo -e "${GREEN}Database snapshot: $SNAP/db.dump ($(du -sh "$SNAP" | cut -f1))${NC}"
    echo "  Restore: ./$(backup_script) --restore-db $SNAP/db.dump   (or ./deploy_server.sh --rollback)"
    record_rollback_point "$SNAP"
    # Keep the newest BACKUP_KEEP pre-deploy snapshots (from .env, like
    # backup.sh; default 5). The rollback point is a hard link, so pruning
    # its snapshot dir doesn't remove it.
    SNAP_KEEP="$(grep -E '^BACKUP_KEEP=' .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -dc '0-9')"
    [ "${SNAP_KEEP:-0}" -ge 1 ] 2>/dev/null || SNAP_KEEP=5
    ls -1d backups/2*Z-predeploy 2>/dev/null | sort | head -n -"$SNAP_KEEP" | xargs -r rm -rf
fi
# From here until the end, a failure leaves the install mid-deploy.
rm -f "$DEPLOY_OK_MARK"

# 3 & 4. Source files.
#
# Two supported layouts:
#   (a) Zip-based migration/upgrade — a redwire_migration_package.zip is
#       present next to this script. Old source dirs get wiped so the
#       zip overlay can't leave deleted files behind, then the zip is
#       extracted. This is what the export_system.ps1 flow produces.
#   (b) Fresh install from a git clone — no zip present. Source is
#       already in place; skip the wipe (it would delete the tree the
#       user just cloned) and the extract (nothing to extract).
if [ -f redwire_migration_package.zip ]; then
    echo -e "\n${BLUE}[3/8] Cleaning stale source files...${NC}"
    # Refuse to wipe anything unless the zip actually carries a full tree.
    if ! python3 -c "
import sys, zipfile
names = {n.replace(chr(92), '/') for n in zipfile.ZipFile('redwire_migration_package.zip').namelist()}
sys.exit(0 if {'backend/main.py', 'backend/alembic/env.py', 'frontend/package.json'} <= names else 1)
"; then
        echo -e "${RED}redwire_migration_package.zip is missing backend/ or frontend/ sources — aborting before wiping anything.${NC}"
        exit 1
    fi
    for dir in frontend/src frontend/public; do
        if [ -d "$dir" ]; then
            echo "  Removing old $dir/"
            rm -rf "$dir"
        fi
    done
    # Backend code lives directly in backend/ (there is no backend/app), so
    # clear all of it except runtime data the zip never carries — otherwise
    # files deleted or renamed in a release linger and get baked into the
    # image (a removed plugin dir would still be discovered and mounted).
    if [ -d backend ]; then
        echo "  Removing old backend/ sources (keeping uploads/, evidence/, .env*)"
        for entry in backend/* backend/.[!.]*; do
            [ -e "$entry" ] || continue
            case "$(basename "$entry")" in
                uploads|evidence|.env|.env.*) continue ;;
            esac
            rm -rf "$entry"
        done
    fi
    for f in frontend/tailwind.config.ts frontend/tailwind.config.js; do
        if [ -f "$f" ]; then
            echo "  Removing stale $f"
            rm -f "$f"
        fi
    done
    echo -e "${GREEN}Source directories cleaned.${NC}"

    # Handle Windows-created zips that may contain backslash path separators.
    echo -e "\n${BLUE}[4/8] Re-extracting fresh source...${NC}"
    python3 -c "
import zipfile, os
z = zipfile.ZipFile('redwire_migration_package.zip')
for info in z.infolist():
    info.filename = info.filename.replace(chr(92), '/')
    if info.filename.startswith('.env'):
        continue
    z.extract(info, '.')
z.close()
"
    echo -e "${GREEN}Source files extracted.${NC}"

    # Compose-file rename cleanup (2026-07): the previous convention was
    # docker-compose.yml=dev + docker-compose.prod.yml=prod. New shape is
    # docker-compose.yml=prod + docker-compose.dev.yml=dev, so a host that
    # upgraded FROM the old zip has a stale docker-compose.prod.yml on
    # disk (the extract step above overwrites docker-compose.yml with the
    # new prod content but doesn't touch the legacy prod filename). Remove
    # it explicitly so `docker compose down` / `up` operators aren't
    # accidentally pointing at a stale file.
    if [ -f docker-compose.prod.yml ]; then
        echo "  Removing stale docker-compose.prod.yml (superseded by docker-compose.yml)"
        rm -f docker-compose.prod.yml
    fi
else
    echo -e "\n${BLUE}[3/8] No migration zip found — using in-place source (git clone install).${NC}"
    if [ ! -d backend ] || [ ! -d frontend ] || [ ! -f docker-compose.yml ]; then
        echo -e "${RED}Error: No redwire_migration_package.zip and no source tree in the current directory.${NC}"
        echo "Run this script from the root of a git clone of RedWire, or"
        echo "place redwire_migration_package.zip next to it."
        exit 1
    fi
    echo -e "${GREEN}Source tree present; nothing to extract.${NC}"
    echo -e "\n${BLUE}[4/8] Skipping extract step (no zip).${NC}"
fi

# 5. SSL Bootstrap
echo -e "\n${BLUE}[5/8] Preparing SSL Certificates...${NC}"
mkdir -p nginx/certbot/conf/live/${DOMAIN_NAME}
mkdir -p nginx/certbot/www
chmod -R 755 nginx/certbot/www

CERT_LIVE="nginx/certbot/conf/live/${DOMAIN_NAME}"
CERT_RENEWAL="nginx/certbot/conf/renewal/${DOMAIN_NAME}.conf"
# The self-signed placeholder is what on-prem / offline installs keep
# serving, so it lasts 825 days and is replaced when it's within a day of
# expiring. Only ours is replaced: a Let's Encrypt lineage (it has a
# renewal conf) or a cert someone installed (not self-issued) is left be.
needs_placeholder() {
    [ -f "$CERT_RENEWAL" ] && return 1
    [ -f "$CERT_LIVE/fullchain.pem" ] || return 0
    [ "$(openssl x509 -noout -subject -in "$CERT_LIVE/fullchain.pem" 2>/dev/null | sed 's/^subject=//')" = \
      "$(openssl x509 -noout -issuer -in "$CERT_LIVE/fullchain.pem" 2>/dev/null | sed 's/^issuer=//')" ] || return 1
    ! openssl x509 -checkend 86400 -noout -in "$CERT_LIVE/fullchain.pem" >/dev/null 2>&1
}
if needs_placeholder; then
    echo "Generating a self-signed certificate for Nginx (valid 825 days)..."
    openssl req -x509 -nodes -days 825 -newkey rsa:2048 \
        -keyout "$CERT_LIVE/privkey.pem" \
        -out "$CERT_LIVE/fullchain.pem" \
        -subj "/CN=${DOMAIN_NAME}"
fi

# 6. Start Services
echo -e "\n${BLUE}[6/8] Starting Services...${NC}"
# The backend runs as UID 10001 (non-root, backend/Dockerfile): give it the
# bind-mounted uploads dir, which older installs created as root.
mkdir -p backend/uploads
# u+rwX too: root ignored modes, so older installs can have directories
# without the execute bit (seen on prod: drw-r--r--), which a non-root
# backend can't enter — it crash-looped on uploads/wordlists at import.
chown -R 10001:10001 backend/uploads 2>/dev/null && chmod -R u+rwX backend/uploads \
    || echo "  (could not chown/chmod backend/uploads for UID 10001 - the backend will fail to start until it is)"
if [ "$OFFLINE" -eq 1 ]; then
    if [ ! -f redwire_images.tar ]; then
        echo -e "${RED}Error: --offline requires redwire_images.tar in the working directory.${NC}"
        echo "Generate one on a connected machine via:  ./export_system.ps1 -IncludeImages"
        exit 1
    fi
    echo "Loading Docker images from redwire_images.tar..."
    docker load -i redwire_images.tar
    migrate_storage_once
    echo "Bringing services up (no build) and waiting for them to be healthy..."
    start_stack --no-build
else
    echo "Building images (requires internet)..."
    # Bake build metadata into the image so /health can report exactly
    # what's live. GIT_COMMIT falls back to "unknown" when the deploy
    # tree isn't a git clone (zip-based install); BUILD_TIME is always
    # captured. Backend Dockerfile picks these up via ARG.
    GIT_COMMIT=$(git rev-parse --short=12 HEAD 2>/dev/null || echo "unknown")
    BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    export GIT_COMMIT BUILD_TIME
    docker compose build \
        --build-arg GIT_COMMIT="$GIT_COMMIT" \
        --build-arg BUILD_TIME="$BUILD_TIME"
    migrate_storage_once
    echo "Starting services and waiting for them to be healthy..."
    start_stack
fi

# 7. Database Migration (Safe)
echo -e "\n${BLUE}[7/8] Running Database Migrations...${NC}"
# The backend applies them itself before it starts (docker-compose.yml), so
# this only confirms the schema is at head now that it reports healthy.
docker compose run --rm backend python migrate.py upgrade heads
echo -e "${GREEN}Migrations applied successfully!${NC}"

# 7b. Re-key at-rest data onto freshly generated encryption key(s) (GHSA-pg99).
# Only runs when a key was generated for an existing install above. The script
# is idempotent: it reads legacy data via the JWT-derived key and re-encrypts it
# under the new dedicated key; rows already on the new key are skipped.
if [ "${NEEDS_ROTATION:-0}" -eq 1 ]; then
    echo -e "\n${BLUE}[7b] Re-keying existing vault/TOTP data onto the new encryption key(s)...${NC}"
    docker compose run --rm backend python3 rotate_encryption_keys.py
    rm -f "$REKEY_MARK"
    echo -e "${GREEN}Encryption key rotation complete.${NC}"
fi

# The new release is up, healthy and migrated: the next deploy may take
# its rollback point from here.
mkdir -p backups && touch "$DEPLOY_OK_MARK"

# 7c. Daily backups (backup.sh --install-cron), once per host.
BK="$(backup_script)"
if [ -n "$BK" ] && [ "$(id -u)" -eq 0 ] && [ -d /etc/cron.d ]; then
    # Rewritten on every deploy so existing hosts pick up schedule changes
    # (1.9.4 added the weekly restore drill).
    echo -e "\n${BLUE}[7c] Installing the backup jobs...${NC}"
    bash "$BK" --install-cron
    echo "  Backups land in $(pwd)/backups — copy them off this server (BACKUP_REMOTE in backup.sh)."
fi

# Legacy Import Check (Skipped by default for safety as requested)
if [ -f redwire_backup.sql ]; then
    echo -e "\n${BLUE}[NOTICE] redwire_backup.sql found but SKIPPING auto-import.${NC}"
    echo "To import and OVERWRITE data, run: cat redwire_backup.sql | docker exec -i redwire-db psql -U redwire -d redwire"
fi

# 8. SSL Certification (Certbot)
echo -e "\n${BLUE}[8/8] SSL Certificate Configuration${NC}"
if [ "$OFFLINE" -eq 1 ]; then
    echo "  Offline mode - Let's Encrypt requires internet, so the temporary self-signed"
    echo "  certificate will be retained. Browsers will show a warning until you replace"
    echo "  it with an internal CA-signed cert at nginx/certbot/conf/live/${DOMAIN_NAME}/."
    SETUP_CERTBOT=n
else
    echo ""
    echo "  Your platform is currently running with a temporary self-signed certificate."
    echo "  If this server is publicly accessible with DNS pointing to it, you can request"
    echo "  a free Let's Encrypt certificate now."
    echo ""
    echo "  For on-prem / internal deployments, skip this step - the self-signed cert will"
    echo "  keep HTTPS working (browsers will show a warning, which you can accept)."
    echo ""
    read -p "Request a Let's Encrypt certificate? (y/N): " SETUP_CERTBOT
    SETUP_CERTBOT=${SETUP_CERTBOT:-n}
fi

if [[ "$SETUP_CERTBOT" =~ ^[Yy]$ ]]; then
    read -p "Email for Let's Encrypt notifications [admin@${DOMAIN_NAME}]: " CERTBOT_EMAIL
    CERTBOT_EMAIL=${CERTBOT_EMAIL:-admin@${DOMAIN_NAME}}

    echo "Requesting certificate for $DOMAIN_NAME..."

    # Register account (if needed)
    docker compose run --rm --entrypoint certbot certbot register \
        --email "$CERTBOT_EMAIL" --agree-tos --no-eff-email --non-interactive || true

    # Certbot refuses to create a lineage over an existing live/<domain>
    # ("live directory exists"), which is where the placeholder sits on a
    # first request. Move it aside (nginx keeps serving the copy it loaded)
    # and put it back if the request fails.
    PLACEHOLDER_ASIDE=""
    if [ ! -f "$CERT_RENEWAL" ] && [ -d "$CERT_LIVE" ]; then
        PLACEHOLDER_ASIDE="${CERT_LIVE}.self-signed"
        rm -rf "$PLACEHOLDER_ASIDE"
        mv "$CERT_LIVE" "$PLACEHOLDER_ASIDE"
    fi

    # Request cert (using webroot)
    if ! docker compose run --rm --entrypoint certbot certbot certonly \
        --webroot --webroot-path /var/www/certbot -d "$DOMAIN_NAME" --non-interactive --force-renewal; then
        if [ -n "$PLACEHOLDER_ASIDE" ]; then
            rm -rf "$CERT_LIVE"
            mv "$PLACEHOLDER_ASIDE" "$CERT_LIVE"
        fi
        echo -e "${RED}Certificate request failed; still serving the self-signed certificate.${NC}"
        echo "Check that DNS for $DOMAIN_NAME points here and port 80 is reachable, then rerun."
        exit 1
    fi
    if [ -n "$PLACEHOLDER_ASIDE" ]; then rm -rf "$PLACEHOLDER_ASIDE"; fi

    echo "Reloading Nginx with new certificate..."
    docker compose restart nginx
    echo -e "${GREEN}Let's Encrypt certificate installed!${NC}"
else
    echo -e "${BLUE}Skipping Certbot - using self-signed certificate.${NC}"
    echo "You can request a certificate later by running:"
    echo "  docker compose run --rm --entrypoint certbot certbot certonly \\"
    echo "    --webroot --webroot-path /var/www/certbot -d $DOMAIN_NAME --non-interactive"
    echo "  docker compose restart nginx"
fi

echo -e "\n${GREEN}=== Deployment Complete! ===${NC}"
echo -e "Access your platform at: https://${DOMAIN_NAME}"
echo "If this release misbehaves: ./deploy_server.sh --rollback"
}

# Sourced (scripts/tests/test_scripts.sh) the functions load without
# running. One compound command, so bash has parsed the exit too before
# main runs (see the note at the top).
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; exit $?; fi
