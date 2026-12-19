"""Bind a request to its own database. Only the catalogue is shared."""
from dataclasses import replace
from threading import Lock
from time import monotonic

from fastapi import Depends, HTTPException, Request

from app.api.accounts import PUBLIC, current
from app.db.database import Database
from app.db.repository import JobRepository
from app.pipeline.embeddings import JobVectorCache
from app.state import AppContext


def sync_catalog(db, master, account_id):
    # A private copy keeps per-user edits, analysis, logs and foreign keys together.
    with db.connect() as con:
        con.execute("ATTACH DATABASE ? AS catalog", (str(master.db_path),))
        con.execute("BEGIN IMMEDIATE")
        con.execute("""CREATE TABLE IF NOT EXISTS imported (
            source_id INTEGER PRIMARY KEY, deadline TEXT, last_seen_at TEXT)""")
        # Remember imported ids even after a local deletion. Let SQLite allocate
        # ids for later arrivals, since users can also add private jobs.
        first = not con.execute("SELECT 1 FROM jobs LIMIT 1").fetchone()
        # Refresh changed public fields. Preserve an explicitly edited deadline.
        con.execute(f"""UPDATE jobs AS local SET
                title=j.title, company=j.company, location=j.location, tags=j.tags,
                publish_date=j.publish_date, last_seen_at=j.last_seen_at,
                url=j.url, raw_json=j.raw_json,
                version=local.version + CASE WHEN local.deadline IS i.deadline AND j.deadline IS NOT i.deadline THEN 1 ELSE 0 END,
                deadline=CASE WHEN local.deadline IS i.deadline THEN j.deadline ELSE local.deadline END
            FROM catalog.jobs j JOIN imported i ON i.source_id=j.id
            WHERE local.dedup_key=j.dedup_key AND (j.last_seen_at IS NOT i.last_seen_at OR j.deadline IS NOT i.deadline)
              AND {PUBLIC}""")
        columns = ("dedup_key,source,external_id,title,company,category,location,"
                   "publish_date,deadline,url,tags,first_seen_at,last_seen_at,raw_json")
        select = ",".join("j." + name for name in columns.split(","))
        con.execute(f"""INSERT INTO jobs ({'id,' if first else ''}{columns},
                user_status,notes,pipeline_stage,next_event_at,version)
            SELECT {'j.id,' if first else ''}{select},COALESCE(a.user_status,'new'),
                COALESCE(a.notes,''),COALESCE(a.pipeline_stage,''),COALESCE(a.next_event_at,''),
                COALESCE(a.version,0)
            FROM catalog.jobs j LEFT JOIN catalog.applications a
                ON a.job_id=j.id AND a.account_id=?
            WHERE {PUBLIC} AND j.id NOT IN (SELECT source_id FROM imported)
            ON CONFLICT(dedup_key) DO NOTHING""", (account_id,))
        con.execute(f"""INSERT INTO imported
            SELECT j.id,j.deadline,j.last_seen_at FROM catalog.jobs j WHERE {PUBLIC}
            ON CONFLICT(source_id) DO UPDATE SET deadline=excluded.deadline,
                last_seen_at=excluded.last_seen_at
            WHERE imported.last_seen_at IS NOT excluded.last_seen_at OR imported.deadline IS NOT excluded.deadline""")


class Workspaces:
    def __init__(self, shared: AppContext):
        self.shared = shared
        self.lock = Lock()
        self.contexts = {}
        self.updated = {}

    def open(self, user):
        key = user["workspace"]
        with self.lock:
            if key not in self.contexts:
                root = self.shared.db.db_path
                path = root.parent / (root.name + ".users") / (key + ".db")
                db = Database(path)
                self.contexts[key] = replace(
                    self.shared, db=db, repo=JobRepository(db),
                    vector_cache=JobVectorCache(db, self.shared.embedding_engine),
                )
            ctx = self.contexts[key]
            if key not in self.updated or monotonic() - self.updated[key] > 60:
                sync_catalog(ctx.db, self.shared.db, user["id"])
                self.updated[key] = monotonic()
            return ctx


def bind(request: Request, user=Depends(current)):
    path = request.url.path
    if path.startswith(("/api/sources", "/api/rules", "/api/digest")) and not user["is_admin"]:
        raise HTTPException(403, "仅管理员可操作")
    request.state.ctx = request.app.state.workspaces.open(user)
