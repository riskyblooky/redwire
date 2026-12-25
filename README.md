<p align="center">
  <img src="docs/images/logo.png" alt="RedWire" width="520">
</p>

<p align="center">
  <b>Run your offensive security work in one place, on a server you control.</b><br>
  Engagements, findings, evidence, a credential vault, cleanup tracking and the report your client gets at the end.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-2.10.0-b91c1c?style=flat-square" alt="Version 2.10.0">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square" alt="Apache 2.0"></a>
  <img src="https://img.shields.io/badge/self--hosted-Docker%20Compose-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Self-hosted with Docker Compose">
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Next.js-000000?style=flat-square&logo=next.js&logoColor=white" alt="Next.js">
  <img src="https://img.shields.io/badge/PostgreSQL-316192?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL">
  <a href="https://github.com/sponsors/riskyblooky"><img src="https://img.shields.io/badge/sponsor-30363D?style=flat-square&logo=githubsponsors&logoColor=EA4AAA" alt="Sponsor on GitHub"></a>
</p>

# RedWire

## Why it's free

I like to tell people it's free because otherwise you wouldn't use it. The longer answer: it's my way of giving back to the community.

- **No paid tier.** Apache 2.0, self-hosted, your data stays on your server.
- **Why it exists.** A small team shouldn't have to choose between an expensive reporting platform and a shared spreadsheet.
- **How it's built.** One developer, with heavy help from Anthropic's Claude. The scoping, design decisions and review are mine. Model usage and the demo site are paid out of pocket.

**Who it's for:** red teams, pentest teams, and solo bug bounty hunters who just want to stay organised.

**Opinionated, but configurable.** A friend called RedWire an opinionated platform. True. The defaults come from experience with other tools, paid ones included, and from knowing what got in the way. Where teams really do differ, you change it: finding statuses, scoring models, asset and engagement types, custom fields, roles and permissions, report layouts and themes, classification markings, automations, plugins.

## Features at a glance

| Area | What you get |
|---|---|
| **Engagements** | Clients and sub-clients, team assignment, planning timeline and calendar, classification banners, engagement export / import |
| **Findings** | Scoring with CVSS 3.1, DREAD, OWASP Risk Rating and more built in, CVSS 4.0 and your own models as plugins; configurable statuses, templates with variables, version history and restore |
| **Review** | Peer review of findings with comments anchored to the text; findings linked across a client's earlier engagements (still open, re-found, partially fixed) |
| **Test cases and runbooks** | Test case tree linked to findings, reusable templates, runbooks you apply to an engagement, detection results for purple teaming |
| **ATT&CK and attack paths** | MITRE ATT&CK mapping and coverage, cause-and-effect chains between findings, test cases and vault items, attack graph and timeline |
| **Assets and imports** | Nmap, Nessus, Burp, Nuclei, httpx and NetExec imports with a preview and undo; "Seen Before" across engagements; configurable asset types |
| **Evidence** | Drag, drop or paste screenshots; captions, include-in-report flag, EXIF inspect and strip |
| **Vault and cleanup** | Captured credentials, keys and tokens encrypted at rest; everything you dropped on a target tracked until it is cleaned |
| **Reporting** | Block-based report builder with real-data previews, themes and layout templates. PDF, Word (from your own `.docx` template), interactive HTML, Markdown, plus a findings spreadsheet and JSON export |
| **Report control** | Classification and portion marking profiles, pre-flight check, Draft / Final versions, optional required review, a separate finalize permission, permanent finding numbers, SHA-256 of every issued file, retest results |
| **Collaboration** | Live co-editing with named cursors, discussion threads, @mentions, in-app and email notifications, activity feed with diffs |
| **Finding things** | Global search, Ctrl-K command palette, filters and saved views, pins, dashboards with widgets, stats and client analytics |
| **Access control** | Roles, groups with granular permissions, and per-engagement roles. TOTP 2FA, LDAP and SAML SSO, API tokens, sign-in history, an admin Security Center |
| **Automations** | Rules on finding and test case changes or on a schedule, with a dry run and run history |
| **Intel and infrastructure** | Threat intel queue with RSS feeds; servers and domains with usage history and expiry alerts |
| **AI and integrations** | Optional in-app AI assistant (any OpenAI-compatible endpoint, runs under your permissions), MCP server for LLM clients, REST API, plugin system |
| **Operations** | One-command deploy, upgrades with rollback, scheduled backups, offline (air-gapped) install, in-app help and changelog |

## Screenshots

<p align="center">
  <img src="docs/images/screenshots/dashboard.webp" alt="Dashboard: your active engagements, open findings, pending tests and cleanup, and recent activity" width="900">
</p>

