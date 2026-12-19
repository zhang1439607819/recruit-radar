"""Collection runner: polite rate limiting, normalization, filtering, and health alerts."""

from __future__ import annotations

import asyncio
import logging
from time import monotonic
from typing import Callable
from dataclasses import dataclass

import httpx

from app.config import FilterRules, Settings
from app.db.repository import JobRepository
from app.notify.channels import BaseNotifier
from app.pipeline.filters import should_keep_job
from app.pipeline.normalizer import normalize_job
from app.sources.base import BaseSource, SourceRegistry

logger = logging.getLogger("recruit_app.runner")


@dataclass
class RunReport:
    source_name: str
    ok: bool
    fetched: int = 0
    kept: int = 0
    inserted: int = 0
    updated: int = 0
    filtered_out: int = 0
    error: str = ""


class CollectionRunner:
    """Orchestrates running registered sources into the SQLite repository."""

    def __init__(
        self,
        *,
        repo: JobRepository,
        registry: SourceRegistry,
        cfg: Settings,
        rules: FilterRules,
        notifier: BaseNotifier,
    ) -> None:
        self.repo = repo
        self.registry = registry
        self.cfg = cfg
        self.rules = rules
        self.notifier = notifier
        self._sync_source_health_rows()

    def _sync_source_health_rows(self) -> None:
        active_names = set(self.registry.names())
        with self.repo.db.connect() as conn:
            for row in conn.execute("SELECT source_name FROM source_health").fetchall():
                if row["source_name"] not in active_names:
                    conn.execute(
                        "DELETE FROM source_health WHERE source_name = ?",
                        (row["source_name"],),
                    )
        for src in self.registry.all():
            self.repo.ensure_source_health(
                source_name=src.name,
                display_name=src.display_name,
                tier=src.tier,
                enabled=src.enabled_by_default,
            )

    def refresh_rules(self, rules: FilterRules) -> None:
        self.rules = rules

    async def run_source(
        self, source: BaseSource, client: httpx.AsyncClient
    ) -> RunReport:
        try:
            raw_items = await source.fetch(client)
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            logger.warning("Source %s failed: %s", source.name, err)
            failures = self.repo.record_source_failure(source.name, err)
            if failures == self.cfg.source_alert_threshold and not self.cfg.account_mode:
                await self.notifier.send(
                    title=f"⚠️ 数据源连续失效告警：{source.display_name}",
                    markdown_body=(
                        f"数据源 **{source.display_name}** (`{source.name}`) "
                        f"已连续失败 **{failures}** 次。\n\n"
                        f"- 最近错误：`{err}`\n"
                        f"- 建议检查目标站点接口或页面结构是否变更。"
                    ),
                )
            return RunReport(source_name=source.name, ok=False, error=err)

        kept_jobs = []
        filtered_out = 0
        for raw in raw_items:
            norm = normalize_job(
                raw, self.rules, default_category=source.default_category
            )
            keep, _ = should_keep_job(
                norm,
                self.rules,
                require_positive_keyword=source.require_positive_keyword,
                apply_preferences=False,
            )
            if keep:
                kept_jobs.append(norm)
            else:
                filtered_out += 1

        inserted, updated = self.repo.upsert_jobs(kept_jobs)
        self.repo.record_source_success(
            source_name=source.name,
            fetched_count=len(raw_items),
            new_count=inserted,
        )
        return RunReport(
            source_name=source.name,
            ok=True,
            fetched=len(raw_items),
            kept=len(kept_jobs),
            inserted=inserted,
            updated=updated,
            filtered_out=filtered_out,
        )

    def targets(self, only_source: str | None = None) -> list[BaseSource]:
        health_map = {h.source_name: h for h in self.repo.list_source_health()}
        targets: list[BaseSource] = []
        if only_source:
            src = self.registry.get(only_source)
            targets = [src] if src else []
        else:
            for src in self.registry.all():
                h = health_map.get(src.name)
                if h is None or h.enabled:
                    targets.append(src)

        return targets

    async def run_all(
        self, only_source: str | None = None, *,
        targets: list[BaseSource] | None = None,
        progress: Callable[[str, RunReport | None, int], None] | None = None,
    ) -> list[RunReport]:
        if targets is None:
            targets = self.targets(only_source)
        if not targets:
            return [RunReport(only_source, False, error="未知数据源")] if only_source else []
        timeout = httpx.Timeout(self.cfg.request_timeout_seconds)
        sem = asyncio.Semaphore(4)

        async def _guarded(src: BaseSource, client: httpx.AsyncClient) -> RunReport:
            async with sem:
                if progress:
                    progress(src.name, None, 0)
                started = monotonic()
                try:
                    result = await asyncio.wait_for(
                        self.run_source(src, client),
                        timeout=max(self.cfg.request_timeout_seconds * 4, 55.0),
                    )
                except asyncio.TimeoutError:
                    err = "TimeoutError: 数据源请求超时"
                    self.repo.record_source_failure(src.name, err)
                    result = RunReport(source_name=src.name, ok=False, error=err)
                except Exception as exc:
                    err = type(exc).__name__ + ": 数据处理失败"
                    self.repo.record_source_failure(src.name, err)
                    result = RunReport(src.name, False, error=err)
                if progress:
                    progress(src.name, result, round((monotonic() - started) * 1000))
                return result

        async with httpx.AsyncClient(timeout=timeout) as client:
            tasks = [asyncio.create_task(_guarded(src, client)) for src in targets]
            try:
                reports = list(await asyncio.gather(*tasks))
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        if only_source is None:
            pruned = self.repo.delete_expired_jobs(keep_tracked=True)
            if pruned.get("deleted"):
                logger.info(
                    "Auto-pruned %d expired/stale untracked jobs (expired=%d, stale=%d)",
                    pruned["deleted"],
                    pruned.get("deleted_expired", 0),
                    pruned.get("deleted_stale", 0),
                )
        return reports
