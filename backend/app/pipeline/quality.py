"""Explainable field coverage, evaluated locally before any model request."""
from collections import defaultdict
from datetime import date
import json
import re
from urllib.parse import urlsplit

from app.pipeline.analysis import channel_deadlines, deadline, source_text, substantive, warnings_for

WEIGHTS = {"岗位": 10, "单位": 10, "地点": 5, "学历": 10, "专业": 10,
           "岗位职责": 20, "任职条件": 15, "报名截止": 10, "公告链接": 5, "报名方式": 5}

PROFILES = {
    "ncss": ("就业平台", "核对职位详情和转载来源，留意专业概览与正文的差异。"),
    "iguopin": ("国聘网", "优先使用接口学历、专业和经验，网页缺失时可补充职位描述。"),
    "manual": ("手动录入", "粘贴岗位职责、任职要求和报名时间，不要包含个人信息。"),
    "official": ("官方公告", "查看岗位表附件，核对具体岗位和招聘批次。"),
    "regional": ("地方招考", "核对原公告与职位表，注意区分报名、缴费和考试时间。"),
    "other": ("其他来源", "核对招聘单位、原文链接和报名批次。"),
}


def profile(source):
    if source.startswith("hr_"):
        return "regional"
    if source in {"pbc_fintech", "sasac", "tobacco", "boc_official"}:
        return "official"
    return source if source in PROFILES else "other"


def valid(value):
    return bool(value and value.strip().lower() not in
                {"未知", "暂无", "待定", "未提供", "未填写", "详见公告", "详见附件", "-", "null", "none"})


def catalog_evidence(row):
    """Fields identifiable directly from the shared job, before enrichment."""
    kind = profile(row["source"])
    evidence = {}
    for key, col in (("岗位", "title"), ("单位", "company"), ("地点", "location")):
        value = row[col]
        if valid(value):
            evidence[key] = value
    # Aggregator and regional names describe the publisher, not the hiring unit.
    if kind == "regional" or row["source"] in {"sasac", "pbc_fintech", "tobacco"}:
        evidence.pop("单位", None)
    if kind in {"regional", "official"} and row["location"] == "全国":
        evidence.pop("地点", None)
    if re.search(r"公告|简章|通知|公示", row["title"]):
        evidence.pop("岗位", None)
    # A specific company can be present in a group announcement title.
    issuer = re.match(r"^([\u4e00-\u9fff（）]{2,40}有限公司)(?:20\d{2}|公开招聘)", row["title"])
    if issuer:
        evidence["单位"] = issuer[1]
    try:
        parsed = urlsplit(row["url"])
        if parsed.scheme in {"http", "https"} and parsed.hostname:
            evidence["公告链接"] = parsed.hostname
    except ValueError:
        pass
    try:
        evidence["报名截止"] = date.fromisoformat(row["deadline"] or "").isoformat()
    except ValueError:
        pass
    return evidence


def assess(row, text=""):
    kind = profile(row["source"])
    name, tip = PROFILES[kind]
    base = source_text(row)
    evidence = catalog_evidence(row)
    for line in base.splitlines():
        label, _, value = line.partition("：")
        if not valid(value):
            continue
        if label in ("学历", "专业", "报名方式"):
            evidence[label] = value
        if label == "经验" and value not in {"不限", "经验不限"}:
            evidence["任职条件"] = line
        if label == "报名截止" and deadline(line):
            evidence["报名截止"] = deadline(line)

    patterns = {
        "岗位": r"^(?:招聘岗位|岗位名称|职位名称)[：:]\s*\S+",
        "单位": r"^(?:招聘单位|用人单位)[：:]\s*\S+",
        "地点": r"^(?:工作地点|工作地区)[：:]\s*\S+",
        "学历": r"(?:大专|专科|本科|硕士|博士)(?!专业目录)|研究生学历|学历不限",
        "专业": r"(?:所需专业|专业要求|专业)[：:]\s*\S+|不限专业|专业不限|相关专业|类专业|专业一致",
        "岗位职责": r"(?:岗位职责|工作内容|岗位简介|(?:^|[。；]|[0-9][.、])(?:负责|承担|参与|落实(?!工作单位)))[：:， ]*[^。；\n]{4,}",
        "任职条件": r"任职要求|任职条件|报名条件|资格条件|学历要求|中共党员|须具备|熟悉|掌握|要求具备|应聘人员应|经验要求",
        "报名方式": r"网上报名|线上报名|现场报名|网申入口|报名网址|投递至|(?:报名方式|报名链接)[：:]\s*\S+",
    }
    lines = [s.strip() for s in text.splitlines() if s.strip() and not s.startswith("来源：http")]
    for line in lines:
        if not valid(line.partition("：")[2] if "：" in line else line):
            continue
        for field, pattern in patterns.items():
            match = re.search(pattern, line)
            if match:
                evidence[field] = match[0][:80]
        for sentence in re.split(r"[。；，]", line):
            day = deadline(sentence)
            if day:
                evidence["报名截止"] = day

    dates = channel_deadlines(text)
    if dates:
        evidence["报名截止"] = "，".join(f"{d.position} {d.value}" for d in dates)
    warnings = warnings_for(text)
    if warnings:
        evidence.pop("专业", None)
    score = sum(WEIGHTS[k] for k in evidence)
    meaningful = substantive(text, base)
    allowed = score >= 50 and meaningful
    if not text:
        reason = "当前仅评估采集字段，读取正文后重新评分。"
    elif not meaningful:
        reason = "正文缺少新增的有效招聘条件，暂不调用模型。"
    elif score < 50:
        reason = "信息完整度低于 50 分，请先补充资料。"
    elif warnings:
        reason = "专业信息存在冲突，分析前请先核对原文。"
    elif score < 80:
        reason = "建议先补全缺项，也可选择分析当前正文。"
    else:
        reason = "正文可供分析，请以原公告为准。"
    return dict(score=score, profile=name, tip=tip, reason=reason, allowed=allowed,
                auto=allowed and score >= 80 and not warnings, warnings=warnings,
                missing=[k for k in WEIGHTS if k not in evidence],
                evidence={k: str(v)[:80] for k,v in evidence.items()}, weights=WEIGHTS)


def summarize(ctx):
    with ctx.db.connect() as conn:
        rows = conn.execute("""SELECT j.*,a.result FROM jobs j LEFT JOIN job_analysis a
                            ON j.id=a.job_id WHERE j.user_status!='ignored'""").fetchall()
    groups = defaultdict(list)
    for row in rows:
        text = json.loads(row["result"])["text"] if row["result"] else ""
        groups[row["source"]].append((assess(row,text),bool(text)))
    return [dict(source=key, count=len(group), analyzed=sum(t for _,t in group),
                 average=round(sum(a["score"] for a,_ in group)/len(group),1),
                 low=sum(a["score"]<50 for a,_ in group),
                 missing_deadline=sum("报名截止" in a["missing"] for a,_ in group))
            for key,group in sorted(groups.items(), key=lambda pair:-len(pair[1]))]
