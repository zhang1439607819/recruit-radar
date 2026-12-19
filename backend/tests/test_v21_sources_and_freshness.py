"""V2.1 tests: university career sources, 20-source registry, and expired/stale-no-deadline freshness governance."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import FilterRules, Settings
from app.db.schemas import NormalizedJob
from app.main import create_app
from app.pipeline.filters import is_stale_without_deadline, should_keep_job
from app.sources.registry import build_source_registry
from app.sources.university_career import UniversityCareerSource


def _make_client(tmp_path: Path) -> TestClient:
    cfg = Settings(
        database_path=str(tmp_path / "v21.db"),
        enable_scheduler=False,
        push_channel="none",
        llm_model="",
        llm_api_key="",
        llm_base_url="",
    )
    return TestClient(create_app(cfg))


def test_university_career_source_parses_zzu_and_xidian_cards() -> None:
    """UniversityCareerSource extracts clean titles/dates, filters agencies & ended items."""
    zzu_html = """
    <html><body>
      <ul>
        <li>
          <a href="/campus/view/id/1020379">
            中国证券投资基金业协会 2027年度校园招聘公告 浏览次数: 101 进行中 单位：前锦网络信息 时间：2026.12.17
          </a>
        </li>
        <li>
          <a href="/campus/view/id/1020378">
            南京科远智慧科技集团股份有限公司 2027 届校园招聘简章 浏览次数: 209 进行中 单位：南京科远智慧科技集团 时间：2026.12.16
          </a>
        </li>
        <li>
          <a href="/campus/view/id/1020300">
            某已结束专场招聘公告 浏览次数: 500 已结束 单位：测试公司 时间：2026.11.01
          </a>
        </li>
      </ul>
    </body></html>
    """
    src = UniversityCareerSource(
        source_id="uni_zzu",
        display_name="郑州大学就业创业网（河南 211）",
        province="河南",
        url="https://job.zzu.edu.cn/",
        href_patterns=("/campus/view/id/",),
    )
    jobs = src.parse_html(zzu_html, "https://job.zzu.edu.cn/")
    assert len(jobs) == 2
    assert jobs[0].title == "中国证券投资基金业协会 2027年度校园招聘公告"
    assert jobs[0].publish_date == "2026-12-17"
    assert jobs[0].category == "银行"
    # Agency name '前锦网络信息' must not override board display_name
    assert jobs[0].company == "郑州大学就业创业网（河南 211）"
    assert jobs[1].company == "南京科远智慧科技集团"
    assert jobs[1].publish_date == "2026-12-16"

    xidian_html = """
    <html><body>
      <a href="https://job.xidian.edu.cn/news/view/aid/338450/tag/tzgg">
        2026-12-11 【选调生招录】2027年度陕西省面向西安电子科技大学招录选调生公告
      </a>
    </body></html>
    """
    xd_src = UniversityCareerSource(
        source_id="uni_xidian",
        display_name="西安电子科技大学就业网",
        province="陕西",
        url="https://job.xidian.edu.cn/",
        href_patterns=("/news/view/aid/",),
    )
    xd_jobs = xd_src.parse_html(xidian_html, "https://job.xidian.edu.cn/")
    assert len(xd_jobs) == 1
    assert xd_jobs[0].publish_date == "2026-12-11"
    assert xd_jobs[0].title.startswith("【选调生招录】")
    assert xd_jobs[0].category == "公务员"


def test_registry_includes_all_v21_sources() -> None:
    cfg = Settings()
    rules = FilterRules.load(cfg.resolved_rules_path())
    reg = build_source_registry(cfg, rules)
    names = set(reg.names())
    expected = {
        "iguopin",
        "ncss",
        "sasac",
        "tobacco",
        "pbc_fintech",
        "boc_official",
        "uni_zzu",
        "uni_xidian",
        "uni_sdu",
        "uni_ustc",
        "uni_csu",
        "uni_neu",
        "uni_tju",
        "uni_scut",
        "uni_hnu",
        "hr_beijing_sydw",
        "hr_shanghai_sydw",
        "hr_guangdong_sydw",
    }
    assert expected.issubset(names)
    assert len(names) >= 25


def test_freshness_filter_drops_expired_and_stale_no_deadline() -> None:
    rules = FilterRules()
    today = date(2026, 12, 17)

    # 1. Explicit future deadline is kept even if published >90 days ago
    long_open = NormalizedJob(
        dedup_key="k_open",
        source="iguopin",
        title="长期有效央企软件研发岗",
        publish_date="2026-04-01",
        deadline="2027-01-31",
        url="https://example.com/open",
    )
    ok, _ = should_keep_job(long_open, rules, today=today)
    assert ok is True

    # 2. Expired deadline is dropped
    expired = NormalizedJob(
        dedup_key="k_exp",
        source="iguopin",
        title="已截止研发岗",
        publish_date="2026-11-01",
        deadline="2026-12-10",
        url="https://example.com/exp",
    )
    ok, reason = should_keep_job(expired, rules, today=today)
    assert ok is False and reason.startswith("expired:")

    # 3. Empty deadline & publish_date > 90 days ago is dropped as stale
    stale = NormalizedJob(
        dedup_key="k_stale",
        source="boc_official",
        title="中国银行2026年春季招聘公告",
        publish_date="2026-03-11",
        deadline="",
        url="https://example.com/stale",
    )
    ok, reason = should_keep_job(stale, rules, today=today)
    assert ok is False and reason.startswith("stale_no_deadline:")

    # 4. Empty deadline & title only references past calendar year (2025)
    assert is_stale_without_deadline("", "", title="2025年度某单位招聘公告", today=today) is True
    assert is_stale_without_deadline("2026-12-10", "", title="2027届校招公告", today=today) is False


def test_repo_and_recommend_hide_and_clean_expired_and_stale_jobs(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        repo = client.app.state.ctx.repo
        today = date.today()
        fresh_pub = (today - timedelta(days=5)).isoformat()
        stale_pub = (today - timedelta(days=150)).isoformat()
        past_dl = (today - timedelta(days=3)).isoformat()
        future_dl = (today + timedelta(days=15)).isoformat()

        repo.upsert_jobs(
            [
                NormalizedJob(
                    dedup_key="v21:fresh",
                    source="uni_zzu",
                    title="新鲜 2027 计算机后端研发岗",
                    company="测试央企",
                    category="央国企",
                    location="郑州",
                    publish_date=fresh_pub,
                    deadline=future_dl,
                    url="https://example.com/fresh",
                ),
                NormalizedJob(
                    dedup_key="v21:expired",
                    source="iguopin",
                    title="已截止测试研发岗",
                    company="过期公司",
                    category="央国企",
                    location="郑州",
                    publish_date=fresh_pub,
                    deadline=past_dl,
                    url="https://example.com/expired",
                ),
                NormalizedJob(
                    dedup_key="v21:stale",
                    source="tobacco",
                    title="半年前无截止日旧公告计算机岗",
                    company="旧烟草局",
                    category="央国企",
                    location="郑州",
                    publish_date=stale_pub,
                    deadline="",
                    url="https://example.com/stale",
                ),
                NormalizedJob(
                    dedup_key="v21:saved_stale",
                    source="tobacco",
                    title="用户已收藏的旧公告",
                    company="某单位",
                    category="央国企",
                    location="郑州",
                    publish_date=stale_pub,
                    deadline="",
                    url="https://example.com/saved-stale",
                ),
            ]
        )
        # Mark one stale record as saved so we verify keep_tracked protection
        all_rows = client.get("/api/jobs?include_expired=true").json()["items"]
        saved_id = next(j["id"] for j in all_rows if j["title"] == "用户已收藏的旧公告")
        client.patch(f"/api/jobs/{saved_id}", json={"user_status": "saved"})

        # Default list & stats hide expired and >90d stale jobs
        default_list = client.get("/api/jobs").json()["items"]
        titles = [j["title"] for j in default_list]
        assert "新鲜 2027 计算机后端研发岗" in titles
        assert "已截止测试研发岗" not in titles
        assert "半年前无截止日旧公告计算机岗" not in titles

        stats = client.get("/api/stats").json()
        assert stats["total_jobs"] == 1
        assert stats["expired_count"] == 3

        # Recommendations also exclude both expired and stale-no-deadline jobs
        rec = client.post(
            "/api/recommendations/rank",
            json={"profile": {"roles": "后端开发", "cities": "郑州", "skills": "Python"}},
        ).json()
        rec_titles = [j["title"] for j in rec["items"]]
        assert "新鲜 2027 计算机后端研发岗" in rec_titles
        assert "已截止测试研发岗" not in rec_titles
        assert "半年前无截止日旧公告计算机岗" not in rec_titles

        # Cleanup deletes untracked expired + stale while keeping saved record
        cleaned = client.delete("/api/jobs/expired?keep_tracked=true").json()
        assert cleaned["deleted"] == 2
        assert cleaned["deleted_expired"] == 1
        assert cleaned["deleted_stale"] == 1
        assert cleaned["remaining_expired"] == 1
