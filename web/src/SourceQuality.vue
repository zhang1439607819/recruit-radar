<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { RefreshCw, ChevronDown } from "lucide-vue-next";
import DeadlineReview from "./DeadlineReview.vue";
import RequestState from "./RequestState.vue";
import { request } from "./api";

type Metric = { ok: number; total: number };
type Source = {
  source: string;
  name: string;
  enabled: boolean;
  group: string;
  tip: string;
  jobs: number;
  fields: Record<string, number>;
  failures: number;
  alerts: string[];
  score: number | null;
  collection: Metric;
  previous: Metric;
  notice: Metric;
  model: Metric;
  attachment: Metric;
  reasons: Record<string, number>;
};
type Report = { as_of: string; days: number; items: Source[] };
const props = defineProps<{ revision: number }>();
const days = ref(7),
  query = ref(""),
  filter = ref("enabled"),
  refresh = ref(0);
const confirmation = ref("");
function applied(message: string) {
  confirmation.value = message;
  refresh.value++;
}
const data = ref<Report>(),
  error = ref(""),
  loading = ref(false);
const metrics = [
  ["collection", "采集成功"],
  ["notice", "正文可用"],
  ["model", "AI 解析成功"],
  ["attachment", "附件有内容"],
] as const;

watch(
  [days, refresh, () => props.revision],
  async (_, __, cleanup) => {
    const controller = new AbortController();
    cleanup(() => controller.abort());
    const { signal } = controller;
    loading.value = true;
    error.value = "";
    try {
      const report = await request<Report>(
        "/api/sources/quality?days=" + days.value,
        { signal },
      );
      if (!Array.isArray(report?.items)) throw Error("来源质量数据格式异常");
      if (!signal.aborted) data.value = report;
    } catch (e) {
      if (!signal.aborted) error.value = String(e);
    } finally {
      if (!signal.aborted) loading.value = false;
    }
  },
  { immediate: true },
);

