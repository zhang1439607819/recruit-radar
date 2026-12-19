"""Positive/negative keyword filtering at ingestion and preference filtering at digest/push."""

from __future__ import annotations

from datetime import date, timedelta
import re

from app.config import FilterRules
from app.db.schemas import JobOut, NormalizedJob

STALE_NO_DEADLINE_DAYS = 90
_YEAR_RE = re.compile(r"(20[12]\d)\s*(?:年|届|年度)")


def is_stale_without_deadline(
    publish_date: str,
    deadline: str,
    *,
    title: str = "",
    today: date | None = None,
    max_stale_days: int = STALE_NO_DEADLINE_DAYS,
) -> bool:
    """Return True when a posting has no explicit deadline and is clearly outdated."""
    if (deadline or "").strip():
        return False
    ref = today or date.today()
    pub = (publish_date or "").strip()
    if len(pub) >= 10:
        try:
            pub_d = date.fromisoformat(pub[:10])
            if (ref - pub_d).days > max_stale_days:
                return True
        except ValueError:
            pass
    if title:
        years = [int(y) for y in _YEAR_RE.findall(title)]
        if years and max(years) < ref.year:
            return True
    return False


def should_keep_job(
    job: NormalizedJob,
    rules: FilterRules,
    *,
    require_positive_keyword: bool = False,
    apply_preferences: bool = False,
    drop_expired: bool = True,
    max_stale_days: int = STALE_NO_DEADLINE_DAYS,
    today: date | None = None,
) -> tuple[bool, str]:
    """Decide whether a normalized job should be persisted.

    V1.7 Collect-Broad / Rank-Smart + V2.1 Freshness Governance:
    - Ingestion defaults to ``apply_preferences=False``: blocks noise (negative keywords)
      and non-recruitment pages (positive keywords for HTML boards), while keeping valid
      nationwide postings in SQLite so recommendation & search pools stay rich.
    - ``drop_expired=True`` skips both already-expired postings (``deadline < today``)
      and outdated no-deadline postings older than ``max_stale_days`` (default 90 days)
      or explicitly referencing only past years.
    - ``preferred_locations`` and ``preferred_categories`` are applied during WeChat digest
      push (via ``matches_digest_preferences``) and personalized ranking rather than hard-dropping
      at scrape time.
    """
    if not job.title or not job.url:
        return False, "missing_title_or_url"

    if drop_expired:
        ref = today or date.today()
        today_str = ref.isoformat()
        if job.deadline and len(job.deadline) >= 10 and job.deadline[:10] < today_str:
            return False, f"expired:{job.deadline[:10]}"
        if is_stale_without_deadline(
            job.publish_date,
            job.deadline,
            title=job.title,
            today=ref,
            max_stale_days=max_stale_days,
        ):
            return False, f"stale_no_deadline:{job.publish_date or 'past_year'}"

    title_text = job.title
    full_text = f"{job.title} {job.company} {' '.join(job.tags)}"

    # 1. Negative keyword filter (always enforced to exclude 成绩公示/拟聘用/外包客服 noise)
    for bad in rules.negative_keywords:
        if bad and bad in title_text:
            return False, f"negative_keyword:{bad}"

    # 2. Positive keyword filter (enforced on general HTML announcement boards)
    if require_positive_keyword and rules.positive_keywords:
        if not any(good in full_text for good in rules.positive_keywords if good):
            return False, "missing_positive_keyword"

    if apply_preferences:
        # 3. Optional strict category filter
        if rules.preferred_categories and job.category not in rules.preferred_categories:
            return False, f"category_excluded:{job.category}"

        # 4. Optional strict location filter (keep 全国/多地/unspecified)
        if rules.preferred_locations:
            loc = job.location.strip()
            if loc and "全国" not in loc and "多地" not in loc:
                if not any(pref in loc for pref in rules.preferred_locations if pref):
                    return False, f"location_excluded:{loc}"

    return True, "ok"


def matches_digest_preferences(job: JobOut, rules: FilterRules) -> bool:
    """Filter jobs for WeChat daily digest push without losing bookmarked items."""
    if job.user_status == "saved":
        return True
    if rules.preferred_categories and job.category not in rules.preferred_categories:
        return False
    if rules.preferred_locations:
        loc = (job.location or "").strip()
        if loc and "全国" not in loc and "多地" not in loc:
            if not any(pref in loc for pref in rules.preferred_locations if pref):
                return False
    return True
