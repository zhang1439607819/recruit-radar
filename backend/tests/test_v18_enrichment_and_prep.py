"""V1.8 tests: zero-cost batch enrichment, tracker export, and grounded interview PrepKit."""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.db.schemas import NormalizedJob
from app.main import create_app
from app.pipeline.enrichment import run_batch_enrichment


def _make_app(tmp_path: Path):
    cfg = Settings(
        database_path=str(tmp_path / "v18.db"),
        rules_path=str(Path(__file__).resolve().parents[2] / "rules" / "rules.yaml"),
        enable_scheduler=False,
        embedding_provider="local",
    )
    return create_app(cfg)


def test_batch_enrichment_backfills_deadline_and_preserves_model_analysis(tmp_path: Path):
    app = _make_app(tmp_path)
    future_dl = (date.today() + timedelta(days=25)).isoformat()
    with TestClient(app) as client:
        ctx = app.state.ctx
        ctx.repo.upsert_jobs(
            [
                NormalizedJob(
                    dedup_key="ncss:v18_enrich_1",
                    source="ncss",
                    external_id="v18_enrich_1",
                    title="国家电网信息通信公司 后端开发工程师",
                    company="国家电网信息通信有限公司",
                    category="央国企",
                    location="北京",
                    deadline="",
                    url="https://job.ncss.cn/student/jobs/v18_enrich_1/detail.html",
                    tags=["电网", "校招"],
                ),
                NormalizedJob(
                    dedup_key="ncss:v18_enrich_2",
                    source="ncss",
                    external_id="v18_enrich_2",
                    title="精简标题测试岗位",
                    company="测试单位",
                    category="央国企",
                    location="西安",
                    deadline="",
                    url="https://job.ncss.cn/student/jobs/v18_enrich_2/detail.html",
                ),
                NormalizedJob(
                    dedup_key="ncss:v18_enrich_model",
                    source="ncss",
                    external_id="v18_enrich_model",
                    title="已有模型分析的岗位",
                    company="中国银行软件中心",
                    category="银行",
                    location="上海",
                    deadline="",
                    url="https://job.ncss.cn/student/jobs/v18_enrich_model/detail.html",
                ),
            ]
        )
        jobs = ctx.repo.list_jobs(page_size=20).items
        by_ext = {j.external_id: j for j in jobs}
        j1 = by_ext["v18_enrich_1"]
        j_model = by_ext["v18_enrich_model"]

        # Seed an existing paid model analysis on j_model that MUST NOT be overwritten
        with ctx.db.connect() as conn:
            conn.execute(
                "INSERT INTO job_analysis(job_id, fingerprint, result) VALUES (?, ?, ?)",
                (
                    j_model.id,
                    "fp_model_keep",
                    json.dumps({"model": "deepseek-chat", "facts": [], "text": "原有模型解析"}),
                ),
            )

        async def fake_fetch(url: str) -> str:
            if "v18_enrich_1" in url:
                return (
                    f"岗位：国家电网信息通信公司 后端开发工程师\n职位详情\n"
                    f"学历要求：硕士研究生及以上。\n"
                    f"专业要求：0812计算机科学与技术、0835软件工程。\n"
                    f"技能要求：熟悉 Python、MySQL、Redis、Linux 与分布式架构。\n"
                    f"报名截止时间：{future_dl} 18:00。"
                )
            return "精简标题测试岗位\n职位详情\n精简标题测试岗位"

        res = asyncio.run(
            run_batch_enrichment(
                ctx,
                limit=10,
                only_missing_deadline=True,
                fetcher=fake_fetch,
            )
        )
        assert res["attempted"] == 2  # j_model already has job_analysis, skipped
        assert res["enriched"] == 1
        assert res["deadlines_backfilled"] == 1
        assert res["skipped_sparse"] == 1
        assert res["vectors_updated"] == 1

        # Verify deadline was safely backfilled and model analysis stayed intact
        refreshed = ctx.repo.get_job(j1.id)
        assert refreshed is not None
        assert refreshed.deadline == future_dl
        with ctx.db.connect() as conn:
            row_m = conn.execute(
                "SELECT fingerprint FROM job_analysis WHERE job_id=?", (j_model.id,)
            ).fetchone()
            assert row_m["fingerprint"] == "fp_model_keep"

        st = client.get("/api/jobs/enrich/status")
        assert st.status_code == 200
        body = st.json()
        assert body["active_total"] == 3
        assert body["analyzed_total"] == 2
        assert body["missing_deadline_total"] == 2


