"""Repository methods for idempotent job persistence, filtering, and monitoring."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.db.database import Database
from app.pipeline.filters import STALE_NO_DEADLINE_DAYS
from app.db.schemas import (
    ACTIVE_INTERVIEW_STAGES,
    DashboardStats,
    DigestLogOut,
    JobListResponse,
    JobOut,
    NormalizedJob,
    SourceHealthOut,
    UpcomingEventOut,
)


class StaleJob(Exception):
    """Another edit was committed after this job was opened."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_today(today: date | None = None) -> date:
    return today or datetime.now().date()


def stale_cutoff_str(
    today: date | None = None, stale_days: int = STALE_NO_DEADLINE_DAYS
) -> str:
    return (local_today(today) - timedelta(days=stale_days)).isoformat()


# SQL fragment matching fresh postings: either future deadline, or no deadline & published recently
FRESH_JOB_SQL = (
    "((deadline != '' AND date(deadline) >= date(?)) "
    "OR (deadline = '' AND (publish_date = '' OR date(publish_date) >= date(?))))"
)
EXPIRED_OR_STALE_SQL = (
    "((deadline != '' AND date(deadline) < date(?)) "
    "OR (deadline = '' AND publish_date != '' AND date(publish_date) < date(?)))"
)


def compute_deadline_meta(
    deadline_str: str, today: date | None = None
) -> tuple[int | None, str]:
    """Return (days_left, urgency) for an ISO YYYY-MM-DD deadline string."""
    if not deadline_str:
        return None, "unknown"
    try:
        dl = date.fromisoformat(deadline_str[:10])
    except ValueError:
        return None, "unknown"
    days_left = (dl - local_today(today)).days
    if days_left < 0:
        return days_left, "expired"
    if days_left <= 3:
        return days_left, "critical"
    if days_left <= 7:
        return days_left, "soon"
    return days_left, "normal"


