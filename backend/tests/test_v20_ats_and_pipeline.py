"""V2.0 tests: pipeline stages, upcoming interview calendar ICS, digest events, and Resume ATS diagnosis/tailoring."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import Database
from app.main import create_app
from app.notify.channels import NoopNotifier
from app.notify.digest import run_digest


def _make_client(tmp_path: Path, **cfg_overrides) -> TestClient:
    cfg = Settings(
        database_path=str(tmp_path / "v20.db"),
        enable_scheduler=False,
        llm_model=cfg_overrides.get("llm_model", ""),
        llm_api_key=cfg_overrides.get("llm_api_key", ""),
        llm_base_url=cfg_overrides.get("llm_base_url", ""),
    )
    app = create_app(cfg)
    return TestClient(app)


def test_legacy_db_additive_migration_preserves_rows(tmp_path: Path) -> None:
    """Old V1.9 jobs table missing pipeline_stage/next_event columns migrates cleanly."""
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE jobs (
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
            notes TEXT DEFAULT '',
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            notified_new_at TEXT DEFAULT '',
            notified_deadline_stage INTEGER NOT NULL DEFAULT 0,
            raw_json TEXT DEFAULT '{}'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO jobs (dedup_key, source, title, url, first_seen_at, last_seen_at)
        VALUES ('k1', 'manual', '国家电网计算机岗', 'https://example.com/1', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')
        """
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    with db.connect() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(jobs)").fetchall()}
        row = c.execute("SELECT title, pipeline_stage, next_event_at, next_event_title FROM jobs").fetchone()
    assert {"pipeline_stage", "next_event_at", "next_event_title"}.issubset(cols)
    assert row["title"] == "国家电网计算机岗"
    assert row["pipeline_stage"] == ""
    assert row["next_event_at"] == ""


def test_pipeline_stage_events_ics_export_and_digest(tmp_path: Path) -> None:
    """Pipeline stage updates stats, exposes upcoming events, exports RFC5545 .ics, and alerts digest."""
    with _make_client(tmp_path) as client:
        today = date.today()
        tomorrow = (today + timedelta(days=1)).isoformat()
        dl = (today + timedelta(days=10)).isoformat()

        r = client.post(
            "/api/jobs/manual",
            json={
                "title": "中国工商银行软件开发中心 2027 校招",
                "company": "中国工商银行",
                "category": "银行",
                "location": "西安",
                "deadline": dl,
                "url": "https://example.com/icbc",
                "notes": "投递完成",
            },
        )
        assert r.status_code == 201
        job_id = r.json()["id"]

        # Setting pipeline_stage on a saved job auto-promotes user_status to applied
        p = client.patch(
            f"/api/jobs/{job_id}",
            json={
                "pipeline_stage": "笔试",
                "next_event_at": f"{tomorrow}T14:30",
                "next_event_title": "工行科技岗统一在线笔试",
            },
        )
        assert p.status_code == 200
        body = p.json()
        assert body["user_status"] == "applied"
        assert body["pipeline_stage"] == "笔试"
        assert body["next_event_at"] == f"{tomorrow} 14:30"
        assert body["next_event_title"] == "工行科技岗统一在线笔试"

        stats = client.get("/api/stats").json()
        assert stats["applied_count"] == 1
        assert stats["interview_count"] == 1
        assert stats["upcoming_events_count"] == 1

        evs = client.get("/api/jobs/events?days=14").json()
        assert len(evs) == 1
        assert evs[0]["job_id"] == job_id
        assert evs[0]["urgent_48h"] is True
        assert evs[0]["pipeline_stage"] == "笔试"

        # RFC 5545 ICS calendar export
        ics_resp = client.get("/api/jobs/calendar.ics")
        assert ics_resp.status_code == 200
        assert "text/calendar" in ics_resp.headers["content-type"]
        ics = ics_resp.text
        assert "BEGIN:VCALENDAR" in ics
        assert "BEGIN:VEVENT" in ics
        assert "TRIGGER:-PT2H" in ics
        assert "工行科技岗统一在线笔试" in ics
        assert "END:VCALENDAR" in ics

        # CSV & Markdown exports include pipeline_stage & next_event
        csv_text = client.get("/api/jobs/export?status=tracked&fmt=csv").text
        assert "投递环节" in csv_text and "笔试" in csv_text and "工行科技岗统一在线笔试" in csv_text
        md_text = client.get("/api/jobs/export?status=tracked&fmt=md").text
        assert "| 投递环节 |" in md_text and "笔试" in md_text

        # Mark job as notified for "new" so digest ONLY fires because of the upcoming exam event
        ctx = client.app.state.ctx
        ctx.repo.mark_jobs_notified(new_ids=[job_id], critical_ids=[], soon_ids=[])
        import asyncio
        digest_res = asyncio.run(
            run_digest(ctx.repo, NoopNotifier(), dry_run=True, today=today)
        )
        assert digest_res["skipped"] is False
        assert digest_res["event_count"] == 1
        assert "未来 3 天笔试 / 面试日程提醒" in str(digest_res["preview"])
        assert "工行科技岗统一在线笔试" in str(digest_res["preview"])


