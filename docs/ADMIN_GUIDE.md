# RedWire admin guide

Everything an operator needs to deploy, configure, back up, upgrade, and
keep RedWire running. For the environment-variable reference itself, see
[`.env.example`](../.env.example) at the repo root — every var is
documented inline there.

- [Architecture at a glance](#architecture-at-a-glance)
- [First-time install](#first-time-install)
- [TLS and certificates](#tls-and-certificates)
- [Running behind an existing reverse proxy](#running-behind-an-existing-reverse-proxy)
- [Backups](#backups)
- [Restoring from backup](#restoring-from-backup)
- [Upgrades](#upgrades)
- [Rotating credentials and keys](#rotating-credentials-and-keys)
- [Optional integrations](#optional-integrations)
- Admin console tabs: [Operators](#operators-user-management),
  [Security Center](#security-center), [Usage](#usage-analytics),
  [Policies](#policies), [Invite codes](#invite-codes),
  [Taxonomy](#taxonomy-configurable-types), [Auth & Sessions](#auth-sessions),
  [API tokens](#api-tokens), [Wordlists](#wordlists),
  [AI Assistant](#ai-assistant), [Skills](#skills),
  [Dashboard widgets](#dashboard-widgets), [Custom fields](#custom-fields),
  [Audit](#audit-deleted-engagement-logs), [About](#system-status-admin-about)
- [Plugins](#plugins)
- [Troubleshooting](#troubleshooting)

---

## Architecture at a glance

Seven services on one Compose network. Only nginx exposes ports to the
host in prod — everything else is internal to the Docker network.

```mermaid
flowchart TD
    browser["browser"] -->|"443 / HTTPS"| nginx["nginx (server_name = DOMAIN)"]
    certbot["certbot (cert renewals)"] -.-> nginx
    nginx -->|"static / HMR"| frontend["frontend: Next.js 15 :3000"]
    nginx -->|"/api/*"| backend["backend: FastAPI :8000"]
    backend --> postgres["postgres :5432"]
    backend --> redis["redis :6379"]
    backend --> seaweedfs["seaweedfs (S3) :8333"]
    backend --> mcp["mcp-server :3001"]
    backend --> plugins["plugins (in-service)"]
```

**Ports exposed to the host (prod, `docker-compose.yml`):**

| Host port | Service | Purpose |
|---|---|---|
| 80 | nginx | ACME HTTP-01 + 301 redirect to HTTPS |
| 443 | nginx | The one public port. TLS terminated here. |

Everything else (Postgres, Redis, SeaweedFS, MCP, backend, frontend) is
network-internal and unreachable from outside the host. This is by
design — do not add `ports:` mappings for those services in prod.

**Ports exposed in dev (`docker-compose.dev.yml`) for local hacking:**

| Host port | Service | Purpose |
|---|---|---|
| 5432 | postgres | Direct DB access (`psql`, DBeaver) |
| 6379 | redis | Direct Redis access |
| 8000 | backend | Bypass nginx during backend work |
| 8333 | seaweedfs | S3 API (`aws s3 --endpoint-url http://127.0.0.1:8333 ls s3://redwire-evidence`) |
| 3001 | mcp-server | MCP SSE endpoint |
| 8080 / 8443 | nginx (dev) | Test the full nginx flow locally |

---

## First-time install

Prerequisites: Docker + Docker Compose, `git`, Python 3, `openssl` (all
present on any modern Linux). ~2 GB RAM minimum; 4 GB recommended.

```bash
git clone <repository-url>
cd redwire
./scripts/deploy_server.sh
```

The script:

1. **Prompts** for `DOMAIN_NAME`, admin username, admin email, and admin
   password (blank → random hex).
2. **Generates** cryptographically-strong random values for every secret
   in `.env`:
   - `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `S3_SECRET_KEY`, `JWT_SECRET` — each 32 random bytes as hex.
   - `VAULT_ENCRYPTION_KEY`, `TOTP_ENCRYPTION_KEY` — real **Fernet** keys (44-char base64). Hex values will NOT work for these.
3. **Writes** `.env` and `credentials_DO_NOT_SHARE.txt` at mode `0600`.
4. **Builds and starts** every service via `docker-compose.yml`.
5. **Runs Alembic migrations** (via `backend/migrate.py` — advances every
   plugin branch too, not just core).
6. **Optionally bootstraps** a Let's Encrypt certificate via Certbot.
   Skip it for on-prem / internal-CA setups; the temporary self-signed
   cert continues to work.

When the script exits, the platform is reachable at `https://<your-domain>`
and the admin credentials are in `credentials_DO_NOT_SHARE.txt`. **Move
that file somewhere safe and delete the copy on the server.**

### Fresh install from a git clone vs. an offline zip

The deploy script auto-detects which flow to use:

- **`redwire_migration_package.zip` present** — extracts the zip (upgrade
  path from an older install or export from `scripts/export_system.ps1`).
- **No zip present** — uses the in-place source (git clone case). Skips
  the wipe-and-extract step so it doesn't delete the files you just
  cloned.

Offline installs (air-gapped hosts): generate `redwire_images.tar` on a
connected machine with `pwsh scripts/export_system.ps1 -IncludeImages`,
ship both the zip and tar to the target, run `./deploy_server.sh --offline`.

---

## TLS and certificates

Three supported topologies. Pick the one that matches your deploy.

### 1. Let's Encrypt (public internet, RedWire is the only proxy)

The default when you say yes to the Certbot prompt in `deploy_server.sh`.
The script generates a self-signed placeholder cert so nginx boots, then
uses the webroot challenge on port 80 to swap in a real cert.

Renewal is automatic — the `certbot` container runs `certbot renew`
every 12 hours. As long as ports 80 and 443 stay open in your firewall,
you don't have to think about it.

### 2. Bring your own cert (internal CA, wildcard, corporate PKI)

Skip the Certbot prompt. Drop your fullchain + private key into:

```
nginx/certbot/conf/live/${DOMAIN_NAME}/fullchain.pem
nginx/certbot/conf/live/${DOMAIN_NAME}/privkey.pem
```

Then `docker compose restart nginx`. Nothing
else changes; the nginx config already reads from that path.

### 3. Behind another reverse proxy (chained nginx / traefik / CDN)

If TLS is terminated **upstream** (in front of RedWire's nginx), then
RedWire's nginx doesn't need to do TLS at all. See the next section for
the full drill.

---

## Running behind an existing reverse proxy

Common in enterprise deploys — RedWire sits behind an outer load
balancer / WAF / corporate proxy that owns the public cert.

### Things that must be right

1. **The outer proxy must terminate TLS and forward plain HTTP** to
   RedWire's nginx. Modify RedWire's `nginx/conf.d/default.conf.template`
   so the `listen 443 ssl;` block becomes `listen 80;` (and drop the
   `ssl_certificate` / `ssl_certificate_key` lines), then point the outer
   proxy at RedWire's port 80 (or whatever port you map that to). If the
   outer proxy forwards plain HTTP to RedWire's HTTPS listener, you get
   `400 Bad Request — The plain HTTP request was sent to HTTPS port`.

2. **The outer proxy must forward these headers accurately**:

   ```
   proxy_set_header Host              $http_host;      # keep the port
   proxy_set_header X-Real-IP         $remote_addr;    # for rate limiting
   proxy_set_header X-Forwarded-For   $remote_addr;    # do NOT append — see below
   proxy_set_header X-Forwarded-Proto https;           # so cookies get Secure flag
   proxy_set_header Origin            $http_origin;    # preserve the port
   ```

   `$host` (without port) breaks CORS behind non-default ports.
   `proxy_add_x_forwarded_for` (which appends the client's own header)
   opens X-Forwarded-For spoofing that lets a caller escape the rate
   limiter (GHSA-xg53-8wgq-w9cw). Use `$remote_addr` alone.

3. **Set `CORS_ORIGINS`** to exactly what the browser sends in `Origin`.
   That's the URL bar's origin — scheme + host + port, no path. If the
   URL bar shows `https://redwire.example.com` (default 443), the port
   is omitted in `Origin` per the CORS spec.

4. **Set `NEXT_PUBLIC_API_URL=/api`** and rebuild the frontend. This
   avoids the class of "the API URL doesn't include the port the users
   are actually visiting" problems entirely — the client uses the
   current page's origin, which is always right.

### If you can't touch the outer proxy configs

Add EVERY origin the browser might send to `CORS_ORIGINS`, port-having
and port-less:

```
CORS_ORIGINS=https://redwire.example.com,https://redwire.example.com:8443
```

---

## Backups

Four things need backup. In priority order:

| # | What | Where | If lost |
|---|---|---|---|
| 1 | `VAULT_ENCRYPTION_KEY` + `TOTP_ENCRYPTION_KEY` | `.env` | Every vault credential, every automation rule's actions + every user's TOTP secret becomes unrecoverable. There is no admin override for lost-key decrypt. |
| 2 | Postgres data | `postgres_data` Docker volume | All engagements, findings, users, audit trail, settings |
| 3 | Object store (SeaweedFS) | `seaweedfs_data` Docker volume | Evidence files, generated reports, vault files, intel attachments, profile photos |
| 4 | `.env` (rest of it) | Install directory | Config only — you can regenerate on install, but you'll lose custom values |

`backup.sh` covers 2 and 3 (plus `backend/uploads`, which holds only files from before 2.0.0). **The keys (1) are
not in its backups by default**: store `.env` — or at least the two keys —
in your team's secret store, away from the database backups. A backup that
holds both the database and the keys hands every vault secret to whoever
gets a copy of it.

### Automated: `backup.sh`

`deploy_server.sh` installs `/etc/cron.d/redwire-backup` (rewritten on
every deploy) with two jobs, run from the install directory:

- **Daily 03:30 — backup.** Writes `backups/<timestamp>/` (owner-only
  permissions): `db.dump` (Postgres, custom format), `seaweedfs.tar.gz`,
  `uploads.tar.gz`, `alembic_version.txt` and `keys.sha256` (fingerprints
  of the two encryption keys — not the keys). The object store is stopped
  for the seconds its volume takes to archive (about 20 s per 300 MB), so
  its files and their index are copied together; uploads and downloads in
  that window fail and can be retried. A run writes into
  `<timestamp>.partial/` and renames it only once every part is written and
  reads back, so a failed run leaves nothing behind and never pushes a good
  backup out of retention. The newest 7 are kept.
- **Sunday 04:30 — restore drill** (`backup.sh --verify`). Restores the
  newest backup's database into a scratch database, checks its migration
  revision, decrypts a stored vault value and a 2FA secret with the keys in
  use now, tests the archives, compares the key fingerprints, and drops the
  scratch database. Failures are logged as `verify FAIL` lines.

Both log to `backups/backup.log`. Every deploy also writes a database-only
`backups/<timestamp>-predeploy/` snapshot before migrating (the newest 5
are kept) — that's the `--rollback` point.

Each finished backup and drill is also recorded for **Admin → About →
System status** (last backup age, last drill result): the script runs
`docker exec redwire-backend python -m utils.backup_marker …`, which stores
the time, the backup's directory name and its size in the database. Nothing
is recorded while the backend container is down (the log says so); the
backup itself is unaffected. A database restored from a backup shows the
run before it, since the marker is written after the dump.

```bash
./backup.sh                      # full backup now
./backup.sh --db-only            # database only
./backup.sh --verify             # restore drill on the newest full backup
./backup.sh --verify backups/<timestamp>
```

Settings, as environment variables or the same names in `.env` (`.env`
survives deploys and needs no cron edits):

| Setting | Default | |
|---|---|---|
| `BACKUP_REMOTE` | — | rsync target, e.g. `user@host:/srv/redwire-backups`. **Set this**: backups on the server's own disk don't survive losing the server. |
| `BACKUP_KEEP` | `7` | full backups kept |
| `BACKUP_DIR` | `./backups` | where backups go |
| `BACKUP_INCLUDE_ENV` | `0` | `1` also copies `.env` into each backup as `env`. Only if those backups are themselves kept as secrets. |

---

## Restoring from backup

You need the encryption keys the backup was taken with (from your secret
store), else vault items and 2FA secrets come back as unreadable
ciphertext. `--restore-db` compares them with the backup's `keys.sha256`
and refuses on a mismatch (`RESTORE_IGNORE_KEYS=1` overrides).

```bash
# 1. .env with the original VAULT_ENCRYPTION_KEY / TOTP_ENCRYPTION_KEY
#    (and JWT_SECRET, or everyone signs in again)
chmod 600 .env

# 2. The database: stops the app containers, recreates the database empty,
#    restores the dump into it.
./backup.sh --restore-db backups/<timestamp>/db.dump

# 3. Stored files, from the same backup as the dump (rows and files refer
#    to each other). The store is stopped while its data is replaced.
docker compose stop seaweedfs
docker run --rm --volumes-from redwire-seaweedfs -v "$PWD/backups/<timestamp>":/in alpine \
    sh -c 'rm -rf /data/* && tar xzf /in/seaweedfs.tar.gz -C /data'
tar xzf backups/<timestamp>/uploads.tar.gz -C backend/

# 4. Start everything (images of the backup's version or newer — newer
#    ones migrate the database forward on start)
docker compose up -d --wait
```

Don't `pg_restore --clean` over the live database instead: tables the dump
doesn't know survive it, and the backend then crash-loops re-running the
migrations that created them.

A backup from before 2.0.0 has `minio.tar.gz` instead of
`seaweedfs.tar.gz`. Restore it into the old `minio_data` volume (step 3
with `docker compose --profile migrate-storage create minio-legacy` and
`redwire-minio-legacy` / `minio.tar.gz` in place of the seaweedfs names),
then `rm backups/.storage-migrated-seaweedfs` and run `./deploy_server.sh`,
which copies it into SeaweedFS as described in
[Moving to SeaweedFS](#moving-to-seaweedfs-2-0-0).

Verify by logging in as the original admin and opening a vault item whose
plaintext you know — or run `./backup.sh --verify` on the backup first.

---

## Upgrades

The canonical upgrade path is a re-run of `deploy_server.sh` from a
newer git clone (or with a newer `redwire_migration_package.zip` in
place):

```bash
cd /path/to/redwire
git pull
./scripts/deploy_server.sh
```

The script:

- Preserves your existing `.env` (does NOT prompt again).
- Adds any newly-required secret keys if they're missing (currently
  `S3_SECRET_KEY` for the object store, and
  `VAULT_ENCRYPTION_KEY` / `TOTP_ENCRYPTION_KEY` — this is what makes
  upgrades from pre-1.2 installs safe; if it generates new keys it also
  runs `rotate_encryption_keys.py` to migrate existing data onto them).
- Rebuilds the images.
- Runs `python migrate.py upgrade heads` (all Alembic branches — core +
  every plugin).
- Restarts the stack and waits until the backend, frontend and MCP
  server report healthy (`docker compose up -d --wait`); nginx is
  recreated so changes to its config apply. If a service doesn't come
  up, the script prints its state and logs and stops.

Downtime during a normal upgrade is ~30–60 seconds while the containers
restart. Postgres data and the object store are volume-mounted so they
survive the container swap.

### Moving to SeaweedFS (2.0.0)

2.0.0 replaces MinIO, whose images are no longer published, with
SeaweedFS (Apache-2.0) as the object store. The first deploy of 2.0.0
on an install with MinIO data does the move once, before the new backend
starts:

1. Back up first: `./backup.sh` (the deploy's own snapshot covers only
   the database).
2. `./deploy_server.sh` adds `S3_ACCESS_KEY` / `S3_SECRET_KEY` to `.env`,
   removes the old `redwire-minio` container, serves the `minio_data`
   volume through a temporary `minio-legacy` container (from the
   `minio/minio` image already on the host), and runs
   `backend/migrate_storage.py`. That copies every object, plus the
   profile photos from `backend/uploads/profile_photos`, then lists both
   sides and stops the deploy unless every object is present with the
   same size. It prints the counts:
   ```
   MinIO:  2872 objects, 318.9 MB
   Photos: 8 files, 0.2 MB
   Copied 2880, already there 0.
   Store:  2880 objects, 319.1 MB; 2880/2880 source objects present with the same size (...)
   OK: every object and photo is in the store.
   ```
   The copy runs at about 15 MB/s. A stopped or failed run can be
   repeated (the deploy reruns it); files already copied are skipped.
3. Nothing is deleted. Once you've checked evidence downloads and avatars,
   remove the old data: `docker volume rm <project>_minio_data` (the
   deploy prints the name) and `backend/uploads/profile_photos`. The
   `MINIO_ROOT_*` lines in `.env` are then unused.

To repeat the copy by hand:

```bash
docker compose --profile migrate-storage up -d minio-legacy
docker compose run --rm --no-deps -e MINIO_ROOT_USER -e MINIO_ROOT_PASSWORD backend python migrate_storage.py
docker compose --profile migrate-storage rm -sf minio-legacy
```

(`--verify-only` compares without copying.) SeaweedFS stores files in
2 GB volume files, adding more as it fills; space from deleted files is
reclaimed in the background.

### Rolling back

Each deploy that starts from a healthy install records a rollback point
before it upgrades anything: the images that were running, tagged
`:previous`, and the pre-deploy database snapshot (`backups/rollback/`).
To go back to it:

```bash
./deploy_server.sh --rollback        # asks first; --yes skips the prompt
```

It dumps the current database to `backups/<stamp>-prerollback/` (so
nothing written since the deploy is lost for good), stops the app
containers, recreates the database from the snapshot, puts the
`:previous` images back on `:latest` and starts them, waiting until they
report healthy. The source tree on disk stays the new release; deploy a
package again to move forward. Stored files (SeaweedFS) and
`backend/uploads` are left as they are; a rollback to a release before
2.0.0 still reads its files from SeaweedFS.

Don't roll back by checking out an older tag and rebuilding: the older
backend runs its migrations at start, finds a database revision newer
than any it knows, and restarts in a loop. The images and the database
have to go back together, which is what `--rollback` does.

To restore any other dump (a daily backup, a pre-deploy snapshot):

```bash
./backup.sh --restore-db backups/<stamp>/db.dump
docker compose up -d --wait
```

Start it with images of the dump's version or newer; newer ones migrate
it forward. `--restore-db` recreates the database empty first. Restoring
with `pg_restore --clean` over the live database instead leaves the
newer release's tables in place, and the backend then crash-loops
re-running the migrations that created them.

---

## Rotating credentials and keys

### Admin password

Log in as the admin and change it from Settings → Profile. No compose
work needed. To do it from the DB shell (lost admin password scenario):

```bash
docker exec -it redwire-backend python -c "
from auth.password import get_password_hash
print(get_password_hash('newpassword'))
"
docker exec -it redwire-db psql -U redwire -d redwire -c \
    "UPDATE users SET hashed_password='<hash from above>' WHERE username='admin';"
```

### Postgres / Redis / object store passwords

These are stored in `.env` and read by both Compose (to init the
service) and the backend (to connect). Change one at a time:

```bash
# Example: rotate REDIS_PASSWORD
sed -i 's/^REDIS_PASSWORD=.*/REDIS_PASSWORD=<new-value>/' .env
docker compose up -d --force-recreate redis backend
```

Both services need to restart together — old backend + new Redis (or
vice versa) means the backend can't authenticate.

The object store takes its key from `.env` at every start, so rotating
`S3_SECRET_KEY` is the same: edit it, then
`docker compose up -d --force-recreate seaweedfs backend`.

### `JWT_SECRET`

Rotating this invalidates every active session — every user gets
logged out on the next request. Do it during a maintenance window.

```bash
sed -i "s/^JWT_SECRET=.*/JWT_SECRET=$(openssl rand -hex 32)/" .env
docker compose up -d backend    # recreate: `restart` keeps the old environment
```

### `VAULT_ENCRYPTION_KEY` / `TOTP_ENCRYPTION_KEY`

**Do not just change these.** The vault, spray results, auth settings
(LDAP/SMTP/SAML secrets), plugin settings, automation rule actions
(webhook URLs) and TOTP seeds are encrypted
under the current keys. Changing a key without re-encrypting the data
leaves that data unreadable, exactly like losing the key.

`rotate_encryption_keys.py` re-encrypts everything. It reads the
**current** keys from `OLD_VAULT_ENCRYPTION_KEY` / `OLD_TOTP_ENCRYPTION_KEY`
and the **new** keys from `VAULT_ENCRYPTION_KEY` / `TOTP_ENCRYPTION_KEY`, so
pass all four to a one-off container. Stop the backend first: while it runs
it keeps writing under the old key, and those rows would be unreadable
afterwards.

```bash
# 1. Back up first (database, object store and .env).
./backup.sh

# 2. Generate new keys and note the current ones.
python3 scripts/generate_encryption_keys.py
grep -E '^(VAULT|TOTP)_ENCRYPTION_KEY=' .env

# 3. Stop the backend, then preview the rotation.
docker compose stop backend
docker compose run --rm \
  -e OLD_VAULT_ENCRYPTION_KEY=<current vault key> \
  -e OLD_TOTP_ENCRYPTION_KEY=<current totp key> \
  -e VAULT_ENCRYPTION_KEY=<new vault key> \
  -e TOTP_ENCRYPTION_KEY=<new totp key> \
  backend python3 rotate_encryption_keys.py --dry-run

# 4. Run the same command without --dry-run.

# 5. Put the NEW keys in .env, then recreate the backend. `restart` would
#    keep the old environment.
docker compose up -d backend

# 6. Confirm everything opens under the new keys (read only).
docker compose exec backend python3 rotate_encryption_keys.py --verify
```

The preview reports how many values it would re-key. If it reports any
`UNDECRYPTABLE` values, the "current" key you passed is not the one the
data was written with. A real run refuses to write anything in that case,
so check the key and try again. Pass `--allow-undecryptable` only if you
know those values are already lost. The script is safe to re-run if it's
interrupted: values already under the new key are skipped.

Rotate both keys in one run, or pass the same value as old and new for the
key you're keeping.

`--verify` decrypts every encrypted value and vault file with the keys the
backend is running with and changes nothing. It prints `OK` and exits 0, or
lists what doesn't open and exits 1. It's also a quick check after restoring
a backup onto a server whose `.env` you've rebuilt.

---

## Hiding pages from groups

Every main-nav page except Dashboard, Engagements and Automations has a
view permission. Without it, the tab is hidden and the page refuses a
direct link:

| Page | Permission |
|---|---|
| Calendar | `calendar_view` |
| Planning | `planning_view` |
| Stats | `stats_view` |
| Remediation | `remediation_view` |
| Intelligence | `intel_view` |
| Infrastructure | `infra_view` |
| Templates | `template_view` |
| Tags | `tag_view` |
| Clients | `client_view` |

To hide a page from a group, remove its permission in **Admin →
Permissions**. A user sees the page if any of their groups grants it.
Admins and read-only admins always see every page.

Automations is open to everyone because personal rules need no
permission. Its **Org Rules** view needs `automation_view`.

A page permission controls whether the page is offered. It doesn't change
what data the page shows: Remediation still lists only engagements you
can see, Clients only clients you've been granted, and so on. Template
and tag pickers inside findings and engagements keep working without
`template_view` / `tag_view`.

---

## Optional integrations

RedWire supports three optional identity / notification providers.
**None are configured via env vars** — all three live in the
`auth_settings` DB table and are configured from the admin UI. This
keeps secrets out of `.env` and lets you rotate them without restarts.

### LDAP (Active Directory / OpenLDAP)

Admin → Auth & Sessions → LDAP / Active Directory:

- Enable the integration.
- Enter `server_url` — `ldap://` for plaintext or `ldap://` with
  StartTLS mode, or `ldaps://` for direct TLS from connect.
- Pick TLS mode: `LDAPS`, `StartTLS`, or `None` (not recommended —
  cleartext bind).
- Toggle "Verify certificate" off ONLY for self-signed servers where you
  can't ship a CA cert (marked "insecure" in the UI).
- Configure `bind_dn`, `bind_password`, `search_base`, and the attribute
  mapping (`username_attribute`, `email_attribute`, etc.).
- Test the connection before saving.

RedWire uses JIT (just-in-time) provisioning — LDAP users show up in
the users table on first successful login.

### SAML 2.0 SSO

Admin → Auth & Sessions → SAML 2.0 SSO:

- Provide the IdP metadata: `idp_entity_id`, `idp_sso_url`,
  `idp_slo_url`, `idp_x509_cert`.
- Set your SP entity ID (usually your domain).
- Enable "Require signed messages" if your IdP signs.

Also set `BACKEND_URL` and `FRONTEND_URL` in `.env` — they're used to
construct the AssertionConsumerService callback URL. Get those wrong
and SAML validation fails with cryptic errors.

### Email (password resets, notifications, automations)

Admin → Email → **SMTP** (administrators only):

- **Enable Email**, then the standard SMTP fields (host, port, username,
  password, from email and from name).
- **Use TLS** turns on STARTTLS (most servers offer it on port 587).
- Save, then use **Send Test Email** to check delivery before relying on it.
- While email is off (or has no host or from address), the login page hides
  **Forgot password?** and the Forgot Password page says reset by email isn't
  available, since no reset link could be sent.

Password and two-factor changes always send the account's owner a security
notice, whatever their notification settings are, as long as email is on.

#### Email templates

Admin → Email → **Templates** changes the branding and wording of these emails
(administrators only; read-only admins can look). The preview on the right
updates as you type, and **Send to me** sends it to your own address.

- **Detail in emails.** *Full* sends titles and messages. *Minimal* sends only
  the kind of event and a link, so no finding title, engagement or client name
  leaves RedWire by email. Engagements with classification markings (a marking
  profile, or a default or ceiling level) always use Minimal. In an automation
  email the rule's own words are still sent; variables that would add content,
  such as `{{resource_name}}`, are replaced.
- **Branding.** Product name, tagline, footer, accent colour (dark enough for
  white button text) and logo: a PNG or JPEG of at most 512 KB, shown on a dark
  background.
- **Text.** Each email has a few plain-text fields with a fixed list of
  variables such as `{{ product.name }}`. HTML is shown as typed. An unknown
  variable is refused, and the two account emails refuse web addresses.
- **Always included.** Links, expiry times and security wording are added by
  RedWire and can't be edited out. If saved text ever can't be used, the
  default is sent instead and the page says so.
- **Reset to default** goes back to the original text of one email.

An automation rule sets its own subject and message in **Automations**.

### Word report templates

Word reports are built from customer .docx templates (docxtpl / Jinja), managed under **Templates → Word Templates**. They follow the same permissions as report themes and report layout templates: anyone signed in can list and download them and read the variable reference (the report builder offers them); uploading, replacing, editing, making default and deleting need `manage_report_layout_templates`. A template linked to a client the reader can't see (the Clients rule: a client access grant, or `view_all_engagements`) shows no client; a manager can't link to such a client, and saving the template keeps the existing link. In an engagement's report builder (`report_generate` there) the engagement's own client is always shown. Generating a Word report uses the normal report permissions. With no template chosen and none marked default, the built-in starter (`backend/report_templates/docx/starter.docx`, rebuilt by `scripts/build_docx_starter_template.py`) is used.

Uploads are checked before they are stored: .docx only (macro-enabled files and anything carrying a VBA project are refused), a size limit, zip-bomb caps, and a test render with sample data. Templates render in a Jinja sandbox in a separate process with a time and memory limit. Every upload, replacement, edit and deletion is in the activity log.

Settings in `.env` (recreate the backend after changing them):

| Variable | Default | What it limits |
|---|---|---|
| `DOCX_TEMPLATE_MAX_BYTES` | `20971520` (20 MB) | Size of an uploaded template. |
| `DOCX_RENDER_TIMEOUT_S` | `120` | How long one Word report may render. |
| `DOCX_VALIDATE_TIMEOUT_S` | `30` | How long the test render at upload may take. |
| `DOCX_RENDER_MAX_MEMORY_MB` | `1536` | Address-space cap for the render process. |
| `DOCX_REPORT_MAX_EMBED_BYTES` | `52428800` (50 MB) | Evidence and pasted images embedded in one report; beyond it images are left out. |

Upgrading adds `docxtpl`, `python-docx` and `jinja2` to the backend image, so rebuild it (`docker compose build backend`) rather than only restarting.

### Signed HTML reports

Every generated report's SHA-256 is written to the engagement's activity log ("Generated html report … · SHA-256 …") and returned in the `X-Report-SHA256` header. A client can compare their copy against it with `sha256sum` or `Get-FileHash`. Each HTML report also carries a manifest. Its *About this file* page checks the report data against that manifest, which catches damage but does not prove where the file came from.

To prove origin, set a signing key in `.env` and recreate the backend:

```bash
python3 -c "import os,base64; print(base64.b64encode(os.urandom(32)).decode())"
# REPORT_SIGNING_KEY=<that value>
```

HTML reports are then signed (Ed25519) over every byte of the file. Give clients `scripts/verify_html_report.py` and the public key from `GET /api/reports/signing-key`:

```bash
python3 verify_html_report.py Report_Acme.html --key <public_key>
```

Keep the key with `VAULT_ENCRYPTION_KEY` and out of backups, because a leaked key lets anyone sign reports as you. To rotate it, set a new value. Reports signed earlier still verify against the old public key, so keep a note of it with its key id. If the value is malformed, the backend logs an error and generates reports unsigned.

### Accessible PDF reports

PDF reports are **tagged PDFs**: they carry a structure tree (headings, paragraphs, lists, tables with their header cells, figures with alternative text, links), the document language and title, so screen readers and reflow work. Every image has alternative text: an evidence item's description (else "Screenshot: *file name*"), a pasted image's alt text (else "Image: *file name*"), the logo, and a summary of each chart's numbers. When a theme hides evidence file names, the fallback is the figure number instead. A password-protected PDF keeps the accessibility and copy permissions, so assistive technology can still read it once opened.

Tagged PDF, validated against the PDF/UA-1 rules by an automated check: every change to RedWire renders sample reports (each marking profile, every block and image kind, a letter, a draft) and runs veraPDF on them, and the build fails on any rule failure. The PDF/UA claim itself follows a manual check, which a validator cannot do. Until that check has been done and recorded, RedWire does not describe its PDFs as PDF/UA.

**The manual check.** Once per release that changes the report templates, with the sample reports (`cd backend && python -m tests.ua_fixtures /tmp/ua`, inside the backend container) and one real report:

1. **PAC 2024** (PDF Accessibility Checker, Windows): open each file; the PDF/UA and WCAG results should show no errors. Note any warnings.
2. **Screen reader**: NVDA or JAWS with Adobe Acrobat Reader (Windows), or VoiceOver with Preview / Acrobat (macOS). For each file check:
   - **Reading order**: read from the top; text comes in the order it prints, the running header, footer and banner are not read as body text, and each finding reads as one piece (title, criticality, status, score, fields, evidence).
   - **Headings**: the headings list (NVDA *Insert+F7*, VoiceOver rotor) shows chapters, then findings and sub-headings under them, with no level skipped.
   - **Tables**: moving through a findings summary and a test case table, each cell is announced with its column header; in a test case's detail box, with its row label.
   - **Alternative text**: every figure announces something meaningful (the evidence description or file name, the chart summaries with their numbers, the logo); nothing is announced as "graphic" without a description.
   - **Links and bookmarks**: contents entries and finding references jump to the right place; the bookmarks panel lists the chapters and findings.
   - **Language and title**: the window shows the report title (not the file name), and the reader uses the English voice.
   - **Password**: a protected copy opens with the password and reads the same.
3. **Record it**: in `backend/CHANGELOG.md`, under the release's `### Technical`, a line with the date, the RedWire version, the tools and their versions (PAC, screen reader, reader application), the files checked and what was found and fixed. Keep PAC's report with the release. Only after that line exists may the documentation and the UI say "PDF/UA".

---

## External MCP clients

The MCP server (`mcp-server`, port 3001 inside the Docker network) is what
the in-app AI chat uses. **Production doesn't expose it**: it has no
published port and nginx has no route to it, so an external client such
as Claude Desktop can't reach it on a default install. Development doesn't
publish it either: a direct port would skip the authentication nginx does.

To allow external clients, add these to the HTTPS `server` block of
`nginx/conf.d/default.conf.template` and restart nginx. The SSE stream
tells the client to POST back to `/messages/`, so both paths are needed:

```nginx
location = /mcp/sse {
    set $mcp_url http://mcp-server:3001;
    rewrite ^/mcp/sse$ /sse break;
    proxy_pass $mcp_url;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header Authorization $http_authorization;
    proxy_buffering off;            # SSE
    proxy_read_timeout 1h;
}
location ^~ /messages/ {
    set $mcp_url http://mcp-server:3001;
    proxy_pass $mcp_url;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
}
```

Clients connect to `https://<your-domain>/mcp/sse` with
`Authorization: Bearer <token>` (a RedWire API token is best); the session
has exactly that token's permissions. Routing it publicly adds an
internet-facing endpoint, so only do this if you need it.

The tools call the REST API as that user, so they show exactly what the
web app would. Besides the engagement records (findings, assets, test
cases, notes, vault metadata, cleanup artifacts), templates and intel, an
MCP client can read infrastructure items and domains (never their vault
secrets), runbooks, evidence metadata, clients, discussion threads and comments, and
calendar events. These extra read tools aren't offered to the in-app chat.

## Infrastructure servers and domains

Domains live on the Infrastructure page next to servers and use the same
global permissions (`infra_view`, `infra_create`, `infra_edit`,
`infra_delete`). Assigning a server or domain to an engagement needs
`infra_edit` and access to that engagement; usage history only lists
engagements the viewer can see.

- **Expiry alerts.** A background job (one worker at a time) runs every
  `DOMAIN_EXPIRY_CHECK_INTERVAL` seconds (default 86400). It notifies every
  `infra_edit` holder 30, 14 and 3 days before a domain's or server's expiry
  date and when it lapses, once per threshold; changing the expiry date
  re-arms them. A lapsed domain or server is marked Expired unless auto-renew
  is on (decommissioned servers are skipped). Users can mute the "domain
  expiring" and "server expiring" events in their notification preferences.
- **Cost currency.** Server and domain costs are in one currency for the
  whole instance, USD unless changed under **Admin › Policies ›
  Infrastructure** (`manage_site_settings`). Changing it relabels stored
  amounts; it doesn't convert them.
- **Bulk actions** (`POST /infra/bulk`, `POST /infra/domains/bulk-add`) take
  up to 200 items and need the same permission as the single-item change:
  `infra_edit` for status, burn and ending assignments (plus view of each
  assignment's engagement, others are skipped), `infra_create` for bulk add.
  Each item is activity-logged as a single change would be.
- **DNS check.** Off by default. Turn it on under **Admin › Policies ›
  Infrastructure** (`manage_site_settings`). It then lets `infra_edit`
  holders look up a domain's A, AAAA and CNAME records on demand, from the
  backend through its configured resolvers. Each lookup times out after
  `INFRA_DNS_TIMEOUT` seconds (default 3). Nothing runs automatically and
  there are no WHOIS or categorisation lookups.
- **Automations** can trigger on *Infrastructure Assigned to Engagement*,
  *Domain Marked Burned*, *Domain Expiring / Expired*, *Server Marked Burned*
  and *Server Expiring / Expired*. All but the first have no engagement, so
  only global rules match them.

## Time-based automation triggers

*Engagement Ending Soon*, *Phase Overdue* and *Cleanup Pending at Reporting*
are evaluated by a background job (one worker at a time) every
`AUTOMATION_SCHEDULE_INTERVAL` seconds (default 3600, minimum 300). Each
rule fires once per engagement (and phase, for Phase Overdue); the job
records what it fired in `automation_schedule_fires`, and a changed end or
phase date, or an occurrence that clears and comes back, fires it again.
The fires go through the normal engine, so conditions, actions and the run
history apply. Every rule firing is kept in `automation_runs` (newest 200
per rule), with masked webhook URLs and no webhook headers or bodies.

---

## System status (Admin → About)

Below the version card, holders of `manage_site_settings` (and read-only
admins) see the deployment's health, each item ok / warn / fail, or unknown
when its probe couldn't run (`GET /admin/system-status`):

| Item | How it's checked | Warns / fails |
|---|---|---|
| Version | `backend/version.py`, build commit | — |
| Database migrations | `alembic_version` vs. the code's heads (core and plugins) | fails when they differ |
| PostgreSQL | database size | — |
| Object store | every bucket listed over the S3 API: objects and bytes, cached 10 minutes (**Re-check** recounts; past 200,000 objects per bucket the count is partial) | fails when unreachable |
| Disk space | free space where the backend sees the install directory (`backend/uploads` mount) and the Docker data disk | warn under 10 % free, fail under 5 % |
| Redis | ping and memory use | fails when unreachable; warns above 90 % of `maxmemory` if one is set |
| TLS certificate | the certificate nginx serves for `FRONTEND_URL`'s host, read from the backend over the compose network | warn under 30 days or self-signed, fail under 14 days; unknown if nginx can't be reached |
| Last backup | the marker `backup.sh` records (see Backups) | warn with none recorded or older than 7 days, or when the last restore drill failed; fail after 30 days |

Each probe has a timeout (5 s; 25 s for the object-store count) and its
blocking calls run in a worker thread, so a hung service shows as unknown
rather than stalling the page or the server. No paths, hostnames beyond the site's own, or credentials
are returned.

## Operators (user management)

**Admin → Operators** lists every account with its groups, role, sign-in
method (Local, LDAP or SAML), whether two-factor is on, online / away /
offline, and enabled or disabled. Click a column header to sort. **Filters**
narrow the list by role, status, online now, two-factor, sign-in method and
group; the search box matches username, name and email. The filters, sort
and page are in the address bar (`op_…` parameters), so a view can be
bookmarked or shared.

**Export CSV** downloads the accounts matching the current filters and search:
username, name, email, role, status, sign-in method, two-factor, groups,
online, created, last sign-in and last active. No password hashes, 2FA seeds,
recovery codes or tokens. Anyone who can see the list (`view_all_users`) can
export it.

**Bulk actions.** Tick rows (the header box ticks the page; ticks survive
paging and filtering) to add them to or remove them from a group, enable or
disable them, or sign them out everywhere. Each action needs the permission
of its single-account form: `manage_users` for groups and enable / disable,
`manage_security_center` for sign-out (API tokens are left alone, as for one
account). Disabling also ends the accounts' sessions. Some accounts are
skipped, and the result lists them with the reason:

- your own account, for disable, sign-out and group removal;
- the last active admin (disable);
- accounts outside your reach as a delegated user manager (a role above
  yours, or permissions you don't hold), and groups granting permissions you
  don't hold;
- accounts already in the requested state.

Every change is recorded per account in **Admin → Security → Admin audit**,
as a single change is.

## Security Center

**Admin → Security** is the one place to watch the instance itself:

| Tab | What it shows |
|---|---|
| Overview | 24-hour headline numbers and a "needs attention" list (failing posture checks, IPs with repeated sign-in failures, server errors) |
| Sign-ins | Every sign-in, failed sign-in (with the reason), failed 2FA code, sign-out, password and 2FA change, API-token change, calendar feed link created or revoked, rate-limit hit and SSO error — with the user, IP and browser. Top failing IPs and most-targeted usernames. |
| Web traffic | Every request that reached nginx — the web app as well as the API — from nginx's access log: status mix, top client IPs, probe paths (scanners looking for `/wp-login.php`, `/.env`, `/.git/config`…), scanner and tool user agents, 404s and 5xx, and a searchable request log. |
| Accounts & tokens | Privileged accounts, who lacks 2FA, dormant accounts, failed sign-ins per user, every API token with risk flags (never expires, read-write, unused). Sign a user out everywhere, disable an account, or revoke a token. |
| Posture | A configuration checklist with how to fix each item: signing and encryption keys, admin 2FA, default passwords, LDAP/SMTP TLS, SAML signing, CORS, Redis, TLS certificate expiry, open registration codes, plugin secrets, log ingestion. |
| Admin audit | Who changed what in admin configuration (groups, roles, registration codes, authentication / SMTP / SAML, plugins, AI settings and prompts, types, statuses, custom fields, page reminders, the template, Word template, theme and layout libraries and template imports, stats pages…), account changes, and sensitive actions such as vault secret reveals and exports with secrets. Retention settings. |

**Access.** Viewing needs the `view_security_center` permission (read-only
admins have it automatically); the actions and retention settings need
`manage_security_center`. Both are grantable to a group (Admin →
Permissions). Only an admin can sign out or disable another admin.

**Web traffic logging.** nginx writes a second, JSON copy of its access log to
the `nginx_logs` volume, which the backend reads every few seconds and then
truncates (at 50 MB). Query strings are never recorded. If the Web traffic tab
says the log isn't mounted, redeploy with the current `docker-compose.yml`.
Behind another reverse proxy, every request shows that proxy's address unless
nginx is configured to take the client IP from it (`set_real_ip_from` /
`real_ip_header`).

**Retention.** Raw web requests are kept 14 days by default; hourly traffic
totals and security events a year. Change it under Admin audit → Retention.
Old rows are pruned hourly.

**Setup checklist.** On a new instance, holders of `view_security_center` see
a **Finish setting up RedWire** card on the dashboard: change the default admin
password, admin 2FA, your own secrets and keys, the site URL (`FRONTEND_URL` /
`DOMAIN_NAME`), a trusted TLS certificate, SMTP, other users, a first client
and engagement, and scheduled backups. Each step links to where it's done and
is ticked from real data (the posture checks above and the instance's own
records). Backups run on the host: that step ticks itself once `backup.sh`
has recorded a full backup in the last 8 days (see Admin → About), or you can
mark it done yourself. The card goes
away when every step is done, or when you dismiss it (for you only); **Show
setup checklist on the dashboard** on the Posture tab brings it back.

## Usage analytics

**Admin → Usage** shows which features teams actually use, and which nobody
touches. It is **off by default**: switch it on in the tab's Settings.

**What is counted.** While it's on, each browser counts:
- page and tab views by page name (`page.engagement.vault`);
- clicks on buttons tagged with a feature name (`report.generate.pdf`, `vault.reveal`).

It sends the totals once a minute. Names come from a fixed list in the app's
code, never from what's on screen.

**What is never recorded:**
- who did it;
- what record, engagement or client it was on;
- any text, ids or URLs.

**People counts.** The table shows how many *different* people used each
feature in the last 7 or 30 days, out of everyone active, e.g. "3 of 18". That
tells a feature the whole team uses apart from one only a single person uses.
People are counted without being identified:
- the server adds a salted one-way hash of the user id to a Redis HyperLogLog,
  which can report how many but not who;
- the salt changes every 90 days;
- the HyperLogLogs expire after 35 days.

The database keeps only daily totals.

**The tab shows:**
- uses per feature, with a 12-week trend, the last day used and the people
  count;
- a **Never used** list for the chosen period;
- any counted names this version no longer lists.

**Access.**
- Viewing needs `view_usage_analytics` (read-only admins have it automatically).
- Switching it on or off, retention and **Delete all data** need
  `manage_site_settings`.
- Both permissions can be granted to a group.

**Retention.** Daily counts are kept 730 days by default; change it in the tab
(0 keeps everything).

## Policies

Admin → Policies holds the site-wide rules for how records behave. The
**Stats visibility scope** card needs `manage_stats_pages`; every other
card needs `manage_site_settings` (read-only admins see them all without
the save buttons).

- **Stats visibility scope** — *Global*: non-admins see platform-wide
  counts on the dashboard and stats pages, with identifying fields
  (engagement, client and user names, finding titles, activity details)
  stripped. *Scoped*: non-admins see only their assigned engagements, with
  full detail. Admins always see everything.
- **Finding statuses** — rename, recolour, reorder and add statuses. A
  status's key never changes, so renaming never touches findings,
  automation rules or dashboards. What a status does comes from its roles
  (initial, needs peer review, no self-attest, evidence locked, resolved,
  remediation target, excluded, notify reviewers…); the security roles must
  stay on at least one status. Deleting a status in use asks where to move
  its findings.
- **Detection results** — what operators record about whether the blue
  team caught a test case. Rename, recolour, reorder and add; each result
  counts as an outcome for the stats. The default ("not assessed") can be
  renamed but not deleted.
- **Template workflow** — rename and recolour the draft → submitted →
  published states shared by finding templates, test case templates and
  runbooks, and choose per library whether a reviewer must publish a
  submission.
- **Finding peer review** — require a minimum number of approvals from
  operators other than the author before a finding can enter a status with
  the *Needs peer review* role. The gate applies to everyone, team leads and
  admins included.
- **Report review** — require a final report to follow a reviewed draft:
  the engagement's latest issued version must be a draft with the minimum
  number of approvals (default 1) and no reviewer asking for changes before
  a final can be issued. Reviewers are the engagement's members with
  `report_generate` and `evidence_view`, never whoever generated or issued
  the draft, and they are notified when a draft is issued. The gate applies
  to everyone, team leads and admins included. Off, a final can be issued at
  any time and drafts can still be reviewed. Either way, issuing a final
  version needs the `report_finalize` engagement permission: team leads and
  admins hold it through their role, the default *Engagement Lead* role has
  it, and granting it to (or revoking it from) an engagement role changes
  who can finalise.
- **Finding history** — what counts as the same client when a finding is
  linked to one in an earlier engagement (*Seen before*, *Review previous
  findings*): **the whole client family** (a parent and its sub-clients
  share one history; the default) or **the same client only**. Changing it
  keeps existing links. Linking needs `finding_edit` on the newer engagement
  and `finding_view` on the earlier one, and an earlier engagement in another
  client of the family also needs access to that client (the Clients rule).
  Marking the earlier finding fixed from the review needs `finding_edit`
  (or `finding_edit_any` for someone else's finding) on its engagement.
  Nobody sees an earlier finding's title or engagement without access to it.
- **Finding scoring models** — which scoring models are available, the
  default for new findings, and optionally one model locked site-wide
  (engagements can narrow the set unless a model is locked).
- **Infrastructure** — allow on-demand DNS checks (A / AAAA / CNAME, run
  from the RedWire server only when someone clicks *Check now*; off by
  default) and the currency for server and domain costs (changing it
  doesn't convert stored amounts).
- **Page reminders** — a banner at the top of an engagement tab
  (Overview, Findings, ATT&CK, Assets, Test Cases, Team, Activity, Notes,
  Vault, Evidence, Cleanup, Reporting) or a main page (Engagements,
  Findings, Test Cases, Assets, Remediation, Templates, Infrastructure,
  Intelligence), shown to everyone who opens it. Per page: an on/off switch,
  an optional title, Markdown text (up to 2,000 characters, sanitised like
  the rest of the app) and a tone (*info* or *warning*), with a live
  preview. The switch saves at once; text changes save with **Save**, and
  **Default text** restores the shipped text. A reminder that is on but has
  no text isn't shown. Only the Cleanup tab's reminder ships on. Users can
  hide a reminder for the rest of their browser session; it comes back if
  its text changes. Changes appear for others within a few minutes (on
  their next page load after that) and are recorded in the activity log.

## Invite codes

Admin → Invite Codes (`manage_registration_codes`) manages the codes
people use on the Register page. **Generate Code** creates a random code
with an optional label and a maximum number of uses. Each code shows its
usage (used / max) and is *Active*, *Disabled* (switched off) or
*Exhausted* (all uses taken). Toggle a code on or off, see which users
registered with it, or delete it. With no usable code, nobody can
self-register; accounts can still be created under Operators, through LDAP
or SAML. The login page shows **Request credentials** (the link to Register)
only while at least one code is usable (active, not expired, uses left), and
the Register page says registration is closed otherwise.

## Taxonomy (configurable types)

Admin → Taxonomy (`manage_configurable_types`) edits the pick-lists used
across the app, one sub-tab each: client types, engagement types, asset
types, test case categories, finding categories, vault item types, cleanup
item types, intel types, infra types and runbook types. Each entry has a
name, colour and optional description. Entries marked **System** ship with
RedWire and can be edited but not deleted.

## Auth & Sessions

Admin → Auth & Sessions (administrators only) configures how people sign
in, in three cards:

- **LDAP / Active Directory** — server, bind account, search base and
  filter, attribute mapping, TLS mode and certificate checking, plus
  **Test Connection** and **Test Login…** (a real two-stage bind with the
  saved settings; passwords never appear in the trace). See
  [LDAP](#ldap-active-directory-openldap).
- **SAML 2.0 SSO** — IdP entity ID, SSO / SLO URLs and certificate, your SP
  entity ID, the ACS and metadata URLs to give your IdP, and **Download SP
  Metadata**. See [SAML 2.0 SSO](#saml-2-0-sso).
- **Login Banner** — an optional splash (title and message, e.g. a consent
  banner) shown before the login form, with a preview.

Local login always stays available; LDAP and SAML users are created on
first sign-in with the Operator role and the default group. SMTP lives on
the **Email** tab.

## API tokens

Admin → API Tokens (`api_token_manage`) lists every API token across all
users: name, prefix, read-only or read & write, active or revoked, created
and last used. Revoked tokens are hidden behind **Show revoked**.
**Service Token** creates a token for a chosen user (name, permission and
an optional expiry date); the token is shown once, so copy it before
closing. A delegated holder (not an admin) can only create one for an
account that holds nothing they don't, on any engagement as well as
globally. Your own tokens come from your profile, which asks for your
password, not from here. Revoke a token from its row. Tokens authenticate as their user with
that user's permissions (read-only tokens can't write), for scripts and
[external MCP clients](#external-mcp-clients).

## Wordlists

Admin → Wordlists (`wordlist_manage`) builds a weak-password lookup table.
Upload a plaintext wordlist (`.txt`, one password per line); each password
is hashed to NTLM, MD5 and SHA-1 in the background and indexed behind a
Bloom filter. Vault credentials can then be checked against it, and
unsalted hashes reverse-looked-up to their plaintext. The tab shows the
Bloom filter's state and the number of passwords indexed, and each
wordlist's entries and status (processing, ready, failed). Deleting one
removes its entries and rebuilds the filter. Large lists are expensive:
`rockyou.txt` (~14M passwords) takes about 30 minutes and ~5.4 GB of
database space.

## AI Assistant

Admin → AI Assistant (`manage_site_settings`) connects RedWire to any
OpenAI-compatible API (OpenAI, Ollama, LM Studio, vLLM…). Requests go
through the server, so the key never reaches the browser.

- **API Configuration** — base URL, API key, TLS verification, custom
  headers and query parameters, request timeout, streaming, and the default
  model (**Fetch Models** lists what the endpoint offers, or type one in).
- **AI Features** — switch on the editor assistant bar, the site-wide
  chatbot, the RedWire MCP tools (read access to engagements, findings,
  assets) and the MCP write tools. Leave write tools off unless everyone who
  writes finding, note or asset content is trusted: text in a record can
  steer the assistant into writing on behalf of whoever opens it.
- **Context budget & compaction** — the per-request token budget, how many
  recent turns are kept verbatim, and the percentage at which older turns
  are summarised.
- **Prompts** — the instructions behind **Draft with AI** and the editor
  assistant bar. The *General* group holds the shared rules (Draft with AI's
  output and facts rules, the assistant bar's rules, the human-readability
  rules, and the voice and assistant rules from the writing guide); the
  other groups hold one prompt per field: findings, test cases, finding and
  test case templates, report sections and report layout template sections
  (picked by the section title: executive summary, scope and methodology,
  conclusion, anything else), runbook templates, engagements and assets.
  Prompts are edited in the same rich-text editor as the rest of the app and
  saved as plain markdown, which is what the AI receives. Saving a custom
  prompt replaces the shipped default for that prompt;
  **Reset to default** removes it, and **Shipped default** shows the
  original text. Prompts can use the placeholders `{resource_type}`,
  `{field}`, `{section_title}`, `{section_note}`, `{engagement_type}` and
  `{word_count}`, filled in on the server; any other text in braces is sent
  as written. The record's own content (its fields, the current text,
  house-style examples) is always added after the prompt and marked as
  untrusted data, so it needs no placeholder. A prompt is at most 8,192
  characters. Changes are recorded in the activity log.

## Skills

Admin → Skills configures the skill categories and skills operators add to
their profiles (they drive growth-fit matching on the Planning page).
Adding, renaming and recolouring categories needs
`skill_manage_categories`; adding skills `skill_create`; deleting them
`skill_delete`. **Seed Default Skills** loads a starter set.

## Dashboard widgets

Admin → Widgets (`manage_dashboard_widgets`) defines the widgets users can
add to their dashboards. **System** widgets ship with RedWire and can't be
deleted. **Create Widget** sets a name, chart type (bar, pie, area, stat
card, gauge, list, heatmap, scatter, ratio, percentage, delta, overlay…),
size and category, then either a built-in data source or the query builder:
pick a table, metric, grouping and aggregation, an optional date range with
day / week / month buckets, a series split, and filters. Queries are
parameterised (no raw SQL), and the live preview shows the result as a
chart or table.

## Custom fields

Admin → Custom Fields (`manage_custom_fields`) adds fields to the forms and
detail views of engagements, findings, assets, test cases and clients. Each
field has a label, a type (text, text area, number, date, yes / no,
dropdown, multi-select, URL), options for dropdowns, help text and
placeholder, and switches for required, active, a column in the list view
(not for clients) and inclusion in generated reports (findings only).
Reorder fields with the arrows; untick *Active* to hide a field without
deleting it. Deleting a field removes it from the forms; values already
saved stay in the database but aren't shown.

## Plugins

RedWire ships two example plugins (`servicenow_cmdb`, `shodan_enricher`)
in `backend/plugins/`. Third-party or private plugins drop in the same
directory and are discovered on backend startup.

Each plugin can register:

- Backend routes (mounted under `/plugins/<slug>` with `Depends(get_current_user)`).
- Event handlers (subscribe to CRUD events + lifecycle hooks like
  `auth.login.success`, `report.generated`).
- Sidebar nav items (with an icon and per-permission RBAC gate).
- Dashboard widgets.
- Admin settings (encrypted at rest when `type: secret`).
- Alembic migrations on their own branch (`plugin:<slug>`).
- Frontend React pages under `frontend/`.
- Extension slots — plugin components rendered inside core pages via
  `<PluginSlot slot="...">`.

For the full plugin author reference, see
[`backend/plugins/README.md`](../backend/plugins/README.md).

**Operator workflow:**

- **Enable / disable a plugin at runtime:** Admin → Plugins → toggle.
  Routes go 503, event listeners silence, sidebar item disappears. No
  restart needed.
- **Configure plugin settings:** Admin → Plugins → click the plugin.
- **Restart required / health:** a banner on Admin → Plugins lists the
  plugins waiting for a backend restart and why: enabled after startup
  (it was disabled then), installed, upgraded or removed since startup, or
  a setting marked *Applies after restart* changed. It clears once the
  backend restarts with the new state. Each plugin card shows whether it
  loaded, failed (one-line error; the traceback is in the backend log),
  is disabled or pending, plus its migrations, mounted routes and event
  handlers (`GET /plugins/health`, `manage_plugins`).
- **Plugin pages** (`/plugins/<slug>`) open inside the app shell with the
  plugin's name as the header; a disabled, failed or not-yet-loaded
  plugin shows that state instead of a broken page.
- **Install a new plugin:** drop the plugin dir into `backend/plugins/<slug>/`,
  then rebuild. The production images bake the code in (nothing is
  bind-mounted), so a restart alone doesn't see the new directory:
  ```
  docker compose build backend frontend
  docker compose up -d backend frontend
  ```
  (The frontend rebuild is what picks up a plugin's React pages; skip it
  if the plugin has none.) In development (`docker-compose.dev.yml`) the
  backend is bind-mounted, so `docker compose -f docker-compose.dev.yml
  restart backend` is enough there.

  `scripts/deploy_server.sh` replaces everything in `backend/` (except
  `uploads/`, `evidence/` and `.env*`) with the deploy package, so a
  plugin added on the server by hand is removed by the next deploy. Put
  it in the package (`backend/plugins/` of the release you deploy).
- **Uninstall:** remove `backend/plugins/<slug>/` (and from the deploy
  package), then rebuild as above. Any data the plugin persisted stays
  until you drop its tables (they're on their own Alembic branch — see
  `backend/migrate.py` for the multi-head handling).

## Audit (deleted engagement logs)

Admin → Audit (`view_all_engagements`) keeps the activity history of
engagements after they're deleted: one row per deleted engagement with who
deleted it and when, expanding to its paged activity log (time, user,
action, resource, details). Engagements deleted before 1.6.2 show only their
deletion record. Admin configuration changes are audited separately, under
[Security Center](#security-center) → Admin audit.

---

## Troubleshooting

### 502 Bad Gateway from nginx

The service nginx tries to proxy to isn't responding. Usually:

- **Frontend or backend container down.** `docker compose ps` — anything
  in `Exited` state? `docker logs redwire-<service>` for why.
- **Container starting up.** Give it 30–60 seconds after
  `docker compose up`. The backend runs migrations before it accepts
  connections.
- **Nginx can't resolve the upstream hostname.** Rare, happens after a
  compose down/up when nginx cached a stale DNS. `docker compose restart nginx`.

### 400 Bad Request when going through an external proxy

Almost always "The plain HTTP request was sent to HTTPS port." Your
outer proxy is forwarding plain HTTP to RedWire's HTTPS listener. See
[Running behind an existing reverse proxy](#running-behind-an-existing-reverse-proxy).

### CORS error in the browser console

The `Origin` header the backend receives doesn't match anything in
`CORS_ORIGINS`. Steps:

1. Open DevTools → Network → click the failing request → Request Headers.
   Copy the `Origin` value **verbatim** (including scheme, host, and any
   port).
2. Compare to `CORS_ORIGINS` in `.env`.
3. If they differ:
   - Simple case — add the exact value to `CORS_ORIGINS`, then recreate the backend (`docker compose up -d backend`; `restart` keeps the old environment).
   - Complex case (behind chained proxies) — one of the intermediate
     proxies is rewriting `Origin`. See
     [Running behind an existing reverse proxy](#running-behind-an-existing-reverse-proxy).

Special gotcha: **the browser strips the port from `Origin` when it's
the default for the scheme** (443 for https, 80 for http). If your URL
bar shows `https://redwire.example.com` (no port), the port is 443, and
`Origin: https://redwire.example.com` is what the browser sends — not
`:443`.

### Frontend shows stale content after a deploy

`NEXT_PUBLIC_API_URL` is baked into the client bundle at BUILD time —
changing `.env` doesn't help until you rebuild:

```bash
docker compose build --no-cache frontend
docker compose up -d frontend
```

Also possible: browser cache. Hard refresh (Cmd/Ctrl+Shift+R) or clear
site data.

### Vault decrypt errors after restore or key change

Usually one of two things:

- Restored the DB but forgot to restore `.env` with the ORIGINAL
  `VAULT_ENCRYPTION_KEY`. There is no way to recover this — the DB
  ciphertext is encrypted under the missing key.
- Rotated `VAULT_ENCRYPTION_KEY` without running
  `rotate_encryption_keys.py` first. Restore the old key temporarily,
  run the rotation, then set the new key.

### "Rate limit exceeded" on login for internal testing

RedWire caps `/auth/login` at 5/minute per `X-Real-IP` (or per
`no-trusted-proxy` bucket when no proxy header is set). See
`backend/rate_limit.py`. For internal load testing, set distinct
`X-Real-IP` headers per test client — from outside a trusted-proxy CIDR
that header would be ignored, but the test setup can control it. See
`scripts/stress_test.py` (dev-only, gitignored) for the pattern.

### Certbot renewal failing

```bash
docker logs redwire-certbot --tail 50
```

Common causes:

- Port 80 blocked at the firewall — LE uses HTTP-01 challenge on 80.
- DNS points somewhere else — verify `dig $DOMAIN_NAME` returns the
  host running RedWire's nginx.
- Rate-limited by LE (5 duplicate certs per week). Wait a few days or
  request a staging cert.

### Backend log volume too high

Set `SQL_ECHO=false` in `.env` (or unset it) and restart the backend.
Dev compose sets it to `true` for local debugging — never carry that
setting to prod.

---

For further reading:

- [`.env.example`](../.env.example) — every env var with usage notes
- [`backend/plugins/README.md`](../backend/plugins/README.md) — plugin authoring reference
- [`README.md`](../README.md) — project overview, quick start, features
- [`SECURITY.md`](../SECURITY.md) — vulnerability reporting