class JobRepository:
    """Data access layer over SQLite."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def _row_to_job(self, row: Any, today: date | None = None) -> JobOut:
        days_left, urgency = compute_deadline_meta(row["deadline"] or "", today=today)
        try:
            tags = json.loads(row["tags"] or "[]")
            if not isinstance(tags, list):
                tags = []
        except json.JSONDecodeError:
            tags = []
        keys = set(row.keys())
        return JobOut(
            id=row["id"],
            version=row["version"] if "version" in keys else 0,
            dedup_key=row["dedup_key"],
            source=row["source"],
            external_id=row["external_id"] or "",
            title=row["title"],
            company=row["company"] or "",
            category=row["category"] or "其他",
            location=row["location"] or "",
            publish_date=row["publish_date"] or "",
            deadline=row["deadline"] or "",
            days_left=days_left,
            urgency=urgency,  # type: ignore[arg-type]
            url=row["url"],
            tags=tags,
            user_status=row["user_status"],
            pipeline_stage=(row["pipeline_stage"] or "") if "pipeline_stage" in keys else "",
            next_event_at=(row["next_event_at"] or "") if "next_event_at" in keys else "",
            next_event_title=(row["next_event_title"] or "") if "next_event_title" in keys else "",
            notes=row["notes"] or "",
            first_seen_at=row["first_seen_at"],
            last_seen_at=row["last_seen_at"],
        )

    def upsert_jobs(self, items: list[NormalizedJob]) -> tuple[int, int]:
        """Insert new jobs or refresh existing ones without clobbering user state.

        Returns (inserted_count, updated_count).
        """
        if not items:
            return 0, 0
        now = utc_now_iso()
        inserted = 0
        updated = 0
        with self.db.connect() as conn:
            for item in items:
                existing = conn.execute(
                    "SELECT id FROM jobs WHERE dedup_key = ?", (item.dedup_key,)
                ).fetchone()
                tags_json = json.dumps(item.tags, ensure_ascii=False)
                raw_json = json.dumps(item.raw_json, ensure_ascii=False)
                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO jobs (
                            dedup_key, source, external_id, title, company,
                            category, location, publish_date, deadline, url,
                            tags, user_status, notes, first_seen_at, last_seen_at,
                            raw_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', '', ?, ?, ?)
                        """,
                        (
                            item.dedup_key,
                            item.source,
                            item.external_id,
                            item.title,
                            item.company,
                            item.category,
                            item.location,
                            item.publish_date,
                            item.deadline,
                            item.url,
                            tags_json,
                            now,
                            now,
                            raw_json,
                        ),
                    )
                    inserted += 1
                else:
                    conn.execute(
                        """
                        UPDATE jobs
                        SET title = ?,
                            company = CASE WHEN ? != '' THEN ? ELSE company END,
                            location = CASE WHEN ? != '' THEN ? ELSE location END,
                            deadline = CASE WHEN ? != '' THEN ? ELSE deadline END,
                            publish_date = CASE WHEN ? != '' THEN ? ELSE publish_date END,
                            tags = CASE WHEN ? != '[]' THEN ? ELSE tags END,
                            last_seen_at = ?,
                            raw_json = ?
                        WHERE id = ?
                        """,
                        (
                            item.title,
                            item.company,
                            item.company,
                            item.location,
                            item.location,
                            item.deadline,
                            item.deadline,
                            item.publish_date,
                            item.publish_date,
                            tags_json,
                            tags_json,
                            now,
                            raw_json,
                            existing["id"],
                        ),
                    )
                    updated += 1
        return inserted, updated

    def create_manual_job(
        self,
        dedup_key: str,
        title: str,
        company: str,
        category: str,
        location: str,
        deadline: str,
        url: str,
        notes: str,
        tags: list[str],
    ) -> JobOut:
        now = utc_now_iso()
        today_str = local_today().isoformat()
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    dedup_key, source, external_id, title, company,
                    category, location, publish_date, deadline, url,
                    tags, user_status, notes, first_seen_at, last_seen_at,
                    raw_json
                ) VALUES (?, 'manual', '', ?, ?, ?, ?, ?, ?, ?, ?, 'saved', ?, ?, ?, '{}')
                ON CONFLICT(dedup_key) DO UPDATE SET
                    title = excluded.title,
                    company = excluded.company,
                    category = excluded.category,
                    location = excluded.location,
                    deadline = excluded.deadline,
                    notes = excluded.notes,
                    tags = excluded.tags,
                    last_seen_at = excluded.last_seen_at
                """,
                (
                    dedup_key,
                    title,
                    company,
                    category,
                    location,
                    today_str,
                    deadline,
                    url,
                    json.dumps(tags, ensure_ascii=False),
                    notes,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM jobs WHERE dedup_key = ?", (dedup_key,)
            ).fetchone()
        return self._row_to_job(row)

    def list_jobs(
        self,
        *,
        q: str = "",
        category: str = "",
        location: str = "",
        source: str = "",
        tag: str = "",
        user_status: str = "",
        include_ignored: bool = False,
        include_expired: bool = False,
        only_urgent: bool = False,
        sort_by: str = "latest",
        page: int = 1,
        page_size: int = 20,
        today: date | None = None,
    ) -> JobListResponse:
        clauses: list[str] = []
        params: list[Any] = []
        today_str = local_today(today).isoformat()

        if q.strip():
            like = f"%{q.strip()}%"
            clauses.append("(title LIKE ? OR company LIKE ? OR location LIKE ? OR notes LIKE ? OR tags LIKE ?)")
            params.extend([like, like, like, like, like])
        if category and category != "全部":
            clauses.append("category = ?")
            params.append(category)
        if location.strip():
            clauses.append("(location LIKE ? OR title LIKE ?)")
            loc_like = f"%{location.strip()}%"
            params.extend([loc_like, loc_like])
        if source.strip():
            clauses.append("source = ?")
            params.append(source.strip())
        if tag.strip():
            clauses.append("tags LIKE ?")
            params.append(f"%{tag.strip()}%")
        if user_status:
            clauses.append("user_status = ?")
            params.append(user_status)
        elif not include_ignored:
            clauses.append("user_status != 'ignored'")

        if not include_expired and not user_status and not only_urgent:
            clauses.append(FRESH_JOB_SQL)
            params.extend([today_str, stale_cutoff_str(today)])

        if only_urgent:
            # Active jobs with deadline within next 7 days (>= today and <= today + 7)
            clauses.append(
                "deadline != '' AND date(deadline) >= date(?) AND date(deadline) <= date(?, '+7 day')"
            )
            params.extend([today_str, today_str])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        if sort_by == "deadline" and only_urgent:
            # The urgent filter excludes both empty and expired dates.
            order_sql = "ORDER BY deadline ASC, first_seen_at DESC, id ASC"
            order_params = []
        elif sort_by == "deadline":
            order_sql = (
                "ORDER BY CASE WHEN deadline = '' THEN 2 "
                "WHEN date(deadline) < date(?) THEN 3 ELSE 1 END, "
                "deadline ASC, first_seen_at DESC"
            )
            order_params = [today_str]
        else:
            order_sql = "ORDER BY first_seen_at DESC, id DESC"
            order_params = []

        offset = max(page - 1, 0) * page_size
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            total = conn.execute(
                f"SELECT COUNT(*) FROM jobs {where_sql}", params
            ).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM jobs {where_sql} {order_sql} LIMIT ? OFFSET ?",
                [*params, *order_params, page_size, offset],
            ).fetchall()

        return JobListResponse(
            items=[self._row_to_job(r, today=today) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    def get_job(self, job_id: int) -> JobOut | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def update_job(
        self,
        job_id: int,
        *,
        version: int | None = None,
        user_status: str | None = None,
        pipeline_stage: str | None = None,
        next_event_at: str | None = None,
        next_event_title: str | None = None,
        notes: str | None = None,
        deadline: str | None = None,
        category: str | None = None,
    ) -> JobOut | None:
        updates: list[str] = []
        params: list[Any] = []
        if user_status is not None:
            updates.append("user_status = ?")
            params.append(user_status)
            if user_status == "applied" and pipeline_stage is None:
                updates.append(
                    "pipeline_stage = CASE WHEN COALESCE(pipeline_stage, '') = '' THEN '网申已投' ELSE pipeline_stage END"
                )
        if pipeline_stage is not None:
            updates.append("pipeline_stage = ?")
            params.append(pipeline_stage)
            if pipeline_stage and user_status is None:
                updates.append(
                    "user_status = CASE WHEN user_status IN ('new', 'saved') THEN 'applied' ELSE user_status END"
                )
        if next_event_at is not None:
            updates.append("next_event_at = ?")
            params.append(next_event_at)
        if next_event_title is not None:
            updates.append("next_event_title = ?")
            params.append(next_event_title)
        if notes is not None:
            updates.append("notes = ?")
            params.append(notes)
        if deadline is not None:
            updates.append("deadline = ?")
            params.append(deadline)
        if category is not None:
            updates.append("category = ?")
            params.append(category)

        if not updates:
            return self.get_job(job_id)

        with self.db.connect() as conn:
            result = conn.execute(
                f"UPDATE jobs SET {', '.join(updates)}, version=version+1 WHERE id = ?"
                + (" AND version=?" if version is not None else ""),
                [*params, job_id] + ([version] if version is not None else []),
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row and not result.rowcount:
                raise StaleJob()
        return self._row_to_job(row) if row else None

    def list_upcoming_events(
        self, *, days: int = 30, today: date | None = None
    ) -> list[UpcomingEventOut]:
        """List upcoming written-test / interview milestones ordered chronologically."""
        today_d = local_today(today)
        today_str = today_d.isoformat()
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, title, company, category, user_status,
                       pipeline_stage, next_event_at, next_event_title, url
                FROM jobs
                WHERE user_status != 'ignored'
                  AND COALESCE(next_event_at, '') != ''
                  AND date(substr(next_event_at, 1, 10)) >= date(?)
                  AND date(substr(next_event_at, 1, 10)) <= date(?, '+' || ? || ' day')
                ORDER BY next_event_at ASC, id ASC
                LIMIT 60
                """,
                (today_str, today_str, max(1, min(days, 180))),
            ).fetchall()
        out: list[UpcomingEventOut] = []
        for r in rows:
            ev_at = str(r["next_event_at"] or "").strip()
            try:
                ev_date = date.fromisoformat(ev_at[:10])
            except ValueError:
                continue
            delta = (ev_date - today_d).days
            out.append(
                UpcomingEventOut(
                    job_id=int(r["id"]),
                    title=r["title"],
                    company=r["company"] or "",
                    category=r["category"] or "其他",
                    user_status=r["user_status"],
                    pipeline_stage=r["pipeline_stage"] or "",
                    next_event_at=ev_at,
                    next_event_title=r["next_event_title"] or "",
                    days_until=delta,
                    urgent_48h=0 <= delta <= 2,
                    url=r["url"] or "",
                )
            )
        return out

    def delete_job(self, job_id: int) -> bool:
        with self.db.connect() as conn:
            cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            return cur.rowcount > 0

    def delete_expired_jobs(
        self,
        *,
        keep_tracked: bool = True,
        stale_days: int = STALE_NO_DEADLINE_DAYS,
        today: date | None = None,
    ) -> dict[str, int]:
        """Delete postings whose deadline passed OR have no deadline and are older than stale_days."""
        today_str = local_today(today).isoformat()
        cutoff_str = stale_cutoff_str(today, stale_days=stale_days)
        with self.db.connect() as conn:
            if keep_tracked:
                cur_exp = conn.execute(
                    """
                    DELETE FROM jobs
                    WHERE deadline != '' AND date(deadline) < date(?)
                      AND user_status NOT IN ('saved', 'applied')
                    """,
                    (today_str,),
                )
                cur_stale = conn.execute(
                    """
                    DELETE FROM jobs
                    WHERE deadline = '' AND publish_date != '' AND date(publish_date) < date(?)
                      AND user_status NOT IN ('saved', 'applied')
                      AND source != 'manual'
                    """,
                    (cutoff_str,),
                )
            else:
                cur_exp = conn.execute(
                    "DELETE FROM jobs WHERE deadline != '' AND date(deadline) < date(?)",
                    (today_str,),
                )
                cur_stale = conn.execute(
                    "DELETE FROM jobs WHERE deadline = '' AND publish_date != '' AND date(publish_date) < date(?)",
                    (cutoff_str,),
                )
            deleted_exp = int(cur_exp.rowcount or 0)
            deleted_stale = int(cur_stale.rowcount or 0)
            remaining = conn.execute(
                f"SELECT COUNT(*) FROM jobs WHERE {EXPIRED_OR_STALE_SQL}",
                (today_str, cutoff_str),
            ).fetchone()[0]
        return {
            "deleted": deleted_exp + deleted_stale,
            "deleted_expired": deleted_exp,
            "deleted_stale": deleted_stale,
            "remaining_expired": int(remaining),
        }

    def get_unnotified_new_jobs(
        self, limit: int = 50, today: date | None = None
    ) -> list[JobOut]:
        today_str = local_today(today).isoformat()
        cutoff_str = stale_cutoff_str(today)
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM jobs
                WHERE (notified_new_at = '' OR notified_new_at IS NULL)
                  AND user_status != 'ignored'
                  AND {FRESH_JOB_SQL}
                ORDER BY first_seen_at DESC
                LIMIT ?
                """,
                (today_str, cutoff_str, limit),
            ).fetchall()
        return [self._row_to_job(r, today=today) for r in rows]

    def get_urgent_jobs_for_digest(
        self, today: date | None = None
    ) -> tuple[list[JobOut], list[JobOut]]:
        """Return (critical_3d, soon_7d) active jobs not yet alerted at that stage."""
        today_d = local_today(today)
        today_str = today_d.isoformat()
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                WHERE deadline != ''
                  AND user_status IN ('new', 'saved')
                  AND date(deadline) >= date(?)
                  AND date(deadline) <= date(?, '+7 day')
                ORDER BY deadline ASC
                """,
                (today_str, today_str),
            ).fetchall()
        critical: list[JobOut] = []
        soon: list[JobOut] = []
        for row in rows:
            job = self._row_to_job(row, today=today_d)
            stage = row["notified_deadline_stage"] or 0
            if job.days_left is not None and job.days_left <= 3 and stage < 2:
                critical.append(job)
            elif job.days_left is not None and 3 < job.days_left <= 7 and stage < 1:
                soon.append(job)
        return critical, soon

    def mark_jobs_notified(
        self,
        new_ids: list[int],
        critical_ids: list[int],
        soon_ids: list[int],
    ) -> None:
        now = utc_now_iso()
        with self.db.connect() as conn:
            for jid in new_ids:
                conn.execute(
                    "UPDATE jobs SET notified_new_at = ? WHERE id = ?", (now, jid)
                )
            for jid in critical_ids:
                conn.execute(
                    "UPDATE jobs SET notified_deadline_stage = 2 WHERE id = ?", (jid,)
                )
            for jid in soon_ids:
                conn.execute(
                    "UPDATE jobs SET notified_deadline_stage = MAX(notified_deadline_stage, 1) WHERE id = ?",
                    (jid,),
                )

    def ensure_source_health(
        self, source_name: str, display_name: str, tier: str, enabled: bool
    ) -> None:
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO source_health (source_name, display_name, tier, enabled)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(source_name) DO UPDATE SET
                    display_name = excluded.display_name,
                    tier = excluded.tier
                """,
                (source_name, display_name, tier, 1 if enabled else 0),
            )

    def record_source_success(
        self, source_name: str, fetched_count: int, new_count: int
    ) -> None:
        now = utc_now_iso()
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE source_health
                SET last_run_at = ?,
                    last_success_at = ?,
                    consecutive_failures = 0,
                    last_fetched_count = ?,
                    last_new_count = ?,
                    last_error = ''
                WHERE source_name = ?
                """,
                (now, now, fetched_count, new_count, source_name),
            )

    def record_source_failure(self, source_name: str, error_msg: str) -> int:
        now = utc_now_iso()
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE source_health
                SET last_run_at = ?,
                    consecutive_failures = consecutive_failures + 1,
                    last_error = ?
                WHERE source_name = ?
                """,
                (now, error_msg[:500], source_name),
            )
            row = conn.execute(
                "SELECT consecutive_failures FROM source_health WHERE source_name = ?",
                (source_name,),
            ).fetchone()
            return int(row["consecutive_failures"]) if row else 1

    def set_source_enabled(self, source_name: str, enabled: bool) -> bool:
        with self.db.connect() as conn:
            cur = conn.execute(
                "UPDATE source_health SET enabled = ? WHERE source_name = ?",
                (1 if enabled else 0, source_name),
            )
            if not enabled:
                conn.execute("UPDATE collection_steps SET pending=0 WHERE source_name=? AND pending=1",
                             (source_name,))
            return cur.rowcount > 0

    def list_source_health(self) -> list[SourceHealthOut]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM source_health ORDER BY tier ASC, source_name ASC"
            ).fetchall()
        return [
            SourceHealthOut(
                source_name=r["source_name"],
                display_name=r["display_name"] or r["source_name"],
                tier=r["tier"] or "tier1",
                enabled=bool(r["enabled"]),
                last_run_at=r["last_run_at"] or "",
                last_success_at=r["last_success_at"] or "",
                consecutive_failures=int(r["consecutive_failures"] or 0),
                last_fetched_count=int(r["last_fetched_count"] or 0),
                last_new_count=int(r["last_new_count"] or 0),
                last_error=r["last_error"] or "",
            )
            for r in rows
        ]

    def log_digest(
        self,
        channel: str,
        new_count: int,
        urgent_count: int,
        status: str,
        error_message: str,
        payload_preview: str,
    ) -> int:
        now = utc_now_iso()
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO digest_logs (
                    sent_at, channel, new_count, urgent_count,
                    status, error_message, payload_preview
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    channel,
                    new_count,
                    urgent_count,
                    status,
                    error_message[:500],
                    payload_preview[:2000],
                ),
            )
            return int(cur.lastrowid or 0)

    def list_digest_logs(self, limit: int = 20) -> list[DigestLogOut]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM digest_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            DigestLogOut(
                id=r["id"],
                sent_at=r["sent_at"],
                channel=r["channel"],
                new_count=r["new_count"],
                urgent_count=r["urgent_count"],
                status=r["status"],
                error_message=r["error_message"] or "",
                payload_preview=r["payload_preview"] or "",
            )
            for r in rows
        ]

    def get_stats(self, today: date | None = None) -> DashboardStats:
        today_d = local_today(today)
        today_str = today_d.isoformat()
        cutoff_str = stale_cutoff_str(today_d)
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            placeholders = ",".join("?" for _ in ACTIVE_INTERVIEW_STAGES)
            freshness = (today_str, cutoff_str)
            window = (today_str, today_str)
            # Only active counts depend on freshness. Keep expired applications
            # and scheduled interviews visible in the personal pipeline.
            rows = conn.execute(
                f"""
                SELECT category,
                    COUNT(*) FILTER (WHERE {FRESH_JOB_SQL}) AS active,
                    COUNT(*) FILTER (WHERE {EXPIRED_OR_STALE_SQL}) AS expired_count,
                    COUNT(*) FILTER (WHERE substr(first_seen_at, 1, 10) = ?
                                     AND {FRESH_JOB_SQL}) AS new_today,
                    COUNT(*) FILTER (WHERE user_status IN ('new','saved')
                        AND date(deadline) BETWEEN date(?) AND date(?, '+3 day')) AS urgent_3d,
                    COUNT(*) FILTER (WHERE user_status IN ('new','saved')
                        AND date(deadline) BETWEEN date(?) AND date(?, '+7 day')) AS soon_7d,
                    COUNT(*) FILTER (WHERE user_status = 'saved') AS saved_count,
                    COUNT(*) FILTER (WHERE user_status = 'applied') AS applied_count,
                    COUNT(*) FILTER (WHERE user_status = 'applied'
                        AND pipeline_stage IN ({placeholders})) AS interview_count,
                    COUNT(*) FILTER (WHERE next_event_at != ''
                        AND date(substr(next_event_at, 1, 10)) BETWEEN date(?) AND date(?, '+7 day'))
                        AS upcoming_events_count
                FROM jobs WHERE user_status != 'ignored'
                GROUP BY category
                """,
                (*freshness, *freshness, today_str, *freshness,
                 *window, *window, *ACTIVE_INTERVIEW_STAGES, *window),
            ).fetchall()
            by_category = {r["category"]: r["active"] for r in rows if r["active"]}
            src_rows = conn.execute(
                "SELECT enabled, consecutive_failures FROM source_health"
            ).fetchall()
            total_sources = len(src_rows)
            healthy_sources = sum(
                1 for r in src_rows if r["enabled"] and (r["consecutive_failures"] or 0) == 0
            )

        def count(key: str) -> int:
            return sum(row[key] for row in rows)

        return DashboardStats(
            total_jobs=sum(by_category.values()),
            new_today=count("new_today"),
            urgent_3d=count("urgent_3d"),
            soon_7d=count("soon_7d"),
            saved_count=count("saved_count"),
            applied_count=count("applied_count"),
            interview_count=count("interview_count"),
            upcoming_events_count=count("upcoming_events_count"),
            expired_count=count("expired_count"),
            by_category=by_category,
            healthy_sources=healthy_sources,
            total_sources=total_sources,
        )
