"""FastAPI REST API & PWA static endpoint tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def make_client(tmp_path: Path) -> TestClient:
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        "preferred_locations: []\npreferred_categories: []\n"
        "positive_keywords: [招聘]\nnegative_keywords: [拟聘用]\n",
        encoding="utf-8",
    )
    cfg = Settings(
        database_path=str(tmp_path / "api.db"),
        rules_path=str(rules_file),
        scheduler_enabled=False,
        push_channel="none",
    )
    app = create_app(cfg)
    return TestClient(app)


def test_health_and_pwa_routes(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    assert client.get("/api/health").json() == {"status": "ok"}

    idx = client.get("/")
    assert idx.status_code == 200
    assert "求职雷达" in idx.text

    manifest = client.get("/manifest.json")
    assert manifest.status_code == 200
    assert manifest.json()["short_name"] == "求职雷达"


def test_scheduler_lifespan_starts_and_stops(tmp_path: Path) -> None:
    cfg = Settings(
        database_path=str(tmp_path / "sched.db"),
        rules_path=str(tmp_path / "missing_rules.yaml"),
        scheduler_enabled=True,
        digest_times="08:00,20:00",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        job_ids = {j.id for j in app.state.scheduler.get_jobs()}
        assert "watch_sources" in job_ids
        assert "digest_08_00" in job_ids
        assert "digest_20_00" in job_ids


def test_manual_job_tracker_and_digest_flow(tmp_path: Path) -> None:
    client = make_client(tmp_path)

    # Seed demo data
    seed = client.post("/api/jobs/seed-demo")
    assert seed.status_code == 200
    assert seed.json()["inserted"] >= 5

    # Manual quick-add
    created = client.post(
        "/api/jobs/manual",
        json={
            "title": "中国航天科技集团 2027 届校园招聘",
            "company": "航天科技一院",
            "category": "央国企",
            "location": "北京",
            "deadline": "2026-12-10",
            "url": "https://mp.weixin.qq.com/s/demo123",
            "notes": "公众号推送，记得准备简历",
        },
    )
    assert created.status_code == 201
    job = created.json()
    assert job["user_status"] == "saved"
    assert job["source"] == "manual"

    # Update status to applied
    updated = client.patch(
        f"/api/jobs/{job['id']}",
        json={"user_status": "applied", "notes": "已完成网申"},
    )
    assert updated.status_code == 200
    assert updated.json()["user_status"] == "applied"
    assert updated.json()["notes"] == "已完成网申"

    # Stats reflect applied & urgent jobs
    stats = client.get("/api/stats").json()
    assert stats["applied_count"] == 1
    assert stats["total_jobs"] >= 6

    # Preview & send digest (dry-run Noop channel)
    prev = client.post("/api/digest/preview").json()
    assert prev["new_count"] >= 1
    assert "求职简报" in prev["title"]

    sent = client.post("/api/digest/send").json()
    assert sent["sent"] is True
    logs = client.get("/api/digest/logs").json()
    assert len(logs) == 1

    # Rules round-trip
    put_res = client.put(
        "/api/rules",
        json={"preferred_locations": ["北京", "浙江"], "negative_keywords": ["拟聘用", "成绩公示"]},
    )
    assert put_res.status_code == 200
    assert put_res.json()["preferred_locations"] == ["北京", "浙江"]

    # Source health toggle
    sources = client.get("/api/sources").json()
    assert any(s["source_name"] == "iguopin" for s in sources)
    tog = client.patch("/api/sources/ncss", json={"enabled": False})
    assert tog.status_code == 200
    assert tog.json()["enabled"] is False


def test_analysis_preview_cache_and_delete(tmp_path, monkeypatch):
    import json
    import httpx

    client = make_client(tmp_path)
    job = client.post("/api/jobs/manual", json={
        "title": "研发校招", "url": "https://example.org/notice", "notes": "个人备注",
    }).json()
    path = f"/api/jobs/{job['id']}"
    endpoint = path + "/analysis"
    assert "个人备注" not in client.get(endpoint).json()["source"]
    assert client.post(path + "/notice").status_code == 422
    text = "开发岗，学历要求：硕士。报名时间：2027年2月1日至2027年3月5日。笔试时间：2027年4月3日。"
    body = {"text": text}
    preview = client.post(endpoint, json=body).json()
    assert [f["value"] for f in preview["facts"]] == ["硕士", "2027-03-05"]
    assert not client.get(path).json()["deadline"]
    assert client.post(endpoint, json=body).json()["cached"]
    cfg = client.app.state.ctx.cfg
    cfg.llm_api_key = ""
    body["mode"] = "model"
    assert client.post(endpoint, json=body).status_code == 409
    cfg.llm_api_key = "test-key"
    cfg.llm_base_url = "https://example.org/v1"
    cfg.llm_model = "mock-model"
    calls = []

    async def fake_post(self, url, **kwargs):
        calls.append(url)
        assert kwargs["json"]["messages"][-1]["content"] == text
        assert kwargs["headers"]["Authorization"] == "Bearer test-key"
        facts = [
            dict(field="学历", value="硕士", quote="学历要求：硕士", position="开发岗"),
            dict(field="专业", value="计算机", quote="专业要求：计算机"),
            dict(field="截止日期", value="2027-04-03", quote="笔试时间：2027年4月3日"),
            dict(field="学历", value="博士", quote="学历要求：硕士"),
        ]
        content = json.dumps({"facts": facts})
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": content}}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    data = client.post(endpoint, json=body).json()
    assert len(data["facts"]) == 1 and data["facts"][0]["position"] == "开发岗"
    assert client.post(endpoint, json=body).json()["cached"]
    assert calls == ["https://example.org/v1/chat/completions"]
    assert client.get(endpoint).json()["result"]["model"] == "mock-model"
    assert client.post(endpoint, json={"text": "未知"}).status_code == 422
    assert client.get(endpoint).json()["result"]["model"] == "mock-model"
    assert client.delete(path).status_code == 200
    with client.app.state.ctx.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM job_analysis").fetchone()[0] == 0


def test_deadline_evidence():
    from app.pipeline.analysis import deadline
    assert deadline("报名截止时间：2027-01-03 18:00") == "2027-01-03"
    assert deadline("网申截至2027年1月8日") == "2027-01-08"
    for line in ("笔试时间：2027年1月1日", "报名开始：2027-01-01", "报名截止：2027-02-30",
                 "报名时间：2026-11-01", "报名截止：3月2日", "缴费截止时间：2027-01-08"):
        assert not deadline(line)


def test_notice_html_extraction(tmp_path, monkeypatch):
    import httpx

    client = make_client(tmp_path)
    job = client.post("/api/jobs/manual", json={
        "title": "研发校招", "url": "https://www.boc.cn/jobs/notice.html",
    }).json()
    endpoint = f"/api/jobs/{job['id']}/notice"
    original = httpx.AsyncClient
    text = "招聘岗位：软件开发工程师。学历要求：硕士。专业要求：计算机科学与技术、软件工程。报名截止日期为2027年3月31日，请前往招聘网站报名。"

    def respond(request):
        return httpx.Response(200, html='<meta charset="utf-8"><nav>导航</nav><article>'
                              + text + '<script>hidden()</script></article>')

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(
        transport=httpx.MockTransport(respond), **kw))
    assert client.post(endpoint).json() == {"text": text}


def test_ncss_metadata_is_not_a_deadline():
    import json
    from app.pipeline.analysis import source_text
    row = dict(source="ncss", title="研发", company="甲", location="北京")
    row["raw_json"] = json.dumps(dict(headCount=3, recProperty="国有企业", recruitType="1",
                                      sourcesNameCh="招聘平台", updateDate="2027-06-01"))
    text = source_text(row)
    assert "招聘人数：3人" in text and "单位性质：国有企业" in text and "信息来源：招聘平台" in text
    assert "2027" not in text and "招聘类型" not in text


def test_ncss_detail_excludes_page_noise_and_preserves_conflict():
    from app.pipeline.analysis import extract_notice, local_extract, substantive, warnings_for

    html = """<html><head><meta charset="utf-8"></head><body>
    <div id="jobName">党建岗</div><div class="major-bl"><span class="major">专业不限</span></div>
    <div class="jobdetail-box"><div class="mainContent">负责组织开展学习活动，负责日常党建工作；
    研究生学历，0101哲学、0302政治学，最高学历须与岗位要求专业一致；中共党员。</div></div>
    <div>推荐职位：软件开发。报名截止日期：2028年1月1日。</div></body></html>"""
    text = extract_notice(html.encode(), "job.ncss.cn")
    assert "软件开发" not in text and "截止日期" not in text
    assert warnings_for(text) and substantive(text, "岗位：党建岗")
    fields = {f.field for f in local_extract(text).facts}
    assert {"岗位职责", "学历", "政治面貌", "专业"} <= fields


def test_model_skips_basic_and_shares_cache(tmp_path, monkeypatch):
    from app.api import analysis
    from app.pipeline.analysis import Extraction, Fact

    client = make_client(tmp_path)
    cfg = client.app.state.ctx.cfg
    cfg.llm_model, cfg.llm_base_url, cfg.llm_api_key = "test", "https://example.org", "mock"
    calls = []

    async def fake(cfg, text):
        calls.append(text)
        return Extraction(facts=[Fact(field="岗位职责", value="负责开发", quote="负责开发")], tokens=111)

    monkeypatch.setattr(analysis, "model_extract", fake)
    paths = []
    for i in range(2):
        job = client.post("/api/jobs/manual", json={
            "title": "研发岗位", "url": f"https://example.org/{i}", "company": "测试单位",
        }).json()
        paths.append(f"/api/jobs/{job['id']}/analysis")
    source = client.get(paths[0]).json()["source"]
    for text in (source, "岗位：党建岗\n单位：沪联金融科技（上海）有限公司\n地点：全国\n学历：硕士及以上"):
        assert client.post(paths[0], json={"mode": "model", "text": text}).status_code == 422
    assert not calls
    body = {"mode": "model", "text": "负责开发校园招聘系统，任职要求为本科以上学历，熟悉数据库。"}
    first = client.post(paths[0], json=body).json()
    assert not first["cached"] and first["tokens"] == 111
    assert client.post(paths[0], json={"text": "学历：本科"}).status_code == 200
    for path in paths:
        assert client.post(path, json=body).json()["cached"]
    assert len(calls) == 1
    body["text"] += "要求熟悉 Python。"
    assert not client.post(paths[1], json=body).json()["cached"]
    assert len(calls) == 2


def test_pbc_notice_transport_and_separate_deadlines(tmp_path, monkeypatch):
    import httpx
    from app.pipeline.analysis import Extraction, verified

    client = make_client(tmp_path)
    job = client.post("/api/jobs/manual", json={
        "title": "公开招聘公告", "url": "http://www.pbc.gov.cn/recruit/index.html",
    }).json()
    path = f"/api/jobs/{job['id']}"
    body = ("本次招聘采用网上报名方式，应聘人员须填写完整个人信息。"
            "校园招聘报名时间为自公告发布之日起至2026年12月30日止，"
            "社会招聘报名时间为自公告发布之日起至2027年1月10日止。")
    html = f'<meta charset="utf-8"><title>公开招聘公告</title><div class="xxy_text">{body}</div><div>备案信息</div>'
    original = httpx.Client

    def respond(request):
        assert str(request.url) == "https://www.pbc.gov.cn/recruit/index.html"
        return httpx.Response(200, html=html)

    monkeypatch.setattr(httpx, "Client", lambda **kw: original(
        transport=httpx.MockTransport(respond), **kw))
    text = client.post(path + "/notice").json()["text"]
    assert text == "公开招聘公告\n" + body
    expected = [("校园招聘", "2026-12-30"), ("社会招聘", "2027-01-10")]
    assert [(f.position, f.value) for f in verified(Extraction(facts=[]), text)] == expected
    data = client.post(path + "/analysis", json={"text": text}).json()
    assert [(f["position"], f["value"]) for f in data["facts"] if f["field"] == "截止日期"] == expected
    assert not client.get(path).json()["deadline"]


def test_partial_model_output_and_diagnostics(tmp_path, monkeypatch):
    import json
    import httpx
    from app.api import analysis

    client = make_client(tmp_path)
    cfg = client.app.state.ctx.cfg
    cfg.llm_model, cfg.llm_base_url, cfg.llm_api_key = "test", "https://api.deepseek.com", "mock"
    job = client.post("/api/jobs/manual", json={
        "title": "研发工程师", "company": "示例公司", "url": "https://example.org/211",
    }).json()
    path = f"/api/jobs/{job['id']}/analysis"
    body = {"mode": "model", "text": "任职要求为硕士及以上学历，要求具备独立开发和测试的能力。"}
    rows = [{"field": "学历", "position": None, "value": "硕士", "quote": "任职要求为硕士"},
            {"field": "未知字段", "value": ["错误"], "quote": "能力"}]
    choice = {"finish_reason": "stop", "message": {
        "content": "```json\n" + json.dumps({"facts": rows}) + "\n```"}}

    async def fake_post(self, url, **kwargs):
        assert kwargs["json"]["thinking"] == {"type": "disabled"}
        return httpx.Response(200, request=httpx.Request("POST", url), json={"choices": [choice]})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    data = client.post(path, json=body).json()
    assert len(data["facts"]) == 1 and data["warnings"]
    assert data["facts"][0]["value"] == "硕士"
    body["text"] += "具备沟通能力。"
    for reason, content, detail in [
        ("stop", "   ", "空内容"), ("length", '{"facts":[', "长度上限"),
        ("stop", "{", "语法错误"), ("stop", "{}", "facts"), ("stop", '{"facts":[null]}', "字段校验"),
    ]:
        choice.update(finish_reason=reason, message={"content": content})
        response = client.post(path, json=body)
        assert response.status_code == 502 and detail in response.json()["detail"]
    assert client.get(path).json()["result"]["facts"] == data["facts"]

    async def timeout(*args):
        raise httpx.ReadTimeout("test")
    monkeypatch.setattr(analysis, "model_extract", timeout)
    assert client.post(path, json=body).status_code == 504


def test_ncss_title_only_and_short_notice(tmp_path, monkeypatch):
    from app.api import analysis
    from app.pipeline.analysis import extract_notice, substantive
    client = make_client(tmp_path)
    job = client.post("/api/jobs/manual", json={
        "title": "总行管培生", "url": "https://job.ncss.cn/student/jobs/test/detail.html"
    }).json()
    html = """<meta charset="utf-8"><div id="jobName">总行管培生</div>
    <ul class="salary"><li>20k-30k</li><li>硕士及以上</li><li>招聘<span>20</span>人</li></ul>
    <div class="jobdetail-box"><div class="mainContent">总行管培生</div></div>"""

    async def fetch(url):
        return extract_notice(html.encode(), "job.ncss.cn")

    monkeypatch.setattr(analysis, "fetch_notice", fetch)
    url = f"/api/jobs/{job['id']}/notice"
    result = client.post(url).json()
    assert result["text"] == "" and "未调用模型" in result["hint"]
    assert "招聘人数：20人" in result["overview"] and "20k-30k" in result["overview"]
    html = html.replace('mainContent">总行管培生', 'mainContent">报名截止：2027年1月1日')
    text = client.post(url).json()["text"]
    assert "报名截止" in text and substantive(text, "岗位：总行管培生")


def test_supplement_xlsx_preserves_merged_positions_and_gaps():
    from io import BytesIO
    from openpyxl import Workbook
    from app.pipeline.supplement import rows_from_xlsx
    book = Workbook()
    sheet = book.active
    sheet.append(["岗位表"])
    sheet.append(["序号", "招聘岗位", "工作\n地点", "所需专业"])
    sheet.append([1, "X001", "北京", "数学"])
    sheet.append([2, None, "上海", None])
    sheet.merge_cells("B3:B4")
    sheet.append([3, "X002", "贵阳", "计算机"])
    data = BytesIO()
    book.save(data)
    rows = rows_from_xlsx(data.getvalue())
    assert [(r["title"],r["place"],r["row"]) for r in rows] == [
        ("X001","北京",3), ("X001","上海",4), ("X002","贵阳",5)]
    assert "数学" not in rows[1]["text"]


def test_trace_rejects_stale_wrong_company_and_city(tmp_path, monkeypatch):
    from app.pipeline import supplement
    client = make_client(tmp_path)
    ids = []
    for n, (org, city, day) in enumerate([
        ("示例银行股份有限公司","上海","2026-12-05"), ("示例银行","上海","2026-12-08"),
        ("另一银行","上海","2026-12-08"), ("示例银行","北京","2026-12-08"),
        ("示例银行","上海","2025-01-01")
    ]):
        job = client.post("/api/jobs/manual",json={"title":"管理培训生","location":city,
            "company":org,"url":f"https://example.org/{n}","notes":"private"}).json()
        ids.append(job["id"])
        with client.app.state.ctx.db.connect() as conn:
            conn.execute("UPDATE jobs SET publish_date=? WHERE id=?", (day,job["id"]))
    async def fake(url):
        return "本岗位负责公司财务管理与数据分析，要求具备金融专业知识。"
    monkeypatch.setattr(supplement,"fetch_notice",fake)
    items=client.get(f"/api/jobs/{ids[0]}/trace").json()["related"]
    assert [i["id"] for i in items]==ids[1:2]
    assert "财务" in items[0]["text"] and "private" not in str(items)


def test_recommendations_and_advice(tmp_path, monkeypatch):
    import httpx
    client = make_client(tmp_path)
    for status in ("ignored", "applied", "expired", "saved"):
        job = client.post("/api/jobs/manual", json={
            "title": "Python开发" + status, "company": "模拟银行", "category": "银行",
            "deadline": "2001-01-01" if status == "expired" else "2099-10-01",
            "notes": "私人备注", "url": "https://example.org/" + status,
        }).json()
        if status in ("ignored", "applied"):
            client.patch(f"/api/jobs/{job['id']}", json={"user_status": status})
    payload = client.get("/api/recommendations").json()
    items = payload["items"]
    assert {r["user_status"] for r in payload["feedback"]} == {"ignored","applied","saved"}
    assert all(set(r)=={"id","title","user_status"} for r in payload["feedback"])
    assert [i["id"] for i in items] == [job["id"]]
    assert "notes" not in items[0]
    cfg = client.app.state.ctx.cfg
    cfg.llm_api_key = "dummy"
    cfg.llm_base_url = "https://example.invalid"
    cfg.llm_model = "dummy"
    calls = []

    async def mock_post(self, url, **kw):
        calls.append(kw["json"]["messages"][1]["content"])
        content = '{"fit":"Python","gap":"待核对","action":"查看原文"}' if len(calls)==1 else '{}'
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices":[{"message":{"content": content}}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    endpoint = f"/api/recommendations/{job['id']}/advice"
    body = {"text":"Python开发"}
    assert client.post(endpoint, json=body).status_code == 422
    assert not calls
    body["consent"] = True
    assert client.post(endpoint, json=body).json()["fit"] == "Python"
    assert calls == [body["text"]]
    assert client.post(endpoint, json=body).status_code == 502
