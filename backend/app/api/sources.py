"""Source health monitoring, toggle, and manual collection endpoints."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.accounts import PUBLIC
from app.pipeline.source_quality import report
from app.db.schemas import SourceHealthOut
from app.pipeline.collection import collect, launch
from app.state import AppContext

router = APIRouter(prefix="/api/sources", tags=["sources"])


class SourceToggleBody(BaseModel):
    enabled: bool


class SourceRunBody(BaseModel):
    source_name: str | None = None


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


@router.get("", response_model=list[SourceHealthOut])
def list_sources(request: Request) -> list[SourceHealthOut]:
    return _ctx(request).repo.list_source_health()


@router.patch("/{source_name}")
def toggle_source(
    request: Request, source_name: str, body: SourceToggleBody
) -> dict[str, object]:
    ok = _ctx(request).repo.set_source_enabled(source_name, body.enabled)
    if not ok:
        raise HTTPException(status_code=404, detail="数据源不存在")
    return {"source_name": source_name, "enabled": body.enabled}


@router.post("/run")
async def run_sources(
    request: Request, body: SourceRunBody | None = None
) -> dict[str, object]:
    target = body.source_name if body else None
    reports = await collect(request.app, target, "手动")
    return {
        "reports": [asdict(r) for r in reports],
        "total_inserted": sum(r.inserted for r in reports),
        "total_fetched": sum(r.fetched for r in reports),
    }


class TaskBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_name: str | None = Field(default=None, min_length=1, max_length=120)
    retry_of: int | None = Field(default=None, gt=0)


@router.post("/tasks", status_code=202)
async def start_task(request: Request, body: TaskBody):
    if body.retry_of and not body.source_name:
        raise HTTPException(422, "请选择需要重试的来源")
    origin = "手动重试" if body.retry_of else "手动"
    run_id, _ = await launch(request.app, body.source_name, origin, body.retry_of)
    return {"id": run_id}


@router.get("/tasks/history")
def history(request: Request):
    ctx = _ctx(request)
    with ctx.db.connect() as con:
        con.execute("BEGIN")
        runs = [dict(r, steps=[]) for r in con.execute(
            "SELECT * FROM collection_runs ORDER BY id DESC LIMIT 20")]
        if runs:
            by_id = {run["id"]: run for run in runs}
            for step in con.execute("""SELECT s.*, COALESCE(h.enabled,0) AS enabled,
                    NOT EXISTS (SELECT 1 FROM collection_steps newer
                        WHERE newer.source_name=s.source_name AND newer.run_id>s.run_id) AS latest
                FROM collection_steps s LEFT JOIN source_health h ON h.source_name=s.source_name
                WHERE s.run_id>=? ORDER BY s.run_id DESC,s.source_name""", (runs[-1]["id"],)):
                by_id[step["run_id"]]["steps"].append(dict(step))
    return {"enabled":ctx.cfg.scheduler_enabled,"minutes":max(ctx.cfg.watch_interval_minutes,5),
            "auto_retry":ctx.cfg.account_mode and ctx.cfg.scheduler_enabled,"runs":runs}


@router.get("/quality")
def source_quality(request: Request, days: int = Query(7, ge=1, le=90)):
    return report(_ctx(request).db, request.state.ctx.db, days, PUBLIC)


class ConfirmDeadline(BaseModel):
    token: str = Field(min_length=32, max_length=32)


def deadline_context(request, source):
    from app.pipeline.deadline_checks import SUPPORTED
    ctx = _ctx(request)
    if source not in SUPPORTED:
        raise HTTPException(404, "该来源暂不支持专项核对")
    return ctx


@router.get("/{source}/deadlines")
def deadline_results(request: Request, source: str):
    from app.pipeline.deadline_checks import checks
    return checks(deadline_context(request, source), source, PUBLIC)


@router.post("/{source}/deadlines/scan")
async def scan_deadlines(request: Request, source: str):
    from app.pipeline.deadline_checks import scan, checks
    ctx = deadline_context(request, source)
    lock = request.app.state.deadline_lock
    if lock.locked():
        raise HTTPException(409, "已有公告核对任务，请稍后再试")
    async with lock:
        ids = await scan(ctx, source, PUBLIC)
        return {**checks(ctx, source, PUBLIC), "scanned": ids}


@router.post("/{source}/deadlines/confirm")
def confirm_deadline(request: Request, source: str, body: ConfirmDeadline):
    import json
    from datetime import date
    from app.pipeline.deadline_checks import classify, coverage, snapshot
    ctx = deadline_context(request, source)
    with ctx.db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(f"""SELECT j.*,c.result,c.snapshot FROM jobs j
            JOIN deadline_checks c ON j.id=c.job_id
            WHERE c.token=? AND j.source=? AND c.applied IS NULL AND c.checked>=datetime('now','-1 day')
              AND COALESCE(j.deadline,'')='' AND {PUBLIC}""", (body.token,source)).fetchone()
        if not row or snapshot(row)!=row["snapshot"]:
            raise HTTPException(409, "核对记录已过期或岗位已变化，请重新检查")
        result = json.loads(row["result"])
        value, _ = classify(result["evidence"], date.today())
        if not result["day"] or result["day"] != value:
            raise HTTPException(409, "没有可确认的唯一截止日期")
        before = coverage(con, source, PUBLIC)
        con.execute("UPDATE jobs SET deadline=?,version=version+1 WHERE id=?", (value,row["id"]))
        con.execute("UPDATE deadline_checks SET applied=CURRENT_TIMESTAMP WHERE token=?", (body.token,))
        after = coverage(con, source, PUBLIC)
    if ctx.cfg.account_mode:
        pool = request.app.state.workspaces
        with pool.lock:
            pool.updated.clear()
    return dict(before=before,after=after,deadline=value)
