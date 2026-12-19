"""Daily digest builder (new jobs + deadline countdown highlights) and sender."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime

from app.config import FilterRules
from app.db.repository import JobRepository
from app.db.schemas import JobOut, UpcomingEventOut
from app.notify.channels import BaseNotifier, PushResult
from app.pipeline.filters import matches_digest_preferences

CATEGORY_ORDER = ["央国企", "银行", "公务员", "事业编", "教资", "其他"]


def format_job_line(job: JobOut, *, show_deadline: bool = True) -> str:
    badges = [
        t
        for t in (job.tags or [])
        if t in ("📡运营商", "🏦银行科技", "⚡电网", "🍃烟草", "💻计算机匹配", "🎓校招")
    ]
    badge_str = f"{' '.join(badges)} " if badges else ""
    company = f"「{job.company}」" if job.company else ""
    loc = f" · {job.location}" if job.location else ""
    dl = ""
    if show_deadline and job.deadline:
        if job.days_left is not None and job.days_left <= 3:
            dl = f" · **剩 {job.days_left} 天截止 ({job.deadline})**"
        elif job.days_left is not None:
            dl = f" · 截止 {job.deadline} (剩 {job.days_left} 天)"
        else:
            dl = f" · 截止 {job.deadline}"
    return f"- {badge_str}[{job.title}]({job.url}) {company}{loc}{dl}"


def build_digest_content(
    new_jobs: list[JobOut],
    critical_jobs: list[JobOut],
    soon_jobs: list[JobOut],
    *,
    upcoming_events: list[UpcomingEventOut] | None = None,
    today: date | None = None,
) -> tuple[str, str]:
    """Return (title, markdown_body) for the scheduled digest."""
    d = today or datetime.now().date()
    events = upcoming_events or []
    urgent_total = len(critical_jobs) + len(soon_jobs)
    ev_suffix = f" · 日程 {len(events)}" if events else ""
    title = f"求职简报 {d.strftime('%m-%d')}｜新增 {len(new_jobs)} · 临近截止 {urgent_total}{ev_suffix}"

    sections: list[str] = [f"### 📅 求职聚合简报（{d.isoformat()}）"]

    if events:
        sections.append("\n#### 🗓️ 未来 3 天笔试 / 面试日程提醒")
        for ev in events[:10]:
            stage_tag = f"[{ev.pipeline_stage}] " if ev.pipeline_stage else ""
            comp = f"「{ev.company}」" if ev.company else ""
            when = f"**{ev.next_event_at}**"
            note = f" · {ev.next_event_title}" if ev.next_event_title else ""
            sections.append(f"- {stage_tag}[{ev.title}]({ev.url}) {comp}{note} · {when}")

    if critical_jobs:
        sections.append("\n#### 🔴 3 天内紧急截止（优先网申）")
        for job in critical_jobs[:15]:
            sections.append(format_job_line(job))

    if soon_jobs:
        sections.append("\n#### 🟡 7 天内即将截止")
        for job in soon_jobs[:15]:
            sections.append(format_job_line(job))

    if new_jobs:
        sections.append(f"\n#### 🆕 今日新增岗位（共 {len(new_jobs)} 条）")
        grouped: dict[str, list[JobOut]] = defaultdict(list)
        for job in new_jobs:
            grouped[job.category].append(job)

        ordered_cats = [c for c in CATEGORY_ORDER if c in grouped] + [
            c for c in grouped if c not in CATEGORY_ORDER
        ]
        for cat in ordered_cats:
            items = grouped[cat]
            sections.append(f"\n**{cat}（{len(items)}）**")
            for job in items[:10]:
                sections.append(format_job_line(job))
            if len(items) > 10:
                sections.append(f"- ……还有 {len(items) - 10} 条，请在 Recruit_app 中查看")

    if not events and not critical_jobs and not soon_jobs and not new_jobs:
        sections.append("\n暂无新增岗位、笔面试日程或临近截止提醒。")

    return title, "\n".join(sections)


async def run_digest(
    repo: JobRepository,
    notifier: BaseNotifier,
    *,
    rules: FilterRules | None = None,
    dry_run: bool = False,
    force_send: bool = False,
    today: date | None = None,
) -> dict[str, object]:
    """Generate and optionally send the digest, updating notification markers."""
    new_jobs = repo.get_unnotified_new_jobs(limit=120, today=today)
    critical_jobs, soon_jobs = repo.get_urgent_jobs_for_digest(today=today)
    upcoming_events = repo.list_upcoming_events(days=3, today=today)
    if rules is not None:
        new_jobs = [j for j in new_jobs if matches_digest_preferences(j, rules)][:60]
        critical_jobs = [j for j in critical_jobs if matches_digest_preferences(j, rules)]
        soon_jobs = [j for j in soon_jobs if matches_digest_preferences(j, rules)]
    urgent_count = len(critical_jobs) + len(soon_jobs)

    title, body = build_digest_content(
        new_jobs,
        critical_jobs,
        soon_jobs,
        upcoming_events=upcoming_events,
        today=today,
    )

    if not force_send and not new_jobs and urgent_count == 0 and not upcoming_events:
        return {
            "sent": False,
            "skipped": True,
            "reason": "no_new_or_urgent_jobs",
            "title": title,
            "preview": body,
            "new_count": 0,
            "urgent_count": 0,
            "event_count": 0,
        }

    if dry_run:
        return {
            "sent": False,
            "skipped": False,
            "title": title,
            "preview": body,
            "new_count": len(new_jobs),
            "urgent_count": urgent_count,
            "event_count": len(upcoming_events),
            "channel": notifier.channel_name,
        }

    result: PushResult = await notifier.send(title, body)
    repo.log_digest(
        channel=result.channel,
        new_count=len(new_jobs),
        urgent_count=urgent_count,
        status="success" if result.ok else "failed",
        error_message=result.error,
        payload_preview=body,
    )
    if result.ok:
        repo.mark_jobs_notified(
            new_ids=[j.id for j in new_jobs],
            critical_ids=[j.id for j in critical_jobs],
            soon_ids=[j.id for j in soon_jobs],
        )

    return {
        "sent": result.ok,
        "skipped": False,
        "channel": result.channel,
        "error": result.error,
        "title": title,
        "preview": body,
        "new_count": len(new_jobs),
        "urgent_count": urgent_count,
    }
