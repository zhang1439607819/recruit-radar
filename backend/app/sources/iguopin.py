"""Tier 1 Source: 国聘网 (iguopin.com) public listing & keyword search API."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.pipeline.normalizer import RawJob
from app.sources.base import BaseSource, DEFAULT_HEADERS

DEFAULT_SEARCH_KEYWORDS = [
    "国家电网",
    "南方电网",
    "烟草",
    "计算机",
    "人工智能",
    "大数据",
]

PROVINCE_CODE_MAP = {
    "110000": "北京",
    "120000": "天津",
    "130000": "河北",
    "140000": "山西",
    "150000": "内蒙古",
    "210000": "辽宁",
    "220000": "吉林",
    "230000": "黑龙江",
    "310000": "上海",
    "320000": "江苏",
    "330000": "浙江",
    "340000": "安徽",
    "350000": "福建",
    "360000": "江西",
    "370000": "山东",
    "410000": "河南",
    "420000": "湖北",
    "430000": "湖南",
    "440000": "广东",
    "450000": "广西",
    "460000": "海南",
    "500000": "重庆",
    "510000": "四川",
    "520000": "贵州",
    "530000": "云南",
    "540000": "西藏",
    "610000": "陕西",
    "620000": "甘肃",
    "630000": "青海",
    "640000": "宁夏",
    "650000": "新疆",
}


class IguopinSource(BaseSource):
    """Fetch public campus/SOE recruitment postings from iguopin.com."""

    name = "iguopin"
    display_name = "国聘网（央国企 + 电网/烟草/计算机检索）"
    tier = "tier1"
    default_category = "央国企"
    enabled_by_default = True
    require_positive_keyword = False

    LIST_URL = "https://gp-api.iguopin.com/api/jobs/v1/list"

    def __init__(
        self,
        page_size: int = 50,
        max_pages: int = 6,
        campus_pages: int = 4,
        search_keywords: list[str] | None = None,
    ) -> None:
        self.page_size = page_size
        self.max_pages = max_pages
        self.campus_pages = campus_pages
        self.search_keywords = (
            list(search_keywords) if search_keywords is not None else list(DEFAULT_SEARCH_KEYWORDS)
        )

    @classmethod
    def parse_items(cls, payload: dict[str, Any]) -> list[RawJob]:
        if payload.get("code") not in (None, 200, 0):
            return []
        data = payload.get("data")
        if isinstance(data, dict):
            rows = data.get("list") or data.get("items") or data.get("records") or []
        elif isinstance(data, list):
            rows = data
        else:
            rows = []

        results: list[RawJob] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            job_id = str(row.get("job_id") or row.get("id") or "").strip()
            title = str(row.get("job_name") or row.get("title") or "").strip()
            if not title:
                continue

            company_info = row.get("company_info") if isinstance(row.get("company_info"), dict) else {}
            company = str(
                row.get("company_name")
                or company_info.get("show_name")
                or company_info.get("name")
                or row.get("cname")
                or ""
            ).strip()

            loc_raw = row.get("district_list") or row.get("city") or row.get("location") or ""
            if isinstance(loc_raw, list):
                loc_parts = []
                for entry in loc_raw:
                    if isinstance(entry, dict):
                        area = str(entry.get("area_cn") or entry.get("name") or "").strip()
                        prov_code = str(entry.get("province") or "").strip()
                        prov_name = PROVINCE_CODE_MAP.get(prov_code, "")
                        if prov_name and prov_name not in area:
                            loc_parts.append(f"{prov_name}·{area}" if area else prov_name)
                        elif area:
                            loc_parts.append(area)
                    else:
                        loc_parts.append(str(entry))
                location = " / ".join(p for p in loc_parts if p)[:80]
            else:
                location = str(loc_raw).strip()

            url = str(row.get("url") or "").strip()
            if not url and job_id:
                url = f"https://www.iguopin.com/job/detail?id={job_id}"

            deadline = row.get("end_time") or row.get("deadline") or row.get("expire_time") or ""
            publish_date = (
                row.get("start_time")
                or row.get("refresh_time")
                or row.get("update_time")
                or row.get("create_time")
                or ""
            )

            tags: list[str] = []
            for val in (
                row.get("nature_cn"),
                company_info.get("nature_cn"),
                row.get("education_cn"),
                row.get("experience_cn"),
            ):
                s = str(val or "").strip()
                if s and s not in tags:
                    tags.append(s)

            # Include up to 2 major hints so CS major matching works even if title is generic
            majors = row.get("major_cn")
            if isinstance(majors, list):
                for m in majors[:3]:
                    ms = str(m or "").strip()
                    if ms and ms not in tags:
                        tags.append(ms)

            compact_raw = {k: v for k, v in row.items() if k != "contents"}

            results.append(
                RawJob(
                    source=cls.name,
                    external_id=job_id,
                    title=title,
                    company=company,
                    category="央国企",
                    location=location,
                    publish_date=publish_date,
                    deadline=deadline,
                    url=url,
                    tags=tags,
                    raw_json=compact_raw,
                )
            )
        return results

    async def _post_list(
        self, client: httpx.AsyncClient, headers: dict[str, str], payload: dict[str, Any]
    ) -> list[RawJob]:
        resp = await client.post(self.LIST_URL, headers=headers, json=payload)
        resp.raise_for_status()
        body = resp.json()
        if body.get("code") not in (None, 200, 0):
            raise RuntimeError(f"iguopin API error: {body.get('code')} {body.get('msg')}")
        return self.parse_items(body)

    async def fetch(self, client: httpx.AsyncClient) -> list[RawJob]:
        headers = {
            **DEFAULT_HEADERS,
            "Origin": "https://www.iguopin.com",
            "Referer": "https://www.iguopin.com/",
        }
        all_jobs: list[RawJob] = []
        seen_ids: set[str] = set()

        def _extend(batch: list[RawJob]) -> None:
            for item in batch:
                key = item.external_id or item.url
                if key not in seen_ids:
                    seen_ids.add(key)
                    all_jobs.append(item)

        # 1. Deep public listings (up to 6 * 50 = 300 latest SOE postings)
        for page in range(1, self.max_pages + 1):
            if page > 1:
                await asyncio.sleep(0.25)
            batch = await self._post_list(
                client, headers, {"page": page, "page_size": self.page_size}
            )
            _extend(batch)
            if len(batch) < self.page_size:
                break

        # 2. Dedicated campus / fresh-graduate pool (is_graduates=True, up to 200 campus jobs)
        for page in range(1, self.campus_pages + 1):
            try:
                await asyncio.sleep(0.25)
                batch = await self._post_list(
                    client,
                    headers,
                    {"page": page, "page_size": self.page_size, "is_graduates": True},
                )
                _extend(batch)
                if len(batch) < self.page_size:
                    break
            except Exception:
                break

        # 3. Targeted CS / Grid / Tobacco / Carrier / Bank keyword searches
        for kw in self.search_keywords:
            kw = kw.strip()
            if not kw:
                continue
            try:
                await asyncio.sleep(0.3)
                batch = await self._post_list(
                    client, headers, {"page": 1, "page_size": 20, "keyword": kw}
                )
                _extend(batch)
            except Exception:
                continue

        return all_jobs
