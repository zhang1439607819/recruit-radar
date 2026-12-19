"""V1.6 tests: pluggable embeddings, incremental vector cache, multi-channel RRF, feedback & benchmark."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.db.database import Database
from app.main import create_app
from app.pipeline.embeddings import (
    EmbeddingEngine,
    JobVectorCache,
    LOCAL_DIMS,
    cosine_similarity,
    encode_hybrid_local,
    pack_vector,
    unpack_vector,
)
from app.pipeline.eval_benchmark import run_benchmark
from app.pipeline.retrieval import PersonProfile, rank_candidates


def make_client(tmp_path: Path) -> TestClient:
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        "preferred_locations: []\npreferred_categories: []\n"
        "positive_keywords: [招聘]\nnegative_keywords: [拟聘用]\n",
        encoding="utf-8",
    )
    cfg = Settings(
        database_path=str(tmp_path / "v16.db"),
        rules_path=str(rules_file),
        scheduler_enabled=False,
        push_channel="none",
        embedding_provider="local",
    )
    return TestClient(create_app(cfg))


def test_vector_pack_unpack_and_hybrid_encoder() -> None:
    v1 = encode_hybrid_local("翻译 外事笔译")
    v2 = encode_hybrid_local("英文译审与涉外口译专员")
    v3 = encode_hybrid_local("土木工程桥梁隧道施工")
    assert len(v1) == LOCAL_DIMS
    blob = pack_vector(v1)
    assert len(blob) == LOCAL_DIMS * 4
    restored = unpack_vector(blob)
    assert abs(cosine_similarity(v1, restored) - 1.0) < 1e-5
    assert cosine_similarity(v1, v2) > 0.35
    assert cosine_similarity(v1, v2) > cosine_similarity(v1, v3)


def test_embedding_provider_graceful_fallback(tmp_path: Path) -> None:
    cfg = Settings(
        database_path=str(tmp_path / "fb.db"),
        scheduler_enabled=False,
        embedding_provider="openai",
        embedding_base_url="",
        embedding_model="",
    )
    eng = EmbeddingEngine(cfg)
    assert eng.status.active_backend == "hybrid-local"
    assert eng.status.fallback_reason != ""
    vecs = eng.encode(["后端开发工程师"])
    assert len(vecs) == 1 and len(vecs[0]) == LOCAL_DIMS


def test_incremental_sqlite_vector_cache(tmp_path: Path) -> None:
    db = Database(tmp_path / "cache.db")
    cfg = Settings(
        database_path=str(tmp_path / "cache.db"),
        scheduler_enabled=False,
        embedding_provider="local",
    )
    with db.connect() as conn:
        for jid, title in [(1, "Java 后端研发工程师"), (2, "临床内科医师"), (3, "英文译审岗")]:
            conn.execute(
                """INSERT INTO jobs (id, dedup_key, source, title, url, first_seen_at, last_seen_at)
                   VALUES (?, ?, 'iguopin', ?, ?, '2026-12-16T00:00:00Z', '2026-12-16T00:00:00Z')""",
                (jid, f"k:{jid}", title, f"https://example.com/{jid}"),
            )

    engine = EmbeddingEngine(cfg)
    cache = JobVectorCache(db, engine)

    # Round 1: cold start -> 3 misses
    vecs1, st1 = cache.get_or_compute({1: "Java 后端研发工程师", 2: "临床内科医师", 3: "英文译审岗"})
    assert st1.cache_hits == 0 and st1.cache_misses == 3
    assert len(vecs1) == 3

    # Round 2: identical content -> 100% cache hits
    vecs2, st2 = cache.get_or_compute({1: "Java 后端研发工程师", 2: "临床内科医师", 3: "英文译审岗"})
    assert st2.cache_hits == 3 and st2.cache_misses == 0
    assert abs(cosine_similarity(vecs1[1], vecs2[1]) - 1.0) < 1e-5

    # Round 3: job 2 updated -> only 1 miss, 2 hits
    _, st3 = cache.get_or_compute({1: "Java 后端研发工程师", 2: "心血管内科主治医师 急诊", 3: "英文译审岗"})
    assert st3.cache_hits == 2 and st3.cache_misses == 1

    # Deleting job 3 cascades vector row removal
    with db.connect() as conn:
        conn.execute("DELETE FROM jobs WHERE id = 3")
        rem = conn.execute("SELECT COUNT(*) FROM job_embeddings").fetchone()[0]
    assert rem == 2


def test_multichannel_rrf_oov_and_feedback_invariants() -> None:
    prof = PersonProfile(
        degree="硕士",
        major="",
        graduation="2027",
        roles="翻译",
        skills="",
        cities="西安",
        industries=["事业编"],
        channel="校园招聘",
    )
    jobs = [
        {
            "id": 1,
            "source": "hr_shaanxi",
            "title": "陕西省外事办英文译审与口译岗",
            "company": "陕西省人社厅",
            "category": "事业编",
            "location": "陕西·西安",
            "deadline": "2027-01-20",
            "url": "https://rst.shaanxi.gov.cn/1",
            "tags": ["校招"],
            "warnings": [],
            "requirements": {"学历": ["硕士及以上"], "岗位职责": ["负责外事英文译审与口译"]},
        },
        {
            "id": 2,
            "source": "hr_shaanxi",
            "title": "陕西省交通厅桥梁土木工程师",
            "company": "陕西省人社厅",
            "category": "事业编",
            "location": "陕西·西安",
            "deadline": "2027-01-20",
            "url": "https://rst.shaanxi.gov.cn/2",
            "tags": ["校招"],
            "warnings": [],
            "requirements": {"学历": ["博士"], "岗位职责": ["负责桥梁施工管理"]},
        },
    ]

    ranked, meta = rank_candidates(jobs, prof, strategy="multi_stage", feedback=[], personalize=False)
    top = ranked[0]
    assert top["id"] == 1
    assert "semantic" in top["match"]["recall_hits"]
    assert "city" in top["match"]["recall_hits"]
    assert top["match"]["rrf_score"] > 0
    assert "缺少岗位方向依据" not in top["match"]["checks"]
    assert meta["channel_counts"]["semantic"] >= 1

    # Hard degree conflict must be isolated to blocked
    conflict = next(x for x in ranked if x["id"] == 2)
    assert any("学历要求" in b for b in conflict["match"]["blocked"])

    # Self-excluded behavior feedback invariant: bookmarking id=1 must NOT boost id=1
    base_score = top["match"]["score"]
    ranked_self, _ = rank_candidates(
        jobs,
        prof,
        strategy="multi_stage",
        feedback=[{"id": 1, "title": "陕西省外事办英文译审与口译岗", "user_status": "saved"}],
        personalize=True,
    )
    assert next(x for x in ranked_self if x["id"] == 1)["match"]["score"] == base_score

    # Bounded ±5 adjustment with many applied similar jobs
    many_applied = [
        {"id": 100 + i, "title": "同声传译与外事笔译专员", "user_status": "applied"}
        for i in range(40)
    ]
    ranked_fb, _ = rank_candidates(
        jobs, prof, strategy="multi_stage", feedback=many_applied, personalize=True
    )
    boosted = next(x for x in ranked_fb if x["id"] == 1)
    assert 0 < boosted["match"]["feedback_delta"] <= 5


def test_heldout_benchmark_v16_beats_baselines() -> None:
    report = run_benchmark()
    s = report["strategies"]
    assert report["query_count"] >= 20
    assert report["oov_query_count"] >= 6
    assert s["multi_stage"]["recall_at_3"] > s["semantic"]["recall_at_3"] > s["basic"]["recall_at_3"]
    assert s["multi_stage"]["ndcg_at_5"] > s["semantic"]["ndcg_at_5"] > s["basic"]["ndcg_at_5"]
    assert s["multi_stage"]["oov_recall_at_3"] > s["semantic"]["oov_recall_at_3"]
    assert len(report["by_source"]) >= 7
    # Relative ordering alone can pass when all three strategies regress.
    floors = {"recall_at_3": 0.964, "ndcg_at_5": 0.982, "oov_recall_at_3": 0.929}
    for metric, minimum in floors.items():
        actual = s["multi_stage"][metric]
        assert round(actual, 3) >= minimum, f"{metric}: {actual} < {minimum}"


def test_v16_recommend_endpoints_cache_logs_and_feedback(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    assert client.post("/api/jobs/seed-demo").status_code == 200

    # Manual rebuild warms cache
    reb = client.post("/api/recommendations/embeddings/rebuild")
    assert reb.status_code == 200
    reb_data = reb.json()
    assert reb_data["total"] >= 5
    assert reb_data["cache_misses"] >= 5

    # Second rebuild hits 100% cache
    reb2 = client.post("/api/recommendations/embeddings/rebuild").json()
    assert reb2["cache_hits"] == reb_data["total"]
    assert reb2["cache_misses"] == 0

    # Server-side multi-stage rank
    rank_resp = client.post(
        "/api/recommendations/rank",
        json={
            "profile": {
                "degree": "硕士",
                "major": "计算机科学与技术",
                "graduation": "2027",
                "roles": "AI 算法与软件研发",
                "skills": "Python、Java",
                "cities": "北京、上海",
                "industries": ["央国企", "银行"],
                "channel": "校园招聘",
            },
            "strategy": "multi_stage",
            "personalize": True,
            "log_run": True,
        },
    )
    assert rank_resp.status_code == 200
    payload = rank_resp.json()
    assert len(payload["items"]) >= 5
    assert payload["meta"]["cache_hits"] >= 5
    assert payload["meta"]["cache_misses"] == 0
    first_item = payload["items"][0]
    assert "channels" in first_item["match"]
    assert "rrf_score" in first_item["match"]

    # Record explicit feedback
    fb_resp = client.post(
        "/api/recommendations/feedback",
        json={
            "job_id": first_item["id"],
            "action": "useful",
            "strategy": "multi_stage",
            "score": first_item["match"]["score"],
            "channels": first_item["match"]["channels"],
            "note": "方向和城市高度吻合",
        },
    )
    assert fb_resp.status_code == 200
    assert fb_resp.json()["saved"] is True

    # Dashboard aggregates cache, runs, feedback & benchmark
    dash = client.get("/api/recommendations/dashboard")
    assert dash.status_code == 200
    d = dash.json()
    assert d["embedding_cache"]["coverage_pct"] == 100.0
    assert d["runtime"]["runs_logged"] == 1
    assert d["runtime"]["cache_hit_rate"] == 100.0
    assert d["feedback"]["useful"] == 1
    assert d["benchmark"]["strategies"]["multi_stage"]["ndcg_at_5"] > 0.9
