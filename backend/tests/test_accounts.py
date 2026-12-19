import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def app(tmp_path):
    cfg = Settings(database_path=str(tmp_path / "account.db"), scheduler_enabled=False,
                   account_mode=True, embedding_provider="local")
    ctx = create_app(cfg).state.ctx
    with ctx.db.connect() as con:
        for i, source in enumerate(("ncss", "manual"), 1):
            con.execute("""INSERT INTO jobs(id,dedup_key,source,title,url,first_seen_at,
                last_seen_at,user_status,notes,pipeline_stage,deadline)
                VALUES (?,?,?,'研发岗位','https://example.org','','','applied','旧备注','一面','2099-12-12')""",
                        (i, str(i), source))
    return create_app(cfg)


def login(app, name):
    c = TestClient(app, headers={"X-Radar-Client": "web"})
    body = {"username": name, "password": "test-password"}
    assert c.post("/api/auth/register", json=body).status_code == 201
    response = c.post("/api/auth/login", json=body)
    assert "httponly" in response.headers["set-cookie"].lower()
    c.headers["X-Radar-Session"] = response.json()["session"]
    return c


PATH = "/api/jobs/1/application"
RECORD = dict(version=0, user_status="saved", notes="我的面试", pipeline_stage="笔试",
              next_event_at="2027-01-01T12:00")


def test_isolation_and_concurrent_update(app):
    a, b = login(app, "Alice"), login(app, "Bob")
    assert a.put(PATH, json=RECORD).json() == {"version": 1}
    assert a.put(PATH, json=RECORD).status_code == 409
    assert a.get("/api/jobs?status=saved").json()["total"] == 1
    assert b.get("/api/jobs?status=saved").json()["total"] == 0
    assert b.get("/api/jobs", params={"q":"我的面试"}).json()["total"] == 0
    feed = b.get("/api/jobs").json()
    assert feed["total"] == 1
    item = feed["items"][0]
    assert item["user_status"] == "new" and not any(
        item[k] for k in ("notes", "pipeline_stage", "next_event_at"))
    assert b.put(PATH, json={**RECORD, "account_id":1}).status_code == 422
    assert b.put("/api/jobs/2/application", json=RECORD).status_code == 404
    assert b.put(PATH, json={**RECORD, "notes":"独立记录"}).status_code == 200
    assert a.get("/api/jobs").json()["items"][0]["notes"] == "我的面试"
    assert b.delete("/api/jobs/1").is_success
    assert a.get("/api/jobs/1").json()["notes"] == "我的面试"
    with app.state.ctx.db.connect() as con:
        assert con.execute("SELECT notes FROM jobs WHERE id=1").fetchone()[0] == "旧备注"


def test_sessions_and_routes(app):
    c = TestClient(app)
    assert c.get("/api/jobs").status_code == 401
    assert c.post("/api/auth/register", json={}).status_code == 403
    a = login(app, "测试用户")
    for path in ["/api/resumes/workspace", "/api/recommendations", "/api/stats", "/api/jobs/events"]:
        assert c.get(path).status_code == 401
        assert a.get(path).status_code == 200
    assert a.get("/api/digest/logs").status_code == 403
    assert a.post("/api/sources/run").status_code == 403
    assert a.put(PATH, json=RECORD, headers={"X-Radar-Session":"stale"}).status_code == 401
    body = {"username":"测试用户","password":"wrong-password"}
    assert a.post("/api/auth/register", json=body).status_code == 409
    assert a.post("/api/auth/login", json=body).status_code == 401
    cookie = a.cookies["radar_session"]
    assert a.post("/api/auth/logout").is_success
    a.cookies.set("radar_session",cookie)
    assert a.get("/api/auth/me").status_code == 401


def test_expired_session(app):
    c = login(app, "用户01")
    with app.state.ctx.db.connect() as con:
        con.execute("UPDATE account_sessions SET expires=0")
    assert c.put(PATH, json=RECORD).status_code == 401

