"""Dashboard stats, rule management, and digest preview/push endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.db.schemas import DashboardStats, DigestLogOut, RulesUpdate
from app.notify.digest import run_digest
from app.state import AppContext

router = APIRouter(prefix="/api", tags=["system"])


def _ctx(request: Request) -> AppContext:
    return request.state.ctx


@router.get("/stats", response_model=DashboardStats)
def get_stats(request: Request) -> DashboardStats:
    return _ctx(request).repo.get_stats()


@router.get("/rules")
def get_rules(request: Request) -> dict[str, object]:
    ctx = _ctx(request)
    return {
        "preferred_locations": ctx.rules.preferred_locations,
        "preferred_categories": ctx.rules.preferred_categories,
        "positive_keywords": ctx.rules.positive_keywords,
        "negative_keywords": ctx.rules.negative_keywords,
        "cs_keywords": ctx.rules.cs_keywords,
        "search_keywords": ctx.rules.search_keywords,
        "push_channel": ctx.cfg.push_channel,
        "watch_interval_minutes": ctx.cfg.watch_interval_minutes,
        "digest_times": ctx.cfg.digest_times,
    }


@router.put("/rules")
def update_rules(request: Request, body: RulesUpdate) -> dict[str, object]:
    ctx = _ctx(request)
    if body.preferred_locations is not None:
        ctx.rules.preferred_locations = [x.strip() for x in body.preferred_locations if x.strip()]
    if body.preferred_categories is not None:
        ctx.rules.preferred_categories = [x.strip() for x in body.preferred_categories if x.strip()]
    if body.positive_keywords is not None:
        ctx.rules.positive_keywords = [x.strip() for x in body.positive_keywords if x.strip()]
    if body.negative_keywords is not None:
        ctx.rules.negative_keywords = [x.strip() for x in body.negative_keywords if x.strip()]
    if body.cs_keywords is not None:
        ctx.rules.cs_keywords = [x.strip() for x in body.cs_keywords if x.strip()]
    if body.search_keywords is not None:
        ctx.rules.search_keywords = [x.strip() for x in body.search_keywords if x.strip()]

    ctx.rules.save(ctx.cfg.resolved_rules_path())
    ctx.runner.refresh_rules(ctx.rules)
    return {
        "saved": True,
        "preferred_locations": ctx.rules.preferred_locations,
        "preferred_categories": ctx.rules.preferred_categories,
        "positive_keywords": ctx.rules.positive_keywords,
        "negative_keywords": ctx.rules.negative_keywords,
        "cs_keywords": ctx.rules.cs_keywords,
        "search_keywords": ctx.rules.search_keywords,
    }


@router.get("/digest/logs", response_model=list[DigestLogOut])
def list_digest_logs(request: Request) -> list[DigestLogOut]:
    return _ctx(request).repo.list_digest_logs(limit=20)


@router.post("/digest/preview")
async def preview_digest(request: Request) -> dict[str, object]:
    ctx = _ctx(request)
    return await run_digest(ctx.repo, ctx.notifier, rules=ctx.rules, dry_run=True, force_send=True)


@router.post("/digest/send")
async def send_digest(request: Request) -> dict[str, object]:
    ctx = _ctx(request)
    return await run_digest(ctx.repo, ctx.notifier, rules=ctx.rules, dry_run=False, force_send=True)
