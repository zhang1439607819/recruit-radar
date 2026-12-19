"""Pydantic schemas shared across pipeline, repository, and API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

JobCategory = Literal["央国企", "公务员", "事业编", "教资", "银行", "其他"]
UserStatus = Literal["new", "saved", "applied", "ignored"]
PipelineStage = Literal[
    "", "网申已投", "笔试", "一面", "二面", "终面", "Offer", "已结束"
]
ACTIVE_INTERVIEW_STAGES = ("笔试", "一面", "二面", "终面", "Offer")


class NormalizedJob(BaseModel):
    """Canonical job item produced by normalizer before storage."""

    dedup_key: str
    source: str
    external_id: str = ""
    title: str
    company: str = ""
    category: str = "其他"
    location: str = ""
    publish_date: str = ""
    deadline: str = ""  # YYYY-MM-DD when available
    url: str
    tags: list[str] = Field(default_factory=list)
    raw_json: dict[str, Any] = Field(default_factory=dict)


class JobOut(BaseModel):
    """Job record returned by the REST API."""

    id: int
    version: int = 0
    dedup_key: str
    source: str
    external_id: str
    title: str
    company: str
    category: str
    location: str
    publish_date: str
    deadline: str
    days_left: int | None = None
    urgency: Literal["expired", "critical", "soon", "normal", "unknown"] = "unknown"
    url: str
    tags: list[str] = Field(default_factory=list)
    user_status: UserStatus
    pipeline_stage: str = ""
    next_event_at: str = ""
    next_event_title: str = ""
    notes: str
    first_seen_at: str
    last_seen_at: str


class JobListResponse(BaseModel):
    items: list[JobOut]
    total: int
    page: int
    page_size: int


class JobStatusUpdate(BaseModel):
    version: int | None = Field(default=None, ge=0)
    user_status: UserStatus | None = None
    pipeline_stage: PipelineStage | None = None
    next_event_at: str | None = Field(default=None, max_length=32)
    next_event_title: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    deadline: str | None = None
    category: str | None = None


class UpcomingEventOut(BaseModel):
    job_id: int
    title: str
    company: str
    category: str
    user_status: UserStatus
    pipeline_stage: str = ""
    next_event_at: str
    next_event_title: str = ""
    days_until: int
    urgent_48h: bool = False
    url: str = ""


class ManualJobCreate(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    company: str = Field(default="", max_length=120)
    category: str = Field(default="央国企")
    location: str = Field(default="", max_length=80)
    deadline: str = Field(default="", max_length=32)
    url: str = Field(..., min_length=5, max_length=1000)
    notes: str = Field(default="", max_length=1000)
    tags: list[str] = Field(default_factory=list)


class SourceHealthOut(BaseModel):
    source_name: str
    display_name: str
    tier: str
    enabled: bool
    last_run_at: str
    last_success_at: str
    consecutive_failures: int
    last_fetched_count: int
    last_new_count: int
    last_error: str


class DigestLogOut(BaseModel):
    id: int
    sent_at: str
    channel: str
    new_count: int
    urgent_count: int
    status: str
    error_message: str
    payload_preview: str


class DashboardStats(BaseModel):
    total_jobs: int
    new_today: int
    urgent_3d: int
    soon_7d: int
    saved_count: int
    applied_count: int
    interview_count: int = 0
    upcoming_events_count: int = 0
    expired_count: int = 0
    by_category: dict[str, int]
    healthy_sources: int
    total_sources: int


class RulesUpdate(BaseModel):
    preferred_locations: list[str] | None = None
    preferred_categories: list[str] | None = None
    positive_keywords: list[str] | None = None
    negative_keywords: list[str] | None = None
    cs_keywords: list[str] | None = None
    search_keywords: list[str] | None = None
