import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.repository import RunRepository
from app.db.session import init_db, make_engine, make_session_factory


async def test_populated_sqlite_contract_table_migrates_without_losing_rows_or_triggers(tmp_path):
    engine = make_engine(f"sqlite+aiosqlite:///{tmp_path / 'contract-migration.db'}")
    await init_db(engine)
    repo = RunRepository(make_session_factory(engine))
    run_a = await repo.create_run("https://example.test/a", "Inspect A")
    run_b = await repo.create_run("https://example.test/b", "Inspect B")

    async with engine.begin() as conn:
        await conn.exec_driver_sql("DROP TABLE verification_contracts")
        await conn.exec_driver_sql(
            "CREATE TABLE verification_contracts ("
            "id VARCHAR(64) NOT NULL PRIMARY KEY, "
            "run_id VARCHAR(32) NOT NULL REFERENCES runs(id), "
            "contract_id VARCHAR(64) NOT NULL, version INTEGER NOT NULL, "
            "contract_sha256 VARCHAR(64) NOT NULL, data JSON NOT NULL, "
            "created_at DATETIME NOT NULL, workspace_id VARCHAR(32), "
            "CONSTRAINT uq_old_run_contract_version UNIQUE (run_id, contract_id, version), "
            "CONSTRAINT uq_old_contract_hash UNIQUE (contract_sha256))"
        )
        await conn.exec_driver_sql(
            "INSERT INTO verification_contracts "
            "(id, run_id, contract_id, version, contract_sha256, data, created_at, workspace_id) "
            "VALUES ('old-row', ?, 'contract', 1, ?, '{}', '2026-12-16 10:00:00', 'legacy')",
            (run_a, "a" * 64),
        )
        await conn.exec_driver_sql(
            "CREATE TABLE contract_migration_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, row_id TEXT)"
        )
        await conn.exec_driver_sql(
            "CREATE TRIGGER preserve_contract_insert AFTER INSERT ON verification_contracts "
            "BEGIN INSERT INTO contract_migration_audit(row_id) VALUES (NEW.id); END"
        )

    # Re-running initialization upgrades the populated legacy table in place.
    await init_db(engine)

    async with engine.begin() as conn:
        stored = (await conn.exec_driver_sql(
            "SELECT id, run_id, contract_sha256 FROM verification_contracts"
        )).all()
        assert stored == [("old-row", run_a, "a" * 64)]

        # The same digest is now legal for another run.
        await conn.exec_driver_sql(
            "INSERT INTO verification_contracts "
            "(id, run_id, contract_id, version, contract_sha256, data, created_at, workspace_id) "
            "VALUES ('new-row', ?, 'contract', 1, ?, '{}', '2026-12-16 10:01:00', 'legacy')",
            (run_b, "a" * 64),
        )
        with pytest.raises(Exception):
            await conn.exec_driver_sql(
                "INSERT INTO verification_contracts "
                "(id, run_id, contract_id, version, contract_sha256, data, created_at, workspace_id) "
                "VALUES ('duplicate-run', ?, 'other', 2, ?, '{}', '2026-12-16 10:02:00', 'legacy')",
                (run_a, "b" * 64),
            )
        trigger_count = (await conn.exec_driver_sql(
            "SELECT COUNT(*) FROM contract_migration_audit"
        )).scalar_one()
        assert trigger_count == 1
        foreign_key_errors = (await conn.exec_driver_sql("PRAGMA foreign_key_check")).all()
        assert foreign_key_errors == []
        index_names = {
            row[1] for row in (await conn.exec_driver_sql("PRAGMA index_list('verification_contracts')")).all()
        }
        assert "ix_verification_contracts_contract_sha256" in index_names

    await engine.dispose()
