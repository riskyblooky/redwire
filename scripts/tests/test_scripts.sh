#!/usr/bin/env bash
# Behaviour tests for deploy_server.sh and backup.sh, run against a stub
# `docker` on PATH in a throwaway install directory (no Docker needed).
# Run: bash scripts/tests/test_scripts.sh   (CI: .github/workflows/scripts.yml)
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$(dirname "$HERE")"
PASS=0; FAIL=0
ok()   { PASS=$((PASS + 1)); echo "  ok   $*"; }
fail() { FAIL=$((FAIL + 1)); echo "  FAIL $*"; }
check() { local what="$1"; shift; if "$@"; then ok "$what"; else fail "$what"; fi; }

# A fresh install dir with a stub docker that logs every call to docker.log.
# FAKE_DB_RUNNING=0 → redwire-db reported stopped; FAKE_RESTORE_FAIL=1 →
# `pg_restore -l` rejects the dump.
new_install() {
    T="$(mktemp -d)"
    mkdir -p "$T/bin"
    cat > "$T/bin/docker" <<'STUB'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_ROOT/docker.log"
case "$*" in
    "inspect -f {{.State.Running}} redwire-db") [ "${FAKE_DB_RUNNING:-1}" = 1 ] && echo true ;;
    "inspect -f {{.State.Running}} redwire-backend") echo false ;;
    "inspect redwire-seaweedfs") exit 1 ;;
    *"pg_database_size"*) echo 1000 ;;
    *"pg_dump"*) printf 'PGDMP-fake' ;;
    *"pg_restore -l"*) cat >/dev/null; [ "${FAKE_RESTORE_FAIL:-0}" = 1 ] && exit 1 ;;
    *"pg_restore"*) cat >/dev/null ;;
    *"select version_num from alembic_version"*) echo a6d1f4b8c2e7 ;;
    "inspect -f {{.Image}} "*) echo "sha256:${*##* }" ;;
    "image inspect "*) exit 1 ;;
esac
exit 0
STUB
    chmod +x "$T/bin/docker"
    touch "$T/docker-compose.yml"
    printf 'VAULT_ENCRYPTION_KEY=vault-key-one\nTOTP_ENCRYPTION_KEY="totp-key-one"  \n' > "$T/.env"
    cp "$SCRIPTS/backup.sh" "$SCRIPTS/deploy_server.sh" "$T/"
    export FAKE_ROOT="$T"
}
run() { (cd "$T" && PATH="$T/bin:$PATH" "$@"); }

echo "syntax"
for s in deploy_server.sh backup.sh sync_templates.sh init-ssl.sh; do
    # sync_templates.sh isn't in the public repo.
    [ -f "$SCRIPTS/$s" ] || { [ "$s" = sync_templates.sh ] && continue; }
    check "bash -n $s" bash -n "$SCRIPTS/$s"
done

echo "deploy_server.sh: arguments"
new_install
check "--help exits 0 with usage" bash -c "cd '$T' && bash deploy_server.sh --help | grep -q -- --rollback"
run bash deploy_server.sh --bogus >/dev/null 2>&1; check "unknown argument exits 2" [ $? = 2 ]
rm "$T/.env"
out="$(run bash deploy_server.sh --rollback 2>&1)"; rc=$?
check "--rollback without .env refuses" [ "$rc" = 1 ]
check "  ...and says why" grep -q "No .env" <<< "$out"
touch "$T/.env"
out="$(run bash deploy_server.sh --rollback --yes 2>&1)"; rc=$?
check "--rollback without a rollback point refuses" [ "$rc" = 1 ]
check "  ...and says why" grep -q "No rollback point" <<< "$out"
check "  ...before touching docker" [ ! -s "$T/docker.log" ]

echo "deploy_server.sh: load_env"
new_install
cat > "$T/.env" <<'ENV'
# comment
export A=plain
B="double quoted # not a comment"
C='single'
D=value # trailing comment
bad line
E =spaced
ENV
out="$(cd "$T" && bash -c 'source ./deploy_server.sh; load_env .env; printf "%s|%s|%s|%s|%s" "$A" "$B" "$C" "$D" "$E"')"
check "parses quotes, export and comments" [ "$out" = "plain|double quoted # not a comment|single|value|spaced" ]

