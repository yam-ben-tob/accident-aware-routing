from __future__ import annotations

import gzip
import os
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

if os.getenv("RUN_DB_BACKUP_INTEGRATION") != "true":
    pytest.skip("requires the db-backup-test Compose service", allow_module_level=True)

BACKUP_DIR = Path(os.environ.get("BACKUP_DIR", "/backups"))
PGDATABASE = os.environ["PGDATABASE"]
OLD_FIXTURE_NAME = f"{PGDATABASE}_old_fixture.sql.gz"


def _wait_until(predicate, timeout: float = 20.0, interval: float = 0.5) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def _fresh_dumps() -> list[Path]:
    return [
        p
        for p in BACKUP_DIR.glob(f"{PGDATABASE}_*.sql.gz")
        if p.name != OLD_FIXTURE_NAME
    ]


def test_backup_service_writes_a_real_dump_and_prunes_old_ones() -> None:
    # compose.test.yaml's db-backup-test entrypoint seeds a fixture file backdated 30 days before
    # handing off to the real, unmodified scripts/backup_postgres.sh. That script's loop dumps
    # and prunes once immediately on startup (before its first sleep), so both effects should be
    # visible well within this timeout without waiting on the real 24h/14-day production defaults.
    old_fixture = BACKUP_DIR / OLD_FIXTURE_NAME
    assert _wait_until(lambda: not old_fixture.exists()), (
        f"{OLD_FIXTURE_NAME} is older than the retention window and should have been pruned "
        "by the first dump/prune pass"
    )

    assert _wait_until(lambda: bool(_fresh_dumps())), "expected a fresh dump file in the backup volume"

    dump_path = sorted(_fresh_dumps(), key=lambda p: p.stat().st_mtime)[-1]
    with gzip.open(dump_path, "rt", encoding="utf-8") as f:
        content = f.read()

    # A real pg_dump of this database's schema, not an empty or fabricated file.
    assert "CREATE TABLE" in content
    assert "app.users" in content
