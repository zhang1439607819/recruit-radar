"""V1.8 Evidence-grounded local interview & resume preparation kit generator (zero LLM cost)."""

from __future__ import annotations

import re
from typing import Any

from app.pipeline.retrieval import PersonProfile


def _split_tokens(text: str) -> list[str]:
    return [t.strip() for t in re.split(r"[,，、；;\n/]+", text or "") if t.strip()]

_PII_PATTERNS = (
    (re.compile(r"\b1[3-9]\d{9}\b"), "[已遮盖手机号]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[已遮盖邮箱]"),
    (re.compile(r"\b\d{17}[\dXx]\b"), "[已遮盖证件号]"),
)


def sanitize_text(text: str, max_len: int = 800) -> str:
    """Strip common contact/ID PII before including user text in previews."""
    out = (text or "").strip()
    for pat, repl in _PII_PATTERNS:
        out = pat.sub(repl, out)
    return out[:max_len]


def _detect_track(job: dict[str, Any]) -> tuple[str, list[str]]:
    blob = " ".join(
        [
            job.get("title") or "",
            job.get("company") or "",
            job.get("category") or "",
            " ".join(job.get("tags") or []),
        ]
    )
    lower = blob.lower()

    if any(k in blob for k in ("电网", "电力", "南网", "国网")):
        return "电网计算机校招", ["国家电网/南网", "能源电力行业"]
    if any(k in blob for k in ("烟草", "中烟", "烟叶")):
        return "烟草系统技术/信息岗", ["烟草系统", "国企信息岗"]
    if any(k in blob for k in ("移动", "联通", "电信", "铁塔", "广电")):
        return "三大运营商研发/数智岗", ["通信运营商", "云网与数字化"]
    if job.get("category") == "银行" or any(
        k in blob for k in ("银行", "金融科技", "成方", "金科", "银联", "网联", "农信", "农商")
    ):
        return "银行与金融科技岗", ["银行/金科", "金融系统开发与风控"]
    if job.get("category") == "公务员" or any(k in blob for k in ("公务员", "选调生", "国考", "省考")):
        return "公务员 / 定向选调", ["公职招录", "行测+申论+结构化面试"]
    if job.get("category") == "教资" or any(k in blob for k in ("教资", "教师", "中学", "辅导员")):
        return "教师 / 教资与高校岗", ["教育系统", "试讲/说课+专业笔试"]
    if job.get("category") == "事业编" or any(k in blob for k in ("事业单位", "事业编", "研究院", "科研院所", "人才引进")):
        return "事业单位 / 科研院所", ["事业编/院所", "职测+综应/专业加试"]
    if any(k in lower for k in ("ai", "算法", "大模型", "机器学习", "深度学习", "nlp", "cv", "llm")):
        return "央国企 AI / 算法研发", ["算法与模型工程", "技术深挖+论文/项目复盘"]
    return "央国企软件 / 信息科技研发", ["央国企技术研发", "计算机基础+项目实战"]