echo "deploy_server.sh: record_rollback_point"
new_install
mkdir -p "$T/backups/snap" && printf 'dump' > "$T/backups/snap/db.dump" && echo rev1 > "$T/backups/snap/alembic_version.txt"
run bash -c 'source ./deploy_server.sh; record_rollback_point backups/snap' >/dev/null
check "records the snapshot" [ -f "$T/backups/rollback/db.dump" ] && [ -f "$T/backups/rollback/taken_at" ]
check "tags the three running images :previous" [ "$(grep -c ':previous' "$T/docker.log")" = 3 ]
: > "$T/docker.log"; printf 'newer' > "$T/backups/snap/db.dump.new"
out="$(run bash -c 'source ./deploy_server.sh; record_rollback_point backups/snap' 2>&1)"
check "after an unfinished deploy keeps the old point" grep -q "keeping the existing rollback point" <<< "$out"
check "  ...and tags nothing" [ "$(grep -c ':previous' "$T/docker.log")" = 0 ]
touch "$T/backups/.last-deploy-ok"
run bash -c 'source ./deploy_server.sh; record_rollback_point backups/snap' >/dev/null
check "after a finished deploy records a new point" [ "$(grep -c ':previous' "$T/docker.log")" = 3 ]

echo "backup.sh"
new_install
run bash backup.sh --bogus >/dev/null 2>&1; check "unknown argument exits 2" [ $? = 2 ]
FAKE_DB_RUNNING=0 run bash backup.sh --db-only >/dev/null 2>&1; check "refuses when redwire-db is down" [ $? = 1 ]
run bash backup.sh --db-only >/dev/null 2>&1; rc=$?
D="$(ls -d "$T"/backups/2*Z-predeploy 2>/dev/null | head -1)"
check "--db-only succeeds" [ "$rc" = 0 ] && [ -n "$D" ]
check "  writes db.dump, revision and key fingerprints" [ -s "$D/db.dump" ] && grep -q a6d1f4b8c2e7 "$D/alembic_version.txt" && [ "$(wc -l < "$D/keys.sha256")" = 2 ]
check "  fingerprints never contain the keys" bash -c "! grep -q 'key-one' '$D/keys.sha256'"
check "  quoted .env values hash like unquoted ones" grep -q "^TOTP_ENCRYPTION_KEY $(printf totp-key-one | sha256sum | cut -d' ' -f1)$" "$D/keys.sha256"
check "  the backup is private (700)" [ "$(stat -c %a "$D")" = 700 ]
check "  leaves no .partial" bash -c "! ls -d '$T'/backups/*.partial 2>/dev/null | grep -q ."

FAKE_RESTORE_FAIL=1 run bash backup.sh --db-only >/dev/null 2>&1; rc=$?
check "a dump that doesn't read back fails (5)" [ "$rc" = 5 ]
check "  ...and removes its .partial" bash -c "! ls -d '$T'/backups/*.partial 2>/dev/null | grep -q ."

for i in 1 2 3 4 5; do mkdir -p "$T/backups/2020010${i}T000000Z-predeploy"; done
mkdir -p "$T/backups/20200101T000000Z"
BACKUP_KEEP=3 run bash backup.sh --db-only >/dev/null 2>&1
check "retention keeps the newest BACKUP_KEEP of the kind" [ "$(ls -d "$T"/backups/2*Z-predeploy | wc -l)" = 3 ]
check "  ...and leaves the other kind alone" [ -d "$T/backups/20200101T000000Z" ]

: > "$T/docker.log"
sed -i 's/vault-key-one/vault-key-two/' "$T/.env"
run bash backup.sh --restore-db "${D#$T/}/db.dump" >/dev/null 2>&1; rc=$?
check "--restore-db refuses a backup taken with other keys (4)" [ "$rc" = 4 ]
check "  ...without stopping anything" bash -c "! grep -q 'compose stop' '$T/docker.log'"
sed -i 's/vault-key-two/vault-key-one/' "$T/.env"
run bash backup.sh --restore-db "${D#$T/}/db.dump" >/dev/null 2>&1; rc=$?
check "--restore-db with matching keys restores" [ "$rc" = 0 ] && grep -q 'pg_restore' "$T/docker.log"
run bash backup.sh --restore-db nowhere.dump >/dev/null 2>&1; check "--restore-db with no dump exits 2" [ $? = 2 ]

echo
echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
