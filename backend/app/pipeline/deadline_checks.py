"""Reviewable public deadline candidates. Never use account notes or model output."""
import asyncio
import json
import re
import secrets
from datetime import date, timedelta
from urllib.parse import urlsplit

import httpx

from app.pipeline.analysis import DATE, HOSTS, deadline, fetch_notice, title_only
from app.pipeline.quality import catalog_evidence
from app.pipeline.supplement import attachments

OFFICIAL = {"pbc_fintech", "boc_official", "sasac", "tobacco"}
SUPPORTED = OFFICIAL | {"ncss"}
LABEL = re.compile(r"报名|网申|投递|申请|应聘|简历接收|^截止(?:日期|时间)")
EXCLUDE = re.compile(r"缴费|笔试|面试|公示|考试|审核|资格审查|材料补交|发布时间|更新日期|推荐职位")


def snapshot(row):
    return json.dumps([row[k] for k in ("dedup_key", "source", "title", "url", "last_seen_at", "version")])


def candidates(text, origin, url):
    # A label and its value may occupy adjacent lines in HTML and PDF text.
    lines = [line.strip() for line in re.split(r"[；。\n]", text) if line.strip()]
    for i, line in enumerate(lines):
        if not LABEL.search(line) or EXCLUDE.search(line):
            continue
        if i + 1 < len(lines) and re.search(r"(?:截止|截至|至|到|时间|日期)[：:]?$", line):
            if DATE.match(lines[i + 1]) and not EXCLUDE.search(lines[i + 1]):
                line += " " + lines[i + 1]
        value = deadline(line)
        if value and len(line) <= 240:
            yield dict(day=value, quote=line, origin=origin, url=url)


def classify(evidence, today):
    days = {e["day"] for e in evidence}
    if len(days) > 1:
        return "", "多个截止日期，请核对岗位及招聘批次"
    if not days:
        return "", "未发现明确报名截止日期"
    value = date.fromisoformat(next(iter(days)))
    if not today <= value <= today + timedelta(days=540):
        return "", "日期已过或超出未来 540 天"
    return value.isoformat(), "待人工核对"


async def inspect(row):
    url = row["url"]
    evidence, notes = [], []
    try:
        parts = urlsplit(url)
        allowed = parts.scheme in ("http", "https") and parts.netloc in HOSTS and parts.path.strip("/")
    except ValueError:
        allowed = False
    if not allowed:
        return dict(day="", reason="无受支持的详情地址", evidence=[], notes=[])
    try:
        text = await asyncio.wait_for(fetch_notice(url), 15)
        evidence.extend(candidates(text, "职位详情" if row["source"]=="ncss" else "公告正文", url))
        if title_only(text):
            notes.append("职位详情仅重复岗位名")
    except (ValueError, httpx.HTTPError, asyncio.TimeoutError):
        notes.append("正文读取失败")
    if row["source"] in OFFICIAL:
        try:
            files = await asyncio.wait_for(asyncio.to_thread(attachments, url), 28)
            for file in files[:3]:
                if file.get("error"):
                    notes.append("附件解析失败")
                for block in file.get("rows", []):
                    origin = f'{file["title"][:80]} · {block.get("location","")}'
                    evidence.extend(candidates(block["text"], origin, file["url"]))
            if not files:
                notes.append("未找到支持的附件")
            if len(files) > 3:
                notes.append("仅检查前三个附件")
        except (ValueError, httpx.HTTPError, asyncio.TimeoutError):
            notes.append("附件读取失败")
    day, reason = classify(evidence, date.today())
    distinct = {e["day"]: e for e in evidence}
    return dict(day=day, reason=reason, evidence=list(distinct.values())[:8], notes=list(dict.fromkeys(notes)))


def coverage(con, source, public):
    rows = con.execute(f"SELECT source,title,company,location,url,deadline FROM jobs j WHERE j.source=? AND {public}", (source,))
    total = known = 0
    for row in rows:
        total += 1
        known += "报名截止" in catalog_evidence(row)
    return {"total": total, "known": known}


async def scan(ctx, source, public):
    with ctx.db.connect() as con:
        rows = con.execute(f"""SELECT j.* FROM jobs j LEFT JOIN deadline_checks c ON c.job_id=j.id
            WHERE j.source=? AND COALESCE(j.deadline,'')='' AND {public}
            ORDER BY c.checked IS NOT NULL, c.checked, j.id DESC LIMIT 5""", (source,)).fetchall()
    sem = asyncio.Semaphore(2)

    async def check(row):
        async with sem:
            return await inspect(row)

    results = await asyncio.gather(*(check(row) for row in rows), return_exceptions=True)
    with ctx.db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        for row, result in zip(rows, results):
            if isinstance(result, BaseException):
                result = dict(day="", reason="读取异常，请核对原公告", evidence=[], notes=[])
            current = con.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()
            if not current or current["deadline"] or snapshot(current) != snapshot(row):
                continue
            con.execute("""INSERT OR REPLACE INTO deadline_checks(job_id,token,snapshot,result)
                VALUES (?,?,?,?)""", (row["id"], secrets.token_hex(16), snapshot(row),
                                       json.dumps(result, ensure_ascii=False)))
    return [r["id"] for r in rows]


def checks(ctx, source, public):
    with ctx.db.connect() as con:
        rows = con.execute(f"""SELECT j.*,c.token,c.checked,c.result,c.applied,c.snapshot,
                   c.checked<datetime('now','-1 day') AS expired
            FROM jobs j JOIN deadline_checks c ON j.id=c.job_id
            WHERE j.source=? AND {public} ORDER BY c.checked DESC, j.id DESC""", (source,))
        items = []
        for row in rows:
            result = json.loads(row["result"])
            if not row["applied"] and (row["deadline"] or snapshot(row)!=row["snapshot"]):
                continue
            if not row["applied"] and result["day"]:
                eligible, message = classify(result["evidence"], date.today())
                if row["expired"]:
                    result.update(day="", reason="核对记录超过 24 小时，请重新检查")
                elif not eligible:
                    result.update(day="", reason=message)
            items.append(dict(id=row["id"], title=row["title"], company=row["company"],
                              url=row["url"], checked=row["checked"], token=row["token"],
                              applied=row["applied"], **result))
            if len(items)>=30:
                break
        return dict(items=items, coverage=coverage(con, source, public))
