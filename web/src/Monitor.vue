<script setup lang="ts">
import { ref, watch, computed } from "vue";
import { RefreshCw } from "lucide-vue-next";
import { request } from "./api";
import { getProfile } from "./rank";

type Counts = {
  calls: number;
  successes: number;
  hits: number;
  blocked: number;
  local: number;
  reads: number;
  readable: number;
  sparse: number;
  unknown: number;
  tokens: number;
  latency: number | null;
};
type Event = {
  id: number;
  job_id: number;
  kind: string;
  model: string;
  status: string;
  created: string;
  tokens: number | null;
  elapsed_ms: number;
  source: string;
  error: string;
};
type Metrics = {
  totals: Counts;
  sources: (Counts & { source: string })[];
  recent: Event[];
  quality: Record<
    string,
    { samples: number; correct: number; wrong: number; missed: number }
  >;
};
type Review = {
  id: number;
  title: string;
  model: string;
  fingerprint: string;
  labels: string[];
  missed: number;
};
type Fact = { field: string; value: string; quote: string; position: string };

type StrategyRow = {
  recall_at_3: number;
  recall_at_5: number;
  mrr_at_3: number;
  ndcg_at_3: number;
  ndcg_at_5: number;
  oov_recall_at_3: number;
  oov_ndcg_at_5: number;
};
type RecDashboard = {
  embedding_cache: {
    configured_provider: string;
    active_backend: string;
    model_id: string;
    dims: number;
    fallback_reason: string;
    active_jobs: number;
    cached_active_jobs: number;
    coverage_pct: number;
    last_updated_at: string;
  };
  runtime: {
    runs_logged: number;
    avg_elapsed_ms: number | null;
    cache_hit_rate: number | null;
    total_cache_hits: number;
    total_cache_misses: number;
  };
  feedback: {
    useful: number;
    not_fit: number;
    saved: number;
    applied: number;
    ignored: number;
    recent: {
      id: number;
      created: string;
      job_id: number;
      action: string;
      strategy: string;
      score: number;
      title: string;
      source: string;
    }[];
  };
  recent_runs: {
    id: number;
    created: string;
    strategy: string;
    embedding_model: string;
    candidate_count: number;
    recalled_count: number;
    blocked_count: number;
    cache_hits: number;
    cache_misses: number;
    elapsed_ms: number;
    channel_counts: Record<string, number>;
    top_summary: {
      job_id: number;
      title: string;
      score: number;
      recall_hits: string[];
      reasons: string[];
    }[];
  }[];
  ltr?: {
    calibrated: boolean;
    updated_at: string;
    weights: Record<string, number>;
    prior_weights: Record<string, number>;
    labels: Record<string, string>;
    sample_count: number;
    pair_count: number;
    acc_before: number;
    acc_after: number;
    loss_before: number;
    loss_after: number;
  };
  benchmark: {
    dataset_version: string;
    description: string;
    query_count: number;
    oov_query_count: number;
    job_count: number;
    strategies: Record<string, StrategyRow>;
    by_source: {
      source: string;
      relevant_jobs: number;
      basic_recall_at_5: number;
      semantic_recall_at_5: number;
      multi_stage_recall_at_5: number;
      avg_quality: number;
    }[];
  };
};

const props = defineProps<{
  names: Record<string, string>;
  coverage: {
    source: string;
    count: number;
    average: number;
    low: number;
    missing_deadline: number;
  }[];
}>();

const days = ref(7),
  data = ref<Metrics>(),
  recDash = ref<RecDashboard>(),
  enrichInfo = ref<{
    active_total: number;
    analyzed_total: number;
    unanalyzed_total: number;
    missing_deadline_total: number;
    enrichable_missing_deadline: number;
    deadline_coverage: number;
    analysis_coverage: number;
  }>(),
  enriching = ref(false),
  enrichMsg = ref(""),
  rebuilding = ref(false),
  trainingLtr = ref(false),
  ltrMsg = ref(""),
  loading = ref(false),
  error = ref(""),
  message = ref("");
const samples = ref<Review[]>([]),
  pick = ref(""),
  facts = ref<Fact[]>([]),
  text = ref(""),
  labels = ref<string[]>([]),
  missed = ref(0);

