"""FastAPI application entrypoint with APScheduler lifecycle and PWA static serving."""

from __future__ import annotations

import asyncio
import sqlite3
from threading import Lock
from time import monotonic
from collections import deque
import logging
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import AsyncIterator

from fastapi import Depends, FastAPI, Request
from app.workspaces import Workspaces, bind
from app.api.accounts import protect
from app.api.inbox import router as inbox_router
from app.db.repository import StaleJob
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.analysis import router as analysis_router
from app.api.accounts import router as accounts_router
from app.api.profile import router as profile_router
from app.api.recommend import router as recommend_router
from app.api.resumes import router as resumes_router
from app.api.monitor import router as monitor_router
from app.api.jobs import router as jobs_router
from app.api.sources import router as sources_router
from app.api.system import router as system_router
from app.config import PROJECT_ROOT, Settings, settings
from app.scheduler.tasks import create_scheduler
from app.pipeline.collection import interrupt_unfinished
from app.state import create_app_context

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)

FRONTEND_DIR = PROJECT_ROOT / "web" / "dist"
if not (FRONTEND_DIR / "index.html").is_file():
    FRONTEND_DIR = PROJECT_ROOT / "frontend"


def create_app(cfg: Settings | None = None) -> FastAPI:
    active_cfg = cfg or settings
    ctx = create_app_context(active_cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        scheduler = None
        with ctx.db.connect() as con:
            interrupt_unfinished(con)
        if active_cfg.scheduler_enabled:
            scheduler = create_scheduler(ctx, app)
            scheduler.start()
            app.state.scheduler = scheduler
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.shutdown(wait=False)
            task = app.state.collection_task
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                with ctx.db.connect() as con:
                    interrupt_unfinished(con)

    app = FastAPI(
        title="Recruit_app 个人求职信息聚合与提醒系统",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.ctx = ctx
    app.state.collect_lock = asyncio.Lock()
    app.state.deadline_lock = asyncio.Lock()
    app.state.maintenance = Lock()
    app.state.started = monotonic()
    app.state.incidents = deque(maxlen=50)
    app.state.collection_task = None

    @app.get("/api/mode")
    def mode(request: Request):
        from app.api.accounts import COOKIE
        return {"accounts": active_cfg.account_mode, "has_session": COOKIE in request.cookies}

    def personal(request: Request):
        request.state.ctx = ctx

    @app.exception_handler(StaleJob)
    async def stale(request, exc):
        return JSONResponse({"detail": "记录已修改，请复制草稿后刷新"}, status_code=409)

    @app.get("/api/health")
    def health():
        return {"status":"ok"}

    @app.get("/api/ready")
    def ready():
        # Never recreate a missing database from a probe.
        uri = ctx.db.db_path.absolute().as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=1)) as con:
                con.execute("SELECT version FROM jobs LIMIT 1").fetchone()
                if active_cfg.account_mode:
                    con.execute("SELECT workspace FROM accounts LIMIT 1").fetchone()
                    con.execute("SELECT expires FROM account_sessions LIMIT 1").fetchone()
        except sqlite3.Error:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ready"}

    if active_cfg.account_mode:
        from app.api.accounts import initialize
        from app.api.admin import router as admin_router
        initialize(ctx.db)
        app.state.workspaces = Workspaces(ctx)
        dependencies = [Depends(protect), Depends(bind)]
        app.include_router(inbox_router, dependencies=dependencies)
        app.include_router(accounts_router)
        app.include_router(admin_router)

        @app.exception_handler(RequestValidationError)
        async def invalid_input(request, exc):
            return JSONResponse({"detail": "请检查输入格式与长度"}, status_code=422)

    else:
        dependencies = [Depends(personal)]
        app.add_middleware(
            CORSMiddleware, allow_origins=["*"], allow_credentials=False,
            allow_methods=["*"], allow_headers=["*"],
        )
    for router in (monitor_router, recommend_router, resumes_router, profile_router,
                       system_router, jobs_router, analysis_router, sources_router):
        app.include_router(router, dependencies=dependencies)

    if FRONTEND_DIR.exists():
        app.mount(
            "/assets",
            StaticFiles(directory=str(FRONTEND_DIR / "assets")),
            name="assets",
        )

        @app.get("/manifest.json", include_in_schema=False)
        def serve_manifest() -> FileResponse:
            return FileResponse(
                FRONTEND_DIR / "manifest.json",
                media_type="application/manifest+json",
            )

        @app.get("/sw.js", include_in_schema=False)
        def serve_sw() -> FileResponse:
            return FileResponse(
                FRONTEND_DIR / "sw.js",
                media_type="application/javascript",
            )

        @app.get("/", include_in_schema=False)
        def serve_index() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "index.html")

    return app


app = create_app()
