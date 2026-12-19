"""Account mode exposes a bounded public catalogue and per-account applications."""
import hashlib
import secrets
import sqlite3
import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.db.database import Database
from app.db.repository import StaleJob
from app.db.schemas import PipelineStage, UserStatus

COOKIE = "radar_session"
TTL = 12 * 3600


def initialize(db: Database):
    with db.connect() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
            salt BLOB NOT NULL, password_hash BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS account_sessions (
            digest TEXT PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES accounts(id)
                ON DELETE CASCADE, expires INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS session_expiry ON account_sessions(expires);
        CREATE TABLE IF NOT EXISTS account_audit (
            id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP,
            actor_id INTEGER REFERENCES accounts(id), target_id INTEGER NOT NULL REFERENCES accounts(id),
            action TEXT NOT NULL, revoked INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS password_attempts (
            bucket TEXT NOT NULL, created INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS password_attempt_time ON password_attempts(created);
        CREATE TABLE IF NOT EXISTS applications (
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
            user_status TEXT NOT NULL, notes TEXT NOT NULL, pipeline_stage TEXT NOT NULL,
            next_event_at TEXT NOT NULL, version INTEGER NOT NULL,
            PRIMARY KEY(account_id,job_id)
        );
        CREATE INDEX IF NOT EXISTS application_status ON applications(account_id,user_status);
        CREATE INDEX IF NOT EXISTS application_job ON applications(job_id);
        CREATE TRIGGER IF NOT EXISTS preserve_tracked_jobs BEFORE DELETE ON jobs
        WHEN EXISTS(SELECT 1 FROM applications WHERE job_id=OLD.id)
        BEGIN SELECT RAISE(IGNORE); END;
        """)
        columns = {r["name"] for r in con.execute("PRAGMA table_info(accounts)")}
        if "workspace" not in columns:
            con.execute("ALTER TABLE accounts ADD COLUMN workspace TEXT")
        if "is_admin" not in columns:
            con.execute("ALTER TABLE accounts ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0")
        for name, default in (("enabled", 1), ("revision", 0)):
            if name not in columns:
                con.execute(f"ALTER TABLE accounts ADD COLUMN {name} INTEGER NOT NULL DEFAULT {default}")
        con.execute("UPDATE accounts SET workspace=lower(hex(randomblob(16))) WHERE workspace IS NULL")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS account_workspace ON accounts(workspace)")
        if not any(r["name"] == "client" for r in con.execute("PRAGMA table_info(account_sessions)")):
            con.execute("ALTER TABLE account_sessions ADD COLUMN client TEXT NOT NULL DEFAULT '未知浏览器'")


def protect(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if request.method != "GET" and request.headers.get("X-Radar-Client") != "web":
        raise HTTPException(403, "请从求职雷达页面操作")


router = APIRouter(prefix="/api", dependencies=[Depends(protect)])


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_一-龥]{2,24}$")
    password: str = Field(min_length=10, max_length=128)


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=3,
                          maxmem=64 * 1024 * 1024, dklen=32)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def browser(request):
    agent = request.headers.get("user-agent", "")
    for key, name in (("Edg/", "Edge"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"),
                      ("CriOS/", "Chrome"), ("Safari/", "Safari")):
        if key in agent:
            return name
    return "未知浏览器"


def reserve_attempt(request, username):
    # Reserve before running scrypt, including attempts made in parallel.
    bucket = digest(username.lower())
    now = int(time.time())
    with request.app.state.ctx.db.connect() as con:
        con.execute("DELETE FROM password_attempts WHERE created<=?", (now - 300,))
        count = con.execute("SELECT COUNT(*) FROM password_attempts WHERE bucket=?", (bucket,)).fetchone()[0]
        if count >= 6:
            raise HTTPException(429, "密码尝试过多，请在 5 分钟后重试")
        con.execute("INSERT INTO password_attempts VALUES (?,?)", (bucket, now))
    return bucket


@router.post("/auth/register", status_code=201)
def register(body: Credentials, request: Request):
    salt = secrets.token_bytes(16)
    key = password_hash(body.password, salt)
    with request.app.state.ctx.db.connect() as con:
        try:
            con.execute("INSERT INTO accounts(username,salt,password_hash,workspace) VALUES (?,?,?,lower(hex(randomblob(16))))",
                        (body.username.lower(), salt, key))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "该用户名已注册") from None
    return {"registered": True}


@router.post("/auth/login")
def login(body: Credentials, request: Request, response: Response):
    bucket = reserve_attempt(request, body.username)
    with request.app.state.ctx.db.connect() as con:
        row = con.execute("SELECT * FROM accounts WHERE username=?",
                          (body.username.lower(),)).fetchone()
        key = password_hash(body.password, row["salt"] if row else bytes(16))
        if not row or not secrets.compare_digest(row["password_hash"], key):
            raise HTTPException(401, "用户名或密码错误")
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        con.execute("DELETE FROM account_sessions WHERE expires<=? OR digest=?",
                    (now, digest(request.cookies.get(COOKIE, ""))))
        # A simultaneous password change invalidates a previous verification.
        if not con.execute("SELECT 1 FROM accounts WHERE id=? AND password_hash=? AND revision=?",
                           (row["id"], row["password_hash"], row["revision"])).fetchone():
            raise HTTPException(401, "账户已更新，请重新登录")
        if not row["enabled"]:
            raise HTTPException(403, "账户已停用，请联系管理员")
        con.execute("DELETE FROM password_attempts WHERE bucket=?", (bucket,))
        con.execute("INSERT INTO account_sessions(digest,account_id,expires,client) VALUES (?,?,?,?)",
                    (digest(token), row["id"], now + TTL, browser(request)))
    response.set_cookie(COOKIE, token, max_age=TTL, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", path="/api")
    return {"username": row["username"], "session": digest(token)}


def identity(request: Request):
    sid = digest(request.cookies.get(COOKIE, ""))
    with request.app.state.ctx.db.connect() as con:
        row = con.execute("""SELECT a.id,a.username,a.workspace,a.is_admin FROM accounts a
            JOIN account_sessions s ON s.account_id=a.id WHERE digest=? AND expires>? AND a.enabled=1""",
            (sid, int(time.time()))).fetchone()
    if not row:
        raise HTTPException(401, "请重新登录")
    return {**dict(row), "session": sid}


@router.get("/auth/me")
def me(user=Depends(identity)):
    return {k: user[k] for k in ("username","session","workspace","is_admin")}


def current(request: Request, user=Depends(identity)):
    # An older tab must not submit its draft under a newly logged-in account.
    if request.headers.get("X-Radar-Session") != user["session"]:
        raise HTTPException(401, "会话已切换，请刷新页面")
    return user


@router.post("/auth/logout")
def logout(request: Request, response: Response, user=Depends(current)):
    with request.app.state.ctx.db.connect() as con:
        con.execute("DELETE FROM account_sessions WHERE digest=?", (user["session"],))
    response.delete_cookie(COOKIE, path="/api")
    return {"ok": True}


@router.get("/auth/sessions")
def sessions(request: Request, user=Depends(current)):
    with request.app.state.ctx.db.connect() as con:
        rows = con.execute("""SELECT digest,client,expires FROM account_sessions
            WHERE account_id=? AND expires>? ORDER BY digest=? DESC,expires DESC""",
            (user["id"], int(time.time()), user["session"])).fetchall()
    return [{"current": row["digest"] == user["session"], "client": row["client"],
             "login_at": row["expires"] - TTL, "expires": row["expires"]} for row in rows]


@router.post("/auth/logout-others")
def logout_others(request: Request, user=Depends(current)):
    with request.app.state.ctx.db.connect() as con:
        removed = con.execute("DELETE FROM account_sessions WHERE account_id=? AND digest<>? AND expires>?",
                              (user["id"], user["session"], int(time.time()))).rowcount
    return {"removed": removed}


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=10, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


@router.post("/auth/password")
def change_password(body: PasswordChange, request: Request, response: Response, user=Depends(current)):
    if body.current_password == body.new_password or not body.new_password.strip():
        raise HTTPException(422, "请使用与原密码不同的新密码，不能全部为空格")
    bucket = reserve_attempt(request, user["username"])
    with request.app.state.ctx.db.connect() as con:
        row = con.execute("SELECT salt,password_hash FROM accounts WHERE id=?", (user["id"],)).fetchone()
        if not secrets.compare_digest(password_hash(body.current_password, row["salt"]), row["password_hash"]):
            raise HTTPException(403, "当前密码错误")
        salt = secrets.token_bytes(16)
        key = password_hash(body.new_password, salt)
        changed = con.execute("""UPDATE accounts SET salt=?,password_hash=?
            WHERE id=? AND password_hash=? AND EXISTS (
                SELECT 1 FROM account_sessions WHERE digest=? AND account_id=? AND expires>?)""",
            (salt, key, user["id"], row["password_hash"], user["session"], user["id"], int(time.time())))
        if not changed.rowcount:
            raise HTTPException(401, "会话已失效，请重新登录")
        con.execute("DELETE FROM account_sessions WHERE account_id=?", (user["id"],))
        con.execute("DELETE FROM password_attempts WHERE bucket=?", (bucket,))
    response.delete_cookie(COOKIE, path="/api")
    return {"ok": True}


# Project only public metadata. Never select legacy notes, raw payloads or analysis.
PUBLIC = """j.source != 'manual' AND
    CASE WHEN json_valid(j.raw_json) THEN json_extract(j.raw_json,'$.parent_job_id') IS NULL
         ELSE 0 END"""
class Application(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_status: UserStatus
    notes: str = Field(max_length=3000)
    pipeline_stage: PipelineStage
    next_event_at: datetime | None
    version: int = Field(ge=0, lt=2**53)


@router.put("/jobs/{job_id}/application")
def save(job_id: int, body: Application, request: Request, user=Depends(current)):
    ctx = request.app.state.workspaces.open(user)
    try:
        job = ctx.repo.update_job(job_id, user_status=body.user_status, notes=body.notes,
            pipeline_stage=body.pipeline_stage, version=body.version,
            next_event_at=body.next_event_at.strftime("%Y-%m-%d %H:%M") if body.next_event_at else "")
    except StaleJob:
        raise HTTPException(409, "记录已更新，请刷新后再编辑") from None
    if not job:
        raise HTTPException(404, "岗位不存在")
    return {"version":job.version}