def test_portal_data(app):
    a, b = login(app,"alpha"), login(app,"beta")
    with app.state.ctx.db.connect() as con:
        con.execute("""INSERT INTO applications VALUES
            (1,1,'saved','预览版备注','笔试','2027-01-01T12:00',3)""")
    assert a.get("/api/jobs/1").json()["notes"] == "预览版备注"
    assert b.get("/api/jobs/1").json()["notes"] == ""
    assert a.patch("/api/jobs/1",json={"version":3,"notes":"已更新","user_status":"applied"}).is_success
    assert a.patch("/api/jobs/1",json={"version":3,"notes":"覆盖"}).status_code == 409
    assert a.get("/api/stats").json()["applied_count"] == 1
    assert b.get("/api/stats").json()["applied_count"] == 0
    assert a.put("/api/resumes/docs/demo",json={"id":"demo","title":"甲简历"}).is_success
    assert "甲简历" in a.get("/api/resumes/workspace").text
    assert "甲简历" not in b.get("/api/resumes/workspace").text
    assert "已更新" not in b.get("/api/jobs/export?status=tracked&fmt=csv").text
    app.state.workspaces.contexts.clear()
    app.state.workspaces.updated.clear()
    assert a.get("/api/jobs/1").json()["notes"] == "已更新"


def test_password_and_sessions(app):
    first = login(app, "tester")
    unrelated = login(app, "another")
    second = TestClient(app, headers={"X-Radar-Client":"web"})
    old = {"username":"tester","password":"test-password"}
    def sign_in():
        res = second.post("/api/auth/login", json=old)
        second.headers["X-Radar-Session"] = res.json()["session"]
    sign_in()
    sessions = first.get("/api/auth/sessions").json()
    assert [r["current"] for r in sessions] == [True, False]
    assert all("digest" not in r for r in sessions)
    assert first.post("/api/auth/logout-others").json()["removed"] == 1
    assert second.get("/api/auth/me").status_code == 401
    sign_in()
    body = {"current_password":"incorrect-now", "new_password":"new-password-test"}
    assert first.post("/api/auth/password",json=body).status_code == 403
    assert second.get("/api/auth/me").is_success
    body["current_password"] = old["password"]
    assert first.post("/api/auth/password",json=body).is_success
    assert first.get("/api/auth/me").status_code == 401
    assert second.get("/api/auth/me").status_code == 401
    assert unrelated.get("/api/auth/me").is_success
    assert first.post("/api/auth/login",json=old).status_code == 401
    assert first.post("/api/auth/login",json={**old,"password":body["new_password"]}).is_success


def test_throttle(app):
    c = login(app, "limit")
    for _ in range(6):
        assert c.post("/api/auth/login",json={"username":"limit","password":"incorrect-pass"}).status_code == 401
    assert c.post("/api/auth/login",json={"username":"LIMIT","password":"test-password"}).status_code == 429
    assert c.get("/api/auth/me").is_success
    with app.state.ctx.db.connect() as con:
        con.execute("UPDATE password_attempts SET created = created - 301")
    assert c.post("/api/auth/login",json={"username":"limit","password":"test-password"}).is_success


def test_legacy_transfer(app):
    from app.import_legacy import transfer
    a, b = login(app,"legacy"), login(app,"other")
    for c in (a,b):
        assert c.get("/api/jobs").is_success
    db = app.state.ctx.db
    with db.connect() as con:
        con.execute("""INSERT INTO resume_docs(id,title,payload_json)
            VALUES ('old','draft','{"id":"old","title":"draft"}')""")
    assert transfer(db.db_path,"legacy")["resume_docs"] == (1,0)
    assert not a.get("/api/resumes/workspace").json()["docs"]
    assert transfer(db.db_path,"legacy",True)["resume_docs"] == (1,0)
    assert transfer(db.db_path,"legacy",True)["resume_docs"] == (0,1)
    assert a.get("/api/resumes/workspace").json()["docs"]
    with pytest.raises(ValueError):
        transfer(db.db_path,"other",True)
    assert not b.get("/api/resumes/workspace").json()["docs"]