const current = computed(() =>
  samples.value.find((s) => String(s.id) === pick.value),
);
const kinds: Record<string, string> = {
  model: "模型请求",
  local: "本地解析",
  cache: "缓存命中",
  blocked: "质量拦截",
  notice: "网页读取",
  attachment: "公告附件读取",
};
const stratNames: Record<string, string> = {
  basic: "基础规则 (V1.4)",
  semantic: "词表混排 (V1.5)",
  multi_stage: "多路精排 (V1.6)",
  ltr: "LTR 精排 (V1.7)",
};
const pct = (a: number, b: number) =>
  b ? ((100 * a) / b).toFixed(1) + "%" : "—";
const fmt = (v?: number) => (v == null ? "—" : (v * 100).toFixed(1) + "%");

const cards = computed(() => {
  const t = data.value!.totals;
  return [
    [
      "模型请求",
      t.calls,
      "成功 " + t.successes + " 次，失败 " + (t.calls - t.successes) + " 次",
    ],
    [
      "成功率",
      pct(t.successes, t.calls),
      t.latency == null ? "暂无耗时样本" : "平均耗时 " + t.latency + " ms",
    ],
    ["已知 Token", t.tokens.toLocaleString(), t.unknown + " 次用量未知"],
    [
      "缓存命中率",
      pct(t.hits, t.calls + t.hits),
      t.hits + " 次复用，" + t.blocked + " 次拦截",
    ],
  ];
});

async function guard(fn: () => Promise<void>) {
  loading.value = true;
  error.value = "";
  message.value = "";
  try {
    await fn();
  } catch (e) {
    error.value = String(e);
  } finally {
    loading.value = false;
  }
}

async function load() {
  const [metrics, items, dash, enrich] = await Promise.all([
    request<Metrics>("/api/monitor?days=" + days.value),
    request<Review[]>("/api/monitor/reviews"),
    request<RecDashboard>("/api/recommendations/dashboard").catch(() => undefined),
    request<typeof enrichInfo.value>("/api/jobs/enrich/status").catch(() => undefined),
  ]);
  if (
    current.value &&
    !items.some(
      (s: Review) =>
        s.id === current.value?.id &&
        s.fingerprint === current.value?.fingerprint,
    )
  ) {
    pick.value = "";
    facts.value = [];
    text.value = "";
    message.value = "原分析已更新，请重新选择复核岗位";
  }
  data.value = metrics;
  samples.value = items;
  if (dash) recDash.value = dash;
  if (enrich) enrichInfo.value = enrich;
}
watch(days, () => guard(load), { immediate: true });

async function runEnrich(onlyMissingDeadline = true) {
  enriching.value = true;
  enrichMsg.value = "";
  error.value = "";
  try {
    const res = await request<{overview:typeof enrichInfo.value;elapsed_ms:number;attempted:number;enriched:number;deadlines_backfilled:number;vectors_updated:number;skipped_sparse:number;failed:number}>("/api/jobs/enrich", {
      method: "POST",
      body: JSON.stringify({
        limit: 20,
        only_missing_deadline: onlyMissingDeadline,
      }),
    });
    if (res.overview) enrichInfo.value = res.overview;
    await load();
    enrichMsg.value =
      `批量补全完成（${res.elapsed_ms} ms）：尝试 ${res.attempted} 条，成功解析 ${res.enriched} 条，` +
      `回填截止日期 ${res.deadlines_backfilled} 条，增量更新向量 ${res.vectors_updated} 条` +
      (res.skipped_sparse ? `，跳过精简页 ${res.skipped_sparse} 条` : "") +
      (res.failed ? `，读取失败 ${res.failed} 条` : "") +
      "。";
  } catch (e) {
    error.value = String(e);
  } finally {
    enriching.value = false;
  }
}

async function rebuildCache() {
  rebuilding.value = true;
  error.value = "";
  try {
    const res = await request<{cache_hits:number;cache_misses:number;elapsed_ms:number}>("/api/recommendations/embeddings/rebuild", {
      method: "POST",
    });
    await load();
    message.value =
      "向量缓存同步完成：命中 " +
      res.cache_hits +
      " 条，增量编码 " +
      res.cache_misses +
      " 条（" +
      res.elapsed_ms +
      " ms）。";
  } catch (e) {
    error.value = String(e);
  } finally {
    rebuilding.value = false;
  }
}