<table>
  <tr>
    <td width="50%"><img src="docs/images/screenshots/engagement-overview.webp" alt="Engagement overview: critical findings, test progress, time remaining, scope and objectives"></td>
    <td width="50%"><img src="docs/images/screenshots/findings.webp" alt="Findings list with severity, configurable status, discussions and linked items"></td>
  </tr>
  <tr>
    <td align="center"><sub>Engagement overview</sub></td>
    <td align="center"><sub>Findings</sub></td>
  </tr>
</table>

<p align="center">
  <img src="docs/images/screenshots/report-builder.webp" alt="Report builder: the block list, a text block using report variables, and a live preview of the PDF page with the real numbers filled in" width="900"><br>
  <sub>Report builder: variables fill in from the engagement, with a live preview of the PDF</sub>
</p>

## Quick start

You need a Linux host with Docker and Docker Compose, plus Git, Python 3 and OpenSSL. 2 GB of free RAM is the minimum; 4 GB is recommended.

```bash
git clone https://github.com/riskyblooky/redwire.git
cd redwire
./scripts/deploy_server.sh
```

The script asks for a domain name and the admin account (leave the password blank for a random one), generates every secret, writes `.env`, builds and starts the stack, and runs the database migrations. At the end it offers a Let's Encrypt certificate. Skip that for internal installs: a self-signed certificate is already in place.

Then:

1. Open `https://<your-domain>` and sign in with the admin account from `credentials_DO_NOT_SHARE.txt`.
2. Move that file somewhere safe and delete it from the server.
3. **Back up `VAULT_ENCRYPTION_KEY` and `TOTP_ENCRYPTION_KEY` from `.env`, away from the database backups.** If they are lost, vault data and 2FA secrets cannot be recovered.

Only ports 80 and 443 are published. The database, cache, object store and MCP server stay inside the Docker network.

| Later | Command |
|---|---|
| Upgrade | `git pull && ./scripts/deploy_server.sh` |
| Roll back the last upgrade | `./scripts/deploy_server.sh --rollback` |
| Air-gapped install | `./deploy_server.sh --offline` (see the admin guide) |

Backups, restores, TLS options, running behind another proxy, LDAP / SAML / SMTP and troubleshooting are in the [admin guide](docs/ADMIN_GUIDE.md). Every setting is documented in [`.env.example`](.env.example).

**Hacking on it?** `cp .env.example .env`, set the secrets, then `docker compose -f docker-compose.dev.yml up -d` gives you hot reload on `http://localhost:3000`. Plain `docker compose` targets the production file. See [ONBOARDING.md](ONBOARDING.md).

## Try the demo

There is a live demo site. To get access, or to have me walk you through it, [start a demo request](https://github.com/riskyblooky/redwire/discussions/new?category=demo-requests) and say a little about your team and what you'd like to see. I'll get back to you there.

## Documentation

- **User guide:** in the app under Help, or [`backend/help/user.md`](backend/help/user.md)
- **Admin guide:** [`docs/ADMIN_GUIDE.md`](docs/ADMIN_GUIDE.md) for install, backups, upgrades, key rotation and integrations
- **Plugins:** [`backend/help/plugins.md`](backend/help/plugins.md)
- **API:** Swagger UI at `/docs` and ReDoc at `/redoc` on the backend (`http://localhost:8000/docs` in the dev stack)
- **MCP:** used by the in-app assistant; not exposed to outside clients by default. See *External MCP clients* in the admin guide
- **Codebase map:** [ONBOARDING.md](ONBOARDING.md)
- **Release notes:** [`backend/CHANGELOG.md`](backend/CHANGELOG.md)

## Security

RedWire holds sensitive data. Keep it on a network you trust, restrict the host firewall to 80 and 443, turn on 2FA, and keep it up to date. Uploads are type- and size-checked, but they are not virus-scanned.

Found a vulnerability? Please follow [SECURITY.md](SECURITY.md) for the coordinated disclosure process.

## Support the project

RedWire is free and stays free, whether or not anyone donates. If it saves you time and you'd like to say thanks:

<a href="https://github.com/sponsors/riskyblooky"><img src="https://img.shields.io/badge/Sponsor%20on%20GitHub-30363D?style=for-the-badge&logo=githubsponsors&logoColor=EA4AAA" alt="Sponsor on GitHub"></a>

## Contributing

Contributions are welcome. Fork, branch, and open a pull request that describes the change and any migration impact. Commits follow Conventional Commits (`feat:`, `fix:`, `security:`, `chore:`). Bug reports and feature ideas are just as useful: open an issue.

## License

[Apache License 2.0](LICENSE). See [NOTICE](NOTICE) and [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for attribution.