def test_admin_permissions(app):
    from app.api.admin import modify, Change
    from fastapi import HTTPException
    a, b = login(app, "manager"), login(app, "member")
    path = "/api/admin/users"
    assert TestClient(app).get(path).status_code == 401
    assert b.get(path).status_code == 403
    assert b.patch(path+"/2", json={"action":"admin","revision":0}).status_code == 403
    with app.state.ctx.db.connect() as con:
        con.execute("UPDATE accounts SET is_admin=1 WHERE id=1")
        for action in ("member","disable"):
            with pytest.raises(HTTPException) as err:
                modify(con,1,Change(action=action,revision=0))
            assert err.value.status_code == 409
    items = a.get(path,params={"q":"MEM"}).json()["items"]
    assert len(items)==1 and items[0]["username"]=="member"
    assert set(items[0])=={"id","username","enabled","is_admin","revision","self"}
    assert a.patch(path+"/1",json={"action":"disable","revision":0}).status_code == 409
    assert b.patch("/api/jobs/1",json={"notes":"私人备注"}).is_success
    def update(action,revision):
        return a.patch(path+"/2",json={"action":action,"revision":revision})
    def signin():
        r=b.post("/api/auth/login",json={"username":"member","password":"test-password"})
        if r.is_success:
            b.headers["X-Radar-Session"]=r.json()["session"]
        return r
    assert update("disable",0).json()["revoked"] == 1
    assert b.get("/api/jobs").status_code == 401
    assert signin().status_code == 403
    assert update("enable",0).status_code == 409
    assert update("admin",1).status_code == 409
    assert update("enable",1).is_success
    assert signin().is_success
    assert b.get("/api/jobs/1").json()["notes"]=="私人备注"
    assert update("admin",2).is_success
    assert b.get(path).status_code==401
    assert signin().is_success and b.get(path).is_success
    assert update("member",3).is_success
    assert signin().is_success and b.get(path).status_code==403
    events=a.get(path).json()["recent"]
    assert [e["action"] for e in events]==["member","admin","enable","disable"]
    assert all(e["actor"]=="manager" and e["target"]=="member" for e in events)


def test_inbox_isolation(app):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    a, b = login(app,"alice"),login(app,"bob")
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    assert a.patch("/api/jobs/1", json={"user_status":"saved",
        "deadline":(now+timedelta(days=2)).date().isoformat(),
        "next_event_at":(now+timedelta(hours=3)).strftime("%Y-%m-%d %H:%M")}).is_success
    assert a.get("/api/inbox").json()["unread"] == 2
    data=a.get("/api/inbox").json()
    assert data["total"]==2
    assert b.get("/api/inbox").json()["total"]==0
    message=data["items"][0]["id"]
    assert b.post(f"/api/inbox/read?message_id={message}").status_code==404
    assert a.post(f"/api/inbox/read?message_id={message}").is_success
    assert a.get("/api/inbox?unread=true").json()["total"]==1
    assert a.post("/api/inbox/read").is_success
    assert a.get("/api/inbox").json()["unread"]==0
    assert a.patch("/api/jobs/1",json={"deadline":now.date().isoformat()}).is_success
    assert a.get("/api/inbox").json()["unread"]==1
    assert a.patch("/api/jobs/1",json={"user_status":"applied"}).is_success
    assert a.get("/api/inbox").json()["unread"]==0
    assert a.put("/api/inbox/preferences",json={"daily":"24:30"}).status_code==422


def test_daily_matching(app):
    from datetime import datetime
    from app.api.inbox import generate
    a=login(app,"daily")
    assert a.put("/api/inbox/preferences",json={"keywords":"研发、算法","city":"上海","daily":"09:10"}).is_success
    ctx=next(iter(app.state.workspaces.contexts.values()))
    with ctx.db.connect() as con:
        for name,place in [("研发","上海"),("算法","西安"),("销售","上海")]:
            con.execute("""INSERT INTO jobs(dedup_key,title,location,source,url,first_seen_at,last_seen_at)
                VALUES (?,?,?,'test','','','')""",(name,name,place))
    generate(ctx,datetime(2027,1,1,9,9))
    with ctx.db.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM inbox").fetchone()[0]==0
    for minute in [10,11,12]:
        generate(ctx,datetime(2027,1,1,9,minute))
    with ctx.db.connect() as con:
        assert [r[0] for r in con.execute("SELECT title FROM jobs JOIN inbox ON jobs.id=job_id")]==["研发"]