const enabled = computed(
  () => data.value?.items.filter((s) => s.enabled) || [],
);
const warned = computed(() => enabled.value.filter((s) => s.alerts.length));
const visible = computed(() => {
  const list =
    filter.value === "alerts"
      ? warned.value
      : filter.value === "all"
        ? data.value?.items || []
        : enabled.value;
  const text = query.value.trim().toLowerCase();
  return list.filter((s) =>
    [s.name, s.source, s.group].some((part) =>
      part.toLowerCase().includes(text),
    ),
  );
});
const overview = computed(() =>
  metrics.map(([key, label]) => {
    const sum = enabled.value.reduce(
      (acc, s) => ({ ok: acc.ok + s[key].ok, total: acc.total + s[key].total }),
      { ok: 0, total: 0 },
    );
    return { label, ...sum };
  }),
);
function rate(m: Metric) {
  return m.total
    ? ((100 * m.ok) / m.total).toFixed(1).replace(/\.0$/, "") + "%"
    : "暂无样本";
}
function trend(s: Source) {
  if (!s.previous.total || !s.collection.total) return "暂无可比数据";
  const delta =
    100 *
    (s.collection.ok / s.collection.total - s.previous.ok / s.previous.total);
  if (Math.abs(delta) < 0.05) return "与上期持平";
  return (
    (delta > 0 ? "上升 " : "下降 ") + Math.abs(delta).toFixed(1) + " 个百分点"
  );
}
</script>
<template>
  <section class="quality">
    <div class="bar">
      <h2>来源质量</h2>
      <select aria-label="统计周期" v-model.number="days">
        <option v-for="d in [7, 30, 90]" :key="d" :value="d">
          近 {{ d }} 天
        </option>
      </select>
      <button :disabled="loading" @click="refresh++">
        <RefreshCw />刷新数据
      </button>
    </div>
    <p class="hint" role="status" v-if="confirmation">{{ confirmation }}</p>
    <RequestState
      v-if="loading || error || !data?.items.length"
      :loading="loading"
      :error="error"
      empty-text="暂未配置数据源"
      @retry="refresh++"
    />
    <template v-else>
      <small
        >汇总 {{ enabled.length }} 个启用来源 · {{ warned.length }} 个有预警 ·
        更新于
        {{
          new Date(data.as_of.replace(" ", "T") + "Z").toLocaleString("zh-CN")
        }}</small
      >
      <div class="cards">
        <div v-for="m in overview" :key="m.label">
          {{ m.label }}
          <strong>{{ rate(m) }}</strong>
          <small>{{ m.ok }} / {{ m.total }} 次</small>
        </div>
      </div>
      <div
        v-if="enabled.length && !enabled.some((s) => s.collection.total)"
        class="hint"
      >
        本期还没有采集结果。可在「系统配置 →
        采集任务中心」查看任务。每个来源在所选周期内累计至少 3
        次采集结果，且公共库中有至少 5 条岗位后，才显示综合分。
      </div>
      <details class="notes">
        <summary>
          采集看公共库，正文、附件及 AI 看当前账户 · 查看统计规则
        </summary>
        <p>
          采集按任务启动时间统计，含重试，仅计完成或失败的来源。趋势对比前一个等长周期。字段按当前公共岗位计算，排除手动录入和拆分岗位，不随周期变化。
        </p>
        <p>
          综合分满分 100，采集成功率与五项字段平均完整率各占一半。至少有 3
          次采集和 5
          条岗位才评分。标题仅为公告、发布单位代替招聘单位等情况按来源规则判断。
        </p>
        <p>
          正文按网页读取请求统计，精简页计入分母。附件按公开附件读取请求统计，至少一个附件提取到内容即成功，未找到附件也计入分母。AI
          只统计实际岗位模型解析请求，排除缓存、本地解析和调用前拦截。解析成功不代表字段全部正确。
        </p>
        <p>
          启用来源连续采集失败 3 次、截止覆盖低于 50%（至少 5 条）、采集或 AI
          成功率低于 80%、正文可用率低于 60%（各至少 3
          次）会显示站内预警。未记录的历史明细不参与计算。
        </p>
      </details>
      <div class="bar">
        <input
          type="search"
          aria-label="搜索来源"
          placeholder="来源名称、编号或类型"
          v-model="query"
        />
        <select v-model="filter" aria-label="来源范围">
          <option value="enabled">已启用</option>
          <option value="alerts">仅预警（{{ warned.length }}）</option>
          <option value="all">全部来源</option>
        </select>
        <small>共 {{ visible.length }} 个来源</small>
      </div>
      <p v-if="!visible.length" role="status">当前条件下没有来源</p>
      <details v-for="s in visible" :key="s.source" class="item">
        <summary>
          <div class="bar">
            <b>{{ s.name }}</b>
            <span v-if="!s.enabled">已停用</span>
            <span v-else-if="s.alerts.length" class="warn"
              >{{ s.alerts.length }} 项预警</span
            >
            <strong>{{
              s.score === null ? "样本不足" : s.score + " 分"
            }}</strong>
            <ChevronDown />
          </div>
          <small
            >{{ s.group }} · {{ s.source }} · {{ s.jobs }} 条公共岗位</small
          >
          <div class="line">
            <span
              >采集 {{ rate(s.collection) }} <small>{{ trend(s) }}</small></span
            >
            <span
              >截止覆盖
              {{ rate({ ok: s.fields["报名截止"], total: s.jobs }) }}</span
            >
            <span>正文 {{ rate(s.notice) }}</span>
            <span>AI {{ rate(s.model) }}</span>
          </div>
        </summary>
        <div class="detail">
          <small v-if="s.score === null">
            评分样本不足
            <span v-if="s.collection.total < 3">
              · 还需 {{ 3 - s.collection.total }} 次采集结果</span
            >
            <span v-if="s.jobs < 5"> · 还需 {{ 5 - s.jobs }} 条公共岗位</span>
          </small>
          <p v-for="warning in s.alerts" :key="warning" class="warn">
            {{ warning }}
          </p>
          <p>{{ s.tip }}</p>
          <DeadlineReview
            v-if="
              [
                'ncss',
                'sasac',
                'pbc_fintech',
                'boc_official',
                'tobacco',
              ].includes(s.source)
            "
            :source="s.source"
            @changed="applied"
          />
          <div class="columns">
            <div>
              <h3>公共岗位字段</h3>
              <div class="metric" v-for="(count, key) in s.fields" :key="key">
                <span>{{ key }}</span>
                <progress
                  v-if="s.jobs"
                  :aria-label="String(key)"
                  :max="s.jobs"
                  :value="count"
                />
                <span v-else>—</span>
                <small
                  >{{ count }} / {{ s.jobs }} ·
                  {{ rate({ ok: count, total: s.jobs }) }}</small
                >
              </div>
            </div>
            <div>
              <h3>本期请求结果</h3>
              <div v-for="[key, label] in metrics" :key="key" class="bar">
                <span>{{ label }}</span><small
                  >{{ s[key].ok }} / {{ s[key].total }} ·
                  {{ rate(s[key]) }}</small
                >
              </div>
              <small
                >上期采集 {{ s.previous.ok }} / {{ s.previous.total }} ·
                连续失败 {{ s.failures }} 次</small
              >
            </div>
          </div>
          <div v-if="Object.keys(s.reasons).length">
            <h3>本账户未成功的请求</h3>
            <div class="bar" v-for="(count, label) in s.reasons" :key="label">
              {{ label }}<b>{{ count }} 次</b>
            </div>
          </div>
        </div>
      </details>
    </template>
  </section>
