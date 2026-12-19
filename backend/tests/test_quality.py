import json

from app.pipeline.quality import assess, WEIGHTS
from app.pipeline.analysis import extract_notice
from test_api import make_client


def sample(**changes):
    return dict({"title":"研发工程师","company":"甲公司","location":"北京","deadline":"",
                 "source":"manual","url":"https://example.org/notice","raw_json":"{}"}, **changes)


def test_quality_coverage_and_gate():
    assert sum(WEIGHTS.values()) == 100
    assert assess(sample())["score"] == 30
    low = assess(sample(), "报名截止时间：2027年3月1日")
    assert low["score"] == 40 and not low["allowed"]
    mid = assess(sample(), "负责开发交易平台，任职要求为本科。")
    assert mid["score"] == 75 and mid["allowed"] and not mid["auto"]
    full = assess(sample(), "负责开发交易平台，任职要求为本科。专业要求：计算机。报名截止：2027年3月1日。报名方式：网上报名。")
    assert full["score"] == 100 and full["auto"] and not full["missing"]
    assert not assess(sample(), "请先登录，负责开发交易平台，任职要求为本科。")["allowed"]


def test_source_profiles():
    info = {"degreeName":"硕士", "major":"不限专业"}
    row = sample(source="ncss",raw_json=json.dumps(info))
    report = assess(row,"岗位：研发工程师\n职位详情\n研发工程师")
    assert report["score"] == 50 and not report["allowed"]
    report = assess(row,"页面专业概览：专业不限\n职位详情\n负责企业信息化平台建设。专业要求：计算机相关专业。")
    assert "专业" in report["missing"] and report["warnings"] and not report["auto"]
    ig = sample(source="iguopin",raw_json=json.dumps({"education_cn":"本科","major_cn":["物理","数学"]}))
    assert assess(ig)["evidence"]["专业"] == "物理、数学"
    notice = sample(source="hr_beijing",title="北京市公开招聘公告")
    assert {"单位","岗位"}.issubset(assess(notice)["missing"])
    html = '<meta charset="utf-8"><div>登录导航</div><div class="job-description">负责数据分析平台</div>'
    assert extract_notice(html.encode(),"www.iguopin.com") == "负责数据分析平台"


def test_preflight_and_backend_gate(tmp_path,monkeypatch):
    from app.api import analysis
    client = make_client(tmp_path)
    job = client.post("/api/jobs/manual",json={"title":"研发岗","url":"https://example.org/test"}).json()
    url = f"/api/jobs/{job['id']}"
    text = "报名截止时间为2027年2月1日"
    cfg = client.app.state.ctx.cfg
    cfg.llm_base_url,cfg.llm_model,cfg.llm_api_key = "https://example.org","mock","mock"
    monkeypatch.setattr(analysis,"model_extract",lambda *args: (_ for _ in ()).throw(AssertionError()))
    report = client.post(url+"/quality",json={"text":text}).json()
    assert report["score"] < 50 and not report["allowed"]
    assert client.post(url+"/analysis",json={"text":text,"mode":"model"}).status_code == 422
    assert client.get(url+"/analysis").json()["result"] is None
    assert client.post(url+"/analysis",json={"text":text}).status_code == 200
    summary = client.get("/api/jobs/quality/sources").json()[0]
    assert summary["low"] == summary["analyzed"] == summary["count"] == 1


def test_announcement_is_not_a_position():
    row = sample(source="pbc_fintech", title="成方金融信息技术服务有限公司2027年度公开招聘公告",
                 company="中国人民银行及直属金融科技单位", location="全国")
    text = ("未落实工作单位的毕业生。参考普通高等学校本科专业目录。资格条件见附件。网上报名。"
            "校园招聘报名时间至2026年12月30日，社会招聘报名时间至2027年1月10日。")
    report = assess(row, text)
    assert report["score"] == 45 and not report["allowed"]
    assert {"学历","岗位职责","岗位"}.issubset(report["missing"])
    assert "校园招聘 2026-12-30，社会招聘 2027-01-10" == report["evidence"]["报名截止"]
    enriched = assess(row, text+"\n招聘岗位：系统建设类\n工作地点：上海\n岗位简介：负责开发业务平台\n学历要求：硕士")
    assert enriched["score"] == 90 and enriched["auto"]
