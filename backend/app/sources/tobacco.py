"""Tier 2 Source: 国家烟草专卖局 / 中国烟草总公司 人才招聘平台."""

from __future__ import annotations

import asyncio
import re
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from app.pipeline.normalizer import RawJob
from app.sources.base import BaseSource, DEFAULT_HEADERS

DATE_RE = re.compile(r"(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})")
URL_YM_RE = re.compile(r"/(\d{4})(\d{2})/")

PROVINCES = [
    "河南", "陕西", "西安", "山东", "重庆", "北京", "上海", "天津",
    "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江", "江苏", "浙江",
    "安徽", "福建", "江西", "湖北", "湖南", "广东", "广西", "海南",
    "四川", "贵州", "云南", "西藏", "甘肃", "青海", "宁夏", "新疆",
]


def _infer_province(title: str) -> str:
    for p in PROVINCES:
        if p in title:
            return p
    return "全国"


class TobaccoSource(BaseSource):
    """Fetch public recruitment notices from tobacco.gov.cn."""

    name = "tobacco"
    display_name = "国家烟草专卖局（全国烟草/中烟招聘）"
    tier = "tier2"
    default_category = "央国企"
    enabled_by_default = True
    require_positive_keyword = True

    PAGE_URL = "http://www.tobacco.gov.cn/gjyc/zpxx/list.shtml"

    @classmethod
    def parse_html(cls, html: str, base_url: str = PAGE_URL) -> list[RawJob]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[RawJob] = []
        seen_urls: set[str] = set()

        for anchor in soup.select("a"):
            title = " ".join(anchor.get_text(" ", strip=True).split())
            href = (anchor.get("href") or "").strip()
            if len(title) < 8 or "/gjyc/zpxx/" not in href or href.endswith("list.shtml"):
                continue
            full_url = urljoin(base_url, href)
            if full_url in seen_urls:
                continue
            seen_urls.add(full_url)

            parent_text = anchor.parent.get_text(" ", strip=True) if anchor.parent else ""
            m = DATE_RE.search(parent_text)
            if m:
                pub_date = m.group(1)
            else:
                ym = URL_YM_RE.search(href)
                pub_date = f"{ym.group(1)}-{ym.group(2)}-01" if ym else ""

            location = _infer_province(title)
            results.append(
                RawJob(
                    source=cls.name,
                    title=title,
                    company="中国烟草总公司 / 各地烟草与中烟工业",
                    category="央国企",
                    location=location,
                    publish_date=pub_date,
                    deadline="",
                    url=full_url,
                    tags=["🍃烟草", "烟草官网"],
                    raw_json={"href": href},
                )
            )
        return results[:80]

    PAGE_URLS = (
        "http://www.tobacco.gov.cn/gjyc/zpxx/list.shtml",
        "http://www.tobacco.gov.cn/gjyc/zpxx/list_2.shtml",
    )

    async def fetch(self, client: httpx.AsyncClient) -> list[RawJob]:
        all_jobs: list[RawJob] = []
        seen: set[str] = set()
        for idx, url in enumerate(self.PAGE_URLS):
            last_exc: Exception | None = None
            for attempt in range(2):
                try:
                    resp = await client.get(url, headers=DEFAULT_HEADERS, follow_redirects=True)
                    if resp.status_code in (502, 503, 504) and attempt == 0:
                        await asyncio.sleep(1.2)
                        continue
                    resp.raise_for_status()
                    encoding = resp.charset_encoding or "utf-8"
                    html = resp.content.decode(encoding, errors="replace")
                    for job in self.parse_html(html, base_url=str(resp.url)):
                        if job.url not in seen:
                            seen.add(job.url)
                            all_jobs.append(job)
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
                    if attempt == 0:
                        await asyncio.sleep(1.0)
            if last_exc is not None and idx == 0:
                raise last_exc
        return all_jobs
