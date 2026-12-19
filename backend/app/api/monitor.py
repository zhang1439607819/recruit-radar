"""Record each server request separately from the mutable result cache."""
import json
import logging
import sqlite3
from contextlib import contextmanager
from time import monotonic
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/monitor", tags=["monitor"])


@contextmanager
def track(ctx, row, kind, model=""):
    start = monotonic()
    event = dict(kind=kind, status="ok", tokens=None, error="")
    try:
        yield event
    except Exception as exc:
        event["status"] = "failed"
        event["error"] = str(exc.detail)[:120] if isinstance(exc, HTTPException) else "内部异常"
        raise
    finally:
        try:
            with ctx.db.connect() as conn:
                conn.execute("""INSERT INTO analysis_events
                    (source,job_id,kind,model,status,elapsed_ms,tokens,error)
                    VALUES (?,?,?,?,?,?,?,?)""",
                    (row["source"], row["id"], event["kind"], model, event["status"],
                     round((monotonic()-start)*1000), event["tokens"], event["error"]))
        except sqlite3.Error:
            logging.exception("Failed to persist monitoring event")


class Review(BaseModel):
    fingerprint: str
    labels: list[Literal["correct", "wrong"]] = Field(min_length=1, max_length=110)
    missed: int = Field(ge=0, le=1000)


@router.get("/reviews")
def reviews(request: Request):
    with request.state.ctx.db.connect() as conn:
        rows = conn.execute("""SELECT j.id,j.title,j.source,a.fingerprint,a.result,r.labels,r.missed
            FROM job_analysis a JOIN jobs j ON j.id=a.job_id
            LEFT JOIN analysis_reviews r ON r.job_id=a.job_id AND r.fingerprint=a.fingerprint
            ORDER BY r.labels IS NULL DESC,j.id DESC""").fetchall()
    return [dict(id=r["id"], title=r["title"], source=r["source"], fingerprint=r["fingerprint"],
                 labels=json.loads(r["labels"]) if r["labels"] else [], missed=r["missed"] or 0,
                 model=json.loads(r["result"])["model"]) for r in rows]


@router.put("/reviews/{job_id}")
def review(request: Request, job_id: int, body: Review):
    with request.state.ctx.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM job_analysis WHERE job_id=?", (job_id,)).fetchone()
        if not row or row["fingerprint"] != body.fingerprint:
            raise HTTPException(409, "分析结果已更新，请刷新后重新核对")
        result = json.loads(row["result"])
        if len(body.labels) != len(result["facts"]):
            raise HTTPException(422, "请核对每一项提取结果")
        conn.execute("""INSERT OR REPLACE INTO analysis_reviews(job_id,fingerprint,model,labels,missed)
                     VALUES(?,?,?,?,?)""", (job_id,body.fingerprint,result["model"],
                                            json.dumps(body.labels),body.missed))
    return {"saved": True}


@router.get("")
def metrics(request: Request, days: int = Query(7, ge=1, le=365)):
    where = " FROM analysis_events WHERE created>=datetime('now',?)"
    args = (f"-{days} days",)
    columns = """count(*) FILTER(WHERE kind='model') calls,
        count(*) FILTER(WHERE kind='model' AND status='ok') successes,
        count(*) FILTER(WHERE kind='cache' AND status='ok') hits,
        count(*) FILTER(WHERE kind='blocked') blocked,
        count(*) FILTER(WHERE kind='local') local,
        count(*) FILTER(WHERE kind='notice') reads,
        count(*) FILTER(WHERE kind='notice' AND status='ok') readable,
        count(*) FILTER(WHERE kind='notice' AND status='sparse') sparse,
        count(*) FILTER(WHERE kind='model' AND tokens IS NULL) unknown,
        coalesce(sum(tokens),0) tokens,
        round(avg(elapsed_ms) FILTER(WHERE kind='model')) latency"""
    with request.state.ctx.db.connect() as conn:
        totals = dict(conn.execute("SELECT "+columns+where,args).fetchone())
        sources = [dict(r) for r in conn.execute("SELECT source,"+columns+where+
                   " GROUP BY source ORDER BY calls DESC,reads DESC",args)]
        recent = [dict(r) for r in conn.execute("SELECT *"+where+" ORDER BY id DESC LIMIT 25",args)]
        labels = conn.execute("""SELECT r.model,r.labels,r.missed FROM analysis_reviews r
            JOIN job_analysis a ON a.job_id=r.job_id AND a.fingerprint=r.fingerprint""").fetchall()
    quality = {}
    for row in labels:
        score = quality.setdefault(row["model"], dict(samples=0, correct=0, wrong=0, missed=0))
        score["samples"] += 1
        score["missed"] += row["missed"]
        for key in json.loads(row["labels"]):
            score[key] += 1
    return dict(totals=totals,sources=sources,recent=recent,quality=quality)
