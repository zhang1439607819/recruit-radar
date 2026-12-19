from io import BytesIO
import json

import httpx
from docx import Document
from test_api import make_client

TEXT = """姓名： 张同学
联系方式：13812345678 mail@example.org
示例大学 硕士
专业：软件工程
毕业年份：2027
意向岗位：开发工程师
意向城市：上海、北京
技术技能：Python JavaScript SQL
项目经历
实现岗位搜索
实习经历
维护数据接口"""


def test_preview_and_upload(tmp_path):
    c = make_client(tmp_path)
    d = Document()
    d.add_paragraph(TEXT)
    stream = BytesIO()
    d.save(stream)
    for ext, data in [("docx", stream.getvalue()), ("txt", TEXT.encode())]:
        r = c.post("/api/profile/import?ext="+ext, content=data)
        assert r.status_code == 200 and all(x not in r.text for x in ("张同学","13812345678","mail@"))
    assert c.post("/api/profile/import?ext=exe", content=b"x").status_code == 422
    preview = c.post("/api/profile/preview", json={"text":TEXT}).json()
    fields = preview["fields"]
    assert fields["skills"] == ["Python","JavaScript","SQL"]
    assert fields["school"] == ["示例大学"] and fields["major"] == ["软件工程"]
    assert fields["graduation"] == ["2027"] and fields["degree"] == ["硕士"]
    assert fields["projects"] == ["实现岗位搜索"] and fields["experience"] == ["维护数据接口"]
    assert fields["cities"] == ["上海","北京"]
    assert not c.get("/api/monitor").json()["recent"]


def test_consent_and_evidence(tmp_path, monkeypatch):
    c = make_client(tmp_path)
    cfg = c.app.state.ctx.cfg
    cfg.llm_model,cfg.llm_base_url,cfg.llm_api_key="mock","https://example.org","fake"
    calls=[]
    async def post(self,url,**kw):
        calls.append(kw["json"]["messages"][1]["content"])
        result = {"skills":["Python","Kotlin"],"school":"虚构大学","roles":"开发工程师"}
        return httpx.Response(200,request=httpx.Request("POST",url),
            json={"choices":[{"message":{"content":json.dumps(result)}}],"usage":{"total_tokens":50}})
    monkeypatch.setattr(httpx.AsyncClient,"post",post)
    safe = c.post("/api/profile/preview",json={"text":TEXT}).json()["text"]
    assert c.post("/api/profile/extract",json={"text":TEXT,"consent":True}).status_code == 422
    assert c.post("/api/profile/extract",json={"text":safe}).status_code == 422
    assert not calls
    r = c.post("/api/profile/extract",json={"text":safe,"consent":True})
    assert calls == [safe] and r.json()["fields"]["skills"] == ["Python"]
    assert not r.json()["fields"]["school"]
    events = c.get("/api/monitor")
    assert events.json()["totals"]["tokens"] == 50 and "示例大学" not in events.text