def test_resume_version_guard(app):
    user = login(app, "writer")
    path = "/api/resumes/docs/one"
    doc = {"id": "one", "title": "初版"}
    header = {"X-Resume-Version": "new"}
    created = user.put(path, json=doc, headers=header).json()
    assert user.put(path, json=doc, headers=header).status_code == 409
    header["X-Resume-Version"] = created["updatedAt"]
    saved = user.put(path, json={**doc, "title": "新版"}, headers=header).json()
    assert user.put(path, json=doc, headers=header).status_code == 409
    assert user.delete(path, headers=header).status_code == 409
    assert user.get("/api/resumes/workspace").json()["docs"][0]["title"] == "新版"
    header["X-Resume-Version"] = saved["updatedAt"]
    assert user.delete(path, headers=header).is_success
    assert user.put(path, json=doc, headers=header).status_code == 409


def test_orphan_quarantine(app):
    import sqlite3
    from app.backups import location
    admin, member = login(app, "operator"), login(app, "member")
    db = app.state.ctx.db
    with db.connect() as con:
        con.execute("PRAGMA foreign_keys=OFF")
        con.execute("UPDATE accounts SET is_admin=1 WHERE username='operator'")
        con.executemany("""INSERT INTO job_embeddings(job_id, model_id, content_hash, dims, vector_blob)
            VALUES (?, 'test', 'hash', 1, ?)""", [(1,b"valid"),(-99,b"missing")])
    path = "/api/admin/operations"
    action = {"action":"quarantine"}
    assert member.post(path,json=action).status_code == 403
    assert admin.post(path,json={"action":"check"}).status_code == 409
    key = admin.post(path,json={"action":"backup"}).json()["id"]
    with sqlite3.connect(location(db.db_path)/key/db.db_path.name) as copy:
        assert copy.execute("SELECT vector_blob FROM orphan_embeddings").fetchall() == [(b"missing",)]
    assert admin.get(path).json()["orphans"] == 1
    assert admin.post(path,json=action).json()["quarantined"] == 1
    assert admin.post(path,json=action).json()["quarantined"] == 0
    assert admin.post(path,json={"action":"check"}).is_success
    with db.connect() as con:
        assert con.execute("SELECT vector_blob FROM orphan_embeddings").fetchone()[0] == b"missing"
        assert con.execute("SELECT vector_blob FROM job_embeddings WHERE model_id='test'").fetchone()[0] == b"valid"


def test_operations_and_restore(app,tmp_path):
    import sqlite3
    from app.backups import restore, location
    admin, member = login(app,"operator"),login(app,"member")
    db=app.state.ctx.db
    with db.connect() as con:
        con.execute("UPDATE accounts SET is_admin=1 WHERE username='operator'")
    path="/api/admin/operations"
    assert member.get(path).status_code==403
    assert member.post(path,json={"action":"backup"}).status_code==403
    assert member.patch("/api/jobs/1",json={"notes":"私有数据"}).is_success
    assert admin.get("/api/jobs").is_success
    assert admin.post(path,json={"action":"check"}).json()["files"]==3
    result=admin.post(path,json={"action":"backup"})
    assert result.is_success,result.text
    key=result.json()["id"]
    assert key in admin.get(path).json()["copies"]
    assert "私有数据" not in admin.get(path).text
    assert admin.post(path,json={"action":"verify","snapshot":key}).is_success
    assert admin.post(path,json={"action":"verify","snapshot":"../etc"}).status_code==409
    assert member.patch("/api/jobs/1",json={"notes":"原库更新"}).is_success
    target=tmp_path/"recovered"
    restore(db.db_path,key,target)
    with sqlite3.connect(target/db.db_path.name) as con:
        assert con.execute("SELECT count(*) FROM account_sessions").fetchone()[0]==0
        folder=con.execute("SELECT workspace FROM accounts WHERE username='member'").fetchone()[0]
    with sqlite3.connect(target/(db.db_path.name+".users")/(folder+".db")) as con:
        assert con.execute("SELECT notes FROM jobs WHERE id=1").fetchone()[0]=="私有数据"
    assert member.get("/api/jobs/1").json()["notes"]=="原库更新"
    with pytest.raises(ValueError):
        restore(db.db_path,key,target)
    with (location(db.db_path)/key/db.db_path.name).open("ab") as dest:
        dest.write(b"tampered")
    with pytest.raises(ValueError,match="校验"):
        restore(db.db_path,key,tmp_path/"bad")
    assert not (tmp_path/"bad").exists()


