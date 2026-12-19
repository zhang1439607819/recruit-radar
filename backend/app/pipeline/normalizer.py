"""Normalize heterogeneous source payloads into canonical NormalizedJob records."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.config import FilterRules
from app.db.schemas import NormalizedJob

TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "spm", "from"}

DATE_PATTERNS = [
    re.compile(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})"),
]

DEFAULT_CS_KEYWORDS = (
    "计算机", "软件", "算法", "人工智能", "AI", "大数据", "后端", "前端",
    "开发工程师", "研发工程师", "网络安全", "信息安全", "云计算", "运维",
    "信息技术", "信息科技", "金融科技", "科技菁英", "数字化", "信通", "电子信息",
    "成方金科", "沪联金融科技", "建信金科", "兴业数金", "数科", "天翼云",
)
GRID_KEYWORDS = ("国家电网", "南方电网", "电网", "国网信通", "南瑞", "许继", "平高", "电力科学研究院")
TOBACCO_KEYWORDS = ("烟草", "中烟", "烟叶")
CARRIER_KEYWORDS = (
    "中国移动", "中移", "中国联通", "联合网络通信", "联通数科",
    "中国电信", "天翼云", "中国铁塔", "铁塔", "中国广电",
)
BANK_KEYWORDS = (
    "银行", "农信", "农商行", "信用社", "人民银行", "央行",
    "成方金融科技", "成方金科", "沪联金融科技", "建信金科", "兴业数金",
    "银联", "网联", "金融科技", "消费金融",
)
BANK_TECH_HINTS = (
    "科技", "软件", "研发", "开发", "数据", "算法", "信息", "计算机",
    "网络", "安全", "数科", "金科", "数字化", "成方", "沪联", "IT",
    "金融科技", "技术", "校园招聘", "全球校园招聘",
)
CAMPUS_KEYWORDS = ("校招", "校园招聘", "应届", "高校毕业生", "2026届", "2027届", "2028届", "管培生", "提前批", "定向选调")

# Map sub-cities of the 4 focus provinces to their parent province so location filter never drops them
CITY_TO_PROVINCE = {
    "郑州": "河南", "洛阳": "河南", "开封": "河南", "南阳": "河南", "新乡": "河南",
    "许昌": "河南", "安阳": "河南", "焦作": "河南", "平顶山": "河南", "信阳": "河南",
    "商丘": "河南", "周口": "河南", "驻马店": "河南", "漯河": "河南", "濮阳": "河南",
    "西安": "陕西", "咸阳": "陕西", "宝鸡": "陕西", "渭南": "陕西", "榆林": "陕西",
    "延安": "陕西", "汉中": "陕西", "安康": "陕西", "商洛": "陕西", "铜川": "陕西",
    "济南": "山东", "青岛": "山东", "烟台": "山东", "威海": "山东", "潍坊": "山东",
    "淄博": "山东", "临沂": "山东", "济宁": "山东", "泰安": "山东", "德州": "山东",
    "日照": "山东", "聊城": "山东", "滨州": "山东", "东营": "山东", "菏泽": "山东", "枣庄": "山东",
}

PROVINCE_HINTS = (
    "河南", "郑州", "陕西", "西安", "山东", "济南", "青岛", "重庆",
    "北京", "上海", "广东", "深圳", "广州", "浙江", "杭州", "江苏", "南京",
    "四川", "成都", "湖北", "武汉", "湖南", "长沙", "安徽", "合肥", "天津",
)


@dataclass
class RawJob:
    """Raw item returned by any source adapter."""

    source: str
    title: str
    url: str
    external_id: str = ""
    company: str = ""
    category: str = ""
    location: str = ""
    publish_date: str | int | float | None = ""
    deadline: str | int | float | None = ""
    tags: list[str] = field(default_factory=list)
    raw_json: dict[str, Any] = field(default_factory=dict)


def canonicalize_url(url: str) -> str:
    """Normalize a URL by removing tracking params and trailing fragments."""
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    parts = urlsplit(cleaned)
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in TRACKING_PARAMS
    ]
    query_pairs.sort()
    normalized = urlunsplit(
        (
            parts.scheme.lower() or "https",
            parts.netloc.lower(),
            parts.path.rstrip("/") or "/",
            urlencode(query_pairs),
            "",
        )
    )
    return normalized


def build_dedup_key(source: str, external_id: str, url: str) -> str:
    """Create a stable unique deduplication key per source."""
    src = (source or "unknown").strip().lower()
    ext = (external_id or "").strip()
    if ext:
        return f"{src}:{ext}"
    canon = canonicalize_url(url)
    digest = hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]
    return f"{src}:u_{digest}"


def parse_date_str(value: str | int | float | None) -> str:
    """Convert dates or unix timestamps (s / ms) into YYYY-MM-DD."""
    if value is None or value == "":
        return ""
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts <= 0:
            return ""
        if ts > 1e11:  # milliseconds
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            return ""

    text = str(value).strip()
    if not text:
        return ""
    if text.isdigit() and len(text) in (10, 13):
        return parse_date_str(int(text))

    for pat in DATE_PATTERNS:
        m = pat.search(text)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            try:
                return datetime(y, mo, d).strftime("%Y-%m-%d")
            except ValueError:
                return ""
    return ""


def infer_category(
    title: str,
    company: str,
    default_category: str,
    rules: FilterRules,
) -> str:
    """Classify a job into one of the standard categories."""
    haystack = f"{title} {company}"
    for cat, keywords in rules.category_rules.items():
        if any(kw in haystack for kw in keywords):
            return cat
    return default_category or "其他"


def _infer_location(title: str, company: str, raw_loc: str) -> str:
    loc = raw_loc
    if not loc:
        text = f"{title} {company}"
        for city, prov in CITY_TO_PROVINCE.items():
            if city in text:
                return f"{prov}·{city}"
        for hint in PROVINCE_HINTS:
            if hint in text:
                return hint
        return ""
    # Prefix parent province if loc only contains a sub-city name (e.g. 洛阳 -> 河南·洛阳)
    for city, prov in CITY_TO_PROVINCE.items():
        if city in loc and prov not in loc:
            return f"{prov}·{loc}"
    return loc


def _enrich_semantic_tags(
    title: str,
    company: str,
    tags: list[str],
    rules: FilterRules,
) -> list[str]:
    """Add smart highlight badges: 💻计算机匹配 / 📡运营商 / 🏦银行科技 / ⚡电网 / 🍃烟草 / 🎓校招."""
    haystack = f"{title} {company} {' '.join(tags)}"
    haystack_upper = haystack.upper()
    enriched: list[str] = []

    def _add(label: str) -> None:
        if label not in enriched:
            enriched.append(label)

    if any(kw in haystack for kw in CARRIER_KEYWORDS):
        _add("📡运营商")
    if any(kw in haystack for kw in BANK_KEYWORDS) and any(
        (h.upper() in haystack_upper if h.isascii() else h in haystack)
        for h in BANK_TECH_HINTS
    ):
        _add("🏦银行科技")
    if any(kw in haystack for kw in GRID_KEYWORDS):
        _add("⚡电网")
    if any(kw in haystack for kw in TOBACCO_KEYWORDS):
        _add("🍃烟草")

    cs_kws = rules.cs_keywords or list(DEFAULT_CS_KEYWORDS)
    if any(
        (kw.upper() in haystack_upper if kw.isascii() else kw in haystack)
        for kw in cs_kws
        if kw
    ):
        _add("💻计算机匹配")

    if any(kw in haystack for kw in CAMPUS_KEYWORDS):
        _add("🎓校招")

    for t in tags:
        s = str(t).strip()
        if s and s not in enriched:
            enriched.append(s)

    return enriched[:8]


def normalize_job(raw: RawJob, rules: FilterRules, default_category: str = "其他") -> NormalizedJob:
    """Transform RawJob into NormalizedJob ready for filtering and storage."""
    title = " ".join((raw.title or "").split())
    company = " ".join((raw.company or "").split())
    location = _infer_location(title, company, " ".join((raw.location or "").split()))
    url = (raw.url or "").strip()

    category = infer_category(
        title=title,
        company=company,
        default_category=raw.category or default_category,
        rules=rules,
    )

    dedup_key = build_dedup_key(raw.source, raw.external_id, url)
    base_tags = [str(t).strip() for t in (raw.tags or []) if str(t).strip()]
    tags = _enrich_semantic_tags(title, company, base_tags, rules)

    return NormalizedJob(
        dedup_key=dedup_key,
        source=raw.source,
        external_id=str(raw.external_id or "").strip(),
        title=title,
        company=company,
        category=category,
        location=location,
        publish_date=parse_date_str(raw.publish_date),
        deadline=parse_date_str(raw.deadline),
        url=url,
        tags=tags,
        raw_json=raw.raw_json or {},
    )
