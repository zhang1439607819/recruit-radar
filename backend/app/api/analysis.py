"""Job analysis is opt-in. It never updates the job itself."""
import asyncio
import hashlib
import json
from datetime import datetime, timezone
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.pipeline.analysis import (
    MAX_TEXT, ModelOutputError, fetch_notice, local_extract, model_extract, source_text, verified,
    substantive, warnings_for, channel_deadlines, title_only,
)

from app.api.monitor import track
from app.pipeline.quality import assess, summarize

router = APIRouter(prefix="/api/jobs", tags=["analysis"])


class Analyze(BaseModel):
    text: str = Field(min_length=2, max_length=MAX_TEXT)
    mode: Literal["local", "model"] = "local"


def get_row(ctx, job_id):
    with ctx.db.connect() as conn:
        row = conn.execute(
            "SELECT j.*, a.result, a.fingerprint FROM jobs j LEFT JOIN job_analysis a "
            "ON j.id=a.job_id WHERE j.id=?", (job_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "岗位不存在")
    return row


def configured(cfg):
    return bool(cfg.llm_model and cfg.llm_base_url and cfg.llm_api_key)


@router.get("/{job_id}/analysis")
def read_analysis(request: Request, job_id: int):
    ctx = request.state.ctx
    row = get_row(ctx, job_id)
    previous = json.loads(row["result"]) if row["result"] else None
    return {"fingerprint": row["fingerprint"], "quality": assess(row, previous["text"] if previous else ""),
            "source": source_text(row), "model": ctx.cfg.llm_model if configured(ctx.cfg) else "",
            "result": previous}


class QualityInput(BaseModel):
    text: str = Field(default="", max_length=MAX_TEXT)


@router.post("/{job_id}/quality")
def quality(request: Request, job_id: int, body: QualityInput):
    return assess(get_row(request.state.ctx, job_id), body.text.strip())


@router.get("/quality/sources")
def quality_sources(request: Request):
    return summarize(request.state.ctx)


@router.post("/{job_id}/notice")
async def notice(request: Request, job_id: int):
    ctx = request.state.ctx
    row = get_row(ctx, job_id)
    with track(ctx, row, "notice") as event:
        result = await read_notice(row)
        if result.get("hint"):
            event["status"] = "sparse"
        return result


async def read_notice(row):
    try:
        text = await asyncio.wait_for(fetch_notice(row["url"]), timeout=18)
    except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
        raise HTTPException(504, "公告网站响应超时，请稍后重试或粘贴正文") from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"公告网站返回 {exc.response.status_code}，请打开原公告核对") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "无法连接公告网站，请稍后重试或粘贴正文") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if title_only(text):
        return {"text": "", "overview": text.partition("\n职位详情\n")[0],
                "hint": "来源页的职位详情仅重复岗位名称，未调用模型。可补充完整招聘公告后再分析。"}
    if len(text.partition("\n职位详情\n")[2] or text) < 60 and not substantive(text, source_text(row)):
        return {"text": text, "overview": text,
                "hint": "页面未提供足够的岗位要求，未调用模型。可补充公告正文后再分析。"}
    return {"text": text}


@router.post("/{job_id}/analysis")
async def analyze(request: Request, job_id: int, body: Analyze):
    ctx = request.state.ctx
    cfg = ctx.cfg
    row = get_row(ctx, job_id)
    text = body.text.strip()
    if len(text) < 2:
        raise HTTPException(422, "请输入公告正文")
    if body.mode == "model" and not configured(cfg):
        raise HTTPException(409, "尚未配置模型，可使用本地解析")
    model = cfg.llm_model if body.mode == "model" else ""

    version = "v2.1" if channel_deadlines(text) else "v2"
    key = json.dumps([version, body.mode, model, cfg.llm_base_url, text])
    fingerprint = hashlib.sha256(key.encode()).hexdigest()
    # Serialize identical requests in this FastAPI process, including requests from different jobs.
    lock = ctx.analysis_locks.setdefault(fingerprint, asyncio.Lock())
    async with lock:
        with track(ctx, row, "local" if not model else "blocked", model) as event:
            result = await extract_and_save(ctx, job_id, text, model, fingerprint, event)
            if model and result["cached"]:
                event["kind"] = "cache"
            return result


