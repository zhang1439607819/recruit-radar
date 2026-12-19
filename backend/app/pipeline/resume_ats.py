"""V2.0 Zero-cost Canvas Resume ATS diagnosis, semantic alignment, and PII-safe AI prompt builder."""

from __future__ import annotations

import math
import re
from typing import Any

from app.pipeline.embeddings import EmbeddingEngine, cosine_similarity
from app.pipeline.prep import sanitize_text

A4_HEIGHT = 1123

# Canonical technical & SOE recruitment skill dictionary: (Display Label, aliases)
SKILL_LEXICON: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Python", ("python",)),
    ("Java", ("java", "jvm", "springboot", "spring boot", "spring cloud")),
    ("C/C++", ("c++", "cpp", "c/c++", "stl")),
    ("Go", ("golang", "go语言", "go开发")),
    ("SQL/数据库", ("sql", "mysql", "postgresql", "postgres", "oracle", "sqlite", "达梦", "数据库")),
    ("Redis/缓存", ("redis", "缓存")),
    ("Linux", ("linux", "shell", "centos", "ubuntu")),
    ("Docker/容器", ("docker", "容器")),
    ("Kubernetes", ("kubernetes", "k8s")),
    ("FastAPI/后端框架", ("fastapi", "flask", "django", "spring", "后端框架")),
    ("Vue/前端", ("vue", "react", "typescript", "javascript", "前端", "html", "css")),
    ("大模型/LLM", ("大模型", "llm", "agent", "rag", "langchain", "prompt", "微调", "lora", "sft")),
    ("机器学习/深度学习", ("机器学习", "深度学习", "pytorch", "tensorflow", "神经网络", "transformer", "nlp", "cv", "计算机视觉", "自然语言")),
    ("数据分析/算法", ("算法", "数据结构", "数据分析", "数据挖掘", "推荐系统", "检索", "向量")),
    ("大数据/消息队列", ("大数据", "spark", "hadoop", "flink", "kafka", "hive", "消息队列", "rabbitmq")),
    ("分布式/高并发", ("分布式", "微服务", "高并发", "高可用", "负载均衡", "中间件")),
    ("计算机网络", ("计算机网络", "tcp", "http", "网络协议", "通信协议")),
    ("操作系统", ("操作系统", "多线程", "并发编程")),
    ("信息安全/网安", ("信息安全", "网络安全", "密码学", "渗透", "等保", "安全")),
    ("云计算", ("云计算", "云原生", "aws", "阿里云", "华为云", "openstack")),
    ("测试/运维", ("自动化测试", "性能测试", "运维", "devops", "ci/cd")),
    ("嵌入式/硬件", ("嵌入式", "fpga", "单片机", "stm32", "rtos", "verilog")),
    ("金融科技/银行", ("金融科技", "银行", "风控", "支付", "信贷", "核心系统")),
    ("电力/能源互联网", ("电网", "电力", "能源互联网", "智能电网", "调度")),
    ("通信/5G", ("5g", "通信", "物联网", "iot", "云网")),
    ("Git/工程协作", ("git", "github", "gitlab")),
)

# Fallback domain focus skills when a concise announcement title doesn't list explicit tech stack
TRACK_CORE_SKILLS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("ai", "算法", "大模型", "机器学习", "nlp", "cv", "人工智能"), ("Python", "大模型/LLM", "机器学习/深度学习", "数据分析/算法", "Linux")),
    (("银行", "金融科技", "金科", "银联", "农商"), ("Java", "SQL/数据库", "Redis/缓存", "分布式/高并发", "金融科技/银行")),
    (("电网", "电力", "南网", "国网"), ("数据结构", "计算机网络", "操作系统", "SQL/数据库", "信息安全/网安")),
    (("移动", "联通", "电信", "通信", "运营商"), ("Linux", "云计算", "分布式/高并发", "SQL/数据库", "通信/5G")),
    (("烟草", "中烟"), ("SQL/数据库", "信息安全/网安", "计算机网络", "Python")),
    (("前端", "vue", "react", "web"), ("Vue/前端", "Git/工程协作", "计算机网络")),
    (("测试", "运维", "安全"), ("Linux", "Docker/容器", "测试/运维", "信息安全/网安")),
    (("软件", "开发", "研发", "计算机", "信息科技", "数据"), ("Python", "Java", "SQL/数据库", "Linux", "分布式/高并发")),
)