async function trainLtr(reset = false) {
  trainingLtr.value = true;
  ltrMsg.value = "";
  error.value = "";
  try {
    const profile = getProfile() || {
      degree: "",
      major: "",
      graduation: "",
      roles: "",
      skills: "",
      cities: "",
      industries: [],
      channel: "",
    };
    const res = await request<{note:string}>("/api/recommendations/ltr/train", {
      method: "POST",
      body: JSON.stringify({ profile, reset }),
    });
    await load();
    ltrMsg.value = res.note || "LTR 权重已更新";
  } catch (e) {
    error.value = String(e);
  } finally {
    trainingLtr.value = false;
  }
}

async function open() {
  facts.value = [];
  text.value = "";
  const sample = current.value;
  if (!sample) return;
  await guard(async () => {
    const res = await request<{fingerprint:string;result:{facts:Fact[];text:string}}>("/api/jobs/" + sample.id + "/analysis");
    if (sample.fingerprint !== res.fingerprint)
      throw new Error("分析已更新，请刷新列表重新选择");
    facts.value = res.result.facts;
    text.value = res.result.text;
    labels.value = facts.value.map((_, i) => sample.labels[i] || "");
    missed.value = sample.missed;
  });
}

async function save() {
  const sample = current.value;
  if (!sample) return;
  await guard(async () => {
    await request("/api/monitor/reviews/" + sample.id, {
      method: "PUT",
      body: JSON.stringify({
        fingerprint: sample.fingerprint,
        labels: labels.value,
        missed: missed.value,
      }),
    });
    pick.value = "";
    facts.value = [];
    text.value = "";
    await load();
    message.value = "已保存复核结果，评测指标已更新。";
  });
}
</script>
<template>
  <section class="settings monitor">
    <div class="line">
      <h2>调用监控</h2>
      <select v-model.number="days" :disabled="loading" aria-label="统计范围">
        <option v-for="n in [1, 7, 30, 90]" :value="n">
          近 {{ n }} 天
        </option></select
      ><button aria-label="刷新监控" :disabled="loading" @click="guard(load)">
        <RefreshCw :class="{ spin: loading }" />
      </button>
    </div>
    <small v-if="error" class="hot">{{ error }}</small>
    <template v-if="data">
      <div class="tiles">
        <div v-for="c in cards">
          <small>{{ c[0] }}</small><strong>{{ c[1] }}</strong
          ><small>{{ c[2] }}</small>
        </div>
      </div>
      <small
        >仅统计新版后端收到的请求。命中率按缓存命中与模型请求之和计算。页面直接展示旧结果不计入。用量包含服务商已返回用量的失败请求。</small
      >
      <details v-if="coverage.length">
        <summary>当前库存完整度（{{ coverage.length }} 个来源）</summary>
        <small>全部未忽略岗位，含尚未读取网页的记录，不随时间筛选变化。</small>
        <div v-for="c in coverage" class="event">
          <b>{{ names[c.source] || c.source }}　{{ c.average }} 分</b>
          <div class="bar">
            <span :style="{ width: c.average + '%' }"></span>
          </div>
          <small
            >共 {{ c.count }} 条，低于 50 分 {{ c.low }} 条，缺截止日期
            {{ c.missing_deadline }} 条</small
          >
        </div>
      </details>
      <h2>来源表现</h2>
      <p v-if="!data.sources.length">
        所选时段暂无请求。查看历史结果不会重新调用模型。
      </p>
      <div v-for="s in data.sources" class="source">
        <b>{{ names[s.source] || s.source }}</b>
        <div class="bar">
          <span
            :style="{
              width: (s.reads ? (100 * s.readable) / s.reads : 0) + '%',
            }"
          ></span>
        </div>
        <small
          >网页有效 {{ s.readable }} / {{ s.reads }}，正文不足
          {{ s.sparse }}，读取失败 {{ s.reads - s.readable - s.sparse }}</small
        >
        <small
          >模型成功 {{ s.successes }} / {{ s.calls }}，已知
          {{ s.tokens }} tokens，缓存 {{ s.hits }}，本地解析
          {{ s.local }}</small
        >
      </div>
      <details>
        <summary>最近请求（{{ data.recent.length }}）</summary>
        <div v-for="e in data.recent" :key="e.id" class="event">
          <b>#{{ e.job_id }}　{{ kinds[e.kind] }}　{{ e.model }}</b>
          <small
            >{{
              new Date(e.created.replace(" ", "T") + "Z").toLocaleString(
                "zh-CN",
              )
            }}　{{ e.source }}　{{ e.elapsed_ms }} ms
            {{ e.tokens != null ? " · " + e.tokens + " tokens" : "" }}</small
          >
          <small :class="{ hot: e.error }">{{
            e.error || (e.status === "sparse" ? "正文不足" : "成功")
          }}</small>
        </div>
      </details>
    </template>
  </section>

  <!-- V1.6 Recommendation Explainability & Held-Out IR Benchmark Dashboard -->
  <section class="settings monitor" v-if="recDash">
    <div class="line">
      <h2>推荐评测与向量缓存（V1.6）</h2>
      <button
        type="button"
        :disabled="rebuilding || loading"
        @click="rebuildCache"
      >
        {{ rebuilding ? "同步中…" : "增量更新向量缓存" }}
      </button>
    </div>
    <div class="tiles">
      <div>
        <small>向量编码器</small>
        <strong>{{ recDash.embedding_cache.dims }} 维</strong>
        <small>{{ recDash.embedding_cache.model_id }}</small>
      </div>
      <div>
        <small>向量缓存覆盖</small>
        <strong>{{ recDash.embedding_cache.coverage_pct }}%</strong>
        <small
          >已缓存 {{ recDash.embedding_cache.cached_active_jobs }} /
          {{ recDash.embedding_cache.active_jobs }} 条在招</small
        >
      </div>
      <div>
        <small>推荐缓存命中</small>
        <strong>{{
          recDash.runtime.cache_hit_rate == null
            ? "—"
            : recDash.runtime.cache_hit_rate + "%"
        }}</strong>
        <small
          >{{ recDash.runtime.runs_logged }} 次运行 · 均耗时
          {{ recDash.runtime.avg_elapsed_ms ?? "—" }} ms</small
        >
      </div>
      <div>
        <small>用户反馈闭环</small>
        <strong
          >{{ recDash.feedback.useful }} / {{ recDash.feedback.not_fit }}</strong
        >
        <small
          >准确/不匹配 · 想投 {{ recDash.feedback.saved }} · 已投
          {{ recDash.feedback.applied }}</small
        >
      </div>
    </div>
    <small v-if="recDash.embedding_cache.fallback_reason">
      运行说明：{{ recDash.embedding_cache.fallback_reason }}
    </small>

    <h3>
      独立标注评测集对比（{{ recDash.benchmark.query_count }} 组意图 /
      {{ recDash.benchmark.job_count }} 岗位，含
      {{ recDash.benchmark.oov_query_count }} 组词表外方向）
    </h3>
    <small>{{ recDash.benchmark.description }}</small>
    <div class="source" v-for="k in ['basic', 'semantic', 'multi_stage']" :key="k">
      <div class="line">
        <b>{{ stratNames[k] }}</b>
        <small
          >Recall@3 {{ fmt(recDash.benchmark.strategies[k]?.recall_at_3) }} ·
          NDCG@5 {{ fmt(recDash.benchmark.strategies[k]?.ndcg_at_5) }}</small
        >
      </div>
      <div class="bar">
        <span
          :style="{
            width: ((recDash.benchmark.strategies[k]?.ndcg_at_5 || 0) * 100) + '%',
          }"
        ></span>
      </div>
      <small>
        Recall@5 {{ fmt(recDash.benchmark.strategies[k]?.recall_at_5) }} · MRR@3
        {{ fmt(recDash.benchmark.strategies[k]?.mrr_at_3) }} · OOV Recall@3
        {{ fmt(recDash.benchmark.strategies[k]?.oov_recall_at_3) }} · OOV NDCG@5
        {{ fmt(recDash.benchmark.strategies[k]?.oov_ndcg_at_5) }}
      </small>
    </div>

    <details v-if="recDash.benchmark.by_source.length">
      <summary>
        分信息源召回表现（{{ recDash.benchmark.by_source.length }} 个来源）
      </summary>
      <div v-for="src in recDash.benchmark.by_source" :key="src.source" class="event">
        <b>{{ names[src.source] || src.source }}（{{ src.relevant_jobs }} 条相关样本）</b>
        <small>
          基础 R@5 {{ fmt(src.basic_recall_at_5) }} → V1.5 R@5
          {{ fmt(src.semantic_recall_at_5) }} → V1.6 R@5
          {{ fmt(src.multi_stage_recall_at_5) }} · 平均完整度
          {{ src.avg_quality }} 分
        </small>
      </div>
    </details>

    <details v-if="enrichInfo" open>
      <summary>
        零费用公告批量补全与截止回填（V1.8 · 已解析 {{ enrichInfo.analyzed_total }} / {{ enrichInfo.active_total }}）
      </summary>
      <small>
        针对尚未解析或缺少截止日期的公开官网公告（优先想投递/已投递），本地并发抓取正文并执行零模型费用规则解析，自动回填已核验截止日并增量刷新向量缓存，绝不覆盖已有模型分析。
      </small>
      <div class="tiles" style="margin: 8px 0">
        <div>
          <small>截止日期覆盖率</small>
          <strong>{{ fmt(enrichInfo.deadline_coverage) }}</strong>
          <small>缺失 {{ enrichInfo.missing_deadline_total }} 条</small>
        </div>
        <div>
          <small>正文解析覆盖率</small>
          <strong>{{ fmt(enrichInfo.analysis_coverage) }}</strong>
          <small>待补全 {{ enrichInfo.unanalyzed_total }} 条</small>
        </div>
      </div>
      <div class="line" style="margin: 8px 0">
        <button
          type="button"
          class="primary"
          :disabled="enriching || !enrichInfo.unanalyzed_total"
          @click="runEnrich(true)"
        >
          {{ enriching ? "批量补全中…" : "补全缺截止公告（20条·零费用）" }}
        </button>
        <button
          type="button"
          :disabled="enriching || !enrichInfo.unanalyzed_total"
          @click="runEnrich(false)"
        >
          补全未解析公告（20条）
        </button>
      </div>
      <small v-if="enrichMsg">{{ enrichMsg }}</small>
    </details>

    <details v-if="recDash.ltr">
      <summary>
        LTR 个性化权重校准（V1.7 ·
        {{ recDash.ltr.calibrated ? "已校准" : "默认先验" }}）
      </summary>
      <small>
        基于已投递/想投/忽略及显式反馈构造偏好对，采用 L2 先验锚定 Pairwise
        RankNet 更新 8 维特征权重（小样本防过拟合，零外部模型费用）。
      </small>
      <div class="line" style="margin: 8px 0">
        <button
          type="button"
          class="primary"
          :disabled="trainingLtr"
          @click="trainLtr(false)"
        >
          {{ trainingLtr ? "训练中…" : "用当前反馈训练 LTR" }}
        </button>
        <button type="button" :disabled="trainingLtr" @click="trainLtr(true)">
          重置默认权重
        </button>
      </div>
      <small v-if="ltrMsg">{{ ltrMsg }}</small>
      <small v-if="recDash.ltr.calibrated">
        样本 {{ recDash.ltr.sample_count }} 条 / 偏好对
        {{ recDash.ltr.pair_count }} 组 · 成对准确率
        {{ fmt(recDash.ltr.acc_before) }} → {{ fmt(recDash.ltr.acc_after) }} ·
        Loss {{ recDash.ltr.loss_before }} → {{ recDash.ltr.loss_after }}
      </small>
      <div
        v-for="(val, key) in recDash.ltr.weights"
        :key="key"
        class="event"
      >
        <div class="line">
          <b>{{ recDash.ltr.labels[key] || key }}</b>
          <small
            >先验 {{ recDash.ltr.prior_weights[key] }} → 当前 {{ val }}</small
          >
        </div>
        <div class="bar">
          <span :style="{ width: Math.min(100, val * 3) + '%' }"></span>
        </div>
      </div>
    </details>

    <details v-if="recDash.recent_runs.length">
      <summary>推荐解释日志（最近 {{ recDash.recent_runs.length }} 次）</summary>
      <div v-for="run in recDash.recent_runs" :key="run.id" class="event">
        <b>{{ stratNames[run.strategy] || run.strategy }} · {{ run.embedding_model }}</b>
        <small>
          候选 {{ run.candidate_count }} · 有效召回 {{ run.recalled_count }} ·
          冲突隔离 {{ run.blocked_count }} · 缓存命中 {{ run.cache_hits }}/{{
            run.cache_hits + run.cache_misses
          }}
          · {{ run.elapsed_ms }} ms
        </small>
        <small v-if="run.top_summary.length">
          Top1：#{{ run.top_summary[0].job_id }} {{ run.top_summary[0].title }}（{{
            run.top_summary[0].score
          }} 分 · {{ run.top_summary[0].reasons.slice(0, 2).join("，") }}）
        </small>
      </div>
    </details>

    <details v-if="recDash.feedback.recent.length">
      <summary>显式推荐反馈记录（{{ recDash.feedback.recent.length }} 条）</summary>
      <div v-for="fb in recDash.feedback.recent" :key="fb.id" class="event">
        <b
          >{{ fb.action === "useful" ? "👍 准确" : "👎 不太匹配" }} · #{{
            fb.job_id
          }}
          {{ fb.title }}</b
        >
        <small>{{ fb.strategy }} · 匹配分 {{ fb.score }} · {{ fb.source }}</small>
      </div>
    </details>
  </section>

  <section class="settings monitor" v-if="data">
    <h2>提取结果评测</h2>
    <p>
      按岗位当前版本汇总全部已复核样本，与上方时间范围无关。核对字段、数值和适用岗位，漏掉的独立事实单独计数。
    </p>
    <p v-if="!Object.keys(data.quality).length">尚未复核样本，暂无评测分数。</p>
    <div v-for="(m, key) in data.quality" class="source">
      <b>{{ key || "本地规则" }}　{{ m.samples }} 份样本</b>
      <small
        >正确 {{ m.correct }}　错误 {{ m.wrong }}　遗漏 {{ m.missed }}</small
      >
      <div class="line">
        <span>精确率 {{ pct(m.correct, m.correct + m.wrong) }}</span
        ><span>召回率 {{ pct(m.correct, m.correct + m.missed) }}</span
        ><span
          >F1 {{ pct(2 * m.correct, 2 * m.correct + m.wrong + m.missed) }}</span
        >
      </div>
    </div>
    <select
      aria-label="选择复核岗位"
      v-model="pick"
      :disabled="loading"
      @change="open"
    >
      <option value="">选择复核岗位（共 {{ samples.length }} 份）</option>
      <option v-for="s in samples" :value="String(s.id)">
        {{ s.labels.length ? "已复核" : "待复核" }} #{{ s.id }}
        {{ s.model || "本地" }} · {{ s.title }}
      </option>
    </select>
    <small v-if="message">{{ message }}</small>
    <form v-if="facts.length" @submit.prevent="save">
      <details open>
        <summary>原始输入</summary>
        <pre>{{ text }}</pre>
      </details>
      <div class="event" v-for="(f, i) in facts" :key="i">
        <b>{{ f.position }} {{ f.field }}　{{ f.value }}</b
        ><small>依据　{{ f.quote }}</small>
        <div class="line">
          <label v-for="k in ['correct', 'wrong']"
            ><input
              required
              type="radio"
              :name="'fact' + i"
              :value="k"
              v-model="labels[i]"
            />{{ k === "correct" ? "正确" : "错误" }}</label
          >
        </div>
      </div>
      <label
        >原文中未提取的事实数<input
          v-model.number="missed"
          type="number"
          required
          min="0"
          max="1000"
      /></label>
      <button class="primary" :disabled="loading">保存复核</button
      ><small v-if="error" class="hot">{{ error }}</small>
    </form>
  </section>
