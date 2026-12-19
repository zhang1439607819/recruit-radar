"""V1.6 Multi-Channel Retrieval, RRF Fusion, and Explainable Reranker.

Implements an industrial two-stage search & recommendation pipeline:
1. Multi-channel Recall (4 independent recall routes):
   - ``semantic``: Pluggable Chinese embedding (BGE / OpenAI API / 128-dim offline hybrid)
     with SQLite incremental vector caching + direction rules.
   - ``skill``: Word-boundary exact skill matching & coverage ratio.
   - ``city``: City/province hierarchy matching with soft national fallback.
   - ``quality``: Announcement completeness score (from ``quality.py``) + deadline clarity.
2. Reciprocal Rank Fusion (RRF): Combines per-channel rankings without cross-scale distortion.
3. Explainable Reranking: Combines multi-channel recall signals, hard constraint isolation
   (degree / graduation cohort), missing-field checks ("待核实", never treated as mismatch),
   and self-excluded ±5 bounded behavioral feedback.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal, Sequence

from app.pipeline.embeddings import (
    CacheSyncStats,
    EmbeddingEngine,
    JobVectorCache,
    build_job_embedding_text,
    cosine_similarity,
    encode_hybrid_local,
    concept_matcher,
)
from app.pipeline.ltr import DEFAULT_PRIOR_WEIGHTS
from app.pipeline.normalizer import CITY_TO_PROVINCE
from app.pipeline.quality import assess

Strategy = Literal["multi_stage", "ltr", "semantic", "basic"]

RRF_K = 60
CHANNEL_WEIGHTS = {
    "semantic": 1.8,
    "skill": 1.2,
    "city": 1.0,
    "quality": 0.6,
}

ROLE_GROUPS: list[tuple[str, ...]] = [
    ("软件开发", "后端", "服务端", "后台开发", "软件工程师", "程序员", "微服务"),
    ("人工智能", "ai应用", "大模型", "算法", "机器学习", "深度学习", "自然语言处理", "rag", "llm"),
    ("前端", "网页开发", "web开发"),
    ("数据分析", "数据科学", "大数据", "数据工程", "数仓", "数据仓库"),
    ("信息安全", "网络安全", "安全工程"),
    ("金融科技", "信息科技", "科技岗", "成方金科", "成方金融科技", "沪联金融科技"),
    ("管理培训生", "管培生"),
    ("翻译", "译审", "口译", "笔译", "同声传译"),
    ("临床医生", "内科医师", "外科医师", "主治医师", "住院医师", "临床医学"),
    ("电力系统", "电网调度", "变电运行", "输配电", "继电保护", "电网规划"),
    ("法律事务", "法务", "合规管理", "合同审查"),
    ("反洗钱", "可疑交易", "客户尽职调查", "aml"),
]

# V1.5 27-concept baseline (preserved strictly for fair ablation comparison in eval)
V15_CONCEPTS: list[tuple[str, list[re.Pattern[str]]]] = [
    (
        line.split(" ")[0],
        [
            re.compile(
                rf"(?:^|[^a-z0-9]){re.escape(t)}(?![a-z0-9])"
                if t and t[0].isascii() and t[0].isalpha()
                else re.escape(t),
                re.IGNORECASE,
            )
            for t in dict.fromkeys(line.split(" "))
        ],
    )
    for line in [
        "后端开发 服务端 后端 后台开发 微服务 分布式系统 接口开发 springboot spring django fastapi golang java",
        "前端开发 前端 网页开发 页面开发 浏览器端 web开发 vue react javascript typescript",
        "移动开发 移动端 客户端开发 安卓 android ios flutter swift",
        "软件测试 测试开发 自动化测试 质量保障 质量保证 功能测试 性能测试 selenium",
        "基础设施运维 系统运维 云计算 容器平台 云原生 平台运维 生产运维 站点可靠性 kubernetes docker devops sre",
        "网络安全 信息安全 网络与信息安全 安全运营 网络防护 等级保护 数据安全",
        "人工智能 机器学习 深度学习 算法工程 神经网络 人工智能 pytorch tensorflow",
        "语言模型 大模型 语言模型 自然语言处理 智能问答 检索增强 知识库问答 智能体 ai应用 nlp llm rag",
        "数据分析 经营分析 商业分析 商业智能 用户分析 数据可视化 数据挖掘 报表分析 tableau powerbi",
        "数据工程 大数据 数据仓库 数仓 数据治理 数据开发 数据平台 数据集成 数据管道 etl spark hadoop flink",
        "数据库管理 数据库运维 数据库管理 数据库管理员 dba",
        "产品管理 产品经理 产品策划 产品设计 需求分析 需求管理 产品规划",
        "风险管理 风控 风险控制 风险管理 信用风险 风险计量 风险建模 授信审批 信贷审核",
        "反洗钱 反洗钱 可疑交易 大额交易监测 客户尽职调查 aml",
        "审计 内部审计 稽核 审计 内控检查",
        "会计核算 财务会计 财务核算 会计 总账 财务报表 账务处理 财务管理",
        "投资研究 投研 证券研究 行业研究 权益研究 投资分析",
        "银行业务 柜员 柜面服务 柜面业务 综合柜台 营业网点 大堂经理 银行柜台",
        "客户营销 客户经理 业务拓展 客户拓展 市场营销 销售代表 渠道销售",
        "管理培训 管培生 管理培训生 储备干部 轮岗培养",
        "人力资源 人事管理 人力资源 薪酬绩效 招聘专员 员工关系 组织发展 hrbp",
        "党建 党建 党务 党群工作 组织宣传",
        "法律合规 法务 法律事务 合规管理 法律审核 合同审查",
        "电力系统 电气工程 电网调度 变电运行 输配电 电力系统 继电保护",
        "机械设计 机械工程 机械设计 结构设计 机械制造 机电一体化",
        "电子硬件 嵌入式 单片机 硬件开发 电路设计 芯片设计 集成电路 fpga",
        "教学 教师 教学 教研 授课 讲师",
    ]
]

FEEDBACK_WEIGHTS = {"saved": 2.0, "applied": 3.0, "ignored": -2.0}
DEGREE_LEVELS = ["专科", "本科", "硕士", "博士"]


@dataclass
class PersonProfile:
    degree: str = ""
    major: str = ""
    graduation: str = ""
    roles: str = ""
    skills: str = ""
    cities: str = ""
    industries: list[str] = field(default_factory=list)
    channel: str = ""


def _split_terms(raw: str) -> list[str]:
    seen: list[str] = []
    for part in re.split(r"[,，、;；\n/]+", raw or ""):
        s = part.strip()
        if s and s not in seen:
            seen.append(s)
    return seen


def _lower_compact(s: str) -> str:
    return re.sub(r"\s+", "", (s or "").lower())


def _skill_in(term: str, text: str) -> bool:
    escaped = re.escape(term)
    return bool(re.search(rf"(?:^|[^a-z0-9]){escaped}(?![a-z0-9])", text, re.IGNORECASE))


def _degree_rank(value: str) -> int:
    norm = (value or "").replace("大专", "专科")
    for idx, label in enumerate(DEGREE_LEVELS):
        if label in norm:
            return idx
    return -1


def _lexical_tokens(text: str) -> list[str]:
    low = _lower_compact(text)
    words = re.findall(r"[a-z0-9+#.]+|[\u4e00-\u9fff]+", low)
    tokens: set[str] = set()
    for w in words:
        if w[0].isascii():
            tokens.add(w)
        else:
            for i in range(len(w) - 1):
                tokens.add(w[i : i + 2])
    for idx, grp in enumerate(ROLE_GROUPS[:7]):
        if any(k in low for k in grp):
            tokens.add(f"@{idx}")
    # Stable summation order prevents process-dependent ties in channel ranking.
    return sorted(tokens)


def _tfidf_similarities(query: str, docs: Sequence[str]) -> list[float]:
    vectors = [_lexical_tokens(d) for d in docs]
    df: dict[str, int] = {}
    for v in vectors:
        for t in v:
            df[t] = df.get(t, 0) + 1
    query_tokens = _lexical_tokens(query)
    q = set(query_tokens)
    n_docs = len(docs)

    def weight(t: str) -> float:
        mult = 2.0 if t.startswith("@") else 1.0
        idf = 1.0 + math.log((1.0 + n_docs) / (1.0 + df.get(t, 0)))
        return (mult * idf) ** 2

    weights = {t: weight(t) for t in df.keys() | q}
    q_norm = math.sqrt(sum(weights[t] for t in query_tokens))
    out: list[float] = []
    for v in vectors:
        d_norm = math.sqrt(sum(weights[t] for t in v))
        dot = sum(weights[t] for t in v if t in q)
        denom = q_norm * d_norm
        out.append(dot / denom if denom > 1e-12 else 0.0)
    return out


def _embed_v15(text: str) -> list[float]:
    cleaned = re.sub(r"spring\s+boot", "springboot", text or "", flags=re.IGNORECASE)
    vec = [math.sqrt(sum(1 for p in pats if p.search(cleaned))) for _, pats in V15_CONCEPTS]
    norm = math.sqrt(sum(x * x for x in vec))
    return [x / norm for x in vec] if norm > 1e-12 else vec


def _city_match(job_location: str, preferred_cities: list[str]) -> tuple[float, str]:
    """Return (score 0..1, matched_label) supporting province/city hierarchy."""
    if not preferred_cities:
        return 0.0, ""
    loc = (job_location or "").strip()
    if not loc:
        return 0.0, ""
    for c in preferred_cities:
        clean = c.rstrip("市省")
        if clean and clean in loc:
            return 1.0, c
        parent = CITY_TO_PROVINCE.get(clean)
        if parent and parent in loc:
            return 0.8, f"{c}({parent})"
    # Also check if preferred city is a province and job_location is a sub-city in that province
    for c in preferred_cities:
        clean = c.rstrip("市省")
        for sub_city, prov in CITY_TO_PROVINCE.items():
            if prov == clean and sub_city in loc:
                return 0.85, f"{clean}({sub_city})"
    if "全国" in loc or "多地" in loc:
        return 0.35, "全国"
    return 0.0, ""


def _estimate_quality_score(candidate: dict[str, Any]) -> int:
    """Compute local completeness score (0-100) using quality.assess or lightweight fields."""
    if isinstance(candidate.get("quality_score"), (int, float)):
        return int(candidate["quality_score"])
    row_like = {
        "source": candidate.get("source") or "other",
        "title": candidate.get("title") or "",
        "company": candidate.get("company") or "",
        "location": candidate.get("location") or "",
        "url": candidate.get("url") or "",
        "deadline": candidate.get("deadline") or "",
        "raw_json": "{}",
    }
    req = candidate.get("requirements") or {}
    text_lines = []
    for k, vals in req.items():
        if vals:
            text_lines.append(f"{k}：{'、'.join(str(v) for v in vals)}")
    assessed = assess(row_like, "\n".join(text_lines))
    return int(assessed["score"])


def _assign_ranks(scores: list[tuple[int, float]], min_threshold: float) -> dict[int, int]:
    """Return 1-based rank map for items exceeding min_threshold."""
    eligible = [(idx, sc) for idx, sc in scores if sc >= min_threshold]
    eligible.sort(key=lambda pair: (-pair[1], pair[0]))
    return {idx: rank_pos for rank_pos, (idx, _) in enumerate(eligible, start=1)}


def rank_candidates(
    items: list[dict[str, Any]],
    profile: PersonProfile,
    *,
    strategy: Strategy = "multi_stage",
    feedback: list[dict[str, Any]] | None = None,
    personalize: bool = True,
    vector_cache: JobVectorCache | None = None,
    engine: EmbeddingEngine | None = None,
    ltr_weights: dict[str, float] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run V1.6 multi-channel retrieval + RRF + reranking (or V1.4/V1.5 baselines).

    Returns ``(ranked_items, meta)`` without mutating the input list.
    """
    t0 = time.perf_counter()
    if not items:
        return [], {
            "strategy": strategy,
            "embedding_model": engine.status.model_id if engine else "hybrid-local-v1.6",
            "active_backend": engine.status.active_backend if engine else "hybrid-local",
            "fallback_reason": engine.status.fallback_reason if engine else "",
            "cache_hits": 0,
            "cache_misses": 0,
            "elapsed_ms": 0,
            "channel_counts": {"semantic": 0, "skill": 0, "city": 0, "quality": 0},
        }

    roles = _split_terms(profile.roles)
    cities = _split_terms(profile.cities)
    skills = _split_terms(profile.skills)

    # Canonical doc texts for lexical & embedding retrieval
    docs_short = [
        " ".join(
            [
                str(j.get("title") or ""),
                *list((j.get("requirements") or {}).get("岗位职责", [])),
                *list((j.get("requirements") or {}).get("技能", [])),
            ]
        )
        for j in items
    ]
    docs_embed = {
        int(j.get("id", idx)): build_job_embedding_text(
            title=str(j.get("title") or ""),
            company=str(j.get("company") or ""),
            category=str(j.get("category") or ""),
            location=str(j.get("location") or ""),
            tags=list(j.get("tags") or []),
            requirements=j.get("requirements") or {},
        )
        for idx, j in enumerate(items)
    }

    query_text = " ".join(x for x in (profile.roles, profile.skills, profile.major) if x).strip()
    match_concept = concept_matcher(query_text)
    lexical_sims = _tfidf_similarities(query_text, docs_short)

    # Prepare vectors depending on strategy
    cache_stats: CacheSyncStats | None = None
    job_vectors: dict[int, list[float]] = {}
    query_vec: list[float] = []
    history_vectors: dict[int, list[float]] = {}
    history_list = feedback or []

    use_dense = strategy in ("multi_stage", "ltr")
    if use_dense:
        if vector_cache is not None and engine is not None:
            # Include history job texts in incremental cache if they exist
            all_texts = dict(docs_embed)
            for h in history_list:
                hid = int(h["id"])
                if hid not in all_texts:
                    all_texts[hid] = str(h.get("title") or "")
            job_vectors, cache_stats = vector_cache.get_or_compute(all_texts)
            q_role = engine.encode([profile.roles or query_text])[0] if (profile.roles or query_text) else []
            q_skill = engine.encode([profile.skills])[0] if profile.skills else []
            if q_role and q_skill and len(q_role) == len(q_skill):
                combined = [r + 0.45 * s for r, s in zip(q_role, q_skill)]
                norm = math.sqrt(sum(x * x for x in combined)) or 1.0
                query_vec = [x / norm for x in combined]
            else:
                query_vec = q_role or q_skill
        else:
            for jid, txt in docs_embed.items():
                job_vectors[jid] = encode_hybrid_local(txt)
            for h in history_list:
                hid = int(h["id"])
                if hid not in job_vectors:
                    job_vectors[hid] = encode_hybrid_local(str(h.get("title") or ""))
            q_role = encode_hybrid_local(profile.roles or query_text)
            q_skill = encode_hybrid_local(profile.skills) if profile.skills else []
            if q_skill:
                combined = [r + 0.45 * s for r, s in zip(q_role, q_skill)]
                norm = math.sqrt(sum(x * x for x in combined)) or 1.0
                query_vec = [x / norm for x in combined]
            else:
                query_vec = q_role
        history_vectors = job_vectors
    elif strategy == "semantic":
        q_p = _embed_v15(profile.roles)
        q_s = _embed_v15(profile.skills)
        has_p = any(q_p)
        merged = [max(a, b * (0.45 if has_p else 1.0)) for a, b in zip(q_p, q_s)]
        norm = math.sqrt(sum(x * x for x in merged)) or 1.0
        query_vec = [x / norm for x in merged]
        for idx, j in enumerate(items):
            job_vectors[int(j.get("id", idx))] = _embed_v15(docs_short[idx])
        for h in history_list:
            history_vectors[int(h["id"])] = _embed_v15(str(h.get("title") or ""))

    # Precompute self-excluded behavior feedback totals
    fb_dim = len(query_vec) if query_vec else 0
    fb_totals = [0.0] * fb_dim
    fb_own: dict[int, list[float]] = {}
    if personalize and strategy in ("multi_stage", "ltr", "semantic") and fb_dim > 0:
        for h in history_list:
            hid = int(h["id"])
            weight = FEEDBACK_WEIGHTS.get(str(h.get("user_status") or ""), 0.0)
            vec = history_vectors.get(hid)
            if weight and vec and len(vec) == fb_dim:
                scaled = [x * weight for x in vec]
                fb_own[hid] = scaled
                for d_i, val in enumerate(scaled):
                    fb_totals[d_i] += val

    # Stage 1: Evaluate all 4 recall channels across candidate pool
    sem_scores_raw: list[tuple[int, float]] = []
    skill_scores_raw: list[tuple[int, float]] = []
    city_scores_raw: list[tuple[int, float]] = []
    qual_scores_raw: list[tuple[int, float]] = []

    per_item_signals: list[dict[str, Any]] = []
    for idx, j in enumerate(items):
        jid = int(j.get("id", idx))
        title_low = _lower_compact(str(j.get("title") or ""))
        req = j.get("requirements") or {}
        doc_text = docs_short[idx]

        # Direction exact / group match
        exact_role = next(
            (
                r
                for r in roles
                if _lower_compact(r) in title_low
                or (len(title_low) >= 4 and title_low in _lower_compact(r))
            ),
            None,
        )
        related_group_hit = ""
        if not exact_role and profile.roles:
            p_roles_low = _lower_compact(profile.roles)
            for grp in ROLE_GROUPS:
                if any(k in p_roles_low for k in grp):
                    matched_k = next((k for k in grp if k in title_low), "")
                    if matched_k:
                        related_group_hit = matched_k
                        break

        # Semantic cosine similarity
        sem_sim = 0.0
        sem_label = ""
        if use_dense and query_vec:
            vec = job_vectors.get(jid, [])
            sem_sim = max(0.0, cosine_similarity(query_vec, vec))
            sem_label = match_concept(docs_embed[jid]) or (
                "向量语义匹配" if sem_sim >= 0.24 else ""
            )
        elif strategy == "semantic" and query_vec:
            vec = job_vectors.get(jid, [])
            best_part = 0.0
            for c_i, (x, qx) in enumerate(zip(vec, query_vec)):
                part = x * qx
                sem_sim += part
                if part > best_part:
                    best_part = part
                    sem_label = V15_CONCEPTS[c_i][0]

        # Channel 1 composite semantic/direction recall score
        ch_sem = max(
            1.0 if exact_role else (0.72 if related_group_hit else 0.0),
            sem_sim,
            lexical_sims[idx] * 1.4,
        )
        sem_scores_raw.append((idx, ch_sem))

        # Channel 2 skill recall
        matched_skills = [sk for sk in skills if _skill_in(sk, doc_text)]
        req_skills = _split_terms("、".join(req.get("技能", [])))
        gaps = [rs for rs in req_skills if not any(_skill_in(sk, rs) for sk in skills)]
        if matched_skills:
            denom = max(len(req_skills), min(len(skills), 3), 1)
            ch_skill = min(1.0, len(matched_skills) / denom)
        else:
            ch_skill = 0.0
        skill_scores_raw.append((idx, ch_skill))

        # Channel 3 city recall
        ch_city, matched_city = _city_match(str(j.get("location") or ""), cities)
        city_scores_raw.append((idx, ch_city))

        # Channel 4 announcement quality & deadline clarity recall
        q_score = _estimate_quality_score(j)
        deadline_bonus = 0.12 if j.get("deadline") else 0.0
        ch_qual = min(1.0, q_score / 100.0 + deadline_bonus)
        qual_scores_raw.append((idx, ch_qual))

        per_item_signals.append(
            {
                "exact_role": exact_role,
                "related_group_hit": related_group_hit,
                "sem_sim": sem_sim,
                "sem_label": sem_label,
                "ch_sem": ch_sem,
                "matched_skills": matched_skills,
                "gaps": gaps,
                "ch_skill": ch_skill,
                "ch_city": ch_city,
                "matched_city": matched_city,
                "q_score": q_score,
                "ch_qual": ch_qual,
            }
        )

    # Stage 2: Per-channel rankings & Weighted RRF fusion
    sem_ranks = _assign_ranks(sem_scores_raw, min_threshold=0.24)
    skill_ranks = _assign_ranks(skill_scores_raw, min_threshold=0.15)
    city_ranks = _assign_ranks(city_scores_raw, min_threshold=0.30)
    qual_ranks = _assign_ranks(qual_scores_raw, min_threshold=0.55)

    max_possible_rrf = sum(w / (RRF_K + 1) for w in CHANNEL_WEIGHTS.values())

    # Stage 3: Explainable Reranking
    ranked: list[dict[str, Any]] = []
    for idx, j in enumerate(items):
        jid = int(j.get("id", idx))
        sig = per_item_signals[idx]
        req = j.get("requirements") or {}
        tags = list(j.get("tags") or [])
        warnings = list(j.get("warnings") or [])

        reasons: list[str] = []
        checks: list[str] = list(warnings)
        blocked: list[str] = []
        score = 0

        def add(points: int, label: str) -> None:
            nonlocal score
            if points > 0:
                score += points
                reasons.append(f"{label} +{points}")

        # 1. Direction / Role (max 25)
        if sig["exact_role"]:
            add(25, "岗位方向相符")
        elif sig["related_group_hit"]:
            add(14, f"相关方向：{sig['related_group_hit']}")

        # 2. Semantic vs Lexical similarity (max 18 in multi_stage/ltr, max 15 in V1.4/V1.5)
        lexical_pts = min(15, round(lexical_sims[idx] * 45))
        sem_pts = 0
        if use_dense and sig["sem_sim"] >= 0.24:
            sem_pts = min(18, round(20 * sig["sem_sim"]))
        elif strategy == "semantic" and sig["sem_sim"] >= 0.32:
            sem_pts = min(15, round(15 * sig["sem_sim"]))

        if sem_pts > lexical_pts and sig["sem_label"]:
            add(sem_pts, f"语义召回：{sig['sem_label']}")
        elif lexical_pts > 0:
            add(lexical_pts, "文本相似")

        # 3. Skills (max 15)
        if sig["matched_skills"]:
            add(
                min(15, len(sig["matched_skills"]) * 5),
                "技能包含 " + "、".join(sig["matched_skills"][:3]),
            )

        # 4. City (max 15)
        if sig["ch_city"] >= 0.8:
            add(15, f"地点包含 {sig['matched_city']}")
        elif sig["ch_city"] >= 0.35:
            add(5, "全国/多地可选")
            checks.append("具体工作城市待确认")
        elif cities:
            loc = str(j.get("location") or "")
            checks.append(
                "工作地点与意向不同" if (loc and loc != "全国") else "具体工作城市待确认"
            )

        # 5. Preferred industry / category (max 5)
        if profile.industries and j.get("category") in profile.industries:
            add(5, f"意向类别 {j.get('category')}")

        # 6. Degree constraint (strictly distinguish hard conflict vs missing)
        deg_reqs = req.get("学历") or [
            t for t in tags if re.match(r"^(本科|硕士|博士|大专|专科)(研究生)?(及以上)?$", t)
        ]
        user_deg = _degree_rank(profile.degree)
        min_deg = _degree_rank(deg_reqs[0]) if deg_reqs else -1
        if (
            user_deg >= 0
            and min_deg >= 0
            and len(deg_reqs) == 1
            and re.match(r"^(本科|硕士|博士|大专|专科)(研究生)?(学历)?(及以上)?$", deg_reqs[0])
        ):
            if user_deg < min_deg:
                blocked.append(f"学历要求 {deg_reqs[0]}")
            elif user_deg == min_deg or "以上" in deg_reqs[0]:
                add(5, f"学历符合 {deg_reqs[0]}")
            else:
                checks.append(f"核对学历限制 {deg_reqs[0]}")
        else:
            checks.append("学历条件待核实")

        # 7. Major match (max 10)
        major_str = "、".join(req.get("专业", []))
        if profile.major and major_str and not warnings:
            if profile.major in major_str:
                add(10, "专业明确列出")
            elif re.match(r"^(不限专业|专业不限|不限)$", major_str):
                add(4, "专业不限")
            elif re.search(r"计算机|软件工程|人工智能", profile.major) and re.search(
                r"计算机|软件工程|人工智能", major_str
            ):
                add(5, "专业方向相关")
                checks.append("核对专业代码")
            else:
                checks.append("核对专业限制：" + major_str[:70])
        else:
            checks.append("专业条件待核实")

        # 8. Graduation cohort (max 5; hard conflict if explicitly single other year)
        year_text = "、".join(req.get("毕业届别", [])) or str(j.get("title") or "")
        years = re.findall(r"(20\d{2})\s*届", year_text)
        if profile.graduation and profile.graduation in years:
            add(5, "毕业届别相符")
        elif profile.graduation and re.match(r"^仅限20\d{2}届(应届毕业生)?$", year_text):
            blocked.append(f"届别限制 {year_text}")
        elif profile.graduation and profile.channel == "校园招聘":
            checks.append("公告届别不同，请核对" if years else "毕业届别待确认")

        # 9. Channel / recruitment type (max 5)
        hiring_text = " ".join([str(j.get("title") or ""), *tags, *req.get("招聘类型", [])])
        channel_regex = {
            "校园招聘": r"校招|校园招聘|应届",
            "社会招聘": r"社招|社会招聘",
            "实习": r"实习",
        }
        if profile.channel in channel_regex and re.search(channel_regex[profile.channel], hiring_text):
            add(5, "招聘类型相符")
        elif profile.channel in channel_regex and re.search(
            r"校招|校园招聘|社招|社会招聘|实习", hiring_text
        ):
            checks.append("核对招聘类型")

        for extra_k in ("政治面貌", "经验"):
            if req.get(extra_k):
                checks.append(f"{extra_k}：{'、'.join(req[extra_k])[:80]}")

        if not j.get("deadline"):
            checks.append("报名截止时间待核实")

        # Stage 2 RRF & Quality channel contribution (V1.6 multi_stage only)
        r_sem = sem_ranks.get(idx)
        r_skill = skill_ranks.get(idx)
        r_city = city_ranks.get(idx)
        r_qual = qual_ranks.get(idx)

        rrf_raw = 0.0
        recall_hits: list[str] = []
        if r_sem is not None:
            rrf_raw += CHANNEL_WEIGHTS["semantic"] / (RRF_K + r_sem)
            recall_hits.append("semantic")
        if r_skill is not None:
            rrf_raw += CHANNEL_WEIGHTS["skill"] / (RRF_K + r_skill)
            recall_hits.append("skill")
        if r_city is not None:
            rrf_raw += CHANNEL_WEIGHTS["city"] / (RRF_K + r_city)
            recall_hits.append("city")
        if r_qual is not None:
            rrf_raw += CHANNEL_WEIGHTS["quality"] / (RRF_K + r_qual)
            recall_hits.append("quality")

        rrf_norm = round(rrf_raw / max_possible_rrf, 4) if max_possible_rrf else 0.0

        if use_dense:
            # Direction-gated RRF & quality bonus: prevent non-matching roles from jumping
            # ahead purely via city + quality + generic skill overlap.
            if sig["q_score"] >= 70:
                add(5, f"公告完整度高 ({sig['q_score']}分)")
            elif sig["q_score"] >= 50:
                add(2, f"公告较完整 ({sig['q_score']}分)")
            if r_sem is not None and len(recall_hits) >= 2:
                rrf_pts = min(6, max(2, round(rrf_norm * 7)))
                add(rrf_pts, f"多路召回共振 ({len(recall_hits)}路)")

        # Compute 8-dim normalized interpretable feature vector for V1.7 LTR
        f_dir = 1.0 if sig["exact_role"] else (0.56 if sig["related_group_hit"] else 0.0)
        f_sem = max(sig["sem_sim"], min(1.0, lexical_sims[idx] * 2.5))
        f_skill = sig["ch_skill"]
        f_city = sig["ch_city"]
        f_qual = min(1.0, sig["q_score"] / 100.0)
        f_rrf = rrf_norm if r_sem is not None else 0.0
        edu_pts_norm = 0.0
        if any(r.startswith("学历符合") for r in reasons):
            edu_pts_norm += 0.35
        if any(r.startswith("专业明确列出") for r in reasons):
            edu_pts_norm += 0.65
        elif any(r.startswith("专业方向相关") for r in reasons):
            edu_pts_norm += 0.35
        elif any(r.startswith("专业不限") for r in reasons):
            edu_pts_norm += 0.25
        ch_pts_norm = 0.0
        if any(r.startswith("毕业届别相符") for r in reasons):
            ch_pts_norm += 0.35
        if any(r.startswith("招聘类型相符") for r in reasons):
            ch_pts_norm += 0.35
        if any(r.startswith("意向类别") for r in reasons):
            ch_pts_norm += 0.30
        feature_vec = {
            "direction": round(f_dir, 4),
            "semantic": round(min(1.0, f_sem), 4),
            "skill": round(min(1.0, f_skill), 4),
            "city": round(min(1.0, f_city), 4),
            "quality": round(f_qual, 4),
            "rrf": round(f_rrf, 4),
            "edu_major": round(min(1.0, edu_pts_norm), 4),
            "channel": round(min(1.0, ch_pts_norm), 4),
        }

        if strategy == "ltr":
            w = ltr_weights or DEFAULT_PRIOR_WEIGHTS
            ltr_score = sum(float(w.get(k, DEFAULT_PRIOR_WEIGHTS[k])) * feature_vec[k] for k in feature_vec)
            score = round(ltr_score)
            if ltr_weights:
                reasons.insert(0, "LTR 权重校准")

        has_direction_evidence = bool(
            sig["exact_role"]
            or sig["related_group_hit"]
            or sig["matched_skills"]
            or sem_pts > 0
            or lexical_sims[idx] >= 0.055
        )
        if not has_direction_evidence:
            checks.append("缺少岗位方向依据")

        # Behavioral feedback adjustment (strictly self-excluded, bounded to ±5)
        fb_delta = 0
        if personalize and strategy in ("multi_stage", "ltr", "semantic") and fb_dim > 0 and history_list:
            vec = job_vectors.get(jid)
            if vec and len(vec) == fb_dim:
                own_vec = fb_own.get(jid)
                affinity = 0.0
                for d_i, x in enumerate(vec):
                    net = fb_totals[d_i] - (own_vec[d_i] if own_vec else 0.0)
                    affinity += x * net
                raw_adj = round(5.0 * math.tanh(affinity / 4.0))
                if raw_adj:
                    fb_delta = min(100 - score, max(-score, raw_adj))
                    if fb_delta:
                        score += fb_delta
                        sign = "+" if fb_delta > 0 else ""
                        reasons.insert(0, f"行为偏好 {sign}{fb_delta}")

        score = max(0, min(100, score))

        channels_info = {
            "semantic": {
                "hit": r_sem is not None,
                "rank": r_sem,
                "score": round(sig["sem_sim"], 3),
                "label": sig["sem_label"] or sig["exact_role"] or sig["related_group_hit"] or "",
            },
            "skill": {
                "hit": r_skill is not None,
                "rank": r_skill,
                "score": round(sig["ch_skill"], 3),
                "matched": sig["matched_skills"][:5],
            },
            "city": {
                "hit": r_city is not None,
                "rank": r_city,
                "score": round(sig["ch_city"], 3),
                "matched": sig["matched_city"],
            },
            "quality": {
                "hit": r_qual is not None,
                "rank": r_qual,
                "score": round(sig["ch_qual"], 3),
                "completeness": sig["q_score"],
            },
        }

        ranked.append(
            {
                **j,
                "match": {
                    "score": score,
                    "reasons": reasons,
                    "checks": checks,
                    "gaps": sig["gaps"],
                    "blocked": blocked,
                    "channels": channels_info,
                    "rrf_score": rrf_norm,
                    "quality_score": sig["q_score"],
                    "recall_hits": recall_hits,
                    "feedback_delta": fb_delta,
                    "features": feature_vec,
                },
            }
        )

    ranked.sort(
        key=lambda item: (
            -item["match"]["score"],
            -item["match"]["rrf_score"],
            len(item["match"]["checks"]),
            int(item.get("id", 0)),
        )
    )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    meta = {
        "strategy": strategy,
        "embedding_model": (
            cache_stats.model_id
            if cache_stats
            else (engine.status.model_id if engine else "hybrid-local-v1.6")
        ),
        "active_backend": (
            cache_stats.active_backend
            if cache_stats
            else (engine.status.active_backend if engine else "hybrid-local")
        ),
        "fallback_reason": (
            cache_stats.fallback_reason
            if cache_stats
            else (engine.status.fallback_reason if engine else "")
        ),
        "dims": cache_stats.dims if cache_stats else len(query_vec),
        "cache_hits": cache_stats.cache_hits if cache_stats else 0,
        "cache_misses": cache_stats.cache_misses if cache_stats else 0,
        "elapsed_ms": elapsed_ms,
        "channel_counts": {
            "semantic": len(sem_ranks),
            "skill": len(skill_ranks),
            "city": len(city_ranks),
            "quality": len(qual_ranks),
        },
    }
    return ranked, meta