_QUANT_RE = re.compile(
    r"(\d+(?:\.\d+)?\s*(?:%|％|倍|万|千|亿|ms|s|秒|小时|天|人|篇|项|条|个|名|级|GB|MB|KB|TB|QPS|TPS|FPS|W|k|K))"
    r"|(?:TOP\s*\d+|前\s*\d+%|第[一二三123]名|GPA\s*\d|CET-?[46]|六级\s*\d+|四级\s*\d+)",
    re.IGNORECASE,
)

_ACTION_VERB_RE = re.compile(
    r"(负责|主导|设计|实现|开发|构建|搭建|优化|重构|参与|完成|编写|部署|维护|研发|推进|落地|分析|训练|评测)"
)

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_NAME_LINE_RE = re.compile(r"^[\u4e00-\u9fa5]{2,4}$")


def _strip_bold(text: str) -> str:
    return _BOLD_RE.sub(r"\1", text or "")


def _contains_alias(text_lower: str, alias: str) -> bool:
    if re.fullmatch(r"[a-z0-9+.#/-]+", alias):
        if len(alias) <= 2:
            return bool(re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", text_lower))
        return alias in text_lower
    return alias in text_lower


def extract_resume_canvas_text(elements: list[dict[str, Any]]) -> dict[str, Any]:
    """Extract clean reading-order text, bold stats, bullets, and layout signals from A4 elements."""
    ordered = sorted(
        (e for e in elements if isinstance(e, dict)),
        key=lambda e: (float(e.get("y", 0) or 0), float(e.get("x", 0) or 0)),
    )

    chunks: list[str] = []
    headings: list[str] = []
    body_lines: list[str] = []
    bold_spans = 0
    overflow_count = 0
    candidate_name = ""

    for el in ordered:
        y = float(el.get("y", 0) or 0)
        h = float(el.get("h", 0) or 0)
        if y + h > A4_HEIGHT + 2:
            overflow_count += 1

        kind = str(el.get("kind") or "")
        raw_text = str(el.get("text") or "").strip()
        if not raw_text or kind not in ("text", "heading", "tags"):
            continue

        bold_spans += len(_BOLD_RE.findall(raw_text))
        clean = _strip_bold(raw_text)
        chunks.append(clean)

        slot = str(el.get("slot") or "")
        if slot == "name" and not candidate_name:
            candidate_name = clean.splitlines()[0].strip()
        elif not candidate_name and y < 180 and float(el.get("fontSize", 12) or 12) >= 20:
            first_line = clean.splitlines()[0].strip()
            if _NAME_LINE_RE.match(first_line):
                candidate_name = first_line

        if kind == "heading":
            headings.append(clean)
        elif kind == "text":
            for raw_ln in clean.splitlines():
                ln = re.sub(r"^[\s•·\-*▪●①②③④\d.、]+", "", raw_ln).strip()
                if len(ln) >= 14:
                    body_lines.append(ln)

    full_text = "\n".join(chunks)
    has_phone = bool(re.search(r"1[3-9]\d[\d\s-]{8,10}", full_text))
    has_email = bool(re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", full_text))
    has_edu = any(k in full_text for k in ("教育背景", "教育经历", "硕士", "本科", "大学", "学院"))
    has_exp = any(k in full_text for k in ("项目经历", "实习经历", "工作经历", "科研经历", "项目"))
    has_skills = any(k in full_text for k in ("专业技能", "技术栈", "技能", "Python", "Java", "C++", "SQL"))

    return {
        "full_text": full_text,
        "char_count": len(re.sub(r"\s+", "", full_text)),
        "headings": headings,
        "body_lines": body_lines,
        "bold_spans": bold_spans,
        "overflow_count": overflow_count,
        "candidate_name": candidate_name,
        "completeness": {
            "contact": has_phone or has_email,
            "education": has_edu,
            "experience": has_exp,
            "skills": has_skills,
        },
    }


def _extract_skills(text: str) -> list[str]:
    lower = (text or "").lower()
    found: list[str] = []
    for label, aliases in SKILL_LEXICON:
        if any(_contains_alias(lower, a) for a in aliases):
            found.append(label)
    return found


def _build_job_corpus(job: dict[str, Any], analysis: dict[str, Any] | None) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Build isolated corpus solely for the target job (never mixing other jobs)."""
    facts = list((analysis or {}).get("facts") or [])
    req_lines: list[str] = []
    for f in facts:
        if isinstance(f, dict) and f.get("value"):
            req_lines.append(f"{f.get('field', '')}: {f.get('value', '')}")

    raw_json = job.get("raw_json") if isinstance(job.get("raw_json"), dict) else {}
    att_text = str(raw_json.get("attachment_text") or "")

    parts = [
        str(job.get("title") or ""),
        str(job.get("company") or ""),
        str(job.get("category") or ""),
        str(job.get("location") or ""),
        " ".join(str(t) for t in (job.get("tags") or [])),
        " ".join(req_lines),
        att_text[:1800],
    ]
    corpus = "\n".join(p for p in parts if p.strip())

    explicit_skills = _extract_skills(corpus)
    inferred_skills: list[str] = []
    if len(explicit_skills) < 4:
        low = corpus.lower()
        for triggers, defaults in TRACK_CORE_SKILLS:
            if any(t in low for t in triggers):
                for s in defaults:
                    if s not in explicit_skills and s not in inferred_skills:
                        inferred_skills.append(s)
                break

    target_skills = explicit_skills + inferred_skills[: max(0, 6 - len(explicit_skills))]
    return corpus, facts, target_skills


def _check_requirements(
    resume_text: str,
    facts: list[dict[str, Any]],
    job_corpus: str,
) -> list[dict[str, str]]:
    """Ground-truth check of degree/english/major/grad year; missing job info stays 'verify'."""
    checks: list[dict[str, str]] = []
    r_low = resume_text.lower()
    fact_map: dict[str, str] = {}
    for f in facts:
        if isinstance(f, dict) and f.get("field") and f.get("value"):
            k = str(f["field"]).strip()
            fact_map[k] = f"{fact_map.get(k, '')} {f['value']}".strip()

    # 1. Degree
    deg_req = fact_map.get("学历") or fact_map.get("学历要求") or ""
    if not deg_req:
        m = re.search(r"(博士|硕士及以上|硕士研究生|硕士|本科及以上|本科)", job_corpus)
        deg_req = m.group(1) if m else ""
    has_phd = "博士" in resume_text
    has_master = any(k in resume_text for k in ("硕士", "研究生", "研二", "研三"))
    has_bachelor = "本科" in resume_text or "学士" in resume_text
    if not deg_req:
        checks.append({"item": "学历要求", "status": "verify", "detail": "岗位公告未明确标注学历门槛，请核对原公告。"})
    elif "博士" in deg_req and not has_phd:
        checks.append({"item": "学历要求", "status": "attention", "detail": f"岗位提及「{deg_req}」，当前简历未体现博士学历。"})
    elif "硕士" in deg_req and not (has_master or has_phd):
        checks.append({"item": "学历要求", "status": "attention", "detail": f"岗位要求「{deg_req}」，建议确认简历中已清晰标注硕士学历。"})
    else:
        cand_deg = "博士" if has_phd else ("硕士" if has_master else ("本科" if has_bachelor else "未写明"))
        status = "matched" if cand_deg != "未写明" else "verify"
        checks.append({"item": "学历要求", "status": status, "detail": f"岗位要求「{deg_req}」，简历学历标注：{cand_deg}。"})

    # 2. English
    eng_req = fact_map.get("英语") or fact_map.get("外语要求") or ""
    if not eng_req:
        m = re.search(r"(CET-?6|英语六级|六级\s*\d+|CET-?4|英语四级|雅思|托福)", job_corpus, re.IGNORECASE)
        eng_req = m.group(1) if m else ""
    has_cet6 = bool(re.search(r"(cet-?6|英语六级|六级|雅思|托福|ielts|toefl)", r_low))
    if not eng_req:
        checks.append({"item": "外语/证书", "status": "verify", "detail": "公告摘要未明确外语要求（银行/电网/央企通常看重 CET-6，建议在简历标明）。"})
    elif any(k in eng_req.lower() for k in ("6", "六级")) and not has_cet6:
        checks.append({"item": "外语/证书", "status": "verify", "detail": f"岗位提及「{eng_req}」，当前简历未检索到六级/语言成绩，如已通过请补充。"})
    else:
        checks.append({"item": "外语/证书", "status": "matched", "detail": f"岗位要求「{eng_req}」，简历已包含外语能力说明。"})

    # 3. Graduation / Campus year
    grad_req = fact_map.get("招聘对象") or fact_map.get("届别") or ""
    if not grad_req:
        m = re.search(r"(202[5-9]\s*届|应届毕业生|应届高校毕业生)", job_corpus)
        grad_req = m.group(1) if m else ""
    has_grad_year = bool(re.search(r"202[5-9]", resume_text))
    if not grad_req:
        checks.append({"item": "届别与应届身份", "status": "verify", "detail": "请在原公告核实是否限应届生及毕业时间窗口。"})
    elif has_grad_year:
        checks.append({"item": "届别与应届身份", "status": "matched", "detail": f"岗位面向「{grad_req}」，简历已体现毕业时间信息（请核对具体月份）。"})
    else:
        checks.append({"item": "届别与应届身份", "status": "verify", "detail": f"岗位面向「{grad_req}」，建议在教育背景补全毕业年份（如 2027.06）。"})

    return checks


def _build_safe_prompt_preview(
    job: dict[str, Any],
    resume_info: dict[str, Any],
    matched: list[str],
    missing: list[str],
    weak_bullets: list[str],
) -> str:
    """Create a PII-sanitized editable preview before any paid LLM call."""
    text = resume_info["full_text"]
    name = resume_info.get("candidate_name") or ""
    if name and len(name) >= 2:
        text = text.replace(name, "[候选人]")
    safe_resume = sanitize_text(text, max_len=1400)
    lines = [
        f"【目标岗位】{job.get('title', '')}（{job.get('company') or job.get('source', '')} · {job.get('category', '')} · {job.get('location') or '地区待定'}）",
        f"【已命中技能】{', '.join(matched) if matched else '待补充'}",
        f"【岗位关注但简历未充分体现】{', '.join(missing) if missing else '无明显缺口'}",
    ]
    if weak_bullets:
        lines.append("【待补强量化成果的原句】")
        for idx, b in enumerate(weak_bullets[:3], 1):
            lines.append(f"{idx}. {sanitize_text(b, 140)}")
    lines.append("\n【脱敏后的当前简历正文】")
    lines.append(safe_resume)
    return "\n".join(lines)


def diagnose_resume_for_job(
    elements: list[dict[str, Any]],
    job: dict[str, Any],
    *,
    analysis: dict[str, Any] | None = None,
    engine: EmbeddingEngine | None = None,
) -> dict[str, Any]:
    """Run deterministic zero-LLM ATS, semantic, STAR impact, and layout audit."""
    resume_info = extract_resume_canvas_text(elements)
    resume_text = resume_info["full_text"]
    job_corpus, facts, target_skills = _build_job_corpus(job, analysis)

    resume_skills = _extract_skills(resume_text)
    resume_skill_set = set(resume_skills)
    matched_keywords = [s for s in target_skills if s in resume_skill_set]
    missing_keywords = [s for s in target_skills if s not in resume_skill_set]

    # 1. Keyword coverage score (0-100)
    if target_skills:
        keyword_score = int(round(100.0 * len(matched_keywords) / len(target_skills)))
    else:
        keyword_score = 70 if resume_skills else 40

    # 2. Semantic alignment via V1.6 EmbeddingEngine (0-100)
    active_engine = engine or EmbeddingEngine(provider="local")
    vecs = active_engine.encode([resume_text or "空白简历", job_corpus or "岗位"])
    meta = active_engine.status
    raw_cos = cosine_similarity(vecs[0], vecs[1]) if len(vecs) == 2 else 0.0
    # Calibrate cosine into intuitive 0-100 band (offline 128-dim cosine typically lives in 0.15~0.75)
    semantic_score = int(round(max(0.0, min(100.0, (raw_cos / 0.65) * 100.0))))

    # 3. STAR & Quantitative Impact check (0-100)
    action_lines = [
        ln for ln in resume_info["body_lines"]
        if len(ln) >= 18 and (_ACTION_VERB_RE.search(ln) or "：" in ln or ":" in ln)
    ]
    quant_lines = [ln for ln in action_lines if _QUANT_RE.search(ln)]
    weak_bullets = [ln for ln in action_lines if not _QUANT_RE.search(ln)][:4]
    if action_lines:
        quant_ratio = len(quant_lines) / len(action_lines)
        impact_score = int(round(min(100.0, 35.0 + quant_ratio * 65.0)))
    elif resume_info["char_count"] >= 120:
        impact_score = 55
    else:
        impact_score = 20

    # 4. Layout & ATS readability score (0-100)
    comp = resume_info["completeness"]
    layout_score = 100
    layout_issues: list[str] = []
    if resume_info["overflow_count"] > 0:
        layout_score -= min(30, resume_info["overflow_count"] * 12)
        layout_issues.append(f"有 {resume_info['overflow_count']} 个画布元素超出单页 A4 底边，导出 PDF 时可能被裁切。")
    if resume_info["char_count"] < 180:
        layout_score -= 25
        layout_issues.append(f"当前简历有效字数偏少（约 {resume_info['char_count']} 字），建议补充项目职责与成果数据。")
    elif resume_info["char_count"] > 1550:
        layout_score -= 10
        layout_issues.append(f"单页字数较密集（约 {resume_info['char_count']} 字），建议精简次要描述以保留呼吸感。")
    if not comp["contact"]:
        layout_score -= 15
        layout_issues.append("未检测到手机号或邮箱，HR 无法直接联系。")
    if not comp["education"]:
        layout_score -= 12
        layout_issues.append("未检测到教育背景/学历关键词，央国企网申初筛易扣分。")
    if not comp["experience"]:
        layout_score -= 15
        layout_issues.append("未检测到项目或实习经历分节。")
    if resume_info["bold_spans"] == 0 and resume_info["char_count"] > 150:
        layout_score -= 5
        layout_issues.append("未使用局部加粗（选中文字按 ⌘B），建议加粗核心技术栈与量化指标提升扫读效率。")
    layout_score = max(15, min(100, layout_score))

    # Weighted overall ATS score
    overall = int(
        round(
            0.35 * keyword_score
            + 0.25 * semantic_score
            + 0.25 * impact_score
            + 0.15 * layout_score
        )
    )
    overall = max(0, min(100, overall))

    suggestions: list[str] = []
    if missing_keywords:
        top_miss = "、".join(missing_keywords[:4])
        suggestions.append(
            f"目标岗位关注「{top_miss}」，如果你在课题/实习中确实使用过，请在项目经历首句补充具体实践与结果（切勿虚构未掌握技能）。"
        )
    if weak_bullets:
        suggestions.append(
            f"检测到 {len(weak_bullets)} 条经历描述缺少量化指标，建议按「动作 + 技术手段 + 可衡量结果（耗时/准确率/并发/规模）」改写。"
        )
    if layout_issues:
        suggestions.append(layout_issues[0])
    if not suggestions:
        suggestions.append("当前简历与目标岗位的关键技能、量化表达和单页结构契合度较高，可直接导出矢量 PDF 投递。")

    req_checks = _check_requirements(resume_text, facts, job_corpus)
    prompt_preview = _build_safe_prompt_preview(
        job, resume_info, matched_keywords, missing_keywords, weak_bullets
    )

    return {
        "job": {
            "id": job.get("id"),
            "title": job.get("title", ""),
            "company": job.get("company", ""),
            "category": job.get("category", ""),
            "location": job.get("location", ""),
            "deadline": job.get("deadline", ""),
        },
        "overall_score": overall,
        "dimensions": {
            "keyword": keyword_score,
            "semantic": semantic_score,
            "impact": impact_score,
            "layout": layout_score,
        },
        "semantic_meta": {
            "cosine": round(float(raw_cos), 4) if math.isfinite(raw_cos) else 0.0,
            "model_id": meta.model_id,
            "active_backend": meta.active_backend,
        },
        "matched_keywords": matched_keywords,
        "missing_keywords": missing_keywords,
        "resume_skills": resume_skills,
        "quant_stats": {
            "total_bullets": len(action_lines),
            "quantified_bullets": len(quant_lines),
            "weak_bullets": weak_bullets,
        },
        "layout": {
            "char_count": resume_info["char_count"],
            "overflow_count": resume_info["overflow_count"],
            "bold_spans": resume_info["bold_spans"],
            "completeness": comp,
            "issues": layout_issues,
        },
        "requirement_checks": req_checks,
        "suggestions": suggestions,
        "ai_prompt_preview": prompt_preview,
    }