def test_export_jobs_csv_and_markdown_formula_safe(tmp_path: Path):
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        ctx = app.state.ctx
        ctx.repo.upsert_jobs(
            [
                NormalizedJob(
                    dedup_key="manual:exp1",
                    source="manual",
                    external_id="exp1",
                    title="=HYPERLINK(\"http://evil\",\"研发岗\")",
                    company="中行软件中心",
                    category="银行",
                    location="西安",
                    deadline="2027-03-01",
                    url="https://www.boc.cn/aboutboc/bi4/test.html",
                )
            ]
        )
        jid = ctx.repo.list_jobs().items[0].id
        ctx.repo.update_job(jid, user_status="saved", notes="重点准备算法+MySQL")

        r_csv = client.get("/api/jobs/export?status=tracked&fmt=csv")
        assert r_csv.status_code == 200
        assert r_csv.content.startswith(b"\xef\xbb\xbf")
        csv_text = r_csv.content.decode("utf-8-sig")
        assert "'=HYPERLINK" in csv_text
        assert "想投递" in csv_text

        r_md = client.get("/api/jobs/export?status=tracked&fmt=md")
        assert r_md.status_code == 200
        md_text = r_md.text
        assert "# 求职雷达投递跟踪表" in md_text
        assert "中行软件中心" in md_text


def test_grounded_prep_kit_and_pii_sanitization(tmp_path: Path):
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        ctx = app.state.ctx
        ctx.repo.upsert_jobs(
            [
                NormalizedJob(
                    dedup_key="iguopin:prep_grid_1",
                    source="iguopin",
                    external_id="prep_grid_1",
                    title="国家电网数字科技公司 后端与AI研发岗",
                    company="国网数字科技控股有限公司",
                    category="央国企",
                    location="北京",
                    deadline=(date.today() + timedelta(days=5)).isoformat(),
                    url="https://www.iguopin.com/job/detail?id=prep_grid_1",
                    tags=["电网", "校招", "Python", "Redis"],
                )
            ]
        )
        jid = ctx.repo.list_jobs().items[0].id
        with ctx.db.connect() as conn:
            conn.execute(
                "INSERT INTO job_analysis(job_id, fingerprint, result) VALUES (?, ?, ?)",
                (
                    jid,
                    "fp_prep_1",
                    json.dumps(
                        {
                            "model": "",
                            "text": "负责电力调度微服务后端开发，熟悉 Python、MySQL、Kubernetes 与 Redis。",
                            "facts": [
                                {
                                    "field": "岗位职责",
                                    "value": "负责电力调度微服务后端开发",
                                    "quote": "负责电力调度微服务后端开发",
                                    "position": "",
                                },
                                {
                                    "field": "技能",
                                    "value": "熟悉 Python、MySQL、Kubernetes 与 Redis",
                                    "quote": "熟悉 Python、MySQL、Kubernetes 与 Redis",
                                    "position": "",
                                },
                            ],
                        },
                        ensure_ascii=False,
                    ),
                ),
            )

        res = client.post(
            f"/api/recommendations/{jid}/prep",
            json={
                "profile": {
                    "degree": "硕士",
                    "major": "计算机科学与技术",
                    "graduation": "2027",
                    "roles": "后端开发、AI研发",
                    "skills": "Python、MySQL、FastAPI",
                    "cities": "北京、西安",
                    "industries": ["央国企"],
                    "channel": "校园招聘",
                    "projects": "求职雷达多路召回系统，联系 13812345678 / test@example.com",
                    "experience": "实验室后端实习，身份证 110101199901011234",
                }
            },
        )
        assert res.status_code == 200
        kit = res.json()
        assert kit["track"] == "电网计算机校招"
        assert "Python" in kit["resume_alignment"]["matched_skills"]
        assert len(kit["exam_syllabus"]) == 3
        assert len(kit["interview_questions"]) >= 4
        assert any("电力调度微服务" in q["question"] for q in kit["interview_questions"])
        assert "13812345678" not in kit["ai_preview"]
        assert "test@example.com" not in kit["ai_preview"]
        assert "110101199901011234" not in kit["ai_preview"]
        assert "[已遮盖手机号]" in kit["ai_preview"]

        # AI refinement strictly requires explicit consent=True
        r_no_consent = client.post(
            f"/api/recommendations/{jid}/prep/ai",
            json={"text": kit["ai_preview"], "consent": False},
        )
        assert r_no_consent.status_code == 422
