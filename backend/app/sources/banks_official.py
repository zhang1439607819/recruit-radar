"""Tier 2 Official Bank & Fintech Sources: 中国人民银行所属单位平台 + 中国银行官网招聘公告."""

from __future__ import annotations

import re
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from app.pipeline.normalizer import RawJob
from app.sources.base import BaseSource, DEFAULT_HEADERS

DATE_RE = re.compile(r"(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})")
URL_YMD_RE = re.compile(r"/(20\d{2})(\d{2})(\d{2})\d*/")
BOC_YM_RE = re.compile(r"/t(20\d{2})(\d{2})(\d{2})_")


class PbcOfficialSource(BaseSource):
    """中国人民银行所属单位公开招聘平台（含成方金科、沪联金科、央行直属事业单位等）."""

    name = "pbc_fintech"
    display_name = "中国人民银行招聘平台（含成方金科/直属单位）"
    tier = "tier2"
    default_category = "银行"
    enabled_by_default = True
    require_positive_keyword = True

    PAGE_URL = "http://www.pbc.gov.cn/renshisi/144501/144513/5836227/index.html"

    @classmethod
    def parse_html(cls, html: str, base_url: str = PAGE_URL) -> list[RawJob]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[RawJob] = []
        seen: set[str] = set()

        for anchor in soup.select("a"):
            title = " ".join(anchor.get_text(" ", strip=True).split())
            href = (anchor.get("href") or "").strip()
            if len(title) < 10 or not href or href.startswith(("javascript", "#")):
                continue
            if "/5836227/" not in href or href.endswith("/5836227/index.html"):
                continue
            full_url = urljoin(base_url, href)
            if full_url in seen:
                continue
            seen.add(full_url)

            parent_text = anchor.parent.get_text(" ", strip=True) if anchor.parent else ""
            m = DATE_RE.search(parent_text)
            if m:
                pub_date = m.group(1)
            else:
                ym = URL_YMD_RE.search(href)
                pub_date = f"{ym.group(1)}-{ym.group(2)}-{ym.group(3)}" if ym else ""

            results.append(
                RawJob(
                    source=cls.name,
                    title=title,
                    company="中国人民银行及直属金融科技单位",
                    category="银行",
                    location="全国",
                    publish_date=pub_date,
                    deadline="",
                    url=full_url,
                    tags=["央行直属", "金融科技"],
                    raw_json={"href": href},
                )
            )
        return results[:60]

    async def fetch(self, client: httpx.AsyncClient) -> list[RawJob]:
        resp = await client.get(self.PAGE_URL, headers=DEFAULT_HEADERS, follow_redirects=True)
        resp.raise_for_status()
        encoding = resp.charset_encoding or "utf-8"
        html = resp.content.decode(encoding, errors="replace")
        return self.parse_html(html, base_url=str(resp.url))


class BocOfficialSource(BaseSource):
    """中国银行官网招聘公告（含全球校招、软件中心/信息科技及专项招聘）."""

    name = "boc_official"
    display_name = "中国银行官网（校园与科技专项招聘公告）"
    tier = "tier2"
    default_category = "银行"
    enabled_by_default = True
    require_positive_keyword = True

    PAGE_URL = "https://www.boc.cn/aboutboc/bi4/"

    @classmethod
    def parse_html(cls, html: str, base_url: str = PAGE_URL) -> list[RawJob]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[RawJob] = []
        seen: set[str] = set()

        for anchor in soup.select("a"):
            title = " ".join(anchor.get_text(" ", strip=True).split())
            href = (anchor.get("href") or "").strip()
            if len(title) < 10 or not href or href.startswith(("javascript", "#")):
                continue
            if not re.search(r"/t20\d{6}_", href):
                continue
            full_url = urljoin(base_url, href)
            if full_url in seen:
                continue
            seen.add(full_url)

            parent_text = anchor.parent.get_text(" ", strip=True) if anchor.parent else ""
            m = DATE_RE.search(parent_text)
            if m:
                pub_date = m.group(1)
            else:
                ym = BOC_YM_RE.search(href)
                pub_date = f"{ym.group(1)}-{ym.group(2)}-{ym.group(3)}" if ym else ""

            if pub_date and pub_date < "2026-01-01":
                continue

            results.append(
                RawJob(
                    source=cls.name,
                    title=title,
                    company="中国银行股份有限公司",
                    category="银行",
                    location="全国",
                    publish_date=pub_date,
                    deadline="",
                    url=full_url,
                    tags=["国有大行", "中行官网"],
                    raw_json={"href": href},
                )
            )
        return results[:50]

    async def fetch(self, client: httpx.AsyncClient) -> list[RawJob]:
        resp = await client.get(self.PAGE_URL, headers=DEFAULT_HEADERS, follow_redirects=True)
        resp.raise_for_status()
        encoding = resp.charset_encoding or "utf-8"
        html = resp.content.decode(encoding, errors="replace")
        return self.parse_html(html, base_url=str(resp.url))
