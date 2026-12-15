"""The last backup and restore drill, as recorded by ``scripts/backup.sh``.

The backup script runs on the host (cron), so the backend can't see its
output directory (root-owned, mode 700, outside every container). After a
run finishes, the script records it through the backend container instead::

    docker exec redwire-backend python -m utils.backup_marker backup full <name> <bytes>
    docker exec redwire-backend python -m utils.backup_marker verify ok|failed <name>

Each writes one ``auth_settings`` row (the app's key/value store, value
encrypted at rest like every row there) holding when the backend recorded
it, the backup's directory name (its UTC stamp, no path) and its size. Admin
→ About reads them for the system status. When the backend isn't running the
script logs that the marker wasn't recorded and the backup itself still
counts as done.

The marker is written after ``db.dump`` is taken, so a database restored
from a backup carries the previous run's marker, never its own.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from datetime import datetime
from typing import Optional

KEY_BACKUP = "system_status:last_backup"       # full backup (database + object store)
KEY_BACKUP_DB = "system_status:last_backup_db"  # --db-only (the pre-deploy snapshot)
KEY_VERIFY = "system_status:last_verify"        # --verify restore drill

_NAME = re.compile(r"^[0-9A-Za-z_.-]{1,64}$")


def _payload(name: str, **extra) -> str:
    if not _NAME.match(name or ""):
        raise ValueError("backup name must be 1-64 characters of [0-9A-Za-z_.-]")
    return json.dumps({"at": datetime.utcnow().isoformat(), "name": name, **extra})


async def record(db, key: str, value: str) -> None:
    """Store one marker and commit (the CLI's only write)."""
    from models.auth_settings import set_auth_setting
    await set_auth_setting(db, key, value)
    await db.commit()


async def read(db) -> dict[str, Optional[dict]]:
    """``{key: parsed marker or None}`` for the three markers."""
    from sqlalchemy import select
    from models.auth_settings import AuthSetting

    rows = (await db.execute(select(AuthSetting).where(
        AuthSetting.key.in_((KEY_BACKUP, KEY_BACKUP_DB, KEY_VERIFY))))).scalars().all()
    out: dict[str, Optional[dict]] = {KEY_BACKUP: None, KEY_BACKUP_DB: None, KEY_VERIFY: None}
    for r in rows:
        try:
            data = json.loads(r.value or "")
            at = datetime.fromisoformat(data["at"])
            out[r.key] = {**data, "at": at}
        except (ValueError, KeyError, TypeError):
            out[r.key] = None  # unreadable (wrong key, hand-edited): as if never recorded
    return out


def _parse(argv: list[str]) -> tuple[str, str]:
    """argv → (key, JSON value). Raises ValueError on bad input."""
    if len(argv) == 4 and argv[0] == "backup" and argv[1] in ("full", "db"):
        size = int(argv[3])
        if size < 0:
            raise ValueError("size must be >= 0")
        return (KEY_BACKUP if argv[1] == "full" else KEY_BACKUP_DB), _payload(argv[2], bytes=size)
    if len(argv) == 3 and argv[0] == "verify" and argv[1] in ("ok", "failed"):
        return KEY_VERIFY, _payload(argv[2], ok=argv[1] == "ok")
    raise ValueError("usage: backup_marker backup full|db <name> <bytes> | verify ok|failed <name>")


async def _main(argv: list[str]) -> int:
    try:
        key, value = _parse(argv)
    except ValueError as e:
        sys.stderr.write(f"backup_marker: {e}\n")
        return 2
    from database import AsyncSessionLocal, engine
    try:
        async with AsyncSessionLocal() as db:
            await record(db, key, value)
    finally:
        await engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main(sys.argv[1:])))
