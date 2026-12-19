"""Tier 2 Source: 重点 985/211 高校就业信息网（郑大/西电/山大/中科大）公开招聘与定向选调公告解析器."""

from __future__ import annotations

import asyncio
import re
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from app.pipeline.normalizer import RawJob
from app.sources.base import BaseSource, DEFAULT_HEADERS

_DATE_RE = re.compile(r"(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})")
_REV_DATE_RE = re.compile(r"^\s*(\d{1,2})\s+(\d{4})-(\d{1,2})\s+")
_URL_DATE_RE = re.compile(r"/(202\d)/(\d{2})(\d{2})/")
_LEADING_DATE_RE = re.compile(r"^\s*(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}/\s*\d{1,2}\s+\d{1,2}:\d{2})\s*")
_TRAILING_META_RE = re.compile(r"\s*(?:浏览次数|进行中|已结束|已举办|举办地点[：:]|举办时间[：:]|单位[：:]|时间[：:]).*$")
_UNIT_RE = re.compile(r"单位[：:]\s*([^\s时间]{2,40})")
_TIME_RE = re.compile(r"(?:时间|举办时间)[：:]\s*(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})")
_AGENCY_HINTS = ("人力资源", "信息咨询", "硕博信息技术", "海天创高", "前锦网络", "猎头")
_NON_JOB_CARD_HINTS = ("协议书", "解约流程", "签约", "质量报告", "求职补贴", "操作指引", "入校方式", "双选会预订", "招聘会预订", "未收费证明", "讲座", "模拟面试", "培训")


def _fetch_html_sync(url: str) -> tuple[str, str]:
    with httpx.Client(timeout=12.0, headers=DEFAULT_HEADERS, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        encoding = resp.charset_encoding or "utf-8"
        return resp.content.decode(encoding, errors="replace"), str(resp.url)


class UniversityCareerSource(BaseSource):
    """Parse public recruitment & selected-trainee (选调生) notices from university career boards."""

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
        href_patterns: tuple[str, ...] = (),
        default_category: str = "央国企",
        enabled: bool = True,
    ) -> None:
        self.name = source_id
        self.display_name = display_name
        self.province = province
        self.url = url
        self.extra_urls = list(extra_urls or [])
        self.href_patterns = href_patterns
        self.default_category = default_category
        self.enabled_by_default = enabled

    def parse_html(self, html: str, base_url: str) -> list[RawJob]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[RawJob] = []
        seen: set[str] = set()

        for anchor in soup.select("a[href]"):
            href = (anchor.get("href") or "").strip()
            if not href or href.startswith(("javascript:", "#")):
                continue
            if self.href_patterns and not any(pat in href for pat in self.href_patterns):
                continue

            raw_text = " ".join(anchor.get_text(" ", strip=True).split())
            if len(raw_text) < 6:
                continue
            # Skip already-ended campus sessions or non-recruitment administrative notices
            if "已结束" in raw_text or "已举办" in raw_text or raw_text.startswith(("过 ", "已过")):
                continue
            if any(bad in raw_text for bad in _NON_JOB_CARD_HINTS):
                continue

            full_url = urljoin(base_url, href)
            if full_url in seen:
                continue
            seen.add(full_url)

            parent_text = (
                " ".join(anchor.parent.get_text(" ", strip=True).split())
                if anchor.parent
                else ""
            )

            # Extract publish date: HNU 'DD YYYY-MM', explicit '时间：YYYY.MM.DD', inline, parent, or URL '/YYYY/MMDD/'
            pub_date = ""
            rev_m = _REV_DATE_RE.match(raw_text)
            if rev_m:
                pub_date = f"{rev_m.group(2)}-{int(rev_m.group(3)):02d}-{int(rev_m.group(1)):02d}"
            else:
                pub_match = (
                    _TIME_RE.search(raw_text)
                    or _DATE_RE.search(raw_text)
                    or _DATE_RE.search(parent_text)
                )
                if pub_match:
                    pub_date = pub_match.group(1).replace(".", "-").replace("/", "-")
                else:
                    um = _URL_DATE_RE.search(href)
                    if um:
                        pub_date = f"{um.group(1)}-{um.group(2)}-{um.group(3)}"

            # Extract company if present on card (ignoring third-party posting agencies)
            unit_match = _UNIT_RE.search(raw_text)
            company = ""
            if unit_match:
                cand = unit_match.group(1).strip()
                if not any(a in cand for a in _AGENCY_HINTS):
                    company = cand

            # Clean leading date and trailing card metadata from title
            clean_title = _REV_DATE_RE.sub("", raw_text)
            clean_title = _LEADING_DATE_RE.sub("", clean_title)
            clean_title = _TRAILING_META_RE.sub("", clean_title).strip()
            clean_title = re.sub(r"\s*\d{4}[-/.]\d{1,2}[-/.]\d{1,2}\s*$", "", clean_title).strip()
            clean_title = re.sub(r"\s*\d{2}/\d{2}\s*$", "", clean_title).strip()
            clean_title = clean_title.lstrip("\u200b\ufeff").strip()
            if len(clean_title) < 6:
                continue
            # Campus-board company cards (e.g. '/campus/view/id/...') sometimes list only the employer name
            if "/campus/view/id/" in href and not any(
                k in clean_title for k in ("招聘", "校招", "招录", "选调", "简章", "公告", "诚聘", "人才")
            ):
                if not company:
                    company = clean_title
                clean_title = f"{clean_title} 校园招聘简章"
            if len(clean_title) < 8:
                continue

            cat = self.default_category
            if "选调" in clean_title or "公务员" in clean_title:
                cat = "公务员"
            elif any(k in clean_title for k in ("事业单位", "事业编", "科研", "学院", "大学", "实验室", "医院", "气象局")):
                cat = "事业编"
            elif any(k in clean_title for k in ("教师", "中学", "教资")):
                cat = "教资"
            elif any(k in clean_title for k in ("银行", "金融", "证券", "基金")):
                cat = "银行"

            tags = ["高校就业网", "🎓校招"]
            if self.province and self.province not in tags:
                tags.append(self.province)

            results.append(
                RawJob(
                    source=self.name,
                    title=clean_title[:180],
                    company=company or self.display_name,
                    category=cat,
                    location=self.province,
                    publish_date=pub_date,
                    deadline="",
                    url=full_url,
                    tags=tags,
                    raw_json={"href": href, "board": self.display_name},
                )
            )
        return results[:80]

    async def _fetch_one(self, client: httpx.AsyncClient, url: str) -> list[RawJob]:
        try:
            resp = await client.get(url, headers=DEFAULT_HEADERS, follow_redirects=True)
            resp.raise_for_status()
            encoding = resp.charset_encoding or "utf-8"
            html = resp.content.decode(encoding, errors="replace")
            final_url = str(resp.url)
        except (httpx.RemoteProtocolError, httpx.ConnectError, httpx.ConnectTimeout):
            html, final_url = await asyncio.to_thread(_fetch_html_sync, url)
        return self.parse_html(html, base_url=final_url)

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