@pytest.mark.asyncio
async def test_scheduled_retry(app,monkeypatch):
    from app.scheduler.tasks import create_scheduler
    from app.pipeline.runner import RunReport
    from app.api.sources import collect
    from fastapi import HTTPException
    ctx=app.state.ctx
    name=next(h.source_name for h in ctx.repo.list_source_health() if h.enabled)
    calls=[]
    async def fake(only_source=None, *, targets, progress):
        calls.append(only_source)
        reports = [RunReport(src.name, src.name != name) for src in targets]
        for report in reports:
            progress(report.source_name,report,5)
        return reports
    monkeypatch.setattr(ctx.runner,"run_all",fake)
    scheduler=create_scheduler(ctx,app)
    assert not any(j.id.startswith("digest") for j in scheduler.get_jobs())
    async with app.state.collect_lock:
        with pytest.raises(HTTPException) as exc:
            await collect(app)
        assert exc.value.status_code==409
    await scheduler.get_job("watch_sources").func()
    restarted = create_app(ctx.cfg)
    monkeypatch.setattr(restarted.state.ctx.runner,"run_all",fake)
    scheduler = create_scheduler(restarted.state.ctx, restarted)
    await scheduler.get_job("retry_sources").func()
    await scheduler.get_job("retry_sources").func()
    assert calls==[None,name]
    with ctx.db.connect() as con:
        assert [r[0] for r in con.execute("SELECT origin FROM collection_runs ORDER BY id")]==["定时","重试"]


def test_collection_tasks(app, monkeypatch):
    import asyncio
    import threading
    import time
    from app.pipeline.runner import RunReport

    ctx = app.state.ctx
    member = login(app, "member")
    client = login(app, "collector")
    with ctx.db.connect() as con:
        con.execute("UPDATE accounts SET is_admin=1 WHERE username='collector'")
    path = "/api/sources/tasks"
    assert member.post(path, json={}).status_code == 403
    assert member.get(path + "/history").status_code == 403
    one, two = ctx.runner.targets()[:2]
    release = threading.Event()
    calls = []

    async def simulated(source, client):
        calls.append(source.name)
        if source == two and calls.count(two.name) == 1:
            while not release.is_set():
                await asyncio.sleep(.01)
            return RunReport(two.name, False, error="ConnectError: token=private")
        return RunReport(source.name, True, fetched=5, inserted=2, updated=3)

    monkeypatch.setattr(ctx.runner, "run_source", simulated)
    with ctx.db.connect() as con:
        con.execute("UPDATE source_health SET enabled=source_name IN (?,?)", (one.name, two.name))

    def wait_for(predicate):
        for _ in range(100):
            run = client.get(path + "/history").json()["runs"][0]
            if predicate(run):
                return run
            time.sleep(.02)
        pytest.fail("task did not reach expected state")

    with client:
        assert client.post(path,json={"source":"oops"}).status_code == 422
        assert client.post(path,json={"retry_of":1}).status_code == 422
        assert client.post(path,json={"source_name":"unknown"}).status_code == 404
        started = client.post(path, json={})
        assert started.status_code == 202
        run_id = started.json()["id"]
        run = wait_for(lambda r: r["inserted"]==2)
        assert run["status"] == "运行中"
        assert client.post(path,json={}).status_code == 409
        assert client.post("/api/sources/run",json={}).status_code == 409
        release.set()
        failed = wait_for(lambda r:r["status"]=="部分失败")
        assert "private" not in str(failed)
        assert all(s["elapsed_ms"] is not None for s in failed["steps"])
        assert client.post(path,json={"source_name":one.name,"retry_of":run_id}).status_code == 409
        retry = {"source_name":two.name,"retry_of":run_id}
        ctx.repo.set_source_enabled(two.name, False)
        assert client.post(path,json=retry).status_code == 409
        ctx.repo.set_source_enabled(two.name, True)
        assert client.post(path,json=retry).status_code == 202
        done = wait_for(lambda r:r["status"]=="完成")
        assert done["steps"][0]["parent_id"]==run_id
        assert done["steps"][0]["attempt"]==1
        assert client.post(path,json=retry).status_code == 409
        assert calls.count(one.name)==1 and calls.count(two.name)==2


