"""Port ids a finding or test case records against one of its assets."""
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def own_port_ids(db: AsyncSession, asset_id: str, port_ids) -> Optional[list]:
    """``port_ids`` kept to the ports of ``asset_id``, in order, without
    duplicates; None when none are left (= the whole asset). A port id is a
    reference to another record: one from another asset, or another
    engagement, must not be stored, or reading the link back would show
    that port's details."""
    if not port_ids:
        return None
    from models.asset_port import AssetPort
    wanted = list(dict.fromkeys(str(p) for p in port_ids))
    owned = set((await db.execute(
        select(AssetPort.id).where(AssetPort.asset_id == asset_id, AssetPort.id.in_(wanted))
    )).scalars().all())
    kept = [p for p in wanted if p in owned]
    return kept or None
