<script setup lang="ts">
import RequestState from "./RequestState.vue";
import { ApiError } from "./http";
import { computed, nextTick, ref, watch } from "vue";
import {
  Bookmark,
  Check,
  ChevronRight,
  Scale,
  SlidersHorizontal,
  Sparkles,
  X,
} from "lucide-vue-next";
import { request } from "./api";
import { due, categories, type Job } from "./model";
import { rank, getProfile, type Candidate, type Match } from "./rank";
import type { Feedback } from "./semantic";

type Strategy = "multi_stage" | "ltr" | "semantic" | "basic";
type RankedCandidate = Candidate & { match: Match };
type RankMeta = {
  strategy: string;
  embedding_model: string;
  active_backend: string;
  fallback_reason: string;
  dims?: number;
  cache_hits: number;
  cache_misses: number;
  elapsed_ms: number;
  ltr_calibrated?: boolean;
  channel_counts: Record<string, number>;
};
type CompareResult = {
  items: RankedCandidate[];
  highlights: {
    best_score_id: number;
    highest_quality_id: number;
    earliest_deadline_id: number | null;
    common_gaps: string[];
  };
  advice_preview: string;
};

const props = defineProps<{ revision: number }>();
defineEmits<{ profile: []; open: [j: Job]; save: [j: Job] }>();
const person = getProfile();
const strategy = ref<Strategy>("multi_stage");
const personalize = ref(true);
const feedback = ref<Feedback[]>([]);
const feedbackCount = ref(0);
let version = 0;

const rawList = ref<Candidate[]>([]);
const serverRanked = ref<RankedCandidate[]>([]);
const meta = ref<RankMeta | null>(null);
const loading = ref(false);
const error = ref("");
const query = ref("");
const cat = ref("");
const limit = ref(12);
const conflicts = ref(false);
const strict = ref(true);

// V1.7 Multi-job comparison state
const pickedIds = ref<number[]>([]);
const compareOpen = ref(false);
const compareDialog = ref<HTMLDialogElement>();
const compareData = ref<CompareResult | null>(null);
const compareBusy = ref(false);
const compareError = ref("");
const compareText = ref("");
const compareAdvice = ref<{
  ranking: string;
  differences: string;
  prep_plan: string;
} | null>(null);
const compareAdviceBusy = ref(false);
const compareAdviceErr = ref("");

const channelNames: Record<string, string> = {
  semantic: "语义召回",
  skill: "技能召回",
  city: "城市召回",
  quality: "质量召回",
};

function scoreTone(score: number) {
  if (score >= 68) return "high";
  if (score >= 45) return "mid";
  return "low";
}

function togglePick(id: number) {
  const idx = pickedIds.value.indexOf(id);
  if (idx >= 0) {
    pickedIds.value.splice(idx, 1);
  } else if (pickedIds.value.length < 3) {
    pickedIds.value.push(id);
  }
}

const pickedJobs = computed(() => {
  const map = new Map<number, RankedCandidate>();
  for (const item of ranked.value) map.set(item.id, item);
  return pickedIds.value
    .map((id) => map.get(id))
    .filter((x): x is RankedCandidate => Boolean(x));
});

async function openCompare() {
  if (!person || pickedIds.value.length < 2) return;
  compareBusy.value = true;
  compareError.value = "";
  compareAdvice.value = null;
  compareAdviceErr.value = "";
  compareOpen.value = true;
  await nextTick();
  compareDialog.value?.showModal();
  try {
    const res = await request<CompareResult>("/api/recommendations/compare", {
      method: "POST",
      body: JSON.stringify({
        profile: person,
        job_ids: pickedIds.value,
        strategy: strategy.value,
        personalize: personalize.value,
      }),
    });
    compareData.value = res;
    compareText.value = res.advice_preview || "";
  } catch (e) {
    compareError.value = String(e);
  } finally {
    compareBusy.value = false;
  }
}

