"""Tier 2 Source: 国资委官网央企招聘公告页 HTML 适配器."""

from __future__ import annotations

import re
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from app.pipeline.normalizer import RawJob
from app.sources.base import BaseSource, DEFAULT_HEADERS

DATE_RE = re.compile(r"(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})")


class SasacSource(BaseSource):
    """Parse SOE recruitment notices from SASAC official announcement page."""

    name = "sasac"
    display_name = "国资委官网（央企招聘公告）"
    tier = "tier2"
    default_category = "央国企"
    enabled_by_default = True
    require_positive_keyword = True

    PAGE_URL = "http://www.sasac.gov.cn/n2588035/n2588325/n2588350/index.html"

    @classmethod
    def parse_html(cls, html: str, base_url: str = PAGE_URL) -> list[RawJob]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[RawJob] = []
        seen_urls: set[str] = set()

        for anchor in soup.select("ul li a, .zsy_conlist li a, a"):
            title = " ".join(anchor.get_text(" ", strip=True).split())
            href = (anchor.get("href") or "").strip()
            if len(title) < 6 or not href or href.startswith(("javascript", "#")):
                continue
            if title.startswith("专题："):
                continue
            full_url = urljoin(base_url, href)
            if full_url in seen_urls:
                continue
            seen_urls.add(full_url)

            parent_text = anchor.parent.get_text(" ", strip=True) if anchor.parent else ""
            m = DATE_RE.search(parent_text)
            pub_date = m.group(1) if m else ""

            results.append(
                RawJob(
                    source=cls.name,
                    title=title,
                    company="国务院国资委 / 中央企业",
                    category="央国企",
                    location="全国",
                    publish_date=pub_date,
                    deadline="",
                    url=full_url,
                    tags=["国资委公告"],
                    raw_json={"href": href},
                )
            )
        return results[:80]

    async def fetch(self, client: httpx.AsyncClient) -> list[RawJob]:
        import asyncio

        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = await client.get(
                    self.PAGE_URL, headers=DEFAULT_HEADERS, follow_redirects=True
                )
                if resp.status_code in (502, 503, 504) and attempt < 2:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                resp.raise_for_status()
                encoding = resp.charset_encoding or "utf-8"
                html = resp.content.decode(encoding, errors="replace")
                return self.parse_html(html, base_url=str(resp.url))
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    await asyncio.sleep(1.0 * (attempt + 1))
        raise last_exc or RuntimeError("SASAC fetch failed")
