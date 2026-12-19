"""Local account administration. No account workspace is opened here."""
from typing import Literal
import sqlite3
import time
import shutil
from datetime import datetime, timezone

from app import backups

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.accounts import current, protect

router = APIRouter(prefix="/api/admin", dependencies=[Depends(protect)])


def administrator(user=Depends(current)):
    if not user["is_admin"]:
        raise HTTPException(403, "仅管理员可操作")
    return user


@router.get("/operations")
def operations(request: Request, actor=Depends(administrator)):
    state = request.app.state
    db = state.ctx.db
    with db.connect() as con:
        orphans = backups.orphan_count(con)
        retry = con.execute("""SELECT COUNT(*) FROM collection_steps s JOIN source_health h
            ON s.source_name=h.source_name WHERE pending=1 AND h.enabled=1""").fetchone()[0]
        jobs = con.execute("SELECT count(*) FROM jobs").fetchone()[0]
        sources = con.execute("SELECT count(*) FROM source_health WHERE enabled=1").fetchone()[0]
        issues = con.execute("""SELECT source_name, consecutive_failures, last_run_at
            FROM source_health WHERE enabled=1 AND consecutive_failures>0
            ORDER BY consecutive_failures DESC""").fetchall()
        runs = con.execute("""SELECT started,origin,status,failed FROM collection_runs
            WHERE status NOT IN ('完成','运行中') ORDER BY id DESC LIMIT 15""").fetchall()
    scheduler = getattr(state, "scheduler", None)
    running = bool(scheduler and scheduler.running)
    tasks = [{"id":j.id,"next":j.next_run_time.isoformat() if j.next_run_time else None}
             for j in scheduler.get_jobs()] if running else []
    root = backups.location(db.db_path)
    copies = [] if root.is_symlink() else sorted(
        [p.name for p in root.glob("*") if backups.SNAPSHOT.fullmatch(p.name)
         and not p.is_symlink() and (p/"manifest.json").is_file()], reverse=True)
    return {"uptime":int(time.monotonic()-state.started),"scheduler":running,"tasks":tasks,
            "retry":retry,"collecting":state.collect_lock.locked(),
            "jobs":jobs,"orphans":orphans,"sources":sources,"issues":[dict(r) for r in issues],
            "incidents":list(state.incidents),"runs":[dict(r) for r in runs],
            "free":shutil.disk_usage(db.db_path.parent).free,"copies":copies}


class Maintenance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["backup","check","verify","quarantine"]
    snapshot: str = Field("", max_length=40)


@router.post("/operations")
def maintain(body: Maintenance, request: Request, actor=Depends(administrator)):
    state = request.app.state
    db = state.ctx.db.db_path
    if not state.maintenance.acquire(blocking=False):
        raise HTTPException(409,"已有维护任务执行中")
    try:
        if body.action == "quarantine":
            with state.ctx.db.connect() as con:
                con.execute("BEGIN IMMEDIATE")
                return {"quarantined":backups.quarantine(con)}
        if body.action == "check":
            return backups.inspect_databases(db)
        if body.action == "verify":
            return backups.drill(db, body.snapshot)
        return backups.snapshot(db)
    except (ValueError, OSError, sqlite3.Error) as exc:
        state.incidents.appendleft({"time":datetime.now(timezone.utc).isoformat(),
            "job":body.action, "detail":type(exc).__name__})
        detail = str(exc) if type(exc) is ValueError else "维护未完成，请检查文件权限、备份清单和可用空间"
        raise HTTPException(409, detail) from exc
    finally:
        state.maintenance.release()


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["admin", "member", "enable", "disable"]
    revision: int = Field(ge=0)


def modify(con, target_id, change, actor=None):
    """Caller holds a write transaction. A null actor denotes the local CLI."""
    if actor:
        valid = con.execute("""SELECT 1 FROM accounts a JOIN account_sessions s ON a.id=s.account_id
            WHERE a.id=? AND enabled=1 AND is_admin=1 AND s.digest=?
            AND s.expires>CAST(strftime('%s','now') AS INTEGER)""",
            (actor["id"], actor["session"])).fetchone()
        if not valid:
            raise HTTPException(403, "管理权限已失效")
        if actor["id"] == target_id:
            raise HTTPException(409, "不能在后台更改自己的权限或状态")
    row = con.execute("SELECT * FROM accounts WHERE id=?", (target_id,)).fetchone()
    if not row:
        raise HTTPException(404, "账户不存在")
    if row["revision"] != change.revision:
        raise HTTPException(409, "账户已被其他管理员修改，请刷新后重试")
    admin, enabled = row["is_admin"], row["enabled"]
    if change.action in ("admin", "member"):
        if not enabled:
            raise HTTPException(409, "请先启用账户再修改角色")
        admin = int(change.action == "admin")
    else:
        enabled = int(change.action == "enable")
    if (admin, enabled) == (row["is_admin"], row["enabled"]):
        return {"changed": False, "revoked": 0}
    if row["is_admin"] and row["enabled"] and not con.execute(
        "SELECT 1 FROM accounts WHERE is_admin=1 AND enabled=1 AND id<>?", (target_id,)
    ).fetchone():
        raise HTTPException(409, "至少保留一个已启用的管理员")
    con.execute("UPDATE accounts SET is_admin=?,enabled=?,revision=revision+1 WHERE id=?",
                (admin, enabled, target_id))
    revoked = con.execute("DELETE FROM account_sessions WHERE account_id=?", (target_id,)).rowcount
    con.execute("INSERT INTO account_audit(actor_id,target_id,action,revoked) VALUES (?,?,?,?)",
                (actor["id"] if actor else None, target_id, change.action, revoked))
    return {"changed": True, "revoked": revoked}


@router.patch("/users/{target_id}")
def update(target_id: int, change: Change, request: Request, actor=Depends(administrator)):
    with request.app.state.ctx.db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        return modify(con, target_id, change, actor)


@router.get("/users")
def users(request: Request, q: str = Query("", max_length=24),
          page: int = Query(1, ge=1, le=100000), actor=Depends(administrator)):
    with request.app.state.ctx.db.connect() as con:
        con.execute("BEGIN")
        term = q.strip().lower()
        total = con.execute("SELECT COUNT(*) FROM accounts WHERE instr(username,?)>0", (term,)).fetchone()[0]
        rows = con.execute("""SELECT id,username,is_admin,enabled,revision,id=? AS self
            FROM accounts WHERE instr(username,?)>0 ORDER BY id DESC LIMIT 15 OFFSET ?""",
            (actor["id"], term, (page - 1)*15)).fetchall()
        events = con.execute("""SELECT e.created, a.username AS actor, t.username AS target,
            e.action,e.revoked FROM account_audit e LEFT JOIN accounts a ON a.id=e.actor_id
            JOIN accounts t ON t.id=e.target_id ORDER BY e.id DESC LIMIT 20""").fetchall()
    return {"items": [dict(r) for r in rows], "total": total, "recent": [dict(e) for e in events]}