let compareBackdropDown = false;
function isOutsideCompare(e: MouseEvent) {
  const el = compareDialog.value;
  if (!el || e.target !== el) return false;
  const r = el.getBoundingClientRect();
  return (
    e.clientX < r.left ||
    e.clientX > r.right ||
    e.clientY < r.top ||
    e.clientY > r.bottom
  );
}
function onComparePointerDown(e: PointerEvent) {
  compareBackdropDown = isOutsideCompare(e);
}
function onCompareBackdropClick(e: MouseEvent) {
  const shouldClose = compareBackdropDown && isOutsideCompare(e);
  compareBackdropDown = false;
  if (shouldClose) closeCompare();
}

function closeCompare() {
  compareDialog.value?.close();
  compareOpen.value = false;
}

async function runCompareAdvice() {
  if (!confirm("确认将上方对比文本发送给已配置的模型？可能产生费用。")) return;
  compareAdviceBusy.value = true;
  compareAdviceErr.value = "";
  try {
    compareAdvice.value = await request("/api/recommendations/compare/advice", {
      method: "POST",
      body: JSON.stringify({ text: compareText.value, consent: true }),
    });
  } catch (e) {
    compareAdviceErr.value = String(e);
  } finally {
    compareAdviceBusy.value = false;
  }
}

async function load() {
  if (!person) return;
  const current = ++version;
  loading.value = true;
  error.value = "";
  try {
    if (strategy.value === "multi_stage" || strategy.value === "ltr") {
      try {
        const res = await request<{items:RankedCandidate[];feedback_count:number;meta:RankMeta}>("/api/recommendations/rank", {
          method: "POST",
          body: JSON.stringify({
            profile: person,
            strategy: strategy.value,
            personalize: personalize.value,
            log_run: true,
          }),
        });
        if (current !== version) return;
        serverRanked.value = res.items || [];
        feedbackCount.value = res.feedback_count ?? 0;
        meta.value = res.meta || null;
        return;
      } catch (e) {
        if (current !== version) return;
        if (!(e instanceof ApiError) || (e.status !== 404 && e.status < 500)) throw e;
        // Only fall back when the ranking endpoint itself is unavailable.
      }
    }
    const data = await request<{items:Candidate[];feedback?:Feedback[]}>("/api/recommendations");
    if (current !== version) return;
    rawList.value = data.items;
    feedback.value = data.feedback || [];
    feedbackCount.value = feedback.value.length;
    meta.value = null;
  } catch (e) {
    if (current === version) error.value = String(e);
  } finally {
    if (current === version) loading.value = false;
  }
}

watch(
  [() => props.revision, strategy, personalize],
  () => {
    if (
      strategy.value === "multi_stage" ||
      strategy.value === "ltr" ||
      !rawList.value.length
    ) {
      load();
    }
  },
  { immediate: true },
);

const ranked = computed<RankedCandidate[]>(() => {
  if (!person) return [];
  if ((strategy.value === "multi_stage" || strategy.value === "ltr") && meta.value) {
    return serverRanked.value;
  }
  return rank(
    rawList.value,
    person,
    strategy.value !== "basic" ? (personalize.value ? feedback.value : []) : undefined,
  );
});

const count = computed(
  () => ranked.value.filter((j) => j.match.blocked.length).length,
);

