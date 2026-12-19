"""Find corroborating listings and read bounded public Excel attachments."""
import asyncio
import json
import re
import subprocess
import time
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from app.pipeline.attachments import FORMATS, MAX_BYTES, DocumentError, parse_file

from app.config import PROJECT_ROOT
from app.pipeline.analysis import HOSTS, fetch_notice, substantive

BANK = "https://rczp.hsbank.com.cn/pc/"
PORTALS = {
    "徽商银行": BANK,
    "中国银行": "https://www.boc.cn/aboutboc/bi4/",
    "中国人民银行": "https://www.pbc.gov.cn/renshisi/144501/144513/5836227/index.html",
}
_index = {}
_index_lock = asyncio.Lock()


def canonical(text):
    return re.sub(r"[\s（）()·]", "", text).replace("管理培训生", "管培生")


def employer(name):
    return re.sub(r"(?:股份)?有限公司$", "", canonical(name))


def matches(ctx, row):
    """Require both identities, exclude contradictory locations and stale batches."""
    org, title = employer(row["company"]), canonical(row["title"])
    if len(org) < 3 or len(title) < 3 or "及直属" in org:
        return []
    with ctx.db.connect() as conn:
        others = conn.execute(
            """SELECT j.id,j.title,j.company,j.location,j.publish_date,j.source,j.url,
                      j.deadline FROM jobs j
               WHERE j.id!=? AND j.url!=? AND j.user_status!='ignored'
               AND (j.deadline='' OR j.deadline>=date('now','localtime'))
               AND abs(julianday(j.publish_date)-julianday(?))<=45
               ORDER BY j.publish_date DESC""", (row["id"], row["url"], row["publish_date"])
        ).fetchall()
    out = []
    for other in others:
        if employer(other["company"]) != org or canonical(other["title"]) != title:
            continue
        places = {other["location"], row["location"]} - {"全国", ""}
        if len(places) > 1 or not other["url"].startswith(("https://", "http://")):
            continue
        # Never copy private notes or pasted content from a different record.
        out.append({k: other[k] for k in ("id", "source", "publish_date", "url", "title")})
        if len(out) == 4:
            break
    return out


async def bank_index():
    async with _index_lock:
        if _index.get("until", 0) > time.monotonic():
            return _index["data"]
        script = PROJECT_ROOT / "web" / "official.mjs"
        proc = await asyncio.to_thread(
            subprocess.run, ["node", str(script)], capture_output=True, timeout=24, check=True
        )
        data = json.loads(proc.stdout)
        _index.update(until=time.monotonic() + 600, data=data)
        return data


async def check_related(item):
    """Read the public posting only. Candidates are never applied without review."""
    try:
        text = await asyncio.wait_for(fetch_notice(item["url"]), timeout=9)
        if substantive(text, ""):
            item["text"] = text
        else:
            item["note"] = "同样缺少详细条件"
    except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
        item["note"] = "请打开来源核对"


async def trace(ctx, row):
    org = employer(row["company"])
    portal = PORTALS.get(org, "")
    if row["source"] == "pbc_fintech":
        portal = PORTALS["中国人民银行"]
    data = {"portal": portal, "related": matches(ctx, row), "status": "", "candidates": []}
    await asyncio.gather(*(check_related(item) for item in data["related"][:2]))
    if portal == BANK:
        try:
            index = await bank_index()
            title = canonical(row["title"])
            data["candidates"] = [t for t in index["titles"] if title and title in canonical(t)]
            if data["candidates"]:
                data["status"] = "官网首页存在同名线索，请核对招聘批次。"
            elif index["empty"] and "校招" in row["tags"]:
                data["status"] = "官网首页校招栏目暂无最新公告，无法确认此岗位是否仍开放。"
            else:
                data["status"] = "官网首页未找到同名公告，不能据此判断是否截止。"
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            data["status"] = "官网动态列表暂不可用，可打开招聘门户核对。"
    return data


def download(url, limit):
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or parts.netloc not in HOSTS:
        raise ValueError("仅支持已配置的公开招聘站点")
    with httpx.Client(timeout=10, trust_env=False) as client:
        with client.stream("GET", parts._replace(scheme="https").geturl()) as response:
            response.raise_for_status()
            data = bytearray()
            for block in response.iter_bytes():
                data.extend(block)
                if len(data) > limit:
                    raise ValueError("文件过大，请查看原始附件")
            return bytes(data)


def rows_from_xlsx(data):
    return parse_file(data, "xlsx")["rows"]


def attachments(url):
    parts = urlsplit(url)
    if parts.path.lower().rpartition(".")[2] in FORMATS:
        links = [(url, parts.path.split("/")[-1])]
    else:
        page = BeautifulSoup(download(url, 2_000_000), "html.parser")
        links = [(urljoin(url, a["href"]), a.get_text(strip=True)) for a in page.select("a[href]")]
    output = []
    for href, label in links:
        target = urlsplit(href)
        if target.netloc != parts.netloc or target.scheme not in ("http", "https"):
            continue
        ext = target.path.lower().rpartition(".")[2]
        if ext not in FORMATS or any(i["url"] == href for i in output):
            continue
        item = dict(url=href, title=label or target.path.split("/")[-1], rows=[], format=ext.upper())
        if len(output) < 3:
            try:
                item.update(parse_file(download(href, MAX_BYTES), ext))
            except DocumentError as exc:
                item["error"] = str(exc)
            except (httpx.HTTPError, ValueError):
                item["error"] = "附件无法下载，请打开原件或导入本地文件"
        else:
            item["note"] = "仅自动解析前三个附件，可下载后导入"
        output.append(item)
        if len(output) >= 10:
            break
    return output
