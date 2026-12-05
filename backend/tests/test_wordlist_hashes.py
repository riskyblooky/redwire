"""Wordlist bloom filter sizing and NTLM hashing / backfill."""

from __future__ import annotations
import uuid


def test_bloom_is_built_with_headroom_and_reports_overflow(monkeypatch):
    from utils import hash_utils as hu
    assert hu.bloom_capacity_for(0) >= 1_000_000
    assert hu.bloom_capacity_for(14_000_000) > 14_000_000

    svc = hu.BloomFilterService()
    monkeypatch.setattr(hu.BloomFilterService, "_shared_sync", staticmethod(lambda: None))
    svc.install(hu.BloomFilter(capacity=1000), 0)
    svc.add_many([f"pw{i}" for i in range(900)])
    assert not svc.over_capacity()
    svc.add_many([f"more{i}" for i in range(200)])
    assert svc.over_capacity()
    # Legacy shared metadata without a capacity field: derived from bits.
    bf = hu.BloomFilter(capacity=50_000)
    assert abs(hu._capacity_from_bits(bf.bit_count) - 50_000) < 50


def test_ntlm_is_computed_without_openssl_md4():
    from utils import hash_utils as hu
    assert hu.compute_ntlm("password") == "8846f7eaee8fb117ad06bdd830b7586c"
    assert hu._md4(b"").hex() == "31d6cfe0d16ae931b73c59d7e0c089c0"
    assert hu._md4(b"abc").hex() == "a448017aaf21d8525fc10ae87aa6729d"
    assert hu._md4(b"1234567890" * 8).hex() == "e33b4ddc9c38f2199c3e7b164fcc0536"


async def test_ntlm_backfill_fills_empty_rows(db_engine, monkeypatch):
    """Rows committed outside the test transaction (db_session's commits
    aren't visible to the backfill's own connection)."""
    import asyncio
    import asyncpg
    from routers import wordlist as wl
    from tests.conftest import _test_db_url

    url = _test_db_url()
    conn = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://", 1))
    meta_id = str(uuid.uuid4())
    try:
        await conn.execute("INSERT INTO wordlist_meta (id, filename, entry_count, status, created_at) VALUES ($1, 'legacy.txt', 2, 'READY', now())", meta_id)
        await conn.execute("INSERT INTO wordlist_entries (password, ntlm, md5, sha1, source) VALUES "
                           "('password', '', 'x', 'y', $1), ('Summer2024!', NULL, 'x', 'y', $1)", meta_id)
        monkeypatch.setenv("DATABASE_URL", url)
        filled = await asyncio.to_thread(wl.backfill_missing_ntlm_sync, 1)
        assert filled >= 2
        got = dict(await conn.fetch("SELECT password, ntlm FROM wordlist_entries WHERE source = $1", meta_id))
        assert got["password"] == "8846f7eaee8fb117ad06bdd830b7586c"
        assert len(got["Summer2024!"]) == 32
        assert await asyncio.to_thread(wl.backfill_missing_ntlm_sync) == 0  # nothing left: no-op
    finally:
        await conn.execute("DELETE FROM wordlist_entries WHERE source = $1", meta_id)
        await conn.execute("DELETE FROM wordlist_meta WHERE id = $1", meta_id)
        await conn.close()