const visible = computed(() => {
  const seen = new Set<string>();
  return ranked.value.filter((j) => {
    if (Boolean(j.match.blocked.length) !== conflicts.value) return false;
    if (
      !conflicts.value &&
      strict.value &&
      person?.roles &&
      j.match.checks.includes("缺少岗位方向依据")
    )
      return false;
    if (cat.value && j.category !== cat.value) return false;
    if (
      ![j.title, j.company, j.location, ...j.tags]
        .join(" ")
        .toLowerCase()
        .includes(query.value.toLowerCase())
    )
      return false;
    const k = [j.company, j.title, j.location, j.deadline, j.publish_date].join(
      "|",
    );
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
});

watch(
  [cat, query, strict, conflicts, strategy, personalize],
  () => (limit.value = 12),
);
</script>
<template>
  <section class="rec">
    <div class="heading">
      <div>
        <h2>
          为你推荐
          <small v-if="person && !loading">{{ visible.length }} 条匹配</small>
        </h2>
        <small v-if="person">点击卡片查看详情，勾选 2–3 个岗位右侧「对比」按钮可横向对比</small>
      </div>
      <button type="button" @click="$emit('profile')">
        <SlidersHorizontal />调整画像
      </button>
    </div>
    <div class="empty" v-if="!person">
      请先保存意向岗位、技能、专业、城市或类别<button
        class="primary"
        @click="$emit('profile')"
      >
        完善个人画像
      </button>
    </div>
    <template v-else>
      <div class="pref">
        <div class="pref-top">
          <div>
            <b>{{ person.roles || person.major || "个人偏好" }}</b>
            <small>{{
              [
                person.degree,
                person.graduation ? person.graduation + " 届" : "",
                person.cities,
                person.channel,
              ]
                .filter(Boolean)
                .join(" · ")
            }}</small>
          </div>
          <label v-if="strategy !== 'basic'" class="pref-toggle">
            <input type="checkbox" v-model="personalize" />
            <span>参考投递偏好（{{ feedbackCount }} 条）</span>
          </label>
        </div>

        <div class="strategy" role="group" aria-label="排序策略">
          <button
            :aria-pressed="strategy === 'multi_stage'"
            @click="strategy = 'multi_stage'"
          >
            多路精排
          </button>
          <button
            :aria-pressed="strategy === 'ltr'"
            @click="strategy = 'ltr'"
          >
            LTR 精排
          </button>
          <button
            :aria-pressed="strategy === 'semantic'"
            @click="strategy = 'semantic'"
          >
            语义混排
          </button>
          <button
            :aria-pressed="strategy === 'basic'"
            @click="strategy = 'basic'"
          >
            基础排序
          </button>
        </div>

        <div
          v-if="(strategy === 'multi_stage' || strategy === 'ltr') && meta"
          class="engine-bar"
        >
          <span>模型 {{ meta.embedding_model }}</span>
          <span
            >向量缓存 {{ meta.cache_hits }} 命中 / {{ meta.cache_misses }} 新增</span
          >
          <span>{{ meta.elapsed_ms }} ms</span>
          <span v-if="strategy === 'ltr'">
            {{
              meta.ltr_calibrated
                ? "已应用 LTR 校准权重"
                : "LTR 使用先验权重（监控页可训练）"
            }}
          </span>
          <span v-if="meta.channel_counts">
            召回：语义 {{ meta.channel_counts.semantic || 0 }} · 技能
            {{ meta.channel_counts.skill || 0 }} · 城市
            {{ meta.channel_counts.city || 0 }} · 质量
            {{ meta.channel_counts.quality || 0 }}
          </span>
        </div>

        <details>
          <summary>如何排序（V1.6/V1.7 多路召回与 LTR 精排）</summary>
          <p>
            <b>多路精排（V1.6）</b>：服务端增量维护 SQLite 向量缓存（优先可选中文 BGE，离线自动回退 128 维概念+子词向量），并行执行方向/语义、技能、城市、公告完整度四路召回，经方向门控 RRF 融合精排。
          </p>
          <p>
            <b>LTR 精排（V1.7）</b>：在「系统设置 → 监控与评测」中根据你的投递状态与显式反馈（准确/不匹配）执行 L2 先验锚定 Pairwise LTR 权重校准。
          </p>
          <p>
            <b>语义混排（V1.5）</b>与<b>基础排序（V1.4）</b>在浏览器本地计算，方便直接对比。勾选 2–3 个岗位右侧的「对比」即可开启跨岗位横向对比矩阵。得分仅表示候选池内相对排序，不代表录用概率。
          </p>
        </details>
      </div>

      <div class="filters">
        <div class="tabs">
          <button :class="{ active: !conflicts }" @click="conflicts = false">
            推荐排序
          </button>
          <button :class="{ active: conflicts }" @click="conflicts = true">
            条件冲突 {{ count }}
          </button>
        </div>
        <div class="search">
          <input
            type="search"
            v-model.trim="query"
            placeholder="搜索岗位、单位、地区"
          /><select v-model="cat" aria-label="推荐类别">
            <option value="">全部类别</option>
            <option v-for="c in categories">{{ c }}</option>
          </select>
        </div>
        <label v-if="!conflicts && person.roles" class="inline-check">
          <input v-model="strict" type="checkbox" />
          <span>只看有方向或技能依据的岗位</span>
        </label>
      </div>

      <RequestState v-if="loading || error || !visible.length"
        :loading="loading" :error="error" loading-text="正在匹配岗位…"
        :empty-text="conflicts ? '暂未发现明确的条件冲突' : '没有符合当前筛选的岗位，可放宽条件或完善画像。'"
        @retry="load" />
      <div v-else class="rec-list">
        <article
          v-for="j in visible.slice(0, limit)"
          :key="j.id"
          class="rec-card"
          :class="{ selected: pickedIds.includes(j.id) }"
        >
          <div class="body">
            <button class="row" @click="$emit('open', j)">
              <b>{{ j.title }}</b><ChevronRight />
            </button>
            <small class="subline">
              {{ j.company }} · {{ j.location || "地点待定" }} ·
              <span
                :class="{
                  hot:
                    j.days_left != null &&
                    j.days_left >= 0 &&
                    j.days_left <= 7,
                }"
                >{{ due(j) }}</span
              >
            </small>
            <div class="chips" v-if="j.match.recall_hits?.length">
              <span class="ch" v-for="ch in j.match.recall_hits" :key="ch">
                {{ channelNames[ch] || ch
                }}<template
                  v-if="
                    j.match.channels && (j.match.channels as any)[ch]?.rank
                  "
                >
                  #{{ (j.match.channels as any)[ch].rank }}</template
                >
              </span>
            </div>
            <div class="chips">
              <span v-for="s in j.match.reasons.slice(0, 3)">{{ s }}</span>
            </div>
            <small v-if="conflicts" class="hot">{{
              j.match.blocked.join("，")
            }}</small>
            <small v-else-if="j.match.checks.length" class="check-hint">
              {{ j.match.checks[0] }} · 共 {{ j.match.checks.length }} 项待核对
            </small>
          </div>
          <div class="score">
            <div class="score-pill" :class="scoreTone(j.match.score)">
              <strong>{{ j.match.score }}</strong>
              <span>匹配分</span>
            </div>
            <div class="score-acts">
              <button
                class="mark"
                :aria-label="
                  j.user_status === 'saved' ? '取消想投' : '加入想投'
                "
                :class="{ chosen: j.user_status === 'saved' }"
                @click.stop="$emit('save', j)"
              >
                <Bookmark />
              </button>
              <button
                type="button"
                class="cmp-btn"
                :class="{ chosen: pickedIds.includes(j.id) }"
                :aria-pressed="pickedIds.includes(j.id)"
                :disabled="!pickedIds.includes(j.id) && pickedIds.length >= 3"
                @click.stop="togglePick(j.id)"
              >
                <Check v-if="pickedIds.includes(j.id)" class="cmp-ico" />
                {{ pickedIds.includes(j.id) ? "已选" : "对比" }}
              </button>
            </div>
          </div>
        </article>
      </div>
      <footer v-if="limit < visible.length">
        <button @click="limit += 12">加载更多（剩余 {{ visible.length - limit }} 条）</button>
      </footer>

      <!-- Sticky Floating Multi-Job Compare Dock -->
      <div class="compare-dock" v-if="pickedIds.length">
        <div class="dock-left">
          <div class="dock-title">
            <Scale />
            <b>已选 {{ pickedIds.length }} / 3 个岗位</b>
            <small v-if="pickedIds.length < 2">请再勾选 1–2 个岗位即可对比</small>
          </div>
          <div class="dock-pills">
            <span v-for="item in pickedJobs" :key="item.id" class="dock-pill">
              {{ item.title.slice(0, 14) }}{{ item.title.length > 14 ? "…" : "" }}
              <button
                type="button"
                class="dock-x"
                :aria-label="'移除 ' + item.title"
                @click="togglePick(item.id)"
              >
                <X />
              </button>
            </span>
          </div>
        </div>
        <div class="dock-acts">
          <button
            type="button"
            class="primary"
            :disabled="pickedIds.length < 2"
            @click="openCompare"
          >
            <Scale />横向对比
          </button>
          <button type="button" @click="pickedIds = []">清空</button>
        </div>
      </div>
    </template>

    <!-- V1.7 Centered Wide Multi-Job Comparison Modal -->
    <dialog
      v-if="compareOpen"
      ref="compareDialog"
      class="cmp-dialog"
      @close="compareOpen = false"
      @pointerdown="onComparePointerDown"
      @click="onCompareBackdropClick"
    >
      <div class="cmp-card">
        <div class="heading">
          <div>
            <h2>跨岗位横向对比矩阵</h2>
            <small>本地零费用结构化对比 · 仅在展开确认后调用模型</small>
          </div>
          <button type="button" aria-label="关闭对比" @click="closeCompare">
            <X />
          </button>
        </div>
        <p v-if="compareBusy" class="empty">正在生成横向对比…</p>
        <p v-else-if="compareError" class="hot">{{ compareError }}</p>
        <template v-else-if="compareData">
          <div class="cmp-grid">
            <div
              class="cmp-col"
              v-for="item in compareData.items"
              :key="item.id"
            >
              <div class="cmp-badges">
                <span
                  v-if="item.id === compareData.highlights.best_score_id"
                  class="badge-win"
                  >最高匹配</span
                >
                <span
                  v-if="item.id === compareData.highlights.earliest_deadline_id"
                  class="badge-urg"
                  >最早截止</span
                >
                <span
                  v-if="item.id === compareData.highlights.highest_quality_id"
                  class="badge-qual"
                  >信息最全</span
                >
              </div>
              <b class="cmp-title">{{ item.title }}</b>
              <small>{{ item.company }} · {{ item.location || "地点待定" }}</small>
              <div class="cmp-kpis">
                <div>
                  <small>匹配分</small>
                  <strong>{{ item.match.score }}</strong>
                </div>
                <div>
                  <small>完整度</small>
                  <strong>{{ item.match.quality_score ?? "—" }}</strong>
                </div>
                <div>
                  <small>截止</small>
                  <span class="cmp-due">{{ due(item) }}</span>
                </div>
              </div>
              <p><b>加分依据：</b>{{ item.match.reasons.join("；") || "无" }}</p>
              <p v-if="item.match.gaps.length">
                <b>画像未列技能：</b>{{ item.match.gaps.join("、") }}
              </p>
              <p v-if="item.match.checks.length">
                <b>待核实：</b>{{ item.match.checks.slice(0, 4).join("；") }}
              </p>
            </div>
          </div>
          <div
            v-if="compareData.highlights.common_gaps.length"
            class="cmp-common"
          >
            <b>共同待补强技能：</b>{{ compareData.highlights.common_gaps.join("、") }}
          </div>
          <details class="cmp-ai">
            <summary>AI 跨岗位决策与备考建议（需确认后发送）</summary>
            <small>不含姓名与求职备注，请核对下方内容后发送。</small>
            <textarea
              aria-label="跨岗位对比提示词"
              rows="6"
              v-model="compareText"
              maxlength="5000"
              :disabled="compareAdviceBusy"
            />
            <button
              type="button"
              class="primary"
              :disabled="compareAdviceBusy || compareText.length < 4"
              @click="runCompareAdvice"
            >
              <Sparkles />{{
                compareAdviceBusy ? "正在生成…" : "确认并生成对比建议"
              }}
            </button>
            <small v-if="compareAdviceErr" class="hot">{{
              compareAdviceErr
            }}</small>
            <div v-if="compareAdvice" class="cmp-res">
              <p><b>投递优先级：</b>{{ compareAdvice.ranking }}</p>
              <p><b>核心差异：</b>{{ compareAdvice.differences }}</p>
              <p><b>备考计划：</b>{{ compareAdvice.prep_plan }}</p>
            </div>
          </details>
        </template>
      </div>
    </dialog>
  </section>
</template>
<style scoped>
.pref {
  padding: 18px 22px;
  background: linear-gradient(135deg, #f5f8ff 0%, #f0f9ff 100%);
  border-bottom: 1px solid #e1ebff;
  overflow-wrap: anywhere;
}
.pref-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}
.pref-top b {
  font-size: 16px;
  color: var(--ink);
}
.pref-toggle,
.inline-check {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
  color: var(--ink-2);
  cursor: pointer;
}
.pref-toggle input,
.inline-check input {
  width: 16px;
  height: 16px;
  margin: 0;
  accent-color: var(--blue);
}
.strategy {
  display: inline-flex;
  flex-wrap: wrap;
  background: rgba(255, 255, 255, 0.9);
  border: 1px solid #dbe5f7;
  border-radius: 11px;
  padding: 3px;
  margin: 12px 0 8px;
  gap: 3px;
  max-width: 100%;
}
.strategy button {
  font-size: 13px;
  padding: 7px 12px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #475569;
}
.strategy button[aria-pressed="true"] {
  color: white;
  background: var(--blue);
  box-shadow: 0 2px 6px rgba(37, 99, 235, 0.25);
}
.engine-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  margin-top: 8px;
  padding: 8px 12px;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.85);
  border: 1px solid #e2ecff;
  font-size: 12px;
  color: #475569;
}
.engine-bar span {
  font-variant-numeric: tabular-nums;
}
summary {
  font-size: 13px;
  color: var(--blue);
  margin-top: 8px;
  font-weight: 500;
}
p {
  margin-top: 8px;
}
.search {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 8px;
}

