"""Jobs CRUD, filtering, manual quick-add, and demo seeding endpoints."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import csv
import hashlib
import io
import re

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.db.schemas import (
    JobListResponse,
    JobOut,
    JobStatusUpdate,
    ManualJobCreate,
    NormalizedJob,
    UpcomingEventOut,
)
from app.pipeline.enrichment import get_enrichment_overview, run_batch_enrichment
from app.pipeline.normalizer import RawJob, build_dedup_key, normalize_job, parse_date_str
from app.state import AppContext

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _ctx(request: Request) -> AppContext:
    return request.state.ctx


@router.get("", response_model=JobListResponse)
def list_jobs(
    request: Request,
    q: str = Query(default="", max_length=120),
    category: str = Query(default=""),
    location: str = Query(default=""),
    source: str = Query(default=""),
    tag: str = Query(default=""),
    user_status: str = Query(default=""),
    status: str = Query(default=""),
    include_ignored: bool = Query(default=False),
    include_expired: bool = Query(default=False),
    only_urgent: bool = Query(default=False),
    sort_by: str = Query(default="latest", pattern="^(latest|deadline)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> JobListResponse:
    return _ctx(request).repo.list_jobs(
        q=q,
        category=category,
        location=location,
        source=source,
        tag=tag,
        user_status=user_status or status,
        include_ignored=include_ignored,
        include_expired=include_expired,
        only_urgent=only_urgent,
        sort_by=sort_by,
        page=page,
        page_size=page_size,
    )


@router.post("/manual", response_model=JobOut, status_code=201)
def create_manual_job(request: Request, body: ManualJobCreate) -> JobOut:
    ctx = _ctx(request)
    dedup_key = build_dedup_key("manual", "", body.url)
    deadline = parse_date_str(body.deadline) if body.deadline else ""
    return ctx.repo.create_manual_job(
        dedup_key=dedup_key,
        title=body.title.strip(),
        company=body.company.strip(),
        category=body.category.strip() or "其他",
        location=body.location.strip(),
        deadline=deadline,
        url=body.url.strip(),
        notes=body.notes.strip(),
        tags=body.tags or ["手动速录"],
    )


@router.post("/seed-demo")
def seed_demo_jobs(request: Request) -> dict[str, int]:
    """Insert realistic sample postings for offline UI preview and onboarding."""
    ctx = _ctx(request)
    today = date.today()
    samples = [
        NormalizedJob(
            dedup_key="iguopin:demo_sgcc_2027",
            source="iguopin",
            external_id="demo_sgcc_2027",
            title="国家电网有限公司 2027 届高校毕业生提前批校园招聘（计算机/通信类）",
            company="国家电网有限公司",
            category="央国企",
            location="北京 / 上海 / 江苏 / 浙江",
            publish_date=(today - timedelta(days=2)).isoformat(),
            deadline=(today + timedelta(days=2)).isoformat(),
            url="https://www.iguopin.com/",
            tags=["央企总部", "硕士及以上", "校招"],
        ),
        NormalizedJob(
            dedup_key="iguopin:demo_cmcc_ai",
            source="iguopin",
            external_id="demo_cmcc_ai",
            title="中国移动研究院 2027 校园招聘 — AI 算法与大数据研发岗",
            company="中国移动通信研究院",
            category="央国企",
            location="北京",
            publish_date=(today - timedelta(days=1)).isoformat(),
            deadline=(today + timedelta(days=5)).isoformat(),
            url="https://www.iguopin.com/",
            tags=["国有企业", "硕士", "研发"],
        ),
        NormalizedJob(
            dedup_key="ncss:demo_icbc_fintech",
            source="ncss",
            external_id="demo_icbc_fintech",
            title="中国工商银行软件开发中心 2027 届秋季校园招聘",
            company="中国工商银行软件开发中心",
            category="银行",
            location="广州 / 上海 / 北京 / 杭州",
            publish_date=today.isoformat(),
            deadline=(today + timedelta(days=12)).isoformat(),
            url="https://job.ncss.cn/",
            tags=["国有大行", "科技菁英"],
        ),
        NormalizedJob(
            dedup_key="hr_zhejiang:demo_zj_sydw",
            source="hr_zhejiang",
            external_id="demo_zj_sydw",
            title="2027 年浙江省属事业单位统一公开招聘工作人员公告",
            company="浙江人事考试网",
            category="事业编",
            location="浙江",
            publish_date=today.isoformat(),
            deadline=(today + timedelta(days=3)).isoformat(),
            url="https://zjks.rlsbt.zj.gov.cn/",
            tags=["浙江", "统考"],
        ),
        NormalizedJob(
            dedup_key="hr_beijing:demo_bj_xds",
            source="hr_beijing",
            external_id="demo_bj_xds",
            title="北京市 2027 年度定向选调和“优培计划”招聘应届优秀大学毕业生公告",
            company="北京市人力资源和社会保障局",
            category="公务员",
            location="北京",
            publish_date=(today - timedelta(days=3)).isoformat(),
            deadline=(today + timedelta(days=6)).isoformat(),
            url="https://rsj.beijing.gov.cn/",
            tags=["定向选调", "北京"],
        ),
        NormalizedJob(
            dedup_key="hr_guangdong:demo_gd_teacher",
            source="hr_guangdong",
            external_id="demo_gd_teacher",
            title="2027 年广东省中小学教师资格考试及公办学校教师公开招聘公告",
            company="广东省教育考试与人社专栏",
            category="教资",
            location="广东",
            publish_date=today.isoformat(),
            deadline=(today + timedelta(days=15)).isoformat(),
            url="https://hrss.gd.gov.cn/",
            tags=["广东", "教师招聘"],
        ),
    ]
    inserted, updated = ctx.repo.upsert_jobs(samples)
    return {"inserted": inserted, "updated": updated}


class BatchEnrichRequest(BaseModel):
    limit: int = Field(default=20, ge=1, le=60)
    sources: list[str] = Field(default_factory=list, max_length=20)
    only_missing_deadline: bool = True


@router.get("/enrich/status")
def enrichment_status(request: Request):
    """Return live notice analysis & deadline coverage metrics."""
    return get_enrichment_overview(_ctx(request))


@router.post("/enrich")
async def batch_enrich_jobs(request: Request, body: BatchEnrichRequest):
    """V1.8 Zero-LLM batch notice enrichment + safe deadline backfill + vector sync."""
    return await run_batch_enrichment(
        _ctx(request),
        limit=body.limit,
        sources=body.sources or None,
        only_missing_deadline=body.only_missing_deadline,
    )


def _normalize_event_datetime(raw: str | None) -> str | None:
    """Normalize 'YYYY-MM-DD[T| ]HH:MM' or 'YYYY-MM-DD' into canonical storage string."""
    if raw is None:
        return None
    s = raw.strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T\s]+(\d{2}:\d{2}))?", s)
    if not m:
        parsed = parse_date_str(s)
        return parsed
    d_part, t_part = m.group(1), m.group(2)
    try:
        date.fromisoformat(d_part)
    except ValueError:
        return ""
    if t_part:
        hh, mm = int(t_part[:2]), int(t_part[3:5])
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{d_part} {t_part}"
    return d_part


def _ics_escape(text: str) -> str:
    return (
        str(text or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


@router.get("/events", response_model=list[UpcomingEventOut])
def list_upcoming_events(
    request: Request,
    days: int = Query(default=30, ge=1, le=180),
) -> list[UpcomingEventOut]:
    """V2.0 List upcoming written-test / interview milestones chronologically."""
    return _ctx(request).repo.list_upcoming_events(days=days)


@router.get("/calendar.ics")
def export_calendar_ics(
    request: Request,
    include_deadlines: bool = Query(default=True),
):
    """V2.0 Export upcoming interview/exam milestones & tracked deadlines as RFC 5545 .ics."""
    ctx = _ctx(request)
    today_d = date.today()
    today_str = today_d.isoformat()
    dtstamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//RecruitApp//JobRadar V2.0//ZH",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:求职雷达日程",
        "X-WR-TIMEZONE:Asia/Shanghai",
    ]

    events = ctx.repo.list_upcoming_events(days=120, today=today_d)
    for ev in events:
        summary = f"[{ev.pipeline_stage or '日程'}] {ev.next_event_title or ev.title}"
        if ev.company and ev.company not in summary:
            summary += f" - {ev.company}"
        desc = f"岗位：{ev.title}\n单位：{ev.company or '待定'}\n环节：{ev.pipeline_stage or '已安排'}\n原公告：{ev.url}"
        uid = f"event-{ev.job_id}-{ev.next_event_at.replace(' ', 'T').replace(':', '')}@recruit.local"
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{uid}")
        lines.append(f"DTSTAMP:{dtstamp}")
        if len(ev.next_event_at) >= 16 and ":" in ev.next_event_at:
            dt_start = datetime.strptime(ev.next_event_at[:16], "%Y-%m-%d %H:%M")
            dt_end = dt_start + timedelta(hours=1)
            lines.append(f"DTSTART;TZID=Asia/Shanghai:{dt_start.strftime('%Y%m%dT%H%M%S')}")
            lines.append(f"DTEND;TZID=Asia/Shanghai:{dt_end.strftime('%Y%m%dT%H%M%S')}")
            lines.extend([
                "BEGIN:VALARM",
                "TRIGGER:-PT2H",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_ics_escape(summary)}",
                "END:VALARM",
            ])
        else:
            d0 = date.fromisoformat(ev.next_event_at[:10])
            d1 = d0 + timedelta(days=1)
            lines.append(f"DTSTART;VALUE=DATE:{d0.strftime('%Y%m%d')}")
            lines.append(f"DTEND;VALUE=DATE:{d1.strftime('%Y%m%d')}")
        lines.extend([
            "BEGIN:VALARM",
            "TRIGGER:-P1D",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_ics_escape(summary)}",
            "END:VALARM",
        ])
        lines.append(f"SUMMARY:{_ics_escape(summary)}")
        lines.append(f"DESCRIPTION:{_ics_escape(desc)}")
        if ev.url.startswith(("http://", "https://")):
            lines.append(f"URL:{ev.url}")
        lines.append("END:VEVENT")

    if include_deadlines:
        with ctx.db.connect() as conn:
            dl_rows = conn.execute(
                """
                SELECT id, title, company, category, deadline, url, user_status
                FROM jobs
                WHERE user_status IN ('saved', 'applied')
                  AND deadline != '' AND date(deadline) >= date(?)
                ORDER BY deadline ASC
                LIMIT 120
                """,
                (today_str,),
            ).fetchall()
        for r in dl_rows:
            try:
                d0 = date.fromisoformat(str(r["deadline"])[:10])
            except ValueError:
                continue
            d1 = d0 + timedelta(days=1)
            tag = "想投截止" if r["user_status"] == "saved" else "已投截止"
            summary = f"[{tag}] {r['title']}"
            if r["company"] and r["company"] not in summary:
                summary += f" - {r['company']}"
            desc = f"类别：{r['category']}\n原公告：{r['url']}"
            lines.extend([
                "BEGIN:VEVENT",
                f"UID:deadline-{r['id']}-{d0.strftime('%Y%m%d')}@recruit.local",
                f"DTSTAMP:{dtstamp}",
                f"DTSTART;VALUE=DATE:{d0.strftime('%Y%m%d')}",
                f"DTEND;VALUE=DATE:{d1.strftime('%Y%m%d')}",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(desc)}",
                "BEGIN:VALARM",
                "TRIGGER:-P2D",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_ics_escape(summary)}",
                "END:VALARM",
                "END:VEVENT",
            ])

    lines.append("END:VCALENDAR")
    ics_bytes = ("\r\n".join(lines) + "\r\n").encode("utf-8")
    return Response(
        content=ics_bytes,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="recruit-schedule-{today_str}.ics"'
        },
    )


@router.get("/export")
def export_jobs(
    request: Request,
    status: str = Query(default="tracked", pattern="^(tracked|saved|applied|ignored|all)$"),
    fmt: str = Query(default="csv", pattern="^(csv|md)$"),
):
    """Export application tracking table as UTF-8 CSV (Excel-safe) or Markdown."""
    ctx = _ctx(request)
    status_labels = {"new": "未处理", "saved": "想投递", "applied": "已投递", "ignored": "已忽略"}
    if status == "tracked":
        where = "user_status IN ('saved', 'applied')"
        params: list[str] = []
    elif status == "all":
        where = "user_status != 'ignored'"
        params = []
    else:
        where = "user_status = ?"
        params = [status]

    with ctx.db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT id, title, company, category, location, deadline, user_status,
                   pipeline_stage, next_event_at, next_event_title, source, notes, url
            FROM jobs
            WHERE {where}
            ORDER BY
                CASE user_status WHEN 'saved' THEN 0 WHEN 'applied' THEN 1 ELSE 2 END,
                CASE WHEN COALESCE(deadline, '') = '' THEN 1 ELSE 0 END,
                deadline ASC,
                id DESC
            LIMIT 500
            """,
            params,
        ).fetchall()

    today_str = date.today().isoformat()
    if fmt == "md":
        lines = [
            f"# 求职雷达投递跟踪表（{today_str}）",
            "",
            f"导出范围：`{status}` · 共 {len(rows)} 条",
            "",
            "| 状态 | 投递环节 | 下次日程 | 岗位 | 单位 | 类别 | 地区 | 截止日期 | 备注 | 链接 |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            esc = lambda s: str(s or "").replace("|", "\\|").replace("\n", " ").strip()
            link = f"[原公告]({r['url']})" if str(r["url"] or "").startswith(("http://", "https://")) else ""
            ev_txt = " ".join(x for x in (r["next_event_at"], r["next_event_title"]) if x).strip()
            lines.append(
                f"| {status_labels.get(r['user_status'], r['user_status'])} "
                f"| {esc(r['pipeline_stage']) or '-'} | {esc(ev_txt) or '-'} "
                f"| {esc(r['title'])} | {esc(r['company'])} | {esc(r['category'])} "
                f"| {esc(r['location']) or '待定'} | {esc(r['deadline']) or '待定'} "
                f"| {esc(r['notes'])[:80]} | {link} |"
            )
        content = "\n".join(lines) + "\n"
        return Response(
            content=content.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="recruit-tracker-{today_str}.md"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["状态", "投递环节", "下次日程", "岗位", "单位", "类别", "地区", "截止日期", "来源", "备注", "原公告链接"])
    for r in rows:
        # Guard against spreadsheet formula injection on untrusted external fields
        def safe_cell(val: str) -> str:
            s = str(val or "").replace("\r", " ").replace("\n", " ").strip()
            return ("'" + s) if s and s[0] in ("=", "+", "-", "@") else s

        ev_txt = " ".join(x for x in (r["next_event_at"], r["next_event_title"]) if x).strip()
        writer.writerow([
            status_labels.get(r["user_status"], r["user_status"]),
            safe_cell(r["pipeline_stage"]),
            safe_cell(ev_txt),
            safe_cell(r["title"]),
            safe_cell(r["company"]),
            safe_cell(r["category"]),
            safe_cell(r["location"] or "待定"),
            safe_cell(r["deadline"] or "待定"),
            safe_cell(r["source"]),
            safe_cell(r["notes"]),
            safe_cell(r["url"]),
        ])
    # UTF-8 with BOM so Excel on macOS/Windows opens Chinese cleanly
    return Response(
        content=("\ufeff" + buf.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="recruit-tracker-{today_str}.csv"'},
    )


@router.delete("/expired")
def delete_expired_jobs(
    request: Request,
    keep_tracked: bool = Query(default=True),
) -> dict[str, int]:
    """Delete jobs whose deadline has already passed (keeps saved/applied by default)."""
    return _ctx(request).repo.delete_expired_jobs(keep_tracked=keep_tracked)


@router.get("/{job_id}", response_model=JobOut)
def get_job(request: Request, job_id: int) -> JobOut:
    job = _ctx(request).repo.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="岗位不存在")
    return job


@router.patch("/{job_id}", response_model=JobOut)
def update_job(request: Request, job_id: int, body: JobStatusUpdate) -> JobOut:
    deadline = (
        parse_date_str(body.deadline) if (body.deadline is not None and body.deadline != "") else body.deadline
    )
    next_event_at = _normalize_event_datetime(body.next_event_at)
    next_event_title = (
        body.next_event_title.strip() if body.next_event_title is not None else None
    )
    job = _ctx(request).repo.update_job(
        job_id,
        version=body.version,
        user_status=body.user_status,
        pipeline_stage=body.pipeline_stage,
        next_event_at=next_event_at,
        next_event_title=next_event_title,
        notes=body.notes,
        deadline=deadline,
        category=body.category,
    )
    if not job:
        raise HTTPException(status_code=404, detail="岗位不存在")
    return job


class ExpandRowIn(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    place: str = Field(default="", max_length=120)
    location: str = Field(default="", max_length=120)
    sheet: str = Field(default="", max_length=80)
    text: str = Field(default="", max_length=4000)


class ExpandRequest(BaseModel):
    items: list[ExpandRowIn] = Field(..., min_length=1, max_length=100)


@router.post("/{job_id}/expand")
def expand_announcement_positions(
    request: Request, job_id: int, body: ExpandRequest
) -> dict[str, int]:
    """V1.7 Announcement-to-Positions Fan-Out: expand attachment rows into individual trackable jobs."""
    ctx = _ctx(request)
    parent = ctx.repo.get_job(job_id)
    if not parent:
        raise HTTPException(status_code=404, detail="母公告不存在")

    normalized: list[NormalizedJob] = []
    for row in body.items:
        raw_title = row.title.strip()
        if not raw_title:
            continue
        sheet_hint = row.sheet.strip()
        full_title = (
            f"{raw_title}（{sheet_hint}）"
            if sheet_hint and sheet_hint not in raw_title and any(k in sheet_hint for k in ("校招", "校园", "社招", "社会"))
            else raw_title
        )
        sig = hashlib.sha256(
            f"{parent.id}|{full_title}|{row.place}|{row.location}".encode("utf-8")
        ).hexdigest()[:14]
        tags = ["附件展开"]
        if any(k in sheet_hint for k in ("校园", "校招")):
            tags.append("校招")
        elif any(k in sheet_hint for k in ("社会", "社招")):
            tags.append("社招")

        raw_job = RawJob(
            source=parent.source,
            external_id=f"sub_{parent.id}_{sig}",
            title=full_title,
            company=parent.company,
            category=parent.category,
            location=row.place.strip() or parent.location,
            publish_date=parent.publish_date,
            deadline=parent.deadline,
            url=parent.url,
            tags=tags,
            raw_json={
                "parent_job_id": parent.id,
                "parent_title": parent.title,
                "attachment_location": row.location,
                "attachment_sheet": sheet_hint,
                "attachment_text": row.text[:2000],
            },
        )
        normalized.append(
            normalize_job(raw_job, ctx.rules, default_category=parent.category)
        )

    inserted, updated = ctx.repo.upsert_jobs(normalized)
    return {"inserted": inserted, "updated": updated, "total": len(normalized)}


@router.delete("/{job_id}")
def delete_job(request: Request, job_id: int) -> dict[str, bool]:
    deleted = _ctx(request).repo.delete_job(job_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="岗位不存在")
    return {"deleted": True}