def test_collection_startup_without_scheduler(app):
    with app.state.ctx.db.connect() as con:
        con.execute("INSERT INTO collection_runs(id,origin,status) VALUES (99,'手动','运行中')")
        con.execute("INSERT INTO collection_steps(run_id,source_name,display_name) VALUES (99,'a','A')")
    with TestClient(app), app.state.ctx.db.connect() as con:
        assert con.execute("SELECT status FROM collection_runs WHERE id=99").fetchone()[0]=="中断"
        assert con.execute("SELECT status FROM collection_steps WHERE run_id=99").fetchone()[0]=="中断"


def test_source_quality_scopes_and_windows(app, monkeypatch):
    from app.pipeline import supplement
    admin, other, member = (login(app, name) for name in ("quality", "observer", "regular"))
    path = "/api/sources/quality"
    assert member.get(path).status_code == 403
    with app.state.ctx.db.connect() as con:
        con.execute("UPDATE accounts SET is_admin=1 WHERE username<>'regular'")
        con.execute("UPDATE jobs SET deadline='',company='甲公司',location='上海'")
        for i in range(4):
            con.execute("""INSERT INTO jobs(source,dedup_key,title,company,location,url,first_seen_at,last_seen_at)
                VALUES ('ncss',?,'研发','甲公司','上海','https://example.org','','')""", (f"key{i}",))
        for age,status in [(0,'完成'),(1,'完成'),(2,'失败'),(3,'中断'),(9,'完成'),(20,'失败')]:
            key = con.execute("""INSERT INTO collection_runs(origin,status,started)
                VALUES ('手动',?,datetime('now',?))""",(status,f"-{age} days")).lastrowid
            con.execute("""INSERT INTO collection_steps(run_id,source_name,display_name,status)
                VALUES (?,'ncss','测试平台',?)""", (key,status))
    assert admin.get(path+"?days=91").status_code==422
    assert admin.get(path).is_success
    user = admin.get("/api/auth/me").json()
    with app.state.workspaces.open(user).db.connect() as con:
        for kind,status in [('notice','ok'),('notice','sparse'),('model','ok'),
                            ('model','failed'),('model','failed'),('cache','ok'),
                            ('blocked','failed'),('local','ok')]:
            con.execute("""INSERT INTO analysis_events(source,job_id,kind,model,status,elapsed_ms,error)
                VALUES ('ncss',1,?,'',?,1,'JSON private-content')""", (kind,status))
        con.execute("UPDATE jobs SET deadline='2099-12-31'")
    for files in [[],[{"error":"sensitive"}],[{"rows":[{"text":"secret"}]}]]:
        monkeypatch.setattr(supplement,"attachments",lambda url: files)
        assert admin.get("/api/jobs/1/attachments").is_success

    def item(client, suffix=""):
        response = client.get(path+suffix)
        assert response.is_success
        assert all(s not in response.text for s in ("private-content","sensitive","secret"))
        return next(r for r in response.json()["items"] if r["source"]=="ncss")

    data = item(admin)
    assert data["collection"]=={"ok":2,"total":3}
    assert data["previous"]=={"ok":1,"total":1}
    assert data["jobs"]==5 and data["fields"]["报名截止"]==0
    assert data["model"]=={"ok":1,"total":3}
    assert data["notice"]=={"ok":1,"total":2}
    assert data["attachment"]=={"ok":1,"total":3}
    assert data["reasons"]["AI · 模型输出异常"]==2
    assert data["score"]==73.3 and len(data["alerts"])==3
    assert item(admin,"?days=30")["collection"]=={"ok":3,"total":5}
    assert item(admin,"?days=1")["score"] is None
    second = item(other)
    assert second["score"]==data["score"]
    assert second["model"]["total"]==0 and not second["reasons"]


