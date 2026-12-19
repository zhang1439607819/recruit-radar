"""Single-process collection coordinator. SQLite holds the durable task journal."""
import asyncio
import logging

from fastapi import HTTPException

log = logging.getLogger(__name__)


def interrupt_unfinished(con):
    con.execute("""UPDATE collection_steps SET status='中断'
                   WHERE status IN ('等待中','采集中')""")
    con.execute("""UPDATE collection_runs SET status='中断',finished=CURRENT_TIMESTAMP
                   WHERE status='运行中'""")


def pending_retries(ctx):
    with ctx.db.connect() as con:
        return con.execute("""SELECT s.source_name,s.run_id FROM collection_steps s
            JOIN source_health h ON s.source_name=h.source_name
            WHERE pending=1 AND h.enabled=1 ORDER BY s.run_id,s.source_name""").fetchall()


def failure_reason(error):
    # Upstream messages may include signed URLs, cookies or response bodies.
    kind = error.partition(":")[0]
    if "Timeout" in kind:
        return "请求超时，请稍后重试"
    if kind == "HTTPStatusError":
        return "来源返回异常状态，请检查公告入口"
    if kind in ("ConnectError", "ReadError", "ProxyError"):
        return "无法连接来源，请检查网络"
    if kind in ("ValueError", "KeyError", "JSONDecodeError", "IndexError"):
        return "来源内容解析失败，请检查页面结构"
    return "来源读取或处理失败，请检查数据源配置"


def _reserve(ctx, target, origin, parent):
    targets = ctx.runner.targets(target)
    if not targets:
        raise HTTPException(404 if target else 409, "未找到数据源" if target else "请先启用数据源")
    attempt = 0
    with ctx.db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        if parent is not None:
            last = con.execute("""SELECT run_id,status,attempt,pending FROM collection_steps
                WHERE source_name=? ORDER BY run_id DESC LIMIT 1""", (target,)).fetchone()
            if not last or last["run_id"] != parent or last["status"] not in ("失败","中断"):
                raise HTTPException(409, "该来源已有更新记录或无需重试，请刷新任务")
            if origin == "重试" and not last["pending"]:
                raise HTTPException(409, "该来源已取消自动重试")
            if not con.execute("SELECT 1 FROM source_health WHERE source_name=? AND enabled=1",
                               (target,)).fetchone():
                raise HTTPException(409, "请先启用该来源")
            attempt = last["attempt"] + 1
        run_id = con.execute("INSERT INTO collection_runs(origin,status) VALUES (?, '运行中')",
                             (origin,)).lastrowid
        for src in targets:
            con.execute("UPDATE collection_steps SET pending=0 WHERE source_name=? AND pending=1",
                        (src.name,))
            con.execute("""INSERT INTO collection_steps(run_id,source_name,display_name,parent_id,attempt)
                           VALUES (?,?,?,?,?)""", (run_id,src.name,src.display_name,parent,attempt))
    return run_id, targets


async def _execute(state, run_id, targets, target, origin):
    ctx = state.ctx
    status = "异常"

    def progress(name, report, elapsed):
        with ctx.db.connect() as con:
            if report is None:
                con.execute("""UPDATE collection_steps SET status='采集中'
                    WHERE run_id=? AND source_name=?""", (run_id,name))
                return
            retry = not report.ok and origin == "定时" and ctx.cfg.account_mode
            con.execute("""UPDATE collection_steps SET status=?,elapsed_ms=?,fetched=?,inserted=?,
                updated=?,filtered=?,reason=?,pending=? WHERE run_id=? AND source_name=?""",
                ("完成" if report.ok else "失败",elapsed,report.fetched,report.inserted,
                 report.updated,report.filtered_out,"" if report.ok else failure_reason(report.error),
                 int(retry),run_id,name))
            con.execute("UPDATE collection_runs SET inserted=inserted+? WHERE id=?",
                        (report.inserted,run_id))

    try:
        reports = await ctx.runner.run_all(only_source=target, targets=targets, progress=progress)
        failed = sum(not r.ok for r in reports)
        status = "完成" if not failed else ("失败" if failed == len(reports) else "部分失败")
        return reports
    except asyncio.CancelledError:
        status = "中断"
        raise
    finally:
        with ctx.db.connect() as con:
            con.execute("""UPDATE collection_steps SET status='中断' WHERE run_id=?
                           AND status IN ('等待中','采集中')""", (run_id,))
            con.execute("""UPDATE collection_runs SET finished=CURRENT_TIMESTAMP,status=?,
                failed=COALESCE((SELECT group_concat(source_name,'、') FROM collection_steps
                WHERE run_id=? AND status='失败'),'') WHERE id=?""", (status,run_id,run_id))
        if ctx.cfg.account_mode:
            with state.workspaces.lock:
                state.workspaces.updated.clear()


async def launch(app, target=None, origin="手动", parent=None):
    state = app.state
    if state.collect_lock.locked():
        raise HTTPException(409, "已有采集任务运行中，请稍后重试")
    await state.collect_lock.acquire()
    try:
        run_id, targets = _reserve(state.ctx, target, origin, parent)
        task = asyncio.create_task(_execute(state, run_id, targets, target, origin))
        state.collection_task = task
    except BaseException:
        state.collect_lock.release()
        raise

    def done(future):
        state.collection_task = None
        state.collect_lock.release()
        if not future.cancelled() and future.exception():
            log.error("Collection %s failed (%s)", run_id, type(future.exception()).__name__)
    task.add_done_callback(done)
    return run_id, task


async def collect(app, target=None, origin="定时", parent=None):
    _, task = await launch(app, target, origin, parent)
    return await task