_SYLLABUS_BY_TRACK: dict[str, list[dict[str, str]]] = {
    "电网计算机校招": [
        {"module": "专业课笔试（占比约 80%）", "items": "数据结构与算法、操作系统、计算机网络、数据库系统、计算机组成原理、信息安全基础"},
        {"module": "综合能力与企业文化（约 20%）", "items": "一般能力（言语/数理/逻辑/资料分析）+ 国家电网企业文化与能源互联网/新型电力系统热点"},
        {"module": "面试侧重", "items": "半结构化面试：研究生课题/工程项目落地、抗压与服从分配意愿、对电力数字化转型的理解"},
    ],
    "银行与金融科技岗": [
        {"module": "综合笔试（EPI + 英语）", "items": "行测（资料分析/判断推理/言语理解）、托业风格阅读理解、银行时事与金融常识"},
        {"module": "科技专业加试", "items": "Java/Python/C++ 编程题、MySQL 索引与事务隔离、Redis/消息队列、分布式一致性与高可用设计"},
        {"module": "群面 + 技术终面", "items": "无领导小组讨论（金融科技方案/风控场景）+ 围绕高并发、数据一致性与安全合规的项目深挖"},
    ],
    "三大运营商研发/数智岗": [
        {"module": "笔试内容", "items": "行测逻辑 + 计算机基础（Linux、网络协议、数据库、云计算/K8s）+ 2 道中等难度编程题"},
        {"module": "技术面试", "items": "微服务架构、高并发调优、大数据或 AI 大模型落地经验、线上故障排查思路"},
        {"module": "综合素质面", "items": "对运营商政企数字化/算力网络业务的理解、团队协作与跨部门推进案例"},
    ],
    "烟草系统技术/信息岗": [
        {"module": "笔试内容", "items": "行测（侧重言语与资料分析）+ 申论/写作 或 计算机专业基础（视各省中烟/烟草专卖局公告而定）"},
        {"module": "结构化面试", "items": "人际沟通、应急应变、组织协调题 + 结合个人技术背景谈基层信息化与智能制造"},
        {"module": "核查要点", "items": "重点核对本省烟草公告是否限应届、回避原则、专业代码与毕业证/学位证时间节点"},
    ],
    "公务员 / 定向选调": [
        {"module": "笔试核心", "items": "《行政职业能力测验》限时刷题提速 + 《申论》归纳概括/应用文/大作文（选调关注基层治理素材）"},
        {"module": "面试核心", "items": "结构化/结构化小组面试：综合分析、计划组织、应急应变与政务实务表达"},
        {"module": "政审与硬条件", "items": "核对党员/学生干部/校级荣誉要求、本科与研究生专业目录代码是否完全匹配"},
    ],
    "事业单位 / 科研院所": [
        {"module": "笔试核心", "items": "《职业能力倾向测验》+《综合应用能力》（A/C/D类）或院所自主命题计算机/科研专业课"},
        {"module": "面试核心", "items": "科研院所重点考察课题独立推进能力、论文/专利产出与答辩PPT；统考侧重结构化面试"},
        {"module": "核查要点", "items": "核对编制性质（事业编/聘用制）、专业目录代码与资格复审材料清单"},
    ],
    "教师 / 教资与高校岗": [
        {"module": "笔试/资格核心", "items": "教育知识与能力、学科专业知识；高校辅导员/教研岗重点复习思政实务与公文写作"},
        {"module": "试讲与面试", "items": "10–15 分钟无生试讲/说课 + 结构化答辩（板书设计、重难点拆解、师生沟通）"},
        {"module": "核查要点", "items": "核对对应学段教师资格证取得截止时间、普通话等级与专业限制"},
    ],
    "央国企 AI / 算法研发": [
        {"module": "专业基础", "items": "机器学习/深度学习基础、Transformer 架构、RAG/微调/推理加速、Python 与 PyTorch 工程实现"},
        {"module": "编码与评测", "items": "LeetCode 中等题（树/图/DP/双指针）+ 线上指标设计与离线评测体系（Recall/NDCG/消融实验）"},
        {"module": "项目深挖", "items": "重点准备 1–2 个端到端项目：业务痛点、基线对比、踩坑复盘与可量化性能收益"},
    ],
    "央国企软件 / 信息科技研发": [
        {"module": "专业基础", "items": "数据结构与算法、操作系统、计算机网络、MySQL/Redis、后端框架（FastAPI/Spring）与系统设计"},
        {"module": "综合测评", "items": "央国企常见北森/智鼎测评（言语/数理/逻辑/性格测试，保持作答一致性）"},
        {"module": "项目与业务面", "items": "用 STAR 法则准备核心研发项目、代码质量保障（测试/监控/容错）以及稳定发展动机"},
    ],
}


