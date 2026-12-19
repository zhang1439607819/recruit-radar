"""Tier 1 Source (Optional): 咕咕数据全国公职与国企招录岗位 API."""

from __future__ import annotations

from typing import Any

import httpx

from app.pipeline.normalizer import RawJob
from app.sources.base import BaseSource, DEFAULT_HEADERS


class GuguPublicJobSource(BaseSource):
    """Fetches civil-service / public-institution / SOE jobs via GuguData API."""

    name = "gugu_api"
    display_name = "咕咕数据（公考/事业编/国企 API）"
    tier = "tier1"
    default_category = "公务员"
    enabled_by_default = False
    require_positive_keyword = False

    API_URL = "https://api.gugudata.com/recruitment/public-jobs"

    def __init__(self, appid: str = "", appkey: str = "") -> None:
        self.appid = appid.strip()
        self.appkey = appkey.strip()
        self.enabled_by_default = bool(self.appid and self.appkey)

    @classmethod
    def parse_items(cls, payload: dict[str, Any]) -> list[RawJob]:
        rows = payload.get("Data") or payload.get("data") or []
        if isinstance(rows, dict):
            rows = rows.get("Items") or rows.get("list") or []
        if not isinstance(rows, list):
            return []

        results: list[RawJob] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            ext_id = str(row.get("Id") or row.get("id") or "").strip()
            title = str(row.get("Title") or row.get("PositionName") or row.get("title") or "").strip()
            if not title:
                continue
            company = str(row.get("Department") or row.get("UnitName") or row.get("company") or "").strip()
            location = str(row.get("Province") or row.get("Region") or row.get("location") or "").strip()
            url = str(row.get("Url") or row.get("SourceUrl") or row.get("url") or "").strip()
            if not url:
                url = f"https://www.gugudata.com/recruitment/{ext_id}" if ext_id else "https://www.gugudata.com/"
            category = str(row.get("Category") or row.get("ExamType") or "公务员").strip()
            deadline = row.get("ApplyEndTime") or row.get("Deadline") or row.get("deadline") or ""
            pub_date = row.get("PublishTime") or row.get("publish_date") or ""
            results.append(
                RawJob(
                    source=cls.name,
                    external_id=ext_id,
                    title=title,
                    company=company,
                    category=category,
                    location=location,
                    publish_date=pub_date,
                    deadline=deadline,
                    url=url,
                    tags=[t for t in [str(row.get("Education") or "").strip(), category] if t],
                    raw_json=row,
                )
            )
        return results

    async def fetch(self, client: httpx.AsyncClient) -> list[RawJob]:
        if not (self.appid and self.appkey):
            raise RuntimeError("未配置 GUGU_API_APPID / GUGU_API_APPKEY")
        resp = await client.get(
            self.API_URL,
            params={"appkey": self.appkey, "appid": self.appid, "pageSize": 50},
            headers=DEFAULT_HEADERS,
        )
        resp.raise_for_status()
        return self.parse_items(resp.json())
