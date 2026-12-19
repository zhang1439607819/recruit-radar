"""Unit tests for normalizer, filters, source parsers, deduplication, and digest."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from app.config import FilterRules, Settings
from app.db.database import Database
from app.db.repository import JobRepository
from app.notify.channels import BaseNotifier, PushResult
from app.notify.digest import build_digest_content, run_digest
from app.pipeline.filters import should_keep_job
from app.pipeline.normalizer import (
    RawJob,
    build_dedup_key,
    canonicalize_url,
    normalize_job,
    parse_date_str,
)
from app.pipeline.runner import CollectionRunner
from app.sources.banks_official import BocOfficialSource, PbcOfficialSource
from app.sources.base import BaseSource, SourceRegistry
from app.sources.iguopin import IguopinSource
from app.sources.ncss import NcssSource
from app.sources.provincial_hr import GenericRssSource, ProvincialHrHtmlSource
from app.sources.tobacco import TobaccoSource


def make_rules() -> FilterRules:
    return FilterRules(
        positive_keywords=["招聘", "招录", "选调", "事业单位"],
        negative_keywords=["拟聘用", "成绩公示", "体检通知"],
        category_rules={
            "公务员": ["公务员", "选调生"],
            "教资": ["教师资格", "教师招聘"],
            "事业编": ["事业单位", "人才引进"],
            "银行": ["银行", "农信社"],
            "央国企": ["国家电网", "中国移动", "央企"],
        },
    )


def test_url_canonicalization_and_dedup_key() -> None:
    u1 = "https://www.iguopin.com/job/detail?id=100&utm_source=wechat&from=share"
    u2 = "https://www.iguopin.com/job/detail?id=100"
    assert canonicalize_url(u1) == canonicalize_url(u2)
    assert build_dedup_key("iguopin", "", u1) == build_dedup_key("iguopin", "", u2)
    assert build_dedup_key("iguopin", "job_999", u1) == "iguopin:job_999"


def test_parse_date_formats() -> None:
    assert parse_date_str("2026-12-31 23:59:59") == "2026-12-31"
    assert parse_date_str("2026年12月8日") == "2026-12-08"
    assert parse_date_str("2026/05/01") == "2026-05-01"
    assert parse_date_str(1798675200000) == "2026-12-31"  # ms timestamp
    assert parse_date_str("") == ""


def test_filters_drop_noise_and_keep_valid_postings() -> None:
    rules = make_rules()
    noise = normalize_job(
        RawJob(
            source="hr_bj",
            title="北京市某局2027年事业单位公开招聘拟聘用人员公示",
            url="https://rsj.beijing.gov.cn/1.html",
        ),
        rules,
    )
    keep, reason = should_keep_job(noise, rules, require_positive_keyword=True)
    assert not keep
    assert reason.startswith("negative_keyword:")

    valid = normalize_job(
        RawJob(
            source="hr_bj",
            title="北京市2027年度定向选调生招录公告",
            url="https://rsj.beijing.gov.cn/2.html",
        ),
        rules,
    )
    keep, _ = should_keep_job(valid, rules, require_positive_keyword=True)
    assert keep
    assert valid.category == "公务员"


def test_source_parsers() -> None:
    iguopin_payload = {
        "data": {
            "list": [
                {
                    "job_id": "gp123",
                    "job_name": "国家电网算法工程师",
                    "company_name": "国家电网信息通信公司",
                    "district_list": [{"area_cn": "北京"}, {"area_cn": "南京"}],
                    "end_time": "2026-12-20 18:00:00",
                    "nature_cn": "央企",
                }
            ]
        }
    }
    gp_jobs = IguopinSource.parse_items(iguopin_payload)
    assert len(gp_jobs) == 1
    assert gp_jobs[0].external_id == "gp123"
    assert gp_jobs[0].location == "北京 / 南京"

    ncss_payload = {
        "data": {
            "list": [
                {
                    "jobId": "nc456",
                    "jobName": "工商银行科技岗",
                    "recName": "中国工商银行",
                    "areaCodeName": "上海",
                    "endDate": "2026-12-25",
                }
            ]
        }
    }
    nc_jobs = NcssSource.parse_items(ncss_payload)
    assert len(nc_jobs) == 1
    assert "nc456" in nc_jobs[0].url

    hr_src = ProvincialHrHtmlSource(
        source_id="hr_zj",
        display_name="浙江人事考试网",
        province="浙江",
        url="https://zjks.rlsbt.zj.gov.cn/",
    )
    html = """
    <ul>
      <li><a href="/art/1.html">2027年浙江省属事业单位公开招聘公告</a><span>2026-12-06</span></li>
      <li><a href="/art/2.html">2026年成绩公示名单</a><span>2026-12-05</span></li>
    </ul>
    """
    hr_jobs = hr_src.parse_html(html, "https://zjks.rlsbt.zj.gov.cn/")
    assert len(hr_jobs) == 2
    assert hr_jobs[0].publish_date == "2026-12-06"

    rss_src = GenericRssSource(
        source_id="rss_test",
        display_name="测试RSS",
        url="https://example.com/rss.xml",
    )
    xml = """<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <title>中国移动2027校招</title>
      <link>https://example.com/job/1</link>
      <guid>rss-1</guid>
      <pubDate>2026-12-06</pubDate>
    </item></channel></rss>"""
    rss_jobs = rss_src.parse_feed(xml)
    assert len(rss_jobs) == 1
    assert rss_jobs[0].external_id == "rss-1"


def test_repository_upsert_is_idempotent_and_preserves_user_state(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    repo = JobRepository(db)
    rules = make_rules()
    today = date(2026, 12, 6)

    job = normalize_job(
        RawJob(
            source="iguopin",
            external_id="dup_1",
            title="国家电网校招",
            company="国家电网",
            deadline=(today + timedelta(days=2)).isoformat(),
            url="https://www.iguopin.com/job/detail?id=dup_1",
        ),
        rules,
    )

    ins1, upd1 = repo.upsert_jobs([job])
    assert (ins1, upd1) == (1, 0)

    # User saves job and adds notes
    listed = repo.list_jobs(today=today)
    assert listed.total == 1
    job_id = listed.items[0].id
    assert listed.items[0].urgency == "critical"
    repo.update_job(job_id, user_status="saved", notes="12月10日前网申")

    # Re-ingest same job with updated title
    job.title = "国家电网校招（更新）"
    ins2, upd2 = repo.upsert_jobs([job])
    assert (ins2, upd2) == (0, 1)

    refetched = repo.get_job(job_id)
    assert refetched is not None
    assert refetched.title == "国家电网校招（更新）"
    assert refetched.user_status == "saved"
    assert refetched.notes == "12月10日前网申"


class MemoryNotifier(BaseNotifier):
    channel_name = "memory"

    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    async def send(self, title: str, markdown_body: str) -> PushResult:
        self.messages.append((title, markdown_body))
        return PushResult(ok=True, channel=self.channel_name)


@pytest.mark.asyncio
async def test_digest_deduplicates_notifications(tmp_path: Path) -> None:
    db = Database(tmp_path / "digest.db")
    repo = JobRepository(db)
    rules = make_rules()
    today = date(2026, 12, 6)

    jobs = [
        normalize_job(
            RawJob(
                source="iguopin",
                external_id="crit_1",
                title="国家电网提前批",
                deadline=(today + timedelta(days=2)).isoformat(),
                url="https://example.com/1",
            ),
            rules,
        ),
        normalize_job(
            RawJob(
                source="ncss",
                external_id="soon_1",
                title="中国工商银行校招",
                deadline=(today + timedelta(days=6)).isoformat(),
                url="https://example.com/2",
            ),
            rules,
        ),
    ]
    repo.upsert_jobs(jobs)
    notifier = MemoryNotifier()

    res1 = await run_digest(repo, notifier, today=today)
    assert res1["sent"] is True
    assert res1["new_count"] == 2
    assert res1["urgent_count"] == 2
    assert len(notifier.messages) == 1
    assert "3 天内紧急截止" in notifier.messages[0][1]

    # Second run on same day should skip because already notified
    res2 = await run_digest(repo, notifier, today=today)
    assert res2["skipped"] is True
    assert len(notifier.messages) == 1


class BrokenSource(BaseSource):
    name = "broken_test"
    display_name = "测试异常源"
    tier = "tier2"

    async def fetch(self, client):  # type: ignore[override]
        raise RuntimeError("upstream 503")


@pytest.mark.asyncio
async def test_source_failure_triggers_alert_at_threshold(tmp_path: Path) -> None:
    db = Database(tmp_path / "alert.db")
    repo = JobRepository(db)
    reg = SourceRegistry()
    reg.register(BrokenSource())
    notifier = MemoryNotifier()
    cfg = Settings(
        database_path=str(tmp_path / "alert.db"),
        source_alert_threshold=2,
        request_delay_seconds=0,
        scheduler_enabled=False,
    )
    runner = CollectionRunner(
        repo=repo,
        registry=reg,
        cfg=cfg,
        rules=make_rules(),
        notifier=notifier,
    )

    await runner.run_all(only_source="broken_test")
    assert len(notifier.messages) == 0

    await runner.run_all(only_source="broken_test")
    assert len(notifier.messages) == 1
    assert "连续失效告警" in notifier.messages[0][0]


def test_tobacco_parser_and_cs_semantic_tags() -> None:
    html = """
    <a href="/gjyc/grjl9/ldcontent.shtml">领导简历</a>
    <a href="/gjyc/zpxx/202610/abc.shtml">陕西省烟草专卖局2027届高校毕业生招聘公告（计算机类）</a>
    """
    raws = TobaccoSource.parse_html(html, "http://www.tobacco.gov.cn/gjyc/zpxx/list.shtml")
    assert len(raws) == 1
    assert raws[0].location == "陕西"

    rules = make_rules()
    norm = normalize_job(raws[0], rules)
    assert "🍃烟草" in norm.tags
    assert "💻计算机匹配" in norm.tags
    assert "🎓校招" in norm.tags

    grid_norm = normalize_job(
        RawJob(
            source="sasac",
            title="国家电网有限公司2027年第一批高校毕业生招聘公告（人工智能/大数据）",
            url="http://www.sasac.gov.cn/c123.html",
        ),
        rules,
    )
    assert "⚡电网" in grid_norm.tags
    assert "💻计算机匹配" in grid_norm.tags
    assert "🎓校招" in grid_norm.tags

    redir = ProvincialHrHtmlSource._extract_meta_refresh(
        '<meta http-equiv="Refresh" content="0;URL=./sydwgkzp2026/" />',
        "https://rlsbj.cq.gov.cn/zwxx_182/sydw/",
    )
    assert redir == "https://rlsbj.cq.gov.cn/zwxx_182/sydw/sydwgkzp2026/"


def test_carrier_and_bank_fintech_sources_and_tagging() -> None:
    pbc_html = """
    <a href="/renshisi/144501/144513/5836227/5836240/2026120115421549606/index.html">
      成方金融科技有限公司2027年度校园招聘公告
    </a>
    """
    pbc_raws = PbcOfficialSource.parse_html(pbc_html)
    assert len(pbc_raws) == 1
    assert pbc_raws[0].publish_date == "2026-12-01"

    boc_html = """
    <a href="./202609/t20260903_25689311.html">中国银行股份有限公司2027年全球校园招聘公告</a>
    """
    boc_raws = BocOfficialSource.parse_html(boc_html)
    assert len(boc_raws) == 1
    assert boc_raws[0].publish_date == "2026-09-03"

    rules = make_rules()
    pbc_norm = normalize_job(pbc_raws[0], rules)
    assert "🏦银行科技" in pbc_norm.tags
    assert "💻计算机匹配" in pbc_norm.tags
    assert "🎓校招" in pbc_norm.tags

    carrier_norm = normalize_job(
        RawJob(
            source="ncss",
            title="中国联通洛阳分公司2027届校园招聘—大数据研发工程师",
            company="中国联合网络通信有限公司洛阳分公司",
            location="洛阳",
            url="https://job.ncss.cn/student/jobs/test_unicom/detail.html",
        ),
        rules,
    )
    assert "📡运营商" in carrier_norm.tags
    assert "💻计算机匹配" in carrier_norm.tags
    assert carrier_norm.location == "河南·洛阳"