def _skill_question(skill: str) -> str:
    low = skill.lower()
    mapping = {
        "python": "结合你做过的 Python 项目，谈谈如何处理异步并发、类型校验和性能瓶颈排查？",
        "java": "Java 并发编程中线程池参数如何设计？JVM 发生频繁 Full GC 时你的排查步骤是什么？",
        "sql": "在百万级以上数据表中，你如何定位慢查询并设计复合索引与事务隔离策略？",
        "mysql": "MySQL 的 InnoDB 聚簇索引、MVCC 与幻读防护机制是如何协同工作的？",
        "redis": "缓存穿透、击穿与雪崩在你的项目里怎么防范？Redis 与数据库双写一致性如何取舍？",
        "fastapi": "在 FastAPI 异步服务里，遇到阻塞型 I/O 或并发写入共享资源时你是如何隔离和保护的？",
        "docker": "如何编写多阶段 Dockerfile 减小镜像体积，并保证容器内进程优雅退出与数据持久化？",
        "linux": "线上服务 CPU 飙高或端口占用时，你会用哪些 Linux 命令按步骤快速定位？",
        "llm": "做 RAG 或大模型应用时，如何降低幻觉、控制调用成本，并建立可复现的离线评测指标？",
        "rag": "你的多路召回与重排（如 RRF/向量检索）是如何评估效果的？遇到 OOV 词表外查询怎么办？",
        "pytorch": "训练或微调模型时遇到显存不足或过拟合，你通常采取哪些工程与算法手段？",
        "vue": "Vue 3 响应式更新与状态管理中，如何避免大数据列表渲染卡顿与竞态请求覆盖？",
        "typescript": "在复杂前后端联调项目中，TypeScript 类型约束如何帮助你减少线上运行时异常？",
        "c++": "C++ 智能指针、移动语义和内存对齐在实际工程中如何避免悬垂指针与内存泄漏？",
        "go": "Go 的 GMP 调度模型与 channel 并发模式适合哪些场景？如何防范 goroutine 泄漏？",
        "k8s": "Kubernetes 中 Deployment 滚动升级、探针（Liveness/Readiness）与资源限额如何配合保证可用性？",
        "kafka": "消息队列如何保证消息不丢失、不重复消费以及分区内的局部有序性？",
    }
    for k, q in mapping.items():
        if k in low:
            return q
    return f"请结合具体项目经历，说明你在「{skill}」上的实战深度、遇到过的典型问题及解决思路。"


