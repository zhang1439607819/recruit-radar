"""V1.6 Pluggable Chinese Embedding Engine with Incremental SQLite Vector Cache.

Supports three providers via Settings:
- ``bge``: Optional local neural embedding (``fastembed`` or ``sentence-transformers``,
  e.g. ``BAAI/bge-small-zh-v1.5``). Automatically falls back to ``hybrid_local`` if not
  installed or unavailable offline.
- ``openai``: Opt-in OpenAI-compatible ``/embeddings`` endpoint (e.g. local Ollama or
  cloud provider). Never called unless ``EMBEDDING_PROVIDER=openai`` and credentials are set.
- ``local`` / fallback ``hybrid_local``: Zero-dependency deterministic 128-dim L2-normalized
  dense semantic encoder combining 40 fine-grained Chinese career concepts (including
  previously OOV domains such as translation & clinical medicine) with signed character
  n-gram feature hashing so arbitrary OOV job titles remain recallable offline.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import struct
import time
from dataclasses import dataclass
from typing import Any, Callable, Sequence

import httpx

from app.config import Settings
from app.db.database import Database

logger = logging.getLogger("recruit_app.embeddings")

# 40 career domain concepts (extends V1.5's 27 concepts with previously OOV domains
# such as translation, clinical medicine, biotech, energy, supply chain, civil eng, etc.)
CONCEPT_DEFINITIONS: list[tuple[str, tuple[str, ...]]] = [
    ("后端开发", ("后端开发", "服务端", "后端", "后台开发", "微服务", "分布式系统", "接口开发", "springboot", "spring", "django", "fastapi", "golang", "java", "高并发")),
    ("前端开发", ("前端开发", "前端", "网页开发", "页面开发", "浏览器端", "web开发", "vue", "react", "javascript", "typescript", "css", "html5")),
    ("移动开发", ("移动开发", "移动端", "客户端开发", "安卓", "android", "ios", "flutter", "swift", "鸿蒙", "harmonyos")),
    ("软件测试", ("软件测试", "测试开发", "自动化测试", "质量保障", "质量保证", "功能测试", "性能测试", "selenium", "pytest", "白盒测试", "黑盒测试")),
    ("基础设施运维", ("基础设施运维", "系统运维", "云计算", "容器平台", "云原生", "平台运维", "生产运维", "站点可靠性", "kubernetes", "k8s", "docker", "devops", "sre", "linux运维")),
    ("网络安全", ("网络安全", "信息安全", "网络与信息安全", "安全运营", "网络防护", "等级保护", "数据安全", "渗透测试", "应急响应", "密码学")),
    ("人工智能", ("人工智能", "机器学习", "深度学习", "算法工程", "神经网络", "计算机视觉", "语音识别", "pytorch", "tensorflow", "推荐算法", "搜索算法")),
    ("语言模型", ("语言模型", "大模型", "自然语言处理", "智能问答", "检索增强", "知识库问答", "智能体", "ai应用", "nlp", "llm", "rag", "agent", "prompt")),
    ("数据分析", ("数据分析", "经营分析", "商业分析", "商业智能", "用户分析", "数据可视化", "数据挖掘", "报表分析", "tableau", "powerbi", "sql分析")),
    ("数据工程", ("数据工程", "大数据", "数据仓库", "数仓", "数据治理", "数据开发", "数据平台", "数据集成", "数据管道", "etl", "spark", "hadoop", "flink", "kafka")),
    ("数据库管理", ("数据库管理", "数据库运维", "数据库管理员", "dba", "oracle", "mysql", "postgresql", "达梦", "gaussdb")),
    ("产品管理", ("产品管理", "产品经理", "产品策划", "产品设计", "需求分析", "需求管理", "产品规划", "原型设计")),
    ("风险管理", ("风险管理", "风控", "风险控制", "信用风险", "风险计量", "风险建模", "授信审批", "信贷审核", "合规风控", "量化风控")),
    ("反洗钱", ("反洗钱", "可疑交易", "大额交易监测", "客户尽职调查", "aml", "反欺诈", "交易监测")),
    ("审计", ("审计", "内部审计", "稽核", "内控检查", "财务审计", "信息科技审计")),
    ("会计核算", ("会计核算", "财务会计", "财务核算", "会计", "总账", "财务报表", "账务处理", "财务管理", "税务筹划", "出纳")),
    ("投资研究", ("投资研究", "投研", "证券研究", "行业研究", "权益研究", "投资分析", "宏观研究", "固收研究")),
    ("银行业务", ("银行业务", "柜员", "柜面服务", "柜面业务", "综合柜台", "营业网点", "大堂经理", "银行柜台")),
    ("金融科技", ("金融科技", "信息科技", "科技菁英", "成方金科", "成方金融科技", "建信金科", "兴业数金", "沪联金融科技", "银联", "网联", "银行软件开发", "数字金融")),
    ("客户营销", ("客户营销", "客户经理", "业务拓展", "客户拓展", "市场营销", "销售代表", "渠道销售", "对公业务")),
    ("管理培训", ("管理培训", "管培生", "管理培训生", "储备干部", "轮岗培养", "总行管培")),
    ("人力资源", ("人力资源", "人事管理", "薪酬绩效", "招聘专员", "员工关系", "组织发展", "hrbp", "干部人事")),
    ("党建宣传", ("党建", "党务", "党群工作", "组织宣传", "纪检监察", "思想政治", "新闻宣传")),
    ("法律合规", ("法律合规", "法务", "法律事务", "合规管理", "法律审核", "合同审查", "知识产权", "诉讼仲裁")),
    ("电力系统", ("电力系统", "电气工程", "电网调度", "变电运行", "输配电", "继电保护", "国家电网", "南方电网", "电网规划", "配电网", "电力电子")),
    ("通信网络", ("通信网络", "通信工程", "无线通信", "5g", "光通信", "核心网", "智算网络", "网络规划", "中国移动", "中国联通", "中国电信", "中国铁塔")),
    ("机械设计", ("机械设计", "机械工程", "结构设计", "机械制造", "机电一体化", "自动化设备", "工业设计")),
    ("电子硬件", ("电子硬件", "嵌入式", "单片机", "硬件开发", "电路设计", "芯片设计", "集成电路", "fpga", "驱动开发", "mcu", "arm", "pcb")),
    ("教学科研", ("教学", "教师", "教研", "授课", "讲师", "高校辅导员", "中小学教师", "学科教学", "教资")),
    ("语言翻译", ("翻译", "译审", "英文译审", "口译", "笔译", "同声传译", "外语翻译", "英语翻译", "日语翻译", "小语种", "本地化翻译", "外事翻译")),
    ("临床医疗", ("临床医生", "内科医师", "外科医师", "临床医学", "主治医师", "住院医师", "全科医生", "儿科医师", "急诊医师", "执业医师", "医学影像", "护理")),
    ("生物医药", ("生物医药", "生物信息", "药学研发", "药物分析", "临床试验", "基因测序", "分子生物学", "医药注册")),
    ("烟草专卖", ("烟草", "中烟", "烟草专卖", "卷烟工艺", "烟叶评级", "专卖稽查", "烟草物流")),
    ("土木建筑", ("土木工程", "建筑设计", "给排水", "暖通", "工程造价", "市政工程", "岩土工程", "桥梁隧道")),
    ("供应链物流", ("供应链", "物流管理", "采购管理", "仓储运营", "招投标", "物资管理", "国际物流")),
    ("行政文秘", ("行政管理", "综合文秘", "公文写作", "办公室综合", "文字综合", "档案管理", "会务组织")),
    ("新闻传媒", ("新闻采编", "融媒体", "新媒体运营", "内容编辑", "品牌公关", "视频编导")),
    ("新能源双碳", ("新能源", "光伏", "风电", "储能", "碳中和", "碳达峰", "节能环保", "氢能")),
    ("芯片半导体", ("半导体", "晶圆", "光刻", "eda", "数字ic", "模拟ic", "芯片验证", "封装测试")),
    ("公共治理", ("公务员", "选调生", "行政执法", "综合管理", "基层治理", "政策研究", "统计分析", "市场监管")),
]

HASH_DIMS = 88
LOCAL_DIMS = len(CONCEPT_DEFINITIONS) + HASH_DIMS  # 40 + 88 = 128

_COMPILED_CONCEPTS: list[tuple[str, list[re.Pattern[str]]]] = [
    (
        name,
        [
            re.compile(
                rf"(?:^|[^a-z0-9]){re.escape(term)}(?![a-z0-9])"
                if term and term[0].isascii() and term[0].isalpha()
                else re.escape(term),
                re.IGNORECASE,
            )
            for term in dict.fromkeys((name, *terms))
        ],
    )
    for name, terms in CONCEPT_DEFINITIONS
]

_TOKEN_RE = re.compile(r"[a-z0-9+#.]{2,}|[\u4e00-\u9fff]+", re.IGNORECASE)
_STOP_BIGRAMS = {"招聘", "公告", "岗位", "职位", "公司", "有限", "集团", "工作", "人员", "年度", "2026", "2027", "2025"}


def pack_vector(vec: Sequence[float]) -> bytes:
    """Serialize a float vector to compact IEEE-754 float32 bytes."""
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_vector(blob: bytes) -> list[float]:
    """Deserialize IEEE-754 float32 bytes back to a Python float list."""
    if not blob:
        return []
    count = len(blob) // 4
    return list(struct.unpack(f"<{count}f", blob))


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity for two equal-length vectors (assumed L2-normalized or general)."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    denom = math.sqrt(na * nb)
    return dot / denom if denom > 1e-12 else 0.0


def l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    if norm <= 1e-12:
        return vec
    return [x / norm for x in vec]


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def build_job_embedding_text(
    *,
    title: str,
    company: str = "",
    category: str = "",
    location: str = "",
    tags: Sequence[str] = (),
    requirements: dict[str, list[str]] | None = None,
) -> str:
    """Build deterministic canonical text for job vectorization and content hashing."""
    req = requirements or {}
    parts = [
        title.strip(),
        company.strip(),
        category.strip(),
        location.strip(),
        " ".join(t.strip() for t in tags if t and t.strip()),
        " ".join(req.get("岗位职责", [])[:4]),
        " ".join(req.get("技能", [])[:6]),
        " ".join(req.get("专业", [])[:4]),
    ]
    return " ".join(p for p in parts if p).strip()[:1600]


def encode_hybrid_local(text: str) -> list[float]:
    """Encode Chinese/English recruitment text into a 128-dim L2-normalized dense vector.

    - First 40 dims: square-root TF over 40 career domain concepts (weighted 1.5x).
    - Last 88 dims: signed feature hashing over English terms + Chinese 2/3-grams
      so out-of-vocabulary domains retain dense semantic overlap.
    """
    cleaned = re.sub(r"spring\s+boot", "springboot", (text or "").strip(), flags=re.IGNORECASE)
    if not cleaned:
        return [0.0] * LOCAL_DIMS

    concept_vec = [0.0] * len(_COMPILED_CONCEPTS)
    for idx, (_, patterns) in enumerate(_COMPILED_CONCEPTS):
        hits = sum(1 for pat in patterns if pat.search(cleaned))
        if hits:
            concept_vec[idx] = math.sqrt(hits) * 1.5

    hash_vec = [0.0] * HASH_DIMS
    lowered = cleaned.lower()
    seen_features: set[str] = set()
    for token in _TOKEN_RE.findall(lowered):
        if token[0].isascii():
            seen_features.add("en:" + token)
        else:
            n = len(token)
            for i in range(n - 1):
                bg = token[i : i + 2]
                if bg not in _STOP_BIGRAMS:
                    seen_features.add("bg:" + bg)
            for i in range(n - 2):
                tg = token[i : i + 3]
                seen_features.add("tg:" + tg)

    if seen_features:
        # Dampen hash subspace weight relative to explicit concepts so noise stays low,
        # while OOV texts (0 concept hits) still normalize to unit length cleanly.
        scale = 0.55 / math.sqrt(len(seen_features))
        for feat in sorted(seen_features):
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=4).digest()
            bucket_raw = int.from_bytes(digest[:2], "little")
            sign = 1.0 if (digest[2] & 1) == 0 else -1.0
            bucket = bucket_raw % HASH_DIMS
            hash_vec[bucket] += sign * scale

    return l2_normalize(concept_vec + hash_vec)


def concept_matcher(query_text: str) -> Callable[[str], str]:
    """Compute query-side matches once per ranking request."""
    q_clean = re.sub(r"spring\s+boot", "springboot", query_text or "", flags=re.IGNORECASE)
    shared = []
    for name, patterns in _COMPILED_CONCEPTS:
        hits = sum(1 for p in patterns if p.search(q_clean))
        if hits:
            shared.append((name, patterns, hits))

    def match(text: str) -> str:
        clean = re.sub(r"spring\s+boot", "springboot", text or "", flags=re.IGNORECASE)
        best_label = ""
        best_score = 0
        for name, patterns, hits in shared:
            score = hits * sum(1 for p in patterns if p.search(clean))
            if score > best_score:
                best_score = score
                best_label = name
        return best_label

    return match


def top_matched_concept(text: str, query_text: str) -> str:
    return concept_matcher(query_text)(text)


@dataclass
class EmbedderStatus:
    configured_provider: str
    active_backend: str  # "bge-fastembed" | "bge-st" | "openai-api" | "hybrid-local"
    model_id: str
    dims: int
    fallback_reason: str = ""


class EmbeddingEngine:
    """Unified pluggable embedding service with graceful offline fallback."""

    def __init__(self, cfg: Settings) -> None:
        self.cfg = cfg
        self._bge_model: Any = None
        self._status = self._resolve_backend()

    @property
    def status(self) -> EmbedderStatus:
        return self._status

    def _resolve_backend(self) -> EmbedderStatus:
        provider = (self.cfg.embedding_provider or "auto").strip().lower()
        model_name = (self.cfg.embedding_model or "BAAI/bge-small-zh-v1.5").strip()

        if provider == "openai":
            if self.cfg.embedding_base_url and self.cfg.embedding_model:
                return EmbedderStatus(
                    configured_provider="openai",
                    active_backend="openai-api",
                    model_id=f"openai:{model_name}",
                    dims=0,  # dynamically determined on first response
                    fallback_reason="",
                )
            return EmbedderStatus(
                configured_provider="openai",
                active_backend="hybrid-local",
                model_id="hybrid-local-v1.6",
                dims=LOCAL_DIMS,
                fallback_reason="未配置 EMBEDDING_BASE_URL 或 EMBEDDING_MODEL，已自动回退离线语义编码器",
            )

        if provider in ("bge", "auto"):
            loaded = self._try_load_local_bge(model_name)
            if loaded is not None:
                return loaded
            reason = (
                "本机未安装 fastembed / sentence-transformers（或离线未缓存 BGE 权重），已自动回退离线 128 维语义编码器"
                if provider == "bge"
                else "未检测到本机 BGE 推理依赖，当前使用离线 128 维语义编码器（零费用）"
            )
            return EmbedderStatus(
                configured_provider=provider,
                active_backend="hybrid-local",
                model_id="hybrid-local-v1.6",
                dims=LOCAL_DIMS,
                fallback_reason=reason,
            )

        return EmbedderStatus(
            configured_provider="local",
            active_backend="hybrid-local",
            model_id="hybrid-local-v1.6",
            dims=LOCAL_DIMS,
            fallback_reason="",
        )

    def _try_load_local_bge(self, model_name: str) -> EmbedderStatus | None:
        # 1. Try lightweight ONNX fastembed first
        try:
            from fastembed import TextEmbedding  # type: ignore[import-not-found]

            self._bge_model = ("fastembed", TextEmbedding(model_name=model_name))
            probe = list(self._bge_model[1].embed(["测试"]))[0]
            dims = len(probe)
            return EmbedderStatus(
                configured_provider=self.cfg.embedding_provider,
                active_backend="bge-fastembed",
                model_id=f"bge:{model_name}",
                dims=dims,
            )
        except Exception:
            pass

        # 2. Try sentence-transformers (local cache only in auto mode to avoid surprise downloads)
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

            local_only = (self.cfg.embedding_provider or "auto").strip().lower() == "auto"
            model = SentenceTransformer(model_name, local_files_only=local_only)
            dims = int(model.get_sentence_embedding_dimension() or 512)
            self._bge_model = ("st", model)
            return EmbedderStatus(
                configured_provider=self.cfg.embedding_provider,
                active_backend="bge-st",
                model_id=f"bge:{model_name}",
                dims=dims,
            )
        except Exception:
            return None

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        backend = self._status.active_backend
        if backend == "bge-fastembed" and self._bge_model is not None:
            try:
                vecs = [l2_normalize([float(x) for x in v]) for v in self._bge_model[1].embed(list(texts))]
                return vecs
            except Exception as exc:
                logger.warning("fastembed failed, falling back to hybrid-local: %s", exc)
                return [encode_hybrid_local(t) for t in texts]

        if backend == "bge-st" and self._bge_model is not None:
            try:
                arr = self._bge_model[1].encode(list(texts), normalize_embeddings=True)
                return [[float(x) for x in row] for row in arr]
            except Exception as exc:
                logger.warning("sentence-transformers failed, falling back to hybrid-local: %s", exc)
                return [encode_hybrid_local(t) for t in texts]

        if backend == "openai-api":
            try:
                return self._encode_openai_api(texts)
            except Exception as exc:
                logger.warning("OpenAI embedding API failed, falling back to hybrid-local: %s", exc)
                self._status.fallback_reason = f"远程向量接口调用失败（{type(exc).__name__}），本次回退离线编码"
                return [encode_hybrid_local(t) for t in texts]

        return [encode_hybrid_local(t) for t in texts]

    def _encode_openai_api(self, texts: Sequence[str]) -> list[list[float]]:
        url = self.cfg.embedding_base_url.rstrip("/") + "/embeddings"
        headers = {"Content-Type": "application/json"}
        if self.cfg.embedding_api_key:
            headers["Authorization"] = f"Bearer {self.cfg.embedding_api_key}"
        results: list[list[float]] = []
        batch_size = 32
        with httpx.Client(timeout=30.0) as client:
            for start in range(0, len(texts), batch_size):
                chunk = [t[:2000] for t in texts[start : start + batch_size]]
                resp = client.post(
                    url,
                    headers=headers,
                    json={"model": self.cfg.embedding_model, "input": chunk},
                )
                resp.raise_for_status()
                data = resp.json().get("data") or []
                data.sort(key=lambda item: item.get("index", 0))
                for item in data:
                    vec = l2_normalize([float(x) for x in item["embedding"]])
                    results.append(vec)
        if results and self._status.dims == 0:
            self._status.dims = len(results[0])
        return results


@dataclass
class CacheSyncStats:
    model_id: str
    active_backend: str
    fallback_reason: str
    dims: int
    total: int
    cache_hits: int
    cache_misses: int
    elapsed_ms: int


class JobVectorCache:
    """SQLite-backed incremental vector cache keyed by (job_id, model_id, content_hash)."""

    def __init__(self, db: Database, engine: EmbeddingEngine) -> None:
        self.db = db
        self.engine = engine

    def get_or_compute(
        self, jobs_text: dict[int, str]
    ) -> tuple[dict[int, list[float]], CacheSyncStats]:
        """Return dense vectors for every job_id, incrementally encoding only new/changed jobs."""
        t0 = time.perf_counter()
        status = self.engine.status
        model_id = status.model_id
        if not jobs_text:
            return {}, CacheSyncStats(
                model_id=model_id,
                active_backend=status.active_backend,
                fallback_reason=status.fallback_reason,
                dims=status.dims,
                total=0,
                cache_hits=0,
                cache_misses=0,
                elapsed_ms=0,
            )

        hashes = {jid: content_sha256(txt) for jid, txt in jobs_text.items()}
        vectors: dict[int, list[float]] = {}
        missing_ids: list[int] = []

        with self.db.connect() as conn:
            existing_rows = conn.execute(
                "SELECT job_id, content_hash, dims, vector_blob FROM job_embeddings WHERE model_id = ?",
                (model_id,),
            ).fetchall()
            cached_map = {int(r["job_id"]): r for r in existing_rows}

        for jid, chash in hashes.items():
            row = cached_map.get(jid)
            if row is not None and row["content_hash"] == chash and row["vector_blob"]:
                vec = unpack_vector(row["vector_blob"])
                if vec:
                    vectors[jid] = vec
                    continue
            missing_ids.append(jid)

        cache_hits = len(vectors)
        cache_misses = len(missing_ids)

        if missing_ids:
            texts_to_encode = [jobs_text[jid] for jid in missing_ids]
            computed = self.engine.encode(texts_to_encode)
            with self.db.connect() as conn:
                for jid, vec in zip(missing_ids, computed):
                    vectors[jid] = vec
                    conn.execute(
                        """
                        INSERT INTO job_embeddings (job_id, model_id, content_hash, dims, vector_blob, updated_at)
                        VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                        ON CONFLICT(job_id, model_id) DO UPDATE SET
                            content_hash = excluded.content_hash,
                            dims = excluded.dims,
                            vector_blob = excluded.vector_blob,
                            updated_at = CURRENT_TIMESTAMP
                        """,
                        (jid, model_id, hashes[jid], len(vec), pack_vector(vec)),
                    )

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        actual_dims = len(next(iter(vectors.values()))) if vectors else status.dims
        return vectors, CacheSyncStats(
            model_id=model_id,
            active_backend=status.active_backend,
            fallback_reason=status.fallback_reason,
            dims=actual_dims,
            total=len(jobs_text),
            cache_hits=cache_hits,
            cache_misses=cache_misses,
            elapsed_ms=elapsed_ms,
        )

    def summary(self) -> dict[str, Any]:
        status = self.engine.status
        with self.db.connect() as conn:
            active_jobs = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE user_status IN ('new', 'saved')"
            ).fetchone()[0]
            cached_jobs = conn.execute(
                """
                SELECT COUNT(*) FROM job_embeddings e
                JOIN jobs j ON j.id = e.job_id
                WHERE e.model_id = ? AND j.user_status IN ('new', 'saved')
                """,
                (status.model_id,),
            ).fetchone()[0]
            total_cached_all = conn.execute(
                "SELECT COUNT(*) FROM job_embeddings WHERE model_id = ?",
                (status.model_id,),
            ).fetchone()[0]
            latest = conn.execute(
                "SELECT MAX(updated_at) FROM job_embeddings WHERE model_id = ?",
                (status.model_id,),
            ).fetchone()[0]
        return {
            "configured_provider": status.configured_provider,
            "active_backend": status.active_backend,
            "model_id": status.model_id,
            "dims": status.dims,
            "fallback_reason": status.fallback_reason,
            "active_jobs": int(active_jobs),
            "cached_active_jobs": int(cached_jobs),
            "total_cached_vectors": int(total_cached_all),
            "coverage_pct": round(100.0 * cached_jobs / active_jobs, 1) if active_jobs else 0.0,
            "last_updated_at": latest or "",
        }
