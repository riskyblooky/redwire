"""System status for Admin → About: version, migration head, database size,
object-store usage, disk free, Redis, TLS certificate expiry and last
backup age, each with an ok / warn / fail state (utils/system_status.py).

Read-only. Gated on MANAGE_SITE_SETTINGS (read side: read-only admins pass
too), the permission that owns the instance's operational settings; never on
role names.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import require_global_perm_read
from database import get_db
from models.permission import Permission
from schemas.system_status import SystemStatus
from utils import system_status

router = APIRouter(prefix="/admin/system-status", tags=["system-status"])


@router.get("", response_model=SystemStatus,
            dependencies=[Depends(require_global_perm_read(Permission.MANAGE_SITE_SETTINGS))])
async def get_system_status(refresh: bool = False, db: AsyncSession = Depends(get_db)):
    """Health of the deployment's moving parts. The object-store count is
    cached for 10 minutes per worker; ``refresh=true`` recounts it."""
    return await system_status.collect(db, refresh=refresh)
