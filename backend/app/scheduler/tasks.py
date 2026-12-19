"""APScheduler setup: watch (collection) and digest (summary push) schedules."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_MISSED, EVENT_JOB_MAX_INSTANCES
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import HTTPException

from app.notify.digest import run_digest
from app.pipeline.collection import collect, pending_retries
from app.state import AppContext

logger = logging.getLogger("recruit_app.scheduler")


def create_scheduler(ctx: AppContext, app=None) -> AsyncIOScheduler:
    tz = ZoneInfo(ctx.cfg.app_timezone)
    scheduler = AsyncIOScheduler(timezone=tz)

    async def watch_job() -> None:
        logger.info("Scheduled watch_job started")
        if app is not None:
            if app.state.collect_lock.locked() or not ctx.runner.targets():
                return
            reports = await collect(app)
        else:
            reports = await ctx.runner.run_all()
        summary = ", ".join(
            f"{r.source_name}:+{r.inserted}" if r.ok else f"{r.source_name}:ERR"
            for r in reports
        )
        logger.info("Scheduled watch_job finished (%s)", summary)

    async def digest_job() -> None:
        logger.info("Scheduled digest_job started")
        res = await run_digest(ctx.repo, ctx.notifier, rules=ctx.rules, dry_run=False, force_send=False)
        logger.info("Scheduled digest_job finished: %s", res.get("sent"))

    scheduler.add_job(
        watch_job,
        trigger=IntervalTrigger(minutes=max(ctx.cfg.watch_interval_minutes, 5), timezone=tz),
        id="watch_sources",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )

    if ctx.cfg.account_mode and app is not None:
        from app.api.inbox import scan_accounts

        def incident(job, detail):
            app.state.incidents.appendleft({"time":datetime.now(timezone.utc).isoformat(),
                                            "job":job,"detail":detail})

        def job_issue(event):
            kind = {EVENT_JOB_ERROR:"任务异常", EVENT_JOB_MISSED:"错过执行时间",
                    EVENT_JOB_MAX_INSTANCES:"上次任务未结束"}.get(event.code)
            incident(event.job_id, kind)

        scheduler.add_listener(job_issue, EVENT_JOB_ERROR | EVENT_JOB_MISSED | EVENT_JOB_MAX_INSTANCES)

        async def reminders():
            failures = await asyncio.to_thread(scan_accounts, app.state.workspaces)
            if failures:
                incident("account_reminders", f"{failures} 个工作区扫描失败")

        async def retry():
            for name, parent in pending_retries(ctx):
                if app.state.collect_lock.locked():
                    break
                try:
                    await collect(app, name, "重试", parent)
                except HTTPException as exc:
                    # Another collection or source toggle can supersede a queued retry.
                    if exc.status_code not in (404, 409):
                        raise

        for name, task, minutes in [("account_reminders", reminders, 1), ("retry_sources", retry, 5)]:
            scheduler.add_job(task, trigger=IntervalTrigger(minutes=minutes, timezone=tz),
                              id=name, coalesce=True, max_instances=1)
        return scheduler

    for hh, mm in ctx.cfg.parsed_digest_times():
        scheduler.add_job(
            digest_job,
            trigger=CronTrigger(hour=hh, minute=mm, timezone=tz),
            id=f"digest_{hh:02d}_{mm:02d}",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

    return scheduler
