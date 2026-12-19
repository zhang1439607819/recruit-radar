"""V1.8 Zero-cost local batch announcement enrichment & verified deadline backfill."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.pipeline.analysis import (
    HOSTS,
    channel_deadlines,
    fetch_notice,
    local_extract,
    source_text,
    substantive,
    title_only,
    verified,
    warnings_for,
)
from app.pipeline.normalizer import parse_date_str

logger = logging.getLogger(__name__)


def _pick_safe_deadline(facts: list[Any]) -> str:
    """Return an unambiguous verified deadline (YYYY-MM-DD) suitable for automatic backfill."""
    today = date.today()
    min_ok = today - timedelta(days=30)
    max_ok = today + timedelta(days=540)

    candidates: list[tuple[str, str]] = []
    for f in facts:
        if f.field != "截止日期":
            continue
        parsed = parse_date_str(f.value)
        if not parsed:
            continue
        try:
            d = date.fromisoformat(parsed)
        except ValueError:
            continue
        if min_ok <= d <= max_ok:
            candidates.append((parsed, f.position or ""))

    if not candidates:
        return ""
    unique_dates = list(dict.fromkeys(d for d, _ in candidates))
    if len(unique_dates) == 1:
        return unique_dates[0]
    # If multiple channels exist, prefer an explicit campus-recruitment deadline.
    campus = [
        d for d, pos in candidates if any(k in pos for k in ("校园", "校招", "应届"))
    ]
    unique_campus = list(dict.fromkeys(campus))
    if len(unique_campus) == 1:
        return unique_campus[0]
    return ""


def get_enrichment_overview(ctx) -> dict[str, Any]:
    """Return live coverage metrics for notice analysis and deadline completeness."""
    with ctx.db.connect() as conn:
        totals = conn.execute(
            """
            SELECT
                COUNT(*) AS active_total,
                SUM(CASE WHEN a.job_id IS NOT NULL THEN 1 ELSE 0 END) AS analyzed_total,
                SUM(CASE WHEN COALESCE(j.deadline, '') = '' THEN 1 ELSE 0 END) AS missing_deadline_total,
                SUM(CASE WHEN a.job_id IS NULL AND COALESCE(j.deadline, '') = '' THEN 1 ELSE 0 END) AS enrichable_missing_deadline
            FROM jobs j
            LEFT JOIN job_analysis a ON j.id = a.job_id
            WHERE j.user_status != 'ignored'
            """
        ).fetchone()
        by_source_rows = conn.execute(
            """
            SELECT
                j.source,
                COUNT(*) AS total,
                SUM(CASE WHEN a.job_id IS NOT NULL THEN 1 ELSE 0 END) AS analyzed,
                SUM(CASE WHEN COALESCE(j.deadline, '') != '' THEN 1 ELSE 0 END) AS with_deadline
            FROM jobs j
            LEFT JOIN job_analysis a ON j.id = a.job_id
            WHERE j.user_status != 'ignored'
            GROUP BY j.source
            ORDER BY total DESC
            """
        ).fetchall()

    active_total = int(totals["active_total"] or 0)
    analyzed_total = int(totals["analyzed_total"] or 0)
    missing_deadline_total = int(totals["missing_deadline_total"] or 0)
    return {
        "active_total": active_total,
        "analyzed_total": analyzed_total,
        "unanalyzed_total": max(0, active_total - analyzed_total),
        "missing_deadline_total": missing_deadline_total,
        "enrichable_missing_deadline": int(totals["enrichable_missing_deadline"] or 0),
        "deadline_coverage": round((active_total - missing_deadline_total) / active_total, 3)
        if active_total
        else 0.0,
        "analysis_coverage": round(analyzed_total / active_total, 3) if active_total else 0.0,
        "by_source": [
            {
                "source": r["source"],
                "total": int(r["total"]),
                "analyzed": int(r["analyzed"] or 0),
                "with_deadline": int(r["with_deadline"] or 0),
            }
            for r in by_source_rows
        ],
    }


def _select_candidates(
    ctx,
    *,
    limit: int,
    sources: list[str] | None,
    only_missing_deadline: bool,
) -> list[dict[str, Any]]:
    where = ["j.user_status != 'ignored'", "a.job_id IS NULL"]
    params: list[Any] = []
    if only_missing_deadline:
        where.append("COALESCE(j.deadline, '') = ''")
    if sources:
        marks = ",".join("?" for _ in sources)
        where.append(f"j.source IN ({marks})")
        params.extend(sources)

    sql = f"""
        SELECT j.*
        FROM jobs j
        LEFT JOIN job_analysis a ON j.id = a.job_id
        WHERE {' AND '.join(where)}
        ORDER BY
            CASE j.user_status WHEN 'saved' THEN 0 WHEN 'applied' THEN 1 ELSE 2 END,
            CASE WHEN COALESCE(j.deadline, '') = '' THEN 0 ELSE 1 END,
            j.first_seen_at DESC,
            j.id DESC
        LIMIT ?
    """
    params.append(max(limit * 8, 240))
    with ctx.db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()

    # Priority 1: saved / applied jobs first; Priority 2: round-robin across sources
    # so a single high-volume feed (e.g. ncss) never starves rich announcement portals.
    priority_rows: list[dict[str, Any]] = []
    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        parts = urlsplit(row["url"] or "")
        if not (parts.scheme in {"http", "https"} and parts.netloc in HOSTS and parts.path.strip("/")):
            continue
        item = dict(row)
        if item["user_status"] in ("saved", "applied"):
            priority_rows.append(item)
        else:
            buckets.setdefault(item["source"], []).append(item)

    selected: list[dict[str, Any]] = []
    for item in priority_rows:
        selected.append(item)
        if len(selected) >= limit:
            return selected

    # Favor rich announcement portals earlier in the round-robin cycle
    preferred_order = [
        "sasac",
        "tobacco",
        "boc_official",
        "pbc_fintech",
        "hr_henan_zngg",
        "hr_chongqing_sydw",
        "hr_shandong",
        "hr_shaanxi",
        "hr_xian",
        "hr_henan",
    ]
    source_keys = [s for s in preferred_order if s in buckets] + [
        s for s in buckets if s not in preferred_order
    ]
    while len(selected) < limit and source_keys:
        next_keys: list[str] = []
        for s in source_keys:
            if len(selected) >= limit:
                break
            q = buckets[s]
            if q:
                selected.append(q.pop(0))
            if q:
                next_keys.append(s)
        source_keys = next_keys

    return selected


async def run_batch_enrichment(
    ctx,
    *,
    limit: int = 20,
    sources: list[str] | None = None,
    only_missing_deadline: bool = True,
    concurrency: int = 4,
    fetcher=None,
) -> dict[str, Any]:
    """Fetch public notice pages and run zero-LLM local extraction + safe deadline backfill."""
    t0 = time.perf_counter()
    limit = max(1, min(limit, 60))
    candidates = _select_candidates(
        ctx,
        limit=limit,
        sources=sources,
        only_missing_deadline=only_missing_deadline,
    )
    if not candidates:
        return {
            "attempted": 0,
            "enriched": 0,
            "deadlines_backfilled": 0,
            "skipped_sparse": 0,
            "failed": 0,
            "vectors_updated": 0,
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
            "details": [],
            "overview": get_enrichment_overview(ctx),
        }

    fetch_fn = fetcher or fetch_notice
    sem = asyncio.Semaphore(max(1, min(concurrency, 6)))

    async def process_one(row: dict[str, Any]) -> dict[str, Any]:
        async with sem:
            try:
                text = await asyncio.wait_for(fetch_fn(row["url"]), timeout=12)
            except asyncio.TimeoutError:
                return {"job_id": row["id"], "title": row["title"], "source": row["source"], "status": "failed", "reason": "读取超时"}
            except (httpx.HTTPError, ValueError) as exc:
                return {"job_id": row["id"], "title": row["title"], "source": row["source"], "status": "failed", "reason": (str(exc) or exc.__class__.__name__)[:120]}
            except Exception as exc:
                logger.warning("Unexpected enrichment fetch error for job %s: %s", row["id"], exc)
                return {"job_id": row["id"], "title": row["title"], "source": row["source"], "status": "failed", "reason": "读取异常"}

        if not text or title_only(text):
            return {"job_id": row["id"], "title": row["title"], "source": row["source"], "status": "sparse", "reason": "页面仅含标题"}
        detail_part = text.partition("\n职位详情\n")[2] or text
        if len(detail_part) < 40 and not substantive(text, source_text(row)):
            return {"job_id": row["id"], "title": row["title"], "source": row["source"], "status": "sparse", "reason": "正文过短"}

        extracted = local_extract(text)
        facts = verified(extracted, text)
        if not facts:
            return {"job_id": row["id"], "title": row["title"], "source": row["source"], "status": "sparse", "reason": "无可核验字段"}

        version = "v2.1" if channel_deadlines(text) else "v2"
        key = json.dumps([version, "local", "", ctx.cfg.llm_base_url, text])
        fingerprint = hashlib.sha256(key.encode()).hexdigest()
        payload_obj = {
            "facts": [f.model_dump() for f in facts],
            "model": "",
            "text": text,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "version": 2,
            "warnings": warnings_for(text),
            "tokens": None,
        }
        inferred_deadline = _pick_safe_deadline(facts) if not (row.get("deadline") or "").strip() else ""
        return {
            "job_id": row["id"],
            "title": row["title"],
            "source": row["source"],
            "status": "enriched",
            "facts_count": len(facts),
            "fingerprint": fingerprint,
            "payload": payload_obj,
            "deadline_backfilled": inferred_deadline,
        }

    outcomes = await asyncio.gather(*(process_one(r) for r in candidates))

    enriched_ids: list[int] = []
    deadlines_backfilled = 0
    skipped_sparse = 0
    failed = 0
    details: list[dict[str, Any]] = []

    with ctx.db.connect() as conn:
        for out in outcomes:
            st = out["status"]
            if st == "enriched":
                jid = int(out["job_id"])
                # Never overwrite an existing analysis (especially a paid model analysis).
                cur = conn.execute(
                    "INSERT OR IGNORE INTO job_analysis(job_id, fingerprint, result) VALUES (?, ?, ?)",
                    (jid, out["fingerprint"], json.dumps(out["payload"], ensure_ascii=False)),
                )
                if cur.rowcount:
                    enriched_ids.append(jid)
                dl = out.get("deadline_backfilled") or ""
                if dl:
                    upd = conn.execute(
                        "UPDATE jobs SET deadline=? WHERE id=? AND COALESCE(deadline, '') = ''",
                        (dl, jid),
                    )
                    if upd.rowcount:
                        deadlines_backfilled += 1
                details.append(
                    {
                        "job_id": jid,
                        "title": out["title"][:48],
                        "source": out["source"],
                        "status": "enriched",
                        "facts_count": out["facts_count"],
                        "deadline": dl,
                    }
                )
            elif st == "sparse":
                skipped_sparse += 1
                details.append(
                    {
                        "job_id": out["job_id"],
                        "title": out["title"][:48],
                        "source": out["source"],
                        "status": "sparse",
                        "reason": out.get("reason", ""),
                    }
                )
            else:
                failed += 1
                details.append(
                    {
                        "job_id": out["job_id"],
                        "title": out["title"][:48],
                        "source": out["source"],
                        "status": "failed",
                        "reason": out.get("reason", ""),
                    }
                )

    vectors_updated = 0
    if enriched_ids and getattr(ctx, "vector_cache", None) is not None:
        from app.api.recommend import _load_jobs_by_ids
        from app.pipeline.embeddings import build_job_embedding_text

        refreshed = _load_jobs_by_ids(ctx, enriched_ids)
        if refreshed:
            jobs_text = {
                int(j["id"]): build_job_embedding_text(
                    title=str(j.get("title") or ""),
                    company=str(j.get("company") or ""),
                    category=str(j.get("category") or ""),
                    location=str(j.get("location") or ""),
                    tags=list(j.get("tags") or []),
                    requirements=j.get("requirements") or {},
                )
                for j in refreshed
            }
            _, vec_stats = ctx.vector_cache.get_or_compute(jobs_text)
            vectors_updated = int(vec_stats.cache_misses)

    return {
        "attempted": len(candidates),
        "enriched": len(enriched_ids),
        "deadlines_backfilled": deadlines_backfilled,
        "skipped_sparse": skipped_sparse,
        "failed": failed,
        "vectors_updated": vectors_updated,
        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        "details": details[:30],
        "overview": get_enrichment_overview(ctx),
    }
