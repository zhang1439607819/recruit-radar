import json

import httpx
from test_api import make_client


def test_usage_and_failures(tmp_path,monkeypatch):
    c=make_client(tmp_path)
    cfg=c.app.state.ctx.cfg
    cfg.llm_api_key,cfg.llm_base_url,cfg.llm_model="private-key","https://example.org","mock"
    job=c.post("/api/jobs/manual",json={"title":"开发岗","url":"https://example.org/a"}).json()
    path=f"/api/jobs/{job['id']}/analysis"
    body={"mode":"model","text":"负责开发系统和对接项目需求。学历要求：硕士。要求具备独立开发项目的能力。"}
    replies=[(100,json.dumps({"facts":[{"field":"学历","value":"硕士","quote":"学历要求：硕士"}]})),
             (48," "), (None," ")]
    async def mock(self,url,**kwargs):
        total,text=replies.pop(0)
        return httpx.Response(200,request=httpx.Request("POST",url),json={
            "choices":[{"message":{"content":text}}],"usage":{"total_tokens":total}})
    monkeypatch.setattr(httpx.AsyncClient,"post",mock)
    assert c.post(path,json=body).status_code==200
    assert c.post(path,json=body).json()["cached"]
    for i in range(2):
        body["text"]+="补充"
        assert c.post(path,json=body).status_code==502
    assert c.post(path,json={"mode":"model","text":"只有标题"}).status_code==422
    res=c.get("/api/monitor")
    assert "private-key" not in res.text and "对接项目需求" not in res.text
    data=res.json()
    t=data["totals"]
    assert (t["calls"],t["successes"],t["hits"],t["blocked"])==(3,1,1,1)
    assert t["unknown"]==1 and t["tokens"]==148
    assert data["sources"][0]["tokens"]==148
    assert c.get("/api/monitor?days=0").status_code==422


def test_review_replacement_and_filter(tmp_path):
    c=make_client(tmp_path)
    job=c.post("/api/jobs/manual",json={"title":"示范岗位","url":"https://example.org/a"}).json()
    path=f"/api/jobs/{job['id']}/analysis"
    review=f"/api/monitor/reviews/{job['id']}"
    assert c.post(path,json={"text":"学历：硕士"}).status_code==200
    item=c.get("/api/monitor/reviews").json()[0]
    payload={"fingerprint":item["fingerprint"],"labels":["correct"],"missed":1}
    assert c.put(review,json=payload).status_code==200
    payload["labels"]=["wrong"]
    assert c.put(review,json=payload).status_code==200
    result=c.get("/api/monitor").json()
    assert result["quality"][""]==dict(samples=1,wrong=1,correct=0,missed=1)
    assert result["totals"]["calls"]==0 and result["totals"]["local"]==1
    assert c.post(path,json={"text":"学历：本科"}).status_code==200
    assert c.put(review,json=payload).status_code==409
    assert not c.get("/api/monitor").json()["quality"]
    with c.app.state.ctx.db.connect() as conn:
        conn.execute("update analysis_events set created=datetime('now','-4 days')")
    assert not c.get("/api/monitor?days=1").json()["recent"]
    assert len(c.get("/api/monitor?days=7").json()["recent"])==2
