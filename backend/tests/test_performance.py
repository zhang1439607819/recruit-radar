"""Result contracts for indexed lists, dashboard aggregation and ranking."""
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from app.db.database import Database
from app.db.repository import JobRepository, stale_cutoff_str
from app.pipeline.embeddings import concept_matcher


def test_dashboard_and_list_boundaries(tmp_path):
    db = Database(tmp_path / "jobs.db")
    repo = JobRepository(db)
    today = date(2026, 12, 29)
    assert repo.get_stats(today).total_jobs == 0
    assert repo.get_stats(today).by_category == {}

    def day(n):
        return (today + timedelta(days=n)).isoformat()

    with db.connect() as conn:
        def add(key, deadline, status="new", category="银行", published="", event="", stage=""):
            conn.execute(
                """INSERT INTO jobs(dedup_key,source,title,url,first_seen_at,last_seen_at,
                   deadline,user_status,category,publish_date,next_event_at,pipeline_stage)
                   VALUES (?, 'test', ?, '', ?, ?, ?, ?, ?, ?, ?, ?)""",
                (key, key, day(0), day(0), deadline, status, category, published, event, stage),
            )

        add("one", day(3), "saved")
        add("two", day(3))
        add("today", day(0))
        add("week", day(7), category="其他")
        add("later", day(8), event=day(8))
        add("pending", "", published=stale_cutoff_str(today))
        add("stale", "", "saved", "旧", "2020-01-01")
        add("past", day(-1), "applied", "旧", event=day(7) + "T12:00", stage="一面")
        add("ignored", day(1), "ignored", event=day(0))
        add("unknown", "待定", category="未知")

    stats = repo.get_stats(today)
    assert stats.total_jobs == stats.new_today == 6
    assert stats.by_category == {"银行": 5, "其他": 1}
    assert stats.expired_count == 2
    assert (stats.urgent_3d, stats.soon_7d) == (3, 4)
    assert (stats.saved_count, stats.applied_count) == (2, 1)
    assert stats.interview_count == stats.upcoming_events_count == 1

    latest = repo.list_jobs(category="银行", today=today, page_size=2)
    assert latest.total == 5
    assert [j.title for j in latest.items] == ["pending", "later"]
    urgent = repo.list_jobs(only_urgent=True, sort_by="deadline", today=today)
    assert [j.title for j in urgent.items] == ["today", "one", "two", "week"]


def test_concept_matching_is_request_local():
    backend = concept_matcher("Spring Boot 后端开发")
    assert backend("Spring Boot 后端开发")
    assert concept_matcher("")("Spring Boot 后端开发") == ""
    assert backend("无关文本") == ""


def test_lexical_scores_across_processes():
    code = """
from app.pipeline.retrieval import _tfidf_similarities
docs = [f'Python后端开发{i} 单位{i%17} 银行 上海 计算机' for i in range(100)]
print(_tfidf_similarities('后端开发 Python', docs))
"""
    def scores(seed):
        return subprocess.check_output(
            [sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "PYTHONHASHSEED": seed},
        )

    assert scores("1") == scores("2")
