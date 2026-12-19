"""Source reliability from the catalogue, with caller-scoped reading diagnostics."""
from collections import Counter

from app.pipeline.quality import PROFILES, catalog_evidence, profile

FIELDS = ("岗位", "单位", "地点", "报名截止", "公告链接")
MIN_REQUESTS = 3
MIN_JOBS = 5


def reason(kind, status, error):
    # Return only fixed categories, never upstream messages or announcement text.
    if kind == "attachment":
        return "未发现附件" if status == "empty" else "附件读取或提取失败"
    if status == "sparse":
        return "网页正文不足"
    if "超时" in error:
        return "请求超时"
    if "连接" in error:
        return "连接失败"
    if kind == "notice":
        return "网页读取失败"
    if "密钥" in error or "余额" in error:
        return "模型凭据或余额异常"
    if "繁忙" in error:
        return "模型服务限流"
    if "核验" in error or "字段校验" in error:
        return "缺少可核验字段"
    if any(word in error for word in ("JSON", "输出", "空内容", "facts", "答案")):
        return "模型输出异常"
    return "其他解析失败"


def new_item(row):
    source = row["source_name"]
    label, tip = PROFILES[profile(source)]
    return dict(source=source, name=row["display_name"] or source, enabled=bool(row["enabled"]),
                group=label, tip=tip, failures=row["consecutive_failures"], jobs=0,
                fields=dict.fromkeys(FIELDS, 0), reasons=Counter(), alerts=[],
                **{key: dict(ok=0, total=0) for key in
                   ("collection", "previous", "notice", "model", "attachment")})


def finalize(item):
    alerts = item["alerts"]
    runs, jobs = item["collection"], item["jobs"]
    coverage = sum(item["fields"].values())
    item["score"] = None
    if runs["total"] >= MIN_REQUESTS and jobs >= MIN_JOBS:
        item["score"] = round(50 * (runs["ok"] / runs["total"] + coverage / (jobs * len(FIELDS))), 1)
    if not item["enabled"]:
        return
    if item["failures"] >= 3:
        alerts.append("连续采集失败，请核对来源入口")
    if jobs >= MIN_JOBS and item["fields"]["报名截止"] * 2 < jobs:
        alerts.append("截止日期覆盖低于 50%，请核对原公告和附件")
    for key, threshold, message in (
        ("collection", 80, "采集成功率低于 80%，请查看任务记录"),
        ("notice", 60, "正文可用率低于 60%，建议补充岗位表"),
        ("model", 80, "AI 解析成功率低于 80%，请检查失败原因"),
    ):
        sample = item[key]
        if sample["total"] >= MIN_REQUESTS and sample["ok"] * 100 < threshold * sample["total"]:
            alerts.append(message)


def report(shared, workspace, days, public_filter):
    with shared.connect() as con:
        con.execute("BEGIN")
        now, start, prior = con.execute(
            "SELECT datetime('now'),datetime('now',?),datetime('now',?)",
            (f"-{days} days", f"-{2 * days} days")).fetchone()
        items = {r["source_name"]: new_item(r) for r in con.execute(
            "SELECT source_name,display_name,enabled,consecutive_failures FROM source_health")}
        for job in con.execute(f"""SELECT source,title,company,location,deadline,url FROM jobs j
                                   WHERE {public_filter}"""):
            item = items.get(job["source"])
            if item is None:
                continue
            item["jobs"] += 1
            for field in catalog_evidence(job):
                item["fields"][field] += 1
        rows = con.execute("""SELECT s.source_name, r.started>=? AS current_period,
                count(*) AS total, sum(s.status='完成') AS ok
            FROM collection_runs r JOIN collection_steps s ON s.run_id=r.id
            WHERE r.started BETWEEN ? AND ? AND s.status IN ('完成','失败')
            GROUP BY s.source_name,current_period""", (start, prior, now))
        for row in rows:
            if row["source_name"] in items:
                key = "collection" if row["current_period"] else "previous"
                items[row["source_name"]][key] = dict(ok=row["ok"], total=row["total"])

    with workspace.connect() as con:
        rows = con.execute("""SELECT source,kind,status,error,count(*) AS n FROM analysis_events
            WHERE created BETWEEN ? AND ? AND kind IN ('notice','model','attachment')
            GROUP BY source,kind,status,error""", (start, now))
        for row in rows:
            item = items.get(row["source"])
            if item is None:
                continue
            key = row["kind"]
            item[key]["total"] += row["n"]
            if row["status"] == "ok":
                item[key]["ok"] += row["n"]
            else:
                label = {"notice":"正文", "model":"AI", "attachment":"附件"}[key]
                item["reasons"][label + " · " + reason(key, row["status"], row["error"])] += row["n"]
    for item in items.values():
        finalize(item)
    return {"days": days, "as_of": now, "items": sorted(
        items.values(), key=lambda i: (not i["enabled"], not i["alerts"], -i["jobs"], i["source"]))}