</template>
<style scoped>
.hint {
  background: var(--blue-soft);
  color: var(--ink-2);
  border-radius: 12px;
  padding: 12px 14px;
}
.quality,
.detail {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.quality {
  padding: 20px;
}
.bar,
.line {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.bar h2,
.bar b:first-child,
.bar span:first-child {
  margin-right: auto;
}
.bar input {
  min-width: 0;
  flex: 1 1 200px;
}
.bar select {
  max-width: 100%;
  width: auto;
}
.cards,
.columns,
.line,
.metric {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}
.cards > div,
.notes,
.item {
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 14px;
  background: var(--surface);
}
.cards strong {
  display: block;
  font-size: clamp(16px, 2vw, 25px);
  color: var(--crimson);
  margin: 6px 0;
}
small,
.notes {
  color: var(--muted);
}
summary {
  cursor: pointer;
}
.item summary {
  list-style: none;
}
.item summary::-webkit-details-marker {
  display: none;
}
.item[open] summary svg {
  transform: rotate(180deg);
}
.item summary > small {
  display: block;
  margin: 6px 0 12px;
}
.warn {
  color: var(--crimson);
  font-weight: 600;
}
.line {
  font-size: 13px;
}
.line small {
  display: block;
  margin-top: 4px;
}
.columns {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 24px;
}
.metric {
  grid-template-columns: 4.2em 1fr auto;
  align-items: center;
}
progress {
  min-width: 0;
  width: 100%;
  height: 10px;
  accent-color: var(--teal);
}
.detail {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}
.detail p {
  margin: 0;
}
.columns > div {
  display: grid;
  gap: 8px;
  align-content: start;
}
h3 {
  font-size: 14px;
  margin: 0;
}
@media (max-width: 800px) {
  .cards,
  .line {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .columns {
    grid-template-columns: minmax(0, 1fr);
  }
  .quality {
    padding: 10px;
  }
}
@media (max-width: 440px) {
  .cards > div,
  .item,
  .notes {
    padding: 9px;
  }
  .metric {
    grid-template-columns: 1fr auto;
  }
  .metric progress {
    display: none;
  }
  .line {
    grid-template-columns: 1fr;
  }
  .line small {
    display: inline;
  }
}
</style>