/* Card-based Recommendation Feed */
.rec-list {
  display: grid;
  gap: 12px;
  padding: 16px 20px 20px;
}
.rec-card {
  margin: 0;
  padding: 16px 18px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
  transition:
    border-color 0.16s ease,
    box-shadow 0.16s ease,
    background 0.16s ease;
}
.rec-card:hover {
  border-color: #c2d4fd;
  box-shadow: 0 6px 18px rgba(37, 99, 235, 0.08);
  background: var(--surface);
}
.rec-card.selected {
  border-color: var(--blue);
  background: #f5f9ff;
  box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.16);
}
.subline {
  margin-top: 4px;
}
.check-hint {
  color: #64748b;
  font-size: 12px;
}
.chips {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin: 8px 0 0;
}
.chips span {
  background: var(--teal-soft);
  color: var(--teal);
  padding: 3px 9px;
  border-radius: 7px;
  font-size: 12px;
  font-weight: 500;
}
.chips span.ch {
  background: #eef2ff;
  color: #3730a3;
}

/* Right Score & Actions Column */
.score {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  min-width: 74px;
  flex: none;
}
.score-pill {
  width: 68px;
  padding: 6px 4px;
  border-radius: 12px;
  text-align: center;
  background: #eff6ff;
  border: 1px solid #dbeafe;
}
.score-pill.high {
  background: #ecfdf5;
  border-color: #bbf7d0;
}
.score-pill.high strong {
  color: #059669;
}
.score-pill.mid strong {
  color: var(--blue);
}
.score-pill.low {
  background: #f8fafc;
  border-color: #e2e8f0;
}
.score-pill.low strong {
  color: #475569;
}
.score-pill strong {
  font-size: 22px;
  line-height: 1.1;
  margin: 0;
}
.score-pill span {
  display: block;
  font-size: 11px;
  color: var(--muted);
  margin-top: 2px;
}
.score-acts {
  display: flex;
  align-items: center;
  gap: 4px;
}
.rec .cmp-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 12px;
  padding: 5px 9px;
  border-radius: 8px;
  border: 1px solid #cbd5e1;
  background: var(--surface);
  color: #334155;
  white-space: nowrap;
}
.rec .cmp-btn:hover:not(:disabled) {
  border-color: var(--blue);
  color: var(--blue);
  background: var(--blue-soft);
}
.rec .cmp-btn.chosen,
.rec .cmp-btn.chosen:hover:not(:disabled) {
  background: var(--blue);
  border-color: var(--blue);
  color: white;
}
.cmp-ico {
  width: 13px;
  height: 13px;
}
.row {
  width: 100%;
  justify-content: space-between;
}
.rec .heading button {
  padding: 8px 12px;
  font-size: 13px;
}