async def extract_and_save(ctx, job_id, text, model, fingerprint, event):
    row = get_row(ctx, job_id)
    if fingerprint == row["fingerprint"]:
        return {**json.loads(row["result"]), "cached": True}
    if model:
        with ctx.db.connect() as conn:
            cached = conn.execute(
                "SELECT result FROM job_model_cache WHERE fingerprint=? LIMIT 1", (fingerprint,)
            ).fetchone()
        if cached:
            result = json.loads(cached["result"])
            store_result(ctx, job_id, fingerprint, result)
            return {**result, "cached": True}
        report = assess(row, text)
        if not report["allowed"]:
            raise HTTPException(422, report["reason"])
        event["kind"] = "model"
        try:
            extracted = await asyncio.wait_for(model_extract(ctx.cfg, text), timeout=90)
            event["tokens"] = extracted.tokens
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            message = {401: "请检查 API 密钥", 402: "请检查模型账户余额", 429: "模型服务繁忙，请稍后再试"}
            raise HTTPException(502, message.get(status, f"模型服务返回 {status}")) from exc
        except ModelOutputError as exc:
            event["tokens"] = getattr(exc, "tokens", None)
            raise HTTPException(502, str(exc)) from exc
        except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
            raise HTTPException(504, "等待模型回复超时，请稍后重试或使用本地解析") from exc
        except httpx.HTTPError as exc:
            raise HTTPException(502, "模型服务连接中断，请稍后重试") from exc
    else:
        extracted = local_extract(text)
    facts = verified(extracted, text)
    if model:
        facts = [f for f in facts if f.field not in {"岗位", "单位", "地点"}]
    if not facts:
        raise HTTPException(422, "没有可核验的字段，请补充完整公告或改用其他解析方式")
    result = {"facts": [fact.model_dump() for fact in facts], "model": model, "text": text,
              "created_at": datetime.now(timezone.utc).isoformat(), "version": 2,
              "warnings": warnings_for(text), "tokens": extracted.tokens}
    if extracted.skipped:
        result["warnings"].append(f"已跳过 {extracted.skipped} 条格式异常的结果，请核对公告原文。")
    store_result(ctx, job_id, fingerprint, result)
    return {**result, "cached": False}


def store_result(ctx, job_id, fingerprint, result):
    payload = json.dumps(result, ensure_ascii=False)
    with ctx.db.connect() as conn:
        saved = conn.execute(
            "INSERT OR REPLACE INTO job_analysis(job_id,fingerprint,result) "
            "SELECT id,?,? FROM jobs WHERE id=?",
            (fingerprint, payload, job_id),
        )
        if not saved.rowcount:
            raise HTTPException(404, "岗位已删除")
        if result["model"]:
            conn.execute(
                "INSERT OR REPLACE INTO job_model_cache(job_id,fingerprint,result) VALUES (?,?,?)",
                (job_id, fingerprint, payload),
            )


@router.get("/{job_id}/trace")
async def trace_sources(request: Request, job_id: int):
    from app.pipeline.supplement import trace
    ctx = request.state.ctx
    return await trace(ctx, get_row(ctx, job_id))


@router.get("/{job_id}/attachments")
async def read_attachments(request: Request, job_id: int):
    from app.pipeline.supplement import attachments
    row = get_row(request.state.ctx, job_id)
    with track(request.state.ctx, row, "attachment") as event:
        try:
            files = await asyncio.wait_for(asyncio.to_thread(attachments, row["url"]), timeout=28)
        except (ValueError, httpx.HTTPError, asyncio.TimeoutError) as exc:
            raise HTTPException(422, "未能读取附件，请打开原公告查看") from exc
        if not files:
            event.update(status="empty", error="未发现支持的附件")
        elif not any(item.get("rows") for item in files):
            event.update(status="failed", error="未能从附件提取内容")
        return files


@router.post("/{job_id}/attachments/import")
async def import_attachment(request: Request, job_id: int, ext: str):
    """Read a bounded binary body; neither persist the file nor send it to a model."""
    from app.pipeline.attachments import MAX_BYTES, DocumentError, parse_file
    get_row(request.state.ctx, job_id)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "附件不能超过 4 MB")
        data.extend(chunk)
    try:
        return await asyncio.to_thread(parse_file, bytes(data), ext.lower())
    except DocumentError as exc:
        raise HTTPException(422, str(exc)) from exc
