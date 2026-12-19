"""Tier 2 Sources: 配置化省级人社官网 HTML 解析器（支持 meta refresh 跳转）与通用 RSS 适配器."""

from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from app.pipeline.normalizer import RawJob
from app.sources.base import BaseSource, DEFAULT_HEADERS

DATE_RE = re.compile(r"(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2})")
META_REFRESH_RE = re.compile(r'url\s*=\s*["\']?([^"\'\s>]+)', re.IGNORECASE)


class ProvincialHrHtmlSource(BaseSource):
    """Generic configurable HTML announcement adapter for provincial HR websites."""

    tier = "tier2"
    require_positive_keyword = True

    def __init__(
        self,
        *,
        source_id: str,
        display_name: str,
        province: str,
        url: str,
        extra_urls: list[str] | None = None,
        link_selector: str = "ul li a",
        href_contains: str = "",
        default_category: str = "事业编",
        enabled: bool = False,
    ) -> None:
        self.name = source_id
        self.display_name = display_name
        self.province = province
        self.url = url
        self.extra_urls = list(extra_urls or [])
        self.link_selector = link_selector
        self.href_contains = href_contains
        self.default_category = default_category
        self.enabled_by_default = enabled

    def parse_html(self, html: str, base_url: str) -> list[RawJob]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[RawJob] = []
        seen: set[str] = set()
        anchors = soup.select(self.link_selector) or soup.select("a")
        for anchor in anchors:
            title = " ".join(anchor.get_text(" ", strip=True).split())
            href = (anchor.get("href") or "").strip()
            if len(title) < 10 or not href or href.startswith(("javascript", "#")):
                continue
            if self.href_contains and self.href_contains not in href:
                continue
            full_url = urljoin(base_url, href)
            if full_url in seen:
                continue
            seen.add(full_url)

            parent_text = anchor.parent.get_text(" ", strip=True) if anchor.parent else ""
            m = DATE_RE.search(parent_text) or DATE_RE.search(title)
            pub_date = m.group(1) if m else ""
            # Strip trailing inline date from title if glued together
            clean_title = re.sub(r"\s*\d{4}[-/.]\d{1,2}[-/.]\d{1,2}\s*$", "", title).strip()

            results.append(
                RawJob(
                    source=self.name,
                    title=clean_title or title,
                    company=self.display_name,
                    category=self.default_category,
                    location=self.province,
                    publish_date=pub_date,
                    deadline="",
                    url=full_url,
                    tags=[self.province, "官网公告"],
                    raw_json={"href": href},
                )
            )
        return results[:80]

    @staticmethod
    def _extract_meta_refresh(html: str, base_url: str) -> str | None:
        if len(html) > 4000:
            return None
        soup = BeautifulSoup(html, "html.parser")
        meta = soup.find("meta", attrs={"http-equiv": re.compile(r"refresh", re.I)})
        if not meta:
            return None
        content = str(meta.get("content") or "")
        m = META_REFRESH_RE.search(content)
        if not m:
            return None
        return urljoin(base_url, m.group(1).strip())

    @staticmethod
    def _fetch_sync(url: str) -> tuple[str, str]:
        with httpx.Client(timeout=12.0, headers=DEFAULT_HEADERS, follow_redirects=True) as client:
            resp = client.get(url)
            resp.raise_for_status()
            encoding = resp.charset_encoding or "utf-8"
            return resp.content.decode(encoding, errors="replace"), str(resp.url)

    async def _fetch_one(self, client: httpx.AsyncClient, start_url: str) -> list[RawJob]:
        target_url = start_url
        for _ in range(2):
            try:
                resp = await client.get(target_url, headers=DEFAULT_HEADERS, follow_redirects=True)
                resp.raise_for_status()
                encoding = resp.charset_encoding or "utf-8"
                html = resp.content.decode(encoding, errors="replace")
                final_url = str(resp.url)
            except (httpx.RemoteProtocolError, httpx.ConnectError, httpx.ConnectTimeout):
                html, final_url = await asyncio.to_thread(self._fetch_sync, target_url)
            next_url = self._extract_meta_refresh(html, final_url)
            if next_url and next_url != final_url:
                target_url = next_url
                continue
            return self.parse_html(html, base_url=final_url)
        return []

    async def fetch(self, client: httpx.AsyncClient) -> list[RawJob]:
        all_jobs: list[RawJob] = []
        seen: set[str] = set()
        for idx, url in enumerate([self.url, *self.extra_urls]):
            try:
                for job in await self._fetch_one(client, url):
                    if job.url not in seen:
                        seen.add(job.url)
                        all_jobs.append(job)
            except Exception:
                if idx == 0:
                    raise
        return all_jobs


class GenericRssSource(BaseSource):
    """Zero-dependency RSS 2.0 / Atom feed adapter using stdlib ElementTree."""

    tier = "tier2"
    require_positive_keyword = False

    def __init__(
        self,
        *,
        source_id: str,
        display_name: str,
        url: str,
        default_category: str = "央国企",
        enabled: bool = True,
    ) -> None:
        self.name = source_id
        self.display_name = display_name
        self.url = url
        self.default_category = default_category
        self.enabled_by_default = enabled

    def parse_feed(self, xml_text: str) -> list[RawJob]:
        root = ET.fromstring(xml_text)
        results: list[RawJob] = []

        items = root.findall(".//item")
        for item in items:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            guid = (item.findtext("guid") or "").strip()
            if not title or not link:
                continue
            results.append(
                RawJob(
                    source=self.name,
                    external_id=guid,
                    title=title,
                    company=self.display_name,
                    category=self.default_category,
                    publish_date=pub,
                    url=link,
                    tags=["RSS"],
                )
            )

        if not results:
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            for entry in root.findall(".//atom:entry", ns) or root.findall(".//entry"):
                title = (entry.findtext("atom:title", namespaces=ns) or entry.findtext("title") or "").strip()
                link_el = entry.find("atom:link", ns) or entry.find("link")
                link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
                pub = (
                    entry.findtext("atom:updated", namespaces=ns)
                    or entry.findtext("updated")
                    or ""
                ).strip()
                entry_id = (entry.findtext("atom:id", namespaces=ns) or entry.findtext("id") or "").strip()
                if not title or not link:
                    continue
                results.append(
                    RawJob(
                        source=self.name,
                        external_id=entry_id,
                        title=title,
                        company=self.display_name,
                        category=self.default_category,
                        publish_date=pub,
                        url=link,
                        tags=["RSS"],
                    )
                )
        return results

    async def fetch(self, client: httpx.AsyncClient) -> list[RawJob]:
        resp = await client.get(self.url, headers=DEFAULT_HEADERS, follow_redirects=True)
        resp.raise_for_status()
        return self.parse_feed(resp.text)