def test_public_deadline_review(app, monkeypatch):
    from datetime import date, timedelta
    from app.pipeline import deadline_checks as dc
    admin, member = login(app,"operator"), login(app,"viewer")
    path = "/api/sources/ncss/deadlines"
    db=app.state.ctx.db
    with db.connect() as con:
        con.execute("UPDATE accounts SET is_admin=1 WHERE username='operator'")
        con.execute("UPDATE jobs SET deadline='',url='https://job.ncss.cn/student/jobs/sample/detail.html' WHERE id=1")
    assert member.post(path+"/scan").status_code==403
    assert member.get("/api/jobs/1").json()["deadline"]==""
    assert admin.get("/api/jobs/1").json()["deadline"]==""
    assert member.patch("/api/jobs/1",json={"deadline":"2098-01-01"}).is_success
    tomorrow = (date.today()+timedelta(days=10)).isoformat()

    async def page(url):
        return "发布日期：2026-01-01\n报名截止时间：\n"+tomorrow

    monkeypatch.setattr(dc,"fetch_notice",page)
    res=admin.post(path+"/scan").json()
    assert res["coverage"]=={"known":0,"total":1}
    item=res["items"][0]
    assert item["day"]==tomorrow and item["evidence"][0]["quote"].endswith(tomorrow)
    payload={"token":item["token"]}
    assert member.post(path+"/confirm",json=payload).status_code==403
    with db.connect() as con:
        con.execute("UPDATE jobs SET deadline='2099-01-01' WHERE id=1")
    assert admin.post(path+"/confirm",json=payload).status_code==409
    with db.connect() as con:
        con.execute("UPDATE jobs SET deadline='' WHERE id=1")
    token=admin.post(path+"/scan").json()["items"][0]["token"]
    result=admin.post(path+"/confirm",json={"token":token})
    assert result.json()["after"]["known"]==1
    assert admin.post(path+"/confirm",json={"token":token}).status_code==409
    assert admin.get("/api/jobs/1").json()["deadline"]==tomorrow
    assert member.get("/api/jobs/1").json()["deadline"]=="2098-01-01"


@pytest.mark.asyncio
async def test_official_deadline_conflicts(monkeypatch):
    from datetime import date,timedelta
    from app.pipeline import deadline_checks as dc
    from app.pipeline.analysis import extract_notice
    day=(date.today()+timedelta(days=5)).isoformat()
    html=f'<meta charset="utf-8"><div class="jobdetail-box"><li>截止时间：{day}</li><div class="mainContent">岗位说明</div></div>'
    assert day in extract_notice(html.encode(),"job.ncss.cn")
    row={"source":"sasac","url":"https://www.sasac.gov.cn/sample"}
    text="更新日期：2026-01-01。笔试报名截止："+day
    async def page(url):
        return text
    monkeypatch.setattr(dc,"fetch_notice",page)
    monkeypatch.setattr(dc,"attachments",lambda url:[dict(url=url,title="岗位表",rows=[
        {"text":"简历投递截止日期："+day,"location":"第2行"}])])
    result=await dc.inspect(row)
    assert result["day"]==day and "第2行" in result["evidence"][0]["origin"]
    text="网申截止："+(date.today()+timedelta(days=7)).isoformat()
    assert not (await dc.inspect(row))["day"]
