from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_readiness_does_not_recreate_missing_database(tmp_path):
    path = tmp_path / "catalog.db"
    app = create_app(Settings(database_path=str(path), account_mode=True,
                              scheduler_enabled=False, embedding_provider="local"))
    with TestClient(app) as client:
        assert client.get("/api/ready").status_code == 200
        with app.state.ctx.db.connect() as con:
            con.execute("ALTER TABLE account_sessions RENAME TO missing_sessions")
        assert client.get("/api/ready").status_code == 503
        path.rename(tmp_path / "offline.db")
        assert client.get("/api/health").status_code == 200
        res = client.get("/api/ready")
        assert res.status_code == 503 and res.json() == {"status": "unavailable"}
        assert not path.exists()


def test_legacy_catalog_migrates_twice_without_losing_notes(tmp_path):
    import sqlite3
    from app.db.database import Database

    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as con:
        con.execute("""CREATE TABLE jobs (
            id INTEGER PRIMARY KEY, dedup_key TEXT UNIQUE, source TEXT, title TEXT,
            company TEXT, category TEXT, location TEXT, publish_date TEXT, deadline TEXT,
            user_status TEXT, first_seen_at TEXT, last_seen_at TEXT, notes TEXT,
            url TEXT, tags TEXT, raw_json TEXT, external_id TEXT,
            notified_new_at TEXT, notified_deadline_stage INTEGER)""")
        con.execute("INSERT INTO jobs(id, notes) VALUES (42, '已投递')")
    for _ in range(2):
        with Database(path).connect() as con:
            row = con.execute("""SELECT notes,version,pipeline_stage,next_event_at,next_event_title
                                 FROM jobs WHERE id=42""").fetchone()
            assert tuple(row) == ("已投递", 0, "", "", "")
            assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