/* Sticky Bottom Compare Dock */
.compare-dock {
  position: sticky;
  bottom: 14px;
  z-index: 15;
  margin: 0 20px 18px;
  padding: 12px 16px;
  border-radius: 14px;
  background: #0f172a;
  color: #f8fafc;
  box-shadow: 0 14px 36px rgba(15, 23, 42, 0.28);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
}
.dock-left {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  flex: 1;
}
.dock-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13.5px;
}
.dock-title small {
  color: #94a3b8;
  margin: 0;
}
.dock-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.dock-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  padding: 3px 8px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.12);
  color: #e2e8f0;
}
.dock-x {
  border: none;
  background: transparent;
  color: #cbd5e1;
  padding: 0;
  width: 16px;
  height: 16px;
}
.dock-x svg {
  width: 12px;
  height: 12px;
}
.dock-acts {
  display: flex;
  align-items: center;
  gap: 8px;
}
.dock-acts button:not(.primary) {
  background: rgba(255, 255, 255, 0.12);
  border-color: rgba(255, 255, 255, 0.18);
  color: white;
}

/* Centered Wide Comparison Modal (overrides global right-drawer dialog rule) */
.rec dialog.cmp-dialog {
  inset: 0;
  margin: auto;
  width: min(960px, calc(100vw - 24px));
  max-width: calc(100vw - 24px);
  height: fit-content;
  max-height: min(88dvh, 840px);
  border: 1px solid var(--line);
  border-radius: 18px;
  padding: 0;
  box-shadow: var(--shadow-lg);
  overflow: auto;
}
.cmp-card {
  padding: 20px 22px;
  display: grid;
  gap: 14px;
  overflow-wrap: anywhere;
}
.cmp-card .heading {
  padding: 0 0 14px;
}
.cmp-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr));
  gap: 12px;
}
.cmp-col {
  background: #f8fafc;
  border: 1px solid var(--line);
  padding: 14px;
  border-radius: 12px;
  font-size: 13px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.cmp-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.badge-win,
.badge-urg,
.badge-qual {
  font-size: 11px;
  font-weight: 650;
  padding: 2px 7px;
  border-radius: 999px;
}
.badge-win {
  background: #dcfce7;
  color: #15803d;
}
.badge-urg {
  background: #fee2e2;
  color: #b91c1c;
}
.badge-qual {
  background: #dbeafe;
  color: #1d4ed8;
}
.cmp-title {
  font-size: 14.5px;
  color: var(--ink);
  line-height: 1.4;
}
.cmp-kpis {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 6px;
  padding: 8px;
  border-radius: 9px;
  background: white;
  border: 1px solid var(--line-soft);
  text-align: center;
}
.cmp-kpis strong {
  font-size: 18px;
  margin-top: 2px;
  color: var(--blue);
}
.cmp-due {
  display: block;
  font-size: 12px;
  font-weight: 600;
  margin-top: 4px;
  color: var(--ink-2);
}
.cmp-common {
  padding: 10px 12px;
  border-radius: 10px;
  background: #fffbeb;
  border: 1px solid #fde68a;
  font-size: 13px;
  color: #92400e;
}
.cmp-ai {
  border-top: 1px solid var(--line-soft);
  padding-top: 10px;
}
.cmp-ai textarea {
  width: 100%;
  margin: 8px 0;
}
.cmp-res {
  background: var(--blue-soft);
  border: 1px solid #dbeafe;
  padding: 12px;
  border-radius: 10px;
  font-size: 13px;
  margin-top: 10px;
}

@media (max-width: 680px) {
  .pref {
    padding: 14px;
  }
  .rec-list {
    padding: 12px;
  }
  .rec-card {
    padding: 13px;
  }
  .compare-dock {
    margin: 0 12px 14px;
    bottom: 72px;
    padding: 10px 12px;
  }
  .score {
    min-width: 64px;
  }
  .score-pill {
    width: 60px;
  }
}
</style>
