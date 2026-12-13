"""Tests for PostgreSQL-backed distributed sliding-window rate limiting."""

from __future__ import annotations

import asyncio
import re
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import asyncpg
import pytest

from app.core.exceptions import RateLimitExceededError, ServiceUnavailableError
from app.db import pool as db_pool_module
from app.services.client_review_service import PublicReviewRateLimiter
from app.services.document_service import UploadRateLimiter
from app.services.rate_limiter import SlidingWindowRateLimiter

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"
RATE_LIMIT_MIGRATION = MIGRATIONS_DIR / "20261213090000_distributed_rate_limiting.sql"


def _find_local_postgres_bin() -> Path | None:
    pg_ctl = shutil.which("pg_ctl")
    if pg_ctl:
        return Path(pg_ctl).resolve().parent
    for base in (Path("C:/Program Files/PostgreSQL"), Path("C:/Program Files (x86)/PostgreSQL")):
        if base.is_dir():
            for candidate in sorted(base.glob("*/bin"), reverse=True):
                if (candidate / "pg_ctl.exe").is_file() and (candidate / "initdb.exe").is_file():
                    return candidate
    return None


def _alloc_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def ephemeral_rate_limit_pg_port() -> Iterator[int]:
    """Spin up an isolated local PostgreSQL cluster with all migrations applied."""
    pg_bin = _find_local_postgres_bin()
    if pg_bin is None:
        pytest.fail("Local PostgreSQL binaries not available for integration test.")

    initdb_bin = str(pg_bin / ("initdb.exe" if (pg_bin / "initdb.exe").is_file() else "initdb"))
    pg_ctl_bin = str(pg_bin / ("pg_ctl.exe" if (pg_bin / "pg_ctl.exe").is_file() else "pg_ctl"))

    with tempfile.TemporaryDirectory(prefix="briefready_ratelimit_pg_") as temp_dir_str:
        temp_dir = Path(temp_dir_str)
        data_dir = temp_dir / "data"
        port = _alloc_port()

        subprocess.run(
            [
                initdb_bin,
                "-D",
                str(data_dir),
                "-U",
                "postgres",
                "-A",
                "trust",
                "--encoding=UTF8",
                "--no-locale",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                pg_ctl_bin,
                "-D",
                str(data_dir),
                "-l",
                str(temp_dir / "pg.log"),
                "-o",
                f"-h 127.0.0.1 -p {port}",
                "start",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        try:
            async def _bootstrap() -> None:
                conn = await asyncpg.connect(
                    host="127.0.0.1", port=port, user="postgres", database="postgres"
                )
                try:
                    await conn.execute(
                        """
                        DO $$
                        BEGIN
                            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN; END IF;
                            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
                            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN CREATE ROLE service_role NOLOGIN; END IF;
                        END $$;
                        CREATE SCHEMA IF NOT EXISTS auth;
                        CREATE TABLE IF NOT EXISTS auth.users (
                            id UUID PRIMARY KEY,
                            email VARCHAR(320) NOT NULL UNIQUE,
                            raw_user_meta_data JSONB NOT NULL DEFAULT '{}'::jsonb
                        );
                        CREATE OR REPLACE FUNCTION auth.uid() RETURNS UUID
                        LANGUAGE sql STABLE AS $$
                            SELECT NULLIF(pg_catalog.current_setting('request.jwt.claim.sub', true), '')::uuid;
                        $$;
                        """
                    )
                    for mig in sorted(MIGRATIONS_DIR.glob("*.sql")):
                        await conn.execute(mig.read_text(encoding="utf-8"))
                finally:
                    await conn.close()

            asyncio.run(_bootstrap())
            yield port
        finally:
            subprocess.run(
                [pg_ctl_bin, "-D", str(data_dir), "stop", "-m", "immediate"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


class TestDistributedRateLimitMigrationStatic:
    """Static security checks for the distributed rate limiting SQL migration."""

    def test_migration_sql_structure_rls_and_security_definer(self) -> None:
        assert RATE_LIMIT_MIGRATION.is_file()
        assert re.fullmatch(r"\d{14}_distributed_rate_limiting\.sql", RATE_LIMIT_MIGRATION.name)
        sql = RATE_LIMIT_MIGRATION.read_text(encoding="utf-8")
        assert "BEGIN;" in sql and "COMMIT;" in sql
        normalized = " ".join(sql.split())
        assert "ALTER TABLE public.rate_limit_counters ENABLE ROW LEVEL SECURITY;" in normalized
        assert (
            "REVOKE ALL ON TABLE public.rate_limit_counters FROM PUBLIC, anon, authenticated, briefready_app;"
            in normalized
        )
        assert "SECURITY DEFINER SET search_path = ''" in normalized
        assert (
            "GRANT EXECUTE ON FUNCTION public.consume_rate_limit(TEXT, TEXT, INTEGER, INTEGER) TO briefready_app;"
            in normalized
        )


class TestDistributedRateLimiterUnit:
    """Unit tests for hashing, isolation, local fallback, and fail-closed DB errors."""

    def test_scope_and_actor_key_hashing_isolated_without_raw_pii(self) -> None:
        h_review = SlidingWindowRateLimiter.hash_bucket_key("public_review", "203.0.113.5")
        h_upload = SlidingWindowRateLimiter.hash_bucket_key("document_upload", "203.0.113.5")
        assert len(h_review) == 64 and re.fullmatch(r"[0-9a-f]{64}", h_review)
        assert len(h_upload) == 64 and re.fullmatch(r"[0-9a-f]{64}", h_upload)
        assert h_review != h_upload
        assert "203.0.113.5" not in h_review

    def test_fail_closed_when_shared_store_errors(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class _BrokenConn:
            async def execute(self, *args, **kwargs):
                return None

            async def fetchval(self, *args, **kwargs):
                raise asyncpg.ConnectionDoesNotExistError("simulated outage")

        class _BrokenTx:
            async def __aenter__(self):
                return _BrokenConn()

            async def __aexit__(self, exc_type, exc, tb):
                return False

        monkeypatch.setattr(db_pool_module, "_db_pool", object())
        from app.services import rate_limiter as rl_module

        monkeypatch.setattr(rl_module, "is_db_pool_ready", lambda: True)
        monkeypatch.setattr(
            rl_module,
            "tenant_transaction",
            lambda **kwargs: _BrokenTx(),
        )

        limiter = PublicReviewRateLimiter(max_requests=5, window_seconds=60)

        async def _run() -> None:
            with pytest.raises(ServiceUnavailableError):
                await limiter.check_async("198.51.100.42")

        asyncio.run(_run())


class TestDistributedRateLimiterPostgresIntegration:
    """Real PostgreSQL 18 integration tests across simulated worker processes."""

    def test_multi_worker_sharing_concurrency_isolation_and_window_expiry(
        self,
        ephemeral_rate_limit_pg_port: int,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def _run() -> None:
            pg_pool = await asyncpg.create_pool(
                host="127.0.0.1",
                port=ephemeral_rate_limit_pg_port,
                user="postgres",
                database="postgres",
                min_size=2,
                max_size=12,
            )
            monkeypatch.setattr(db_pool_module, "_db_pool", pg_pool)
            try:
                # Direct table access via briefready_app is denied cleanly (RLS + REVOKE ALL)
                async with pg_pool.acquire() as conn:
                    async with conn.transaction():
                        await conn.execute("SET LOCAL ROLE briefready_app")
                        with pytest.raises(asyncpg.InsufficientPrivilegeError):
                            await conn.fetch("SELECT * FROM public.rate_limit_counters")

                # Two independent worker limiter instances share a 4-request budget via PostgreSQL
                worker_a = PublicReviewRateLimiter(max_requests=4, window_seconds=60)
                worker_b = PublicReviewRateLimiter(max_requests=4, window_seconds=60)

                shared_ip = "198.51.100.77"
                await worker_a.check_async(shared_ip)  # 1
                await worker_a.check_async(shared_ip)  # 2
                await worker_b.check_async(shared_ip)  # 3
                await worker_b.check_async(shared_ip)  # 4

                with pytest.raises(RateLimitExceededError):
                    await worker_a.check_async(shared_ip)  # 5 blocked
                with pytest.raises(RateLimitExceededError):
                    await worker_b.check_async(shared_ip)  # 6 blocked

                # Distinct IP & distinct scope remain isolated
                await worker_a.check_async("198.51.100.88")
                upload_worker = UploadRateLimiter(max_requests=2, window_seconds=60)
                await upload_worker.check_and_record_async(shared_ip)
                await upload_worker.check_and_record_async(shared_ip)
                with pytest.raises(RateLimitExceededError):
                    await upload_worker.check_and_record_async(shared_ip)

                # Concurrent multi-worker burst: max_requests=3 strictly allows 3 of 10 calls
                upload_w1 = UploadRateLimiter(max_requests=3, window_seconds=60)
                upload_w2 = UploadRateLimiter(max_requests=3, window_seconds=60)
                concurrent_actor = "user:concurrent-actor-001"
                results = await asyncio.gather(
                    *[
                        (upload_w1 if idx % 2 == 0 else upload_w2).check_and_record_async(
                            concurrent_actor
                        )
                        for idx in range(10)
                    ],
                    return_exceptions=True,
                )
                allowed_count = sum(1 for item in results if item is None)
                rejected_count = sum(
                    1 for item in results if isinstance(item, RateLimitExceededError)
                )
                assert allowed_count == 3
                assert rejected_count == 7

                # Verify no raw IP / actor identifiers are stored in rate_limit_counters
                async with pg_pool.acquire() as admin_conn:
                    hashes = await admin_conn.fetch(
                        "SELECT scope, bucket_hash FROM public.rate_limit_counters"
                    )
                    assert len(hashes) >= 4
                    for row in hashes:
                        assert re.fullmatch(r"[0-9a-f]{64}", row["bucket_hash"])
                        assert shared_ip not in row["bucket_hash"]
                        assert concurrent_actor not in row["bucket_hash"]

                # Sliding window expires after window_seconds=1
                short_w1 = PublicReviewRateLimiter(max_requests=1, window_seconds=1)
                short_w2 = PublicReviewRateLimiter(max_requests=1, window_seconds=1)
                await short_w1.check_async("203.0.113.99")
                with pytest.raises(RateLimitExceededError):
                    await short_w2.check_async("203.0.113.99")
                await asyncio.sleep(1.15)
                await short_w2.check_async("203.0.113.99")
            finally:
                await pg_pool.close()

        asyncio.run(_run())
