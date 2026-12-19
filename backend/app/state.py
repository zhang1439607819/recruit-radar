"""Shared application state container for dependency injection and testing."""

from __future__ import annotations

from asyncio import Lock
from dataclasses import dataclass, field
from weakref import WeakValueDictionary

from app.config import FilterRules, Settings
from app.db.database import Database
from app.db.repository import JobRepository
from app.notify.channels import BaseNotifier, build_notifier
from app.pipeline.embeddings import EmbeddingEngine, JobVectorCache
from app.pipeline.runner import CollectionRunner
from app.sources.base import SourceRegistry
from app.sources.registry import build_source_registry


@dataclass
class AppContext:
    cfg: Settings
    rules: FilterRules
    db: Database
    repo: JobRepository
    registry: SourceRegistry
    notifier: BaseNotifier
    runner: CollectionRunner
    embedding_engine: EmbeddingEngine
    vector_cache: JobVectorCache
    analysis_locks: WeakValueDictionary[str, Lock] = field(default_factory=WeakValueDictionary)


def create_app_context(cfg: Settings) -> AppContext:
    rules = FilterRules.load(cfg.resolved_rules_path())
    db = Database(cfg.resolved_db_path())
    repo = JobRepository(db)
    registry = build_source_registry(cfg, rules)
    notifier = build_notifier(cfg)
    runner = CollectionRunner(
        repo=repo,
        registry=registry,
        cfg=cfg,
        rules=rules,
        notifier=notifier,
    )
    embedding_engine = EmbeddingEngine(cfg)
    vector_cache = JobVectorCache(db, embedding_engine)
    return AppContext(
        cfg=cfg,
        rules=rules,
        db=db,
        repo=repo,
        registry=registry,
        notifier=notifier,
        runner=runner,
        embedding_engine=embedding_engine,
        vector_cache=vector_cache,
    )
