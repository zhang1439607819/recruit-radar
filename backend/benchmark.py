"""Offline ASGI benchmark. Run as a separate process from backend/."""
import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

import httpx


def seed(db, size):
    today = date.today()
    def day(offset):
        return (today + timedelta(days=offset)).isoformat()

    def job(i):
        age = (i * 17) % 240
        title = ("Python后端开发", "硬件工程师", "运营管理", "数据分析", "财务管理")[i % 5]
        return (str(i), "ncss", title + str(i), f"单位{i%173}", ("银行", "事业编", "央国企")[i % 3],
                ("上海", "北京", "河南", "广州")[i % 4], day(-age),
                "" if i % 4 == 0 else day(45 - age), f"https://example.org/{i}",
                day(-age) + "T10:00:00Z", day(0),
                {0:"saved",1:"applied",2:"ignored"}.get(i % 19,"new"),
                json.dumps({"degreeName":"本科","major":"计算机","description":"x"*512}))

    with db.connect() as con:
        con.executemany("""INSERT INTO jobs(dedup_key,source,title,company,category,location,
            publish_date,deadline,url,first_seen_at,last_seen_at,user_status,raw_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (job(i) for i in range(size)))
        con.execute("ANALYZE")


def signature(data):
    # Exclude elapsed time and per-call vector cache counters.
    if "meta" in data:
        data = data["items"]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]


async def measure(client, db, path, workers, repeats):
    async def issue():
        if path.endswith("/rank"):
            return await client.post(path, json={"profile":{"roles":"后端开发","skills":"Python",
                "cities":"上海","degree":"硕士"}, "log_run":False})
        return await client.get(path)

    # Trace the first request only. Do not time SQL instrumentation in the warm run.
    selects = []
    connect = db.connect

    class Probe:
        def __init__(self, connection):
            self.connection = connection

        def execute(self, sql, params=()):
            if sql.lstrip().upper().startswith("SELECT"):
                selects.append((sql, params))
            return self.connection.execute(sql, params)

        def __getattr__(self, key):
            return getattr(self.connection, key)

    @contextmanager
    def traced():
        with connect() as con:
            yield Probe(con)

    db.connect = traced
    try:
        start = time.perf_counter()
        first = (await issue()).raise_for_status()
        first_ms = (time.perf_counter()-start)*1000
    finally:
        db.connect = connect
    data = first.json()
    expected = signature(data)
    with connect() as con:
        plans = [[r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql, params)]
                 for sql, params in selects]

    async def worker():
        times = []
        for _ in range(repeats):
            start = time.perf_counter()
            res = await issue()
            times.append(((time.perf_counter()-start)*1000, res))
        return times

    start = time.perf_counter()
    batches = await asyncio.gather(*(worker() for _ in range(workers)))
    elapsed = time.perf_counter()-start
    results = [entry for batch in batches for entry in batch]
    latencies = sorted(t for t,_ in results)
    errors = sum(not r.is_success or signature(r.json()) != expected for _,r in results)
    def percentile(q):
        return round(latencies[math.ceil(q*len(results))-1], 2)
    return dict(path=path, requests=len(results), concurrency=workers, errors=errors,
                first_ms=round(first_ms,2), p50_ms=percentile(.5), p95_ms=percentile(.95),
                rps=round(len(results)/elapsed,2), selects=len(selects), plans=plans,
                signature=expected, candidates=data.get("meta",{}).get("candidate_count"))


async def main(size):
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(DATABASE_PATH=str(Path(tmp)/"bench.db"),ACCOUNT_MODE="false",
                          EMBEDDING_PROVIDER="local",SCHEDULER_ENABLED="false", LLM_API_KEY="")
        from app.main import app
        db = app.state.ctx.db
        assert db.db_path == Path(tmp)/"bench.db"
        seed(db,size)
        results = {}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://bench") as client:
            for name,path in [
                ("latest","/api/jobs?page_size=15"),
                ("category","/api/jobs?category=银行&page_size=15"),
                ("urgent","/api/jobs?only_urgent=true&sort_by=deadline&page_size=15"),
                ("stats","/api/stats"),
                ("rank","/api/recommendations/rank"),
            ]:
                results[name] = await measure(client,db,path,*( (2,10) if name=="rank" else (4,20)))
        print(json.dumps(dict(rows=size,day=str(date.today()),python=platform.python_version(),
                              sqlite=sqlite3.sqlite_version,results=results),ensure_ascii=False,indent=2))
        if any(r["errors"] for r in results.values()):
            raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows",type=int,default=4000)
    asyncio.run(main(parser.parse_args().rows))