def test_resume_ats_diagnosis_zero_cost_pii_and_isolation(tmp_path: Path) -> None:
    """Zero-LLM ATS diagnosis scores canvas elements, masks PII, flags unquantified lines & overflow."""
    with _make_client(tmp_path) as client:
        r1 = client.post(
            "/api/jobs/manual",
            json={
                "title": "中国移动研究院 AI 大模型与 Python 后端研发岗",
                "company": "中国移动研究院",
                "category": "央国企",
                "location": "北京",
                "deadline": (date.today() + timedelta(days=12)).isoformat(),
                "url": "https://example.com/cmcc-ai",
                "tags": ["硕士及以上", "Python", "大模型", "RAG", "Redis", "Docker"],
            },
        )
        job1 = r1.json()["id"]

        # Create a second job with a doctor requirement to verify strict per-job isolation
        r2 = client.post(
            "/api/jobs/manual",
            json={
                "title": "某研究所博士后科研岗",
                "company": "某研究所",
                "category": "事业编",
                "url": "https://example.com/phd-only",
                "tags": ["博士"],
            },
        )
        job2 = r2.json()["id"]
        with client.app.state.ctx.db.connect() as conn:
            conn.execute(
                "INSERT INTO job_analysis (job_id, fingerprint, result) VALUES (?, 'fp2', ?)",
                (job2, json.dumps({"facts": [{"field": "学历", "value": "博士研究生"}]}, ensure_ascii=False)),
            )

        elements = [
            {"id": "n1", "kind": "text", "slot": "name", "x": 40, "y": 30, "w": 200, "h": 40, "fontSize": 26, "text": "张明远"},
            {"id": "c1", "kind": "text", "x": 40, "y": 80, "w": 400, "h": 26, "text": "手机：13812345678  邮箱：mingyuan@test.edu.cn"},
            {"id": "h1", "kind": "heading", "x": 40, "y": 130, "w": 300, "h": 28, "text": "教育背景"},
            {"id": "e1", "kind": "text", "x": 40, "y": 165, "w": 600, "h": 48, "text": "2024.09-2027.06 计算机科学与技术 硕士研究生 CET-6 560"},
            {"id": "h2", "kind": "heading", "x": 40, "y": 240, "w": 300, "h": 28, "text": "项目经历"},
            {
                "id": "p1",
                "kind": "text",
                "x": 40,
                "y": 280,
                "w": 660,
                "h": 140,
                "text": (
                    "• 主导基于 **Python** 与 FastAPI 的多路检索系统，将 **RAG** 召回率提升 26%，响应耗时降低 40ms。\n"
                    "• 负责日常接口开发和页面维护，参与团队代码评审与文档编写工作。"
                ),
            },
            # Intentionally overflowing element beyond A4_HEIGHT (1123)
            {"id": "ov1", "kind": "text", "x": 40, "y": 1090, "w": 400, "h": 60, "text": "补充说明"},
        ]

        res = client.post(
            "/api/resumes/diagnose",
            json={"job_id": job1, "elements": elements},
        )
        assert res.status_code == 200
        d = res.json()
        assert 0 <= d["overall_score"] <= 100
        assert "Python" in d["matched_keywords"]
        assert "大模型/LLM" in d["matched_keywords"]
        assert "Redis/缓存" in d["missing_keywords"]
        assert "Docker/容器" in d["missing_keywords"]
        assert d["layout"]["overflow_count"] == 1
        assert d["layout"]["bold_spans"] == 2
        # Unquantified line flagged cleanly
        assert any("日常接口开发" in b for b in d["quant_stats"]["weak_bullets"])
        # Job2's PhD requirement must NOT leak into Job1
        deg_check = next(c for c in d["requirement_checks"] if c["item"] == "学历要求")
        assert deg_check["status"] == "matched"
        assert "博士" not in deg_check["detail"]
        # PII strictly masked in AI prompt preview
        preview = d["ai_prompt_preview"]
        assert "13812345678" not in preview
        assert "mingyuan@test.edu.cn" not in preview
        assert "张明远" not in preview
        assert "[已遮盖手机号]" in preview
        assert "[已遮盖邮箱]" in preview