def build_prep_kit(
    job: dict[str, Any],
    profile: PersonProfile,
    *,
    projects: str = "",
    experience: str = "",
) -> dict[str, Any]:
    """Generate a deterministic, evidence-grounded interview & resume prep kit."""
    track, track_tags = _detect_track(job)
    match = job.get("match") or {}
    reasons: list[str] = list(match.get("reasons") or [])
    gaps: list[str] = list(match.get("gaps") or [])
    checks: list[str] = list(match.get("checks") or [])
    facts: list[dict[str, Any]] = list(job.get("facts") or [])

    profile_skills = _split_tokens(profile.skills)
    job_text = " ".join(
        [
            job.get("title") or "",
            job.get("company") or "",
            " ".join(job.get("tags") or []),
            " ".join(f"{f.get('field', '')} {f.get('value', '')}" for f in facts),
        ]
    ).lower()

    matched_skills = [s for s in profile_skills if s.lower() in job_text][:8]
    focus_keywords = gaps[:8]

    # Resume alignment suggestions (strictly truthful, never invent experience)
    resume_bullets: list[str] = []
    if matched_skills:
        resume_bullets.append(
            f"将已掌握且命中岗位需求的技能「{'、'.join(matched_skills[:5])}」前置到简历技能栏与核心项目首行，并补充量化指标。"
        )
    else:
        resume_bullets.append(
            f"在简历顶部突出与「{job.get('title') or '该岗位'}」直接相关的课程、竞赛或工程项目（如架构设计、系统实现、数据处理）。"
        )

    if focus_keywords:
        resume_bullets.append(
            f"公告提到但当前画像未列出的技术词：{'、'.join(focus_keywords[:5])}。"
            "仅当你在课程或项目中真实使用过时再补充到简历，未接触过的不要编造，改为准备原理与迁移学习思路。"
        )

    clean_proj = sanitize_text(projects, 400)
    clean_exp = sanitize_text(experience, 400)
    if clean_proj:
        first_proj = clean_proj.splitlines()[0][:60]
        resume_bullets.append(
            f"围绕你的项目经历（如「{first_proj}」），按「业务背景→个人负责模块→核心难点→量化收益」四段式改写，贴合「{track}」评审视角。"
        )
    else:
        resume_bullets.append(
            "建议在「个人中心」补充 1–2 段核心项目经历，便于系统为你生成更贴合项目细节的深挖追问。"
        )

    if profile.degree or profile.major:
        edu_str = " · ".join(x for x in (profile.degree, profile.major, (profile.graduation + "届") if profile.graduation else "") if x)
        resume_bullets.append(
            f"学历与专业信息（{edu_str}）请在网申首屏与公告要求逐字对照，尤其注意专业大类名称/代码与毕业时间。"
        )

    # Evidence-backed interview questions
    questions: list[dict[str, str]] = []
    seen_q: set[str] = set()

    def add_q(q: str, focus: str, evidence: str) -> None:
        if q not in seen_q and len(questions) < 6:
            seen_q.add(q)
            questions.append({"question": q, "focus": focus, "evidence": evidence})

    # 1) Grounded on matched skills
    for sk in matched_skills[:2]:
        add_q(_skill_question(sk), f"核心技能深挖 · {sk}", f"你的画像与岗位均命中技能「{sk}」")

    # 2) Grounded on parsed JD duties/requirements
    for f in facts:
        fld = str(f.get("field") or "")
        val = str(f.get("value") or "").strip()
        if fld in ("岗位职责", "任职要求", "技能", "其他要求") and len(val) >= 6:
            snippet = val[:42] + ("…" if len(val) > 42 else "")
            add_q(
                f"公告明确提到「{snippet}」，如果入职后由你接手类似任务，你会如何拆解方案并保证落地质量？",
                f"JD 职责场景 · {fld}",
                f"源自公告解析：{fld}「{snippet}」",
            )
            if len(questions) >= 3:
                break

    # 3) Grounded on profile gaps (honest boundary prep)
    for gap in focus_keywords[:2]:
        add_q(
            f"岗位涉及「{gap}」，若面试官追问相关经验，你如何结合现有技术栈展示快速上手能力与底层原理理解？",
            f"差距补强 · {gap}",
            f"公告要求提及「{gap}」，当前画像暂未列出",
        )

    # 4) Track-specific motivation / scenario question
    company_name = job.get("company") or "该单位"
    add_q(
        f"你为什么选择「{company_name}」的「{job.get('title') or '该岗位'}」？结合你的研究生背景，未来 1–3 年能为团队带来什么价值？",
        f"求职动机 · {track}",
        f"匹配赛道：{track}",
    )

    # 5) Project/engineering reliability question
    add_q(
        "在你最熟悉的一个软件/AI 项目中，遇到过最棘手的一次线上故障或效果瓶颈是什么？你是如何定位并验证修复有效的？",
        "工程复盘与排障",
        "央国企/金融科技高频技术必问题",
    )

    # Verification checklist
    checklist: list[str] = []
    days_left = job.get("days_left")
    deadline = (job.get("deadline") or "").strip()
    if deadline:
        if days_left is not None and days_left < 0:
            checklist.append(f"⚠️ 截止日期显示为 {deadline}（可能已过期），请打开原公告确认是否延期或开启补录。")
        elif days_left is not None and days_left <= 7:
            checklist.append(f"🔥 临近截止：{deadline}（剩余 {days_left} 天），建议今天完成网申并预留系统拥堵缓冲时间。")
        else:
            checklist.append(f"⏰ 报名截止：{deadline}，建议至少提前 3 天提交网申，避免最后一天网站卡顿。")
    else:
        checklist.append("⏰ 报名截止时间待核实：建议先在详情页点击「一键智能分析」或打开原公告确认网申窗口。")

    for chk in checks[:5]:
        checklist.append(f"核对项：{chk}")

    if not facts:
        checklist.append("📄 当前尚未解析公告正文：建议先点击「一键智能分析」或读取附件岗位表，以获取更精准的考点与职责依据。")

    syllabus = _SYLLABUS_BY_TRACK.get(track, _SYLLABUS_BY_TRACK["央国企软件 / 信息科技研发"])

    # Build clean Markdown sheet
    md_lines = [
        f"# 备考方案：{job.get('title') or '未命名岗位'}",
        "",
        f"- **招聘单位**：{company_name}",
        f"- **类别 / 赛道**：{job.get('category') or '其他'} · {track}",
        f"- **工作地点**：{job.get('location') or '待定'}",
        f"- **截止日期**：{deadline or '待核实'}",
        f"- **当前匹配分**：{match.get('score', '—')}（依据：{'、'.join(reasons[:4]) or '暂无'}）",
        "",
        "## 一、简历重点对齐",
        *[f"- {b}" for b in resume_bullets],
        "",
        "## 二、笔面试考点大纲",
        *[f"- **{s['module']}**：{s['items']}" for s in syllabus],
        "",
        "## 三、高频模拟追问（附依据）",
        *[f"{idx}. **{q['question']}**\n   - 考察重点：{q['focus']}（{q['evidence']}）" for idx, q in enumerate(questions, 1)],
        "",
        "## 四、投递前核对清单",
        *[f"- [ ] {c}" for c in checklist],
    ]
    markdown = "\n".join(md_lines)

    # Privacy-safe editable prompt preview for optional AI refinement
    fact_lines = [
        f"- {f.get('field')}: {str(f.get('value') or '')[:120]}"
        for f in facts[:10]
    ]
    preview_parts = [
        "【候选人非隐私画像】",
        " · ".join(
            x
            for x in (
                profile.degree,
                profile.major,
                (profile.graduation + "届") if profile.graduation else "",
                f"意向：{profile.roles}" if profile.roles else "",
                f"技能：{profile.skills}" if profile.skills else "",
            )
            if x
        )[:700],
    ]
    if clean_proj:
        preview_parts.append("【核心项目摘要（请自行确认已去除敏感信息）】\n" + clean_proj[:500])
    if clean_exp:
        preview_parts.append("【实习/工作摘要】\n" + clean_exp[:400])
    preview_parts.append(
        "\n【目标岗位】\n"
        f"岗位：{job.get('title')}\n"
        f"单位：{company_name}\n"
        f"赛道：{track}｜地点：{job.get('location') or '待定'}｜截止：{deadline or '待核实'}\n"
        f"已命中技能：{'、'.join(matched_skills) or '暂未显式命中'}\n"
        f"画像未列技能：{'、'.join(focus_keywords) or '无'}\n"
        f"待核实项：{'；'.join(checks[:4]) or '无'}"
    )
    if fact_lines:
        preview_parts.append("【公告已核验事实】\n" + "\n".join(fact_lines))

    ai_preview = sanitize_text("\n".join(preview_parts), max_len=3600)

    return {
        "job_id": job.get("id"),
        "title": job.get("title") or "",
        "company": company_name,
        "track": track,
        "track_tags": track_tags,
        "score": match.get("score"),
        "facts_count": len(facts),
        "resume_alignment": {
            "matched_skills": matched_skills,
            "focus_keywords": focus_keywords,
            "bullets": resume_bullets,
        },
        "exam_syllabus": syllabus,
        "interview_questions": questions,
        "checklist": checklist,
        "markdown": markdown,
        "ai_preview": ai_preview,
    }