def build_default_university_sources() -> list[UniversityCareerSource]:
    """Return live-verified 985/211 university career boards covering focus provinces + nationwide."""
    return [
        UniversityCareerSource(
            source_id="uni_zzu",
            display_name="郑州大学就业创业网（河南 211）",
            province="河南",
            url="https://job.zzu.edu.cn/",
            href_patterns=("/campus/view/id/", "/news/view/"),
            default_category="央国企",
            enabled=True,
        ),
        UniversityCareerSource(
            source_id="uni_xidian",
            display_name="西安电子科技大学就业网（西安 211）",
            province="陕西",
            url="https://job.xidian.edu.cn/",
            href_patterns=("/news/view/aid/", "/campus/view/"),
            default_category="公务员",
            enabled=True,
        ),
        UniversityCareerSource(
            source_id="uni_sdu",
            display_name="山东大学就业信息网（山东 985）",
            province="山东",
            url="https://www.job.sdu.edu.cn/",
            href_patterns=("info/", "rsj.", "nry.jsp"),
            default_category="公务员",
            enabled=True,
        ),
        UniversityCareerSource(
            source_id="uni_ustc",
            display_name="中国科学技术大学就业网（全国选调/引才）",
            province="全国",
            url="https://www.job.ustc.edu.cn/",
            href_patterns=("/SelectedTrainee/", "/Recruitments/"),
            default_category="公务员",
            enabled=True,
        ),
        # V2.2: +5 Strong 985 Engineering Universities (CSU / NEU / TJU / SCUT / HNU)
        UniversityCareerSource(
            source_id="uni_csu",
            display_name="中南大学就业信息网（985 工科）",
            province="湖南",
            url="https://career.csu.edu.cn/",
            href_patterns=("/campus/view/id/", "/news/view/aid/"),
            default_category="央国企",
            enabled=True,
        ),
        UniversityCareerSource(
            source_id="uni_neu",
            display_name="东北大学就业信息网（985 计算机/软件）",
            province="辽宁",
            url="http://job.neu.edu.cn/",
            href_patterns=("/campus/view/id/", "/news/view/aid/"),
            default_category="央国企",
            enabled=True,
        ),
        UniversityCareerSource(
            source_id="uni_tju",
            display_name="天津大学就业指导中心（985 工科）",
            province="天津",
            url="https://job.tju.edu.cn/",
            href_patterns=("/xuanjianghuis/content/", "/news/content/"),
            default_category="央国企",
            enabled=True,
        ),
        UniversityCareerSource(
            source_id="uni_scut",
            display_name="华南理工大学就业中心（985 华南工科）",
            province="广东",
            url="https://jyzx.scut.edu.cn/37785/list.htm",
            href_patterns=("/page.htm",),
            default_category="公务员",
            enabled=True,
        ),
        UniversityCareerSource(
            source_id="uni_hnu",
            display_name="湖南大学就业信息网（985 工科）",
            province="湖南",
            url="https://scc.hnu.edu.cn/",
            href_patterns=("/detail/news", "/detail/career"),
            default_category="公务员",
            enabled=True,
        ),
    ]
