"""Private, persistent reminders. No external notification provider is used."""
import logging
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.db.repository import FRESH_JOB_SQL, stale_cutoff_str

router = APIRouter(prefix="/api/inbox", tags=["inbox"])
logger = logging.getLogger(__name__)


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deadline_days: int = Field(3, ge=0, le=30)
    event_hours: int = Field(24, ge=0, le=168)
    keywords: str = Field("", max_length=120)
    city: str = Field("", max_length=40)
    daily: str = Field("08:00", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")


def terms(value):
    return [s.strip().casefold() for s in re.split("[，,、；;]", value) if s.strip()]


def generate(ctx, now=None):
    now = now or datetime.now(ZoneInfo(ctx.cfg.app_timezone))
    today = now.date()
    day = today.isoformat()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    with ctx.db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT * FROM reminder_settings WHERE id=1").fetchone()
        prefs = Preferences.model_validate_json(row["preferences"]) if row else Preferences()

        def add(job, kind, key, body):
            con.execute("""INSERT INTO inbox(job_id,kind,event_key,body,created)
                SELECT ?1,?2,?3,?4,?5 WHERE NOT EXISTS (
                    SELECT 1 FROM inbox WHERE job_id=?1 AND kind=?2 AND event_key=?3
                )""", (job["id"], kind, key, body, stamp))

        # Superseded dates must not leave a misleading unread badge.
        con.execute("""UPDATE inbox SET seen=1 WHERE seen=0 AND EXISTS (
            SELECT 1 FROM jobs j WHERE j.id=inbox.job_id AND (
                (kind='报名截止' AND (j.user_status!='saved' OR j.deadline!=event_key OR event_key<?))
                OR (kind='日程提醒' AND (j.user_status='ignored' OR j.pipeline_stage='已结束'
                    OR strftime('%Y-%m-%d %H:%M',j.next_event_at) IS NOT event_key OR event_key<?))
            ))""", (day, stamp))

        if prefs.deadline_days:
            end = (today + timedelta(days=prefs.deadline_days)).isoformat()
            for j in con.execute("""SELECT id,deadline FROM jobs WHERE user_status='saved'
                    AND date(deadline) BETWEEN ? AND ?""", (day, end)):
                add(j, "报名截止", j["deadline"], j["deadline"] + " 截止，请核对报名时间")
        if prefs.event_hours:
            end = (now + timedelta(hours=prefs.event_hours)).strftime("%Y-%m-%d %H:%M")
            for j in con.execute("""SELECT id,next_event_title,pipeline_stage,
                    strftime('%Y-%m-%d %H:%M',next_event_at) AS moment FROM jobs
                    WHERE next_event_at != '' AND user_status!='ignored'
                    AND pipeline_stage NOT IN ('已结束') AND moment BETWEEN ? AND ?""", (stamp, end)):
                label = j["next_event_title"] or j["pipeline_stage"] or "求职日程"
                add(j, "日程提醒", j["moment"], j["moment"] + " " + label)
        keys, cities = terms(prefs.keywords), terms(prefs.city)
        if row and (keys or cities) and row["last_day"] < day and stamp[-5:] >= prefs.daily:
            for j in con.execute(f"""SELECT * FROM jobs WHERE id>? AND source!='manual'
                    AND user_status='new' AND {FRESH_JOB_SQL}""",
                    (row["cursor"], day, stale_cutoff_str(today))):
                text = " ".join(j[k] or "" for k in ("title","company","category","tags")).casefold()
                if keys and not any(k in text for k in keys):
                    continue
                if cities and not any(c in (j["location"] or "").casefold() for c in cities):
                    continue
                add(j, "新增岗位", "new", " · ".join(filter(None, [j["company"], j["location"]])))
            con.execute("""UPDATE reminder_settings SET last_day=?,
                cursor=(SELECT COALESCE(MAX(id),0) FROM jobs) WHERE id=1""", (day,))
    return prefs


def scan_accounts(pool):
    failures = 0
    with pool.shared.db.connect() as con:
        users = con.execute("SELECT id,workspace FROM accounts WHERE enabled=1").fetchall()
    for user in users:
        try:
            generate(pool.open(user))
        except Exception:
            failures += 1
            logger.exception("Reminder scan failed for account %s", user["id"])
    return failures


@router.get("")
def inbox(request: Request, unread: bool=False, page: int=Query(1, ge=1, le=100000)):
    ctx = request.state.ctx
    prefs = generate(ctx)
    with ctx.db.connect() as con:
        count, pending = con.execute("SELECT count(*),count(*) FILTER(WHERE seen=0) FROM inbox").fetchone()
        rows = con.execute("""SELECT i.id,i.job_id,i.kind,i.body,i.created,i.seen,j.title
            FROM inbox i JOIN jobs j ON j.id=i.job_id WHERE (?=0 OR seen=0)
            ORDER BY i.id DESC LIMIT 15 OFFSET ?""", (unread, (page-1)*15)).fetchall()
    return {"items": [dict(x) for x in rows], "total": pending if unread else count,
            "unread": pending, "preferences":prefs, "timezone":ctx.cfg.app_timezone}


@router.put("/preferences")
def preferences(request: Request, body: Preferences):
    ctx = request.state.ctx
    with ctx.db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT preferences FROM reminder_settings WHERE id=1").fetchone()
        old = Preferences.model_validate_json(row[0]) if row else None
        if old and (old.keywords,old.city)==(body.keywords,body.city):
            con.execute("UPDATE reminder_settings SET preferences=? WHERE id=1",(body.model_dump_json(),))
        else:
            con.execute("""INSERT OR REPLACE INTO reminder_settings(id,preferences,cursor)
                VALUES(1,?,(SELECT COALESCE(MAX(id),0) FROM jobs))""",(body.model_dump_json(),))
    return body


@router.post("/read")
def mark(request: Request, message_id: int | None=Query(None, ge=1)):
    with request.state.ctx.db.connect() as con:
        if message_id is None:
            con.execute("UPDATE inbox SET seen=1 WHERE seen=0")
        elif not con.execute("UPDATE inbox SET seen=1 WHERE id=?", (message_id,)).rowcount:
            raise HTTPException(404,"消息不存在")
    return {"ok": True}
