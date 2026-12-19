"""V1.7 tests: broad ingestion decoupling, announcement fan-out, Pairwise LTR, and multi-job comparison."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import FilterRules, Settings
from app.db.schemas import JobOut, NormalizedJob
from app.main import create_app
from app.pipeline.filters import matches_digest_preferences, should_keep_job
from app.pipeline.ltr import DEFAULT_PRIOR_WEIGHTS, train_pairwise_ltr


def make_client(tmp_path: Path) -> TestClient:
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        "preferred_locations: [河南, 西安]\npreferred_categories: []\n"
        "positive_keywords: [招聘]\nnegative_keywords: [拟聘用, 接听客服]\n",
        encoding="utf-8",
    )
    cfg = Settings(
        database_path=str(tmp_path / "v17.db"),
        rules_path=str(rules_file),
        scheduler_enabled=False,
        push_channel="none",
        embedding_provider="local",
    )
    return TestClient(create_app(cfg))


def test_broad_ingestion_vs_digest_preference_decoupling() -> None:
    rules = FilterRules(
        preferred_locations=["河南", "西安"],
        negative_keywords=["拟聘用", "接听客服"],
        positive_keywords=["招聘"],
    )
    shanghai_job = NormalizedJob(
        dedup_key="iguopin:sh1",
        source="iguopin",
        title="成方金融科技 2027 校招后端研发",
        company="成方金融科技",
        category="银行",
        location="上海",
        url="https://example.com/sh1",
    )
    # V1.7 ingestion keeps valid nationwide/Shanghai job (does NOT hard-drop by preferred_locations)
    keep, reason = should_keep_job(shanghai_job, rules, apply_preferences=False)
    assert keep and reason == "ok"

    # Noise is still strictly dropped at ingestion
    noise = shanghai_job.model_copy(update={"title": "中国移动 10086 接听客服"})
    keep_n, _ = should_keep_job(noise, rules, apply_preferences=False)
    assert not keep_n

    # Digest push still respects preferred_locations unless bookmarked (saved)
    job_out = JobOut(
        id=1,
        dedup_key="iguopin:sh1",
        source="iguopin",
        external_id="sh1",
        title=shanghai_job.title,
        company=shanghai_job.company,
        category="银行",
        location="上海",
        publish_date="2026-12-16",
        deadline="2027-01-20",
        url=shanghai_job.url,
        tags=[],
        user_status="new",
        notes="",
        first_seen_at="2026-12-16T00:00:00Z",
        last_seen_at="2026-12-16T00:00:00Z",
    )
    assert not matches_digest_preferences(job_out, rules)
    assert matches_digest_preferences(job_out.model_copy(update={"user_status": "saved"}), rules)
    assert matches_digest_preferences(job_out.model_copy(update={"location": "陕西·西安"}), rules)


def test_pairwise_ltr_learns_weights_with_safe_bounds() -> None:
    # Construct synthetic user preference where city & quality strongly separate positive vs negative
    samples = [
        ({"direction": 0.6, "semantic": 0.5, "skill": 0.4, "city": 1.0, "quality": 0.9, "rrf": 0.7, "edu_major": 0.5, "channel": 0.8}, 3.0),
        ({"direction": 0.5, "semantic": 0.5, "skill": 0.3, "city": 1.0, "quality": 0.85, "rrf": 0.6, "edu_major": 0.5, "channel": 0.7}, 2.0),
        ({"direction": 0.7, "semantic": 0.6, "skill": 0.5, "city": 1.0, "quality": 0.8, "rrf": 0.7, "edu_major": 0.4, "channel": 0.7}, 2.0),
        ({"direction": 0.8, "semantic": 0.7, "skill": 0.6, "city": 0.0, "quality": 0.3, "rrf": 0.4, "edu_major": 0.4, "channel": 0.3}, -2.0),
        ({"direction": 0.9, "semantic": 0.8, "skill": 0.6, "city": 0.0, "quality": 0.2, "rrf": 0.4, "edu_major": 0.3, "channel": 0.2}, -2.0),
        ({"direction": 0.7, "semantic": 0.7, "skill": 0.5, "city": 0.0, "quality": 0.25, "rrf": 0.3, "edu_major": 0.3, "channel": 0.3}, -1.5),
    ]
    res = train_pairwise_ltr(samples)
    assert res.calibrated is True
    assert res.pair_count >= 9
    assert res.loss_after < res.loss_before
    assert res.acc_after >= res.acc_before
    # City weight should increase relative to prior, and total stays ~100
    assert res.weights["city"] > DEFAULT_PRIOR_WEIGHTS["city"]
    assert abs(sum(res.weights.values()) - 100.0) < 0.2


def test_announcement_expand_ltr_api_and_compare(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    assert client.post("/api/jobs/seed-demo").status_code == 200
    jobs = client.get("/api/jobs").json()["items"]
    parent_id = jobs[0]["id"]

    # 1. Announcement-to-position expansion (idempotent)
    exp = client.post(
        f"/api/jobs/{parent_id}/expand",
        json={
            "items": [
                {
                    "title": "X001 系统建设类研发岗",
                    "place": "西安",
                    "location": "校园招聘 · 第 6 行",
                    "sheet": "校园招聘-岗位信息表",
                    "text": "岗位：X001 系统建设类研发岗；专业：计算机科学与技术；学历：硕士",
                },
                {
                    "title": "X002 人工智能算法岗",
                    "place": "郑州",
                    "location": "校园招聘 · 第 7 行",
                    "sheet": "校园招聘-岗位信息表",
                    "text": "岗位：X002 人工智能算法岗；专业：人工智能；学历：硕士",
                },
            ]
        },
    )
    assert exp.status_code == 200
    assert exp.json()["inserted"] == 2

    # Second expand with same rows must be idempotent (0 inserted, 2 updated)
    exp2 = client.post(
        f"/api/jobs/{parent_id}/expand",
        json={
            "items": [
                {
                    "title": "X001 系统建设类研发岗",
                    "place": "西安",
                    "location": "校园招聘 · 第 6 行",
                    "sheet": "校园招聘-岗位信息表",
                    "text": "岗位：X001 系统建设类研发岗",
                }
            ]
        },
    )
    assert exp2.json()["inserted"] == 0 and exp2.json()["updated"] == 1

    # 2. Label several jobs and train LTR via API
    all_jobs = client.get("/api/jobs?page_size=20").json()["items"]
    client.patch(f"/api/jobs/{all_jobs[0]['id']}", json={"user_status": "applied"})
    client.patch(f"/api/jobs/{all_jobs[1]['id']}", json={"user_status": "saved"})
    client.patch(f"/api/jobs/{all_jobs[2]['id']}", json={"user_status": "ignored"})
    client.patch(f"/api/jobs/{all_jobs[3]['id']}", json={"user_status": "ignored"})

    profile = {
        "degree": "硕士",
        "major": "计算机科学与技术",
        "graduation": "2027",
        "roles": "AI 算法与软件研发",
        "skills": "Python、Java",
        "cities": "西安、北京",
        "industries": ["央国企", "银行"],
        "channel": "校园招聘",
    }
    tr = client.post("/api/recommendations/ltr/train", json={"profile": profile})
    assert tr.status_code == 200
    assert tr.json()["calibrated"] is True
    assert tr.json()["pair_count"] >= 4

    # Rank using strategy="ltr"
    rk = client.post(
        "/api/recommendations/rank",
        json={"profile": profile, "strategy": "ltr", "personalize": True},
    )
    assert rk.status_code == 200
    assert rk.json()["meta"]["ltr_calibrated"] is True
    assert "features" in rk.json()["items"][0]["match"]

    # Reset LTR
    rst = client.post("/api/recommendations/ltr/train", json={"reset": True})
    assert rst.status_code == 200 and rst.json()["calibrated"] is False

    # 3. Multi-job comparison matrix & consent guard on AI compare advice
    cmp_res = client.post(
        "/api/recommendations/compare",
        json={"profile": profile, "job_ids": [all_jobs[0]["id"], all_jobs[1]["id"]]},
    )
    assert cmp_res.status_code == 200
    cmp_data = cmp_res.json()
    assert len(cmp_data["items"]) == 2
    assert cmp_data["highlights"]["best_score_id"] in (all_jobs[0]["id"], all_jobs[1]["id"])
    assert "待对比岗位" in cmp_data["advice_preview"]

    # Without consent -> 422
    no_consent = client.post(
        "/api/recommendations/compare/advice",
        json={"text": cmp_data["advice_preview"], "consent": False},
    )
    assert no_consent.status_code == 422