def test_resume_tailor_ai_consent_and_mocked_llm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AI tailoring requires explicit consent, returns structured STAR bullets, and logs monitor telemetry."""
    with _make_client(
        tmp_path,
        llm_model="deepseek-chat",
        llm_api_key="test-key",
        llm_base_url="https://api.deepseek.com/v1",
    ) as client:
        job_id = client.post(
            "/api/jobs/manual",
            json={"title": "国家电网信息通信研发岗", "url": "https://example.com/sgcc"},
        ).json()["id"]

        # Without consent -> 422
        no_consent = client.post(
            "/api/resumes/tailor/ai",
            json={"job_id": job_id, "text": "脱敏简历内容测试至少十个字以上", "consent": False},
        )
        assert no_consent.status_code == 422

        class _FakeResp:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "usage": {"total_tokens": 312},
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "summary": "项目架构清晰，建议前置网络与数据库调优证据。",
                                        "rewritten_bullets": [
                                            "主导 **Python / SQL** 高可用服务设计，通过索引优化将慢查询耗时降低 [请补充实际数值]。",
                                            "基于 **Linux** 部署容错采集调度任务，保障 13 个公开源稳定运行。",
                                            "构建可复现离线评测集，量化召回指标并输出技术复盘文档。",
                                        ],
                                        "skill_highlights": "Python、SQL/MySQL、计算机网络、Linux、信息安全",
                                        "caution": "请核对国家电网公告的专业代码与英语六级要求。",
                                    },
                                    ensure_ascii=False,
                                )
                            }
                        }
                    ],
                }

        class _FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, **kwargs):
                return _FakeResp()

        monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)

        ok = client.post(
            "/api/resumes/tailor/ai",
            json={
                "job_id": job_id,
                "text": "【目标岗位】国家电网信息通信研发岗\n【脱敏后的当前简历正文】硕士研究生，Python/SQL 项目开发",
                "consent": True,
            },
        )
        assert ok.status_code == 200
        out = ok.json()
        assert len(out["rewritten_bullets"]) == 3
        assert "Python" in out["skill_highlights"]

        # Verify telemetry logged in analysis_events
        with client.app.state.ctx.db.connect() as conn:
            ev = conn.execute(
                "SELECT source, model, status, tokens FROM analysis_events ORDER BY id DESC LIMIT 1"
            ).fetchone()
        assert ev["source"] == "简历定制"
        assert ev["status"] == "ok"
        assert ev["tokens"] == 312
