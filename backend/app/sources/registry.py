"""Factory that registers all Tier 1 and Tier 2 sources into a SourceRegistry."""

from __future__ import annotations

from app.config import FilterRules, Settings
from app.sources.banks_official import BocOfficialSource, PbcOfficialSource
from app.sources.base import SourceRegistry
from app.sources.gugu_api import GuguPublicJobSource
from app.sources.iguopin import IguopinSource
from app.sources.ncss import NcssSource
from app.sources.provincial_hr import GenericRssSource, ProvincialHrHtmlSource
from app.sources.sasac import SasacSource
from app.sources.tobacco import TobaccoSource
from app.sources.university_career import build_default_university_sources


def build_source_registry(cfg: Settings, rules: FilterRules) -> SourceRegistry:
    registry = SourceRegistry()

    # Tier 1: Structured public APIs (with Carrier / Bank / Grid / Tobacco / CS retrieval)
    registry.register(IguopinSource(search_keywords=rules.search_keywords or None))
    registry.register(NcssSource())
    registry.register(
        GuguPublicJobSource(appid=cfg.gugu_api_appid, appkey=cfg.gugu_api_appkey)
    )

    # Tier 2: Central SOE, National Tobacco, PBOC Fintech, & Bank Official Portals
    registry.register(SasacSource())
    registry.register(TobaccoSource())
    registry.register(PbcOfficialSource())
    registry.register(BocOfficialSource())

    # Tier 2: 985/211 University Career Boards (ZZU / Xidian / SDU / USTC)
    for uni_src in build_default_university_sources():
        registry.register(uni_src)

    # Tier 2: Provincial HR / Civil Service / Teacher exam websites
    for entry in rules.provincial_hr_sources:
        if not entry.get("id") or not entry.get("url"):
            continue
        registry.register(
            ProvincialHrHtmlSource(
                source_id=str(entry["id"]),
                display_name=str(entry.get("name") or entry["id"]),
                province=str(entry.get("province") or ""),
                url=str(entry["url"]),
                extra_urls=list(entry.get("extra_urls") or []),
                link_selector=str(entry.get("link_selector") or "ul li a"),
                href_contains=str(entry.get("href_contains") or ""),
                default_category=str(entry.get("default_category") or "事业编"),
                enabled=bool(entry.get("enabled", False)),
            )
        )

    for entry in rules.rss_sources:
        if not entry.get("id") or not entry.get("url"):
            continue
        registry.register(
            GenericRssSource(
                source_id=str(entry["id"]),
                display_name=str(entry.get("name") or entry["id"]),
                url=str(entry["url"]),
                default_category=str(entry.get("default_category") or "央国企"),
                enabled=bool(entry.get("enabled", True)),
            )
        )

    return registry