</template>
<style scoped>
.monitor {
  grid-template-columns: minmax(0, 1fr);
  overflow-wrap: anywhere;
}
.tiles {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(168px, 100%), 1fr));
  gap: 12px;
}
.tiles > div,
.source {
  background: var(--surface-alt);
  border: 1px solid var(--line-soft);
  padding: 15px 16px;
  border-radius: 13px;
}
h3 {
  margin: 14px 0 4px;
  font-size: 14.5px;
  color: var(--ink);
}
strong {
  font-size: 22px;
  font-variant-numeric: tabular-nums;
}
.line,
label {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.line h2 {
  margin-right: auto;
}
.bar {
  height: 7px;
  background: #e2e8f0;
  border-radius: 999px;
  margin: 9px 0;
  overflow: hidden;
}
.bar span {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #2563eb 0%, #38bdf8 100%);
}
form {
  padding: 0;
  grid-template-columns: minmax(0, 1fr);
}
pre {
  max-height: 240px;
  overflow: auto;
  font: inherit;
  padding: 12px;
  border-radius: 10px;
  border: 1px solid var(--line-soft);
  background: #f8fafc;
}
.event {
  padding: 12px 0;
  border-bottom: 1px solid var(--line-soft);
}
select {
  max-width: 100%;
}
input[type="radio"] {
  width: 18px;
  height: 18px;
  accent-color: var(--blue);
}
</style>
