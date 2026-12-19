"""Tier 1 Source: 国家大学生就业服务平台 (ncss.cn) anonymous public & keyword API."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.pipeline.normalizer import RawJob
from app.sources.base import BaseSource, DEFAULT_HEADERS

PUBLIC_SECTOR_PROPERTIES = (
    "国有企业",
    "机关",
    "事业单位",
    "科研",
    "高等教育",
    "医疗卫生",
    "非营利",
    "部队",
)

PUBLIC_SECTOR_KEYWORDS = (
    "央企",
    "国企",
    "国有",
    "机关",
    "事业单位",
    "公务员",
    "选调",
    "银行",
    "农信",
    "农商",
    "金融科技",
    "银联",
    "网联",
    "电网",
    "烟草",
    "中烟",
    "中石油",
    "中石化",
    "中海油",
    "中建",
    "中铁",
    "中国移动",
    "中国联通",
    "中国电信",
    "中国铁塔",
    "天翼云",
    "联通数科",
    "教师",
    "学校",
    "医院",
    "研究所",
    "研究院",
    "大学",
    "学院",
    "公开招聘",
    "高层次人才引进",
)

# High-value keywords kept concise with polite spacing to avoid upstream soft rate-limits
DEFAULT_NCSS_KEYWORDS = [
    "电网",
    "烟草",
    "中国移动",
    "中国联通",
    "中国电信",
    "中国铁塔",
    "银行",
    "金融科技",
    "计算机",
    "软件开发",
    "人工智能",
    "大数据",
    "网络安全",
    "研究院",
]

# Focus province areaCodes for targeted regional collection
DEFAULT_NCSS_AREA_CODES = [
    "410000",  # 河南
    "610000",  # 陕西
    "370000",  # 山东
    "500000",  # 重庆
]


class NcssSource(BaseSource):
    """Fetch SOE, public-institution, carrier, bank-fintech, grid & tobacco jobs from ncss.cn."""

    name = "ncss"
    display_name = "国家大学生就业服务平台（全国+4省+行业深度检索）"
    tier = "tier1"
    default_category = "央国企"
    enabled_by_default = True
    require_positive_keyword = False

    API_URL = "https://job.ncss.cn/student/jobs/jobslist/ajax/"

    def __init__(
        self,
        max_pages: int = 5,
        page_size: int = 20,
        search_keywords: list[str] | None = None,
        area_codes: list[str] | None = None,
    ) -> None:
        self.max_pages = max_pages
        self.page_size = page_size
        self.search_keywords = (
            list(search_keywords) if search_keywords is not None else list(DEFAULT_NCSS_KEYWORDS)
        )
        self.area_codes = (
            list(area_codes) if area_codes is not None else list(DEFAULT_NCSS_AREA_CODES)
        )

    @classmethod
    def _is_target_public_job(cls, row: dict[str, Any]) -> bool:
        prop = str(row.get("recProperty") or "").strip()
        text = f"{row.get('jobName') or ''} {row.get('recName') or ''}"
        # Keep official carrier/bank/grid/tobacco/public notices even when republished via partner agencies
        if any(
            k in text
            for k in (
                "电网",
                "烟草",
                "中烟",
                "中国移动",
                "中国联通",
                "中国电信",
                "中国铁塔",
                "银行",
                "农商行",
                "农信",
                "金融科技",
                "成方",
                "建信金科",
                "兴业数金",
                "公务员",
                "事业单位",
                "选调",
            )
        ):
            return True
        if any(p in prop for p in PUBLIC_SECTOR_PROPERTIES):
            return True
        if prop in ("民营企业", "外资企业", "三资企业"):
            return False
        return any(kw in text for kw in PUBLIC_SECTOR_KEYWORDS)

    @classmethod
    def _default_category_for(cls, rec_property: str) -> str:
        if any(k in rec_property for k in ("机关", "事业单位", "高等教育", "科研", "医疗", "非营利")):
            return "事业编"
        return "央国企"

    @classmethod
    def parse_items(
        cls,
        payload: dict[str, Any],
        default_category: str = "央国企",
        *,
        filter_public_sector: bool = True,
    ) -> list[RawJob]:
        data = payload.get("data") or {}
        rows = data.get("list") if isinstance(data, dict) else []
        if not isinstance(rows, list):
            return []

        results: list[RawJob] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            if filter_public_sector and not cls._is_target_public_job(row):
                continue
            job_id = str(row.get("jobId") or row.get("id") or "").strip()
            title = str(row.get("jobName") or row.get("title") or "").strip()
            if not title:
                continue
            company = str(row.get("recName") or row.get("companyName") or "").strip()
            location = str(
                row.get("areaCodeName") or row.get("workPlace") or row.get("city") or ""
            ).strip()
            url = str(row.get("url") or "").strip()
            if not url and job_id:
                url = f"https://job.ncss.cn/student/jobs/{job_id}/detail.html"

            rec_prop = str(row.get("recProperty") or "").strip()
            cat = cls._default_category_for(rec_prop) if rec_prop else default_category

            tags: list[str] = []
            for val in (rec_prop, row.get("degreeName"), row.get("major")):
                s = str(val or "").strip()
                if s and s not in tags:
                    tags.append(s)

            results.append(
                RawJob(
                    source=cls.name,
                    external_id=job_id,
                    title=title,
                    company=company,
                    category=cat,
                    location=location,
                    publish_date=row.get("publishDate") or row.get("updateDate") or "",
                    deadline=row.get("endDate") or row.get("deadline") or "",
                    url=url,
                    tags=tags,
                    raw_json=row,
                )
            )
        return results

    async def fetch(self, client: httpx.AsyncClient) -> list[RawJob]:
        headers = {
            **DEFAULT_HEADERS,
            "Referer": "https://job.ncss.cn/student/jobs/index.html",
            "X-Requested-With": "XMLHttpRequest",
        }
        all_jobs: list[RawJob] = []
        seen_ids: set[str] = set()

        def _extend(batch: list[RawJob]) -> None:
            for item in batch:
                key = item.external_id or item.url
                if key not in seen_ids:
                    seen_ids.add(key)
                    all_jobs.append(item)

        # 1. General full-time latest listings (5 pages)
        for page in range(1, self.max_pages + 1):
            resp = await client.get(
                self.API_URL,
                params={"offset": page, "limit": self.page_size, "recruitType": "1"},
                headers=headers,
            )
            resp.raise_for_status()
            if not resp.text.strip():
                break
            payload = resp.json()
            if payload.get("flag") is False:
                err_msg = str(payload.get("global") or payload.get("errors") or "ncss returned flag=false")
                raise RuntimeError(err_msg)
            _extend(self.parse_items(payload, filter_public_sector=True))
            raw_list = (payload.get("data") or {}).get("list") or []
            if len(raw_list) < self.page_size:
                break
            await asyncio.sleep(0.55)

        # 2. Focus-province areaCode targeted pages (河南/陕西/山东/重庆)
        for code in self.area_codes:
            for page in (1, 2):
                try:
                    await asyncio.sleep(0.65)
                    resp = await client.get(
                        self.API_URL,
                        params={
                            "offset": page,
                            "limit": self.page_size,
                            "areaCode": code,
                            "recruitType": "1",
                        },
                        headers=headers,
                    )
                    resp.raise_for_status()
                    if not resp.text.strip():
                        break
                    payload = resp.json()
                    if payload.get("flag") is not False:
                        _extend(self.parse_items(payload, filter_public_sector=True))
                    raw_list = (payload.get("data") or {}).get("list") or []
                    if len(raw_list) < self.page_size:
                        break
                except Exception:
                    break

        # 3. Targeted Carrier / Bank-Fintech / Grid / Tobacco / CS queries (politely spaced)
        for kw in self.search_keywords:
            kw = kw.strip()
            if not kw:
                continue
            try:
                await asyncio.sleep(0.75)
                resp = await client.get(
                    self.API_URL,
                    params={"offset": 1, "limit": 20, "jobName": kw, "recruitType": "1"},
                    headers=headers,
                )
                resp.raise_for_status()
                if not resp.text.strip():
                    break
                payload = resp.json()
                if payload.get("flag") is not False:
                    _extend(self.parse_items(payload, filter_public_sector=True))
            except Exception:
                continue

        return all_jobs
