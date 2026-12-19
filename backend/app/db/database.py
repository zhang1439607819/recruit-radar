"""SQLite (WAL mode) database setup and connection manager."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS reminder_settings (
    id INTEGER PRIMARY KEY CHECK(id=1), preferences TEXT NOT NULL,
    last_day TEXT NOT NULL DEFAULT '', cursor INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, event_key TEXT NOT NULL, body TEXT NOT NULL,
    created TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0,
    UNIQUE(job_id,kind,event_key)
);
CREATE INDEX IF NOT EXISTS inbox_unread ON inbox(seen,id);
CREATE TABLE IF NOT EXISTS collection_runs (
    id INTEGER PRIMARY KEY, started TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished TEXT, origin TEXT NOT NULL, status TEXT NOT NULL,
    inserted INTEGER DEFAULT 0, failed TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS collection_steps (
    run_id INTEGER NOT NULL REFERENCES collection_runs(id) ON DELETE CASCADE,
    source_name TEXT NOT NULL, display_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '等待中', elapsed_ms INTEGER,
    fetched INTEGER NOT NULL DEFAULT 0, inserted INTEGER NOT NULL DEFAULT 0,
    updated INTEGER NOT NULL DEFAULT 0, filtered INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '', parent_id INTEGER, attempt INTEGER NOT NULL DEFAULT 0,
    pending INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_id,source_name)
);
CREATE INDEX IF NOT EXISTS collection_by_source ON collection_steps(source_name,run_id DESC);
CREATE INDEX IF NOT EXISTS collection_pending ON collection_steps(pending) WHERE pending=1;
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    external_id TEXT DEFAULT '',
    title TEXT NOT NULL,
    company TEXT DEFAULT '',
    category TEXT NOT NULL DEFAULT '其他',
    location TEXT DEFAULT '',
    publish_date TEXT DEFAULT '',
    deadline TEXT DEFAULT '',
    url TEXT NOT NULL,
    tags TEXT DEFAULT '[]',
    user_status TEXT NOT NULL DEFAULT 'new',
    pipeline_stage TEXT NOT NULL DEFAULT '',
    next_event_at TEXT NOT NULL DEFAULT '',
    next_event_title TEXT NOT NULL DEFAULT '',
    notes TEXT DEFAULT '',
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    notified_new_at TEXT DEFAULT '',
    notified_deadline_stage INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_jobs_category ON jobs(category);
CREATE INDEX IF NOT EXISTS idx_jobs_deadline ON jobs(deadline);
CREATE INDEX IF NOT EXISTS idx_jobs_user_status ON jobs(user_status);
CREATE INDEX IF NOT EXISTS idx_jobs_first_seen ON jobs(first_seen_at DESC);

CREATE INDEX IF NOT EXISTS idx_jobs_latest
    ON jobs(first_seen_at DESC, id DESC, user_status, deadline, publish_date);
CREATE INDEX IF NOT EXISTS idx_jobs_category_latest
    ON jobs(category, first_seen_at DESC, id DESC, user_status, deadline, publish_date);
CREATE INDEX IF NOT EXISTS idx_jobs_urgent
    ON jobs(deadline, first_seen_at DESC, id, user_status) WHERE deadline != '';

CREATE TABLE IF NOT EXISTS deadline_checks (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    token TEXT NOT NULL UNIQUE, checked TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    snapshot TEXT NOT NULL, result TEXT NOT NULL, applied TEXT
);
CREATE TABLE IF NOT EXISTS job_analysis (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    result TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_model_cache (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_model_fingerprint ON job_model_cache(fingerprint);

CREATE TABLE IF NOT EXISTS analysis_events (
    id INTEGER PRIMARY KEY, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    source TEXT NOT NULL, job_id INTEGER NOT NULL, kind TEXT NOT NULL, model TEXT NOT NULL,
    status TEXT NOT NULL, elapsed_ms INTEGER NOT NULL, tokens INTEGER, error TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analysis_created ON analysis_events(created);
CREATE TABLE IF NOT EXISTS analysis_reviews (
    job_id INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL, model TEXT NOT NULL, labels TEXT NOT NULL,
    missed INTEGER NOT NULL, reviewed TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(job_id, fingerprint)
);

CREATE TABLE IF NOT EXISTS source_health (
    source_name TEXT PRIMARY KEY,
    display_name TEXT NOT NULL DEFAULT '',
    tier TEXT NOT NULL DEFAULT 'tier1',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT DEFAULT '',
    last_success_at TEXT DEFAULT '',
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_fetched_count INTEGER NOT NULL DEFAULT 0,
    last_new_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS digest_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sent_at TEXT NOT NULL,
    channel TEXT NOT NULL,
    new_count INTEGER NOT NULL DEFAULT 0,
    urgent_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'success',
    error_message TEXT DEFAULT '',
    payload_preview TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS job_embeddings (
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    model_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    dims INTEGER NOT NULL,
    vector_blob BLOB NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (job_id, model_id)
);
CREATE INDEX IF NOT EXISTS idx_job_embeddings_model ON job_embeddings(model_id);

CREATE TABLE IF NOT EXISTS recommendation_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    strategy TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    active_backend TEXT NOT NULL,
    candidate_count INTEGER NOT NULL DEFAULT 0,
    recalled_count INTEGER NOT NULL DEFAULT 0,
    blocked_count INTEGER NOT NULL DEFAULT 0,
    cache_hits INTEGER NOT NULL DEFAULT 0,
    cache_misses INTEGER NOT NULL DEFAULT 0,
    elapsed_ms INTEGER NOT NULL DEFAULT 0,
    channel_counts TEXT NOT NULL DEFAULT '{}',
    top_summary TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_rec_logs_created ON recommendation_logs(created DESC);

CREATE TABLE IF NOT EXISTS recommendation_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    strategy TEXT NOT NULL DEFAULT 'multi_stage',
    score INTEGER NOT NULL DEFAULT 0,
    channels_json TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_rec_fb_job ON recommendation_feedback(job_id, created DESC);

CREATE TABLE IF NOT EXISTS ltr_weights (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    weights_json TEXT NOT NULL,
    sample_count INTEGER NOT NULL DEFAULT 0,
    pair_count INTEGER NOT NULL DEFAULT 0,
    acc_before REAL NOT NULL DEFAULT 0.0,
    acc_after REAL NOT NULL DEFAULT 0.0,
    loss_before REAL NOT NULL DEFAULT 0.0,
    loss_after REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS resume_docs (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    template_id TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_resume_docs_updated ON resume_docs(updated_at DESC);

CREATE TABLE IF NOT EXISTS resume_templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tag TEXT NOT NULL DEFAULT '自定义模板',
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_resume_templates_updated ON resume_templates(updated_at DESC);
"""


class Database:
    """Thin SQLite wrapper configured with WAL mode and Row factory."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            self._migrate_schema(conn)

    def _migrate_schema(self, conn: sqlite3.Connection) -> None:
        """Idempotent additive migrations for existing SQLite databases."""
        existing = {
            r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()
        }
        migrations = (
            ("version", "ALTER TABLE jobs ADD COLUMN version INTEGER NOT NULL DEFAULT 0"),
            ("pipeline_stage", "ALTER TABLE jobs ADD COLUMN pipeline_stage TEXT NOT NULL DEFAULT ''"),
            ("next_event_at", "ALTER TABLE jobs ADD COLUMN next_event_at TEXT NOT NULL DEFAULT ''"),
            ("next_event_title", "ALTER TABLE jobs ADD COLUMN next_event_title TEXT NOT NULL DEFAULT ''"),
        )
        for col, sql in migrations:
            if col not in existing:
                conn.execute(sql)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_jobs_next_event ON jobs(next_event_at)"
        )
