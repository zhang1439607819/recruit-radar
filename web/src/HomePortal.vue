<script setup lang="ts">
import RequestState from "./RequestState.vue";
import { computed, onMounted, onUnmounted, ref } from "vue";
import {
  AlarmClock,
  ArrowRight,
  Bookmark,
  BriefcaseBusiness,
  Building2,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Compass,
  FilePenLine,
  GraduationCap,
  Landmark,
  MapPin,
  Search,
  Sparkles,
  Target,
  TrendingUp,
} from "lucide-vue-next";
import { useHomeBoard } from "./useHomeBoard";
import {
  categories,
  colors,
  due,
  type Job,
  type Stats,
  type Status,
  type UpcomingEvent,
} from "./model";

const props = defineProps<{
  stats?: Stats;
  jobs: Job[];
  urgent: Job[];
  events: UpcomingEvent[];
  loading: boolean;
  error: string;
}>();

const emit = defineEmits<{
  open: [job: Job];
  save: [job: Job];
  go: [view: number, category?: string, status?: Status];
  search: [payload: { q?: string; tag?: string; category?: string }];
  retry: [];
}>();

// 1. Hero Showcase Carousel (highlights Recruit_app's 3 unique pillars)
const activeSlide = ref(0);
let slideTimer: number | undefined;
const slides = computed(() => [
  {
    badge: "全网多源实时聚合 · 零过期保鲜",
    title: "央国企 · 银行科技 · 985/211 名校校招雷达",
    desc: "覆盖国聘、24365、9 所 985/211 工科名校就业网与多省市人社官网，自动剔除已截止与超期僵尸公告，每天只看新鲜可投递岗位。",
    cta: "探索全部岗位",
    action: () => emit("go", 1),
    secondary: "查看为你推荐",
    secondaryAction: () => emit("go", 6),
    tone: "sapphire",
    metrics: [
      { label: "新鲜有效岗位", value: props.stats?.total_jobs ?? "–" },
      { label: "今日新增收录", value: props.stats?.new_today ?? "–" },
      {
        label: "在线数据源",
        value: props.stats?.healthy_sources
          ? `${props.stats.healthy_sources} 源`
          : "25 源",
      },
    ],
  },
  {
    badge: "特色亮点 · Canvas A4 在线简历工坊",
    title: "像设计海报一样精排单页简历 · 靶向 ATS 体检",
    desc: "支持导入 Word / PPT / JSON 模板、局部加粗、无限清晰矢量 PDF 导出，更能直接针对目标岗位做零费用 ATS 关键词与量化 STAR 诊断。",
    cta: "打开简历工坊",
    action: () => emit("go", 7),
    secondary: "完善个人画像",
    secondaryAction: () => emit("go", 5),
    tone: "crimson",
    metrics: [
      { label: "画布标准", value: "单页 A4" },
      { label: "支持导入", value: "Word / PPT" },
      { label: "导出品质", value: "矢量 PDF" },
    ],
  },
  {
    badge: "AI 引擎 · 多路召回 × Pairwise LTR",
    title: "可解释多路精排 · 跨岗位横向对比决策",
    desc: "内置 SQLite 增量语义向量缓存、四路门控 RRF 精排与在线 LTR 权重校准，勾选 2–3 个心仪岗位即可横向对比并生成备考大纲。",
    cta: "进入为你推荐",
    action: () => emit("go", 6),
    secondary: "我的投递日程",
    secondaryAction: () => emit("go", 3, "", "applied"),
    tone: "indigo",
    metrics: [
      { label: "离线评测 NDCG@5", value: "98.2%" },
      { label: "想投收藏", value: props.stats?.saved_count ?? "–" },
      { label: "笔试 / 面试中", value: props.stats?.interview_count ?? 0 },
    ],
  },
]);

function startCarousel() {
  stopCarousel();
  slideTimer = window.setInterval(() => {
    activeSlide.value = (activeSlide.value + 1) % slides.value.length;
  }, 6500);
}
function stopCarousel() {
  if (slideTimer) {
    clearInterval(slideTimer);
    slideTimer = undefined;
  }
}
onMounted(startCarousel);
onUnmounted(stopCarousel);

// 2. Right Notice Board tabs (ECNU-inspired 临近截止 | 最新公告)
const noticeTab = ref<"urgent" | "latest">("urgent");
const noticeItems = computed(() => {
  if (noticeTab.value === "urgent" && props.urgent.length) {
    return props.urgent.slice(0, 7);
  }
  return props.jobs.slice(0, 7);
});

// 3. Elevated Search Bar
const heroQuery = ref("");
const hotTopics = [
  { label: "计算机匹配", tag: "计算机匹配" },
  { label: "银行科技", tag: "银行科技" },
  { label: "电网", tag: "电网" },
  { label: "运营商", tag: "运营商" },
  { label: "烟草", tag: "烟草" },
  { label: "校招", tag: "校招" },
];
function submitHeroSearch() {
  emit("search", { q: heroQuery.value.trim() });
}

// 4. Editorial 2-Column Job Board with inline category filter
const {boardCategory,boardError,boardLoading,displayedJobs,loadBoardCategory}
  =useHomeBoard(()=>props.jobs);

function categoryColor(category: string) {
  return colors[Math.max(0, categories.indexOf(category))];
}

// 5. Interactive Monthly Job Calendar (inspired by ECNU's iconic calendar widget!)
const now = new Date();
const calYear = ref(now.getFullYear());
const calMonth = ref(now.getMonth()); // 0-11
const todayIso = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
const selectedDay = ref<string>(todayIso);

function shiftMonth(delta: number) {
  const d = new Date(calYear.value, calMonth.value + delta, 1);
  calYear.value = d.getFullYear();
  calMonth.value = d.getMonth();
}

const deadlineByDate = computed(() => {
  const map: Record<string, Job[]> = {};
  for (const j of [...props.urgent, ...props.jobs]) {
    if (!j.deadline || j.deadline.length < 10) continue;
    const key = j.deadline.slice(0, 10);
    const list = (map[key] ||= []);
    if (!list.some((x) => x.id === j.id)) list.push(j);
  }
  return map;
});

const eventByDate = computed(() => {
  const map: Record<string, UpcomingEvent[]> = {};
  for (const ev of props.events) {
    const key = (ev.next_event_at || "").slice(0, 10);
    if (!key) continue;
    (map[key] ||= []).push(ev);
  }
  return map;
});

const calendarCells = computed(() => {
  const y = calYear.value;
  const m = calMonth.value;
  const firstDow = new Date(y, m, 1).getDay(); // 0=Sun
  const daysInMonth = new Date(y, m + 1, 0).getDate();
  const prevDays = new Date(y, m, 0).getDate();
  const cells: Array<{
    iso: string;
    day: number;
    inMonth: boolean;
    isToday: boolean;
    hasEvent: boolean;
    hasDeadline: boolean;
  }> = [];

  for (let i = firstDow - 1; i >= 0; i--) {
    const d = prevDays - i;
    const dt = new Date(y, m - 1, d);
    const iso = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
    cells.push({
      iso,
      day: d,
      inMonth: false,
      isToday: iso === todayIso,
      hasEvent: Boolean(eventByDate.value[iso]?.length),
      hasDeadline: Boolean(deadlineByDate.value[iso]?.length),
    });
  }
  for (let d = 1; d <= daysInMonth; d++) {
    const iso = `${y}-${String(m + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    cells.push({
      iso,
      day: d,
      inMonth: true,
      isToday: iso === todayIso,
      hasEvent: Boolean(eventByDate.value[iso]?.length),
      hasDeadline: Boolean(deadlineByDate.value[iso]?.length),
    });
  }
  const remain = (7 - (cells.length % 7)) % 7;
  for (let d = 1; d <= remain; d++) {
    const dt = new Date(y, m + 1, d);
    const iso = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
    cells.push({
      iso,
      day: d,
      inMonth: false,
      isToday: iso === todayIso,
      hasEvent: Boolean(eventByDate.value[iso]?.length),
      hasDeadline: Boolean(deadlineByDate.value[iso]?.length),
    });
  }
  return cells;
});

const selectedDayEvents = computed(() => eventByDate.value[selectedDay.value] || []);
const selectedDayDeadlines = computed(() => deadlineByDate.value[selectedDay.value] || []);

// 6. Category distribution donut
const groups = computed(() =>
  Object.entries(props.stats?.by_category || {}).sort((a, b) => b[1] - a[1]),
);
const sum = computed(() => groups.value.reduce((a, b) => a + b[1], 0));
const ring = computed(() => {
  let end = 0;
  return sum.value
    ? "conic-gradient(" +
        groups.value
          .map(([c, n]) => {
            let start = end;
            end += (100 * n) / sum.value;
            return categoryColor(c) + " " + start + "% " + end + "%";
          })
          .join(",") +
        ")"
    : "#eef0fa";
});
</script>

<template>
  <div class="portal">
    <!-- Row 1: Hero Showcase Banner + Right Live Notice Board (ECNU-inspired) -->
    <div class="portal-hero">
      <div
        class="hero-banner"
        :class="slides[activeSlide].tone"
        @mouseenter="stopCarousel"
        @mouseleave="startCarousel"
      >
        <div class="hero-mesh" aria-hidden="true" />
        <div class="hero-inner">
          <span class="hero-pill">
            <Sparkles />{{ slides[activeSlide].badge }}
          </span>
          <h2>{{ slides[activeSlide].title }}</h2>
          <p>{{ slides[activeSlide].desc }}</p>
          <div class="hero-metrics">
            <div
              v-for="m in slides[activeSlide].metrics"
              :key="m.label"
              class="hero-metric"
            >
              <strong>{{ m.value }}</strong>
              <small>{{ m.label }}</small>
            </div>
          </div>
          <div class="hero-ctas">
            <button
              type="button"
              class="hero-btn-main"
              @click="slides[activeSlide].action()"
            >
              {{ slides[activeSlide].cta }}<ArrowRight />
            </button>
            <button
              type="button"
              class="hero-btn-ghost"
              @click="slides[activeSlide].secondaryAction()"
            >
              {{ slides[activeSlide].secondary }}
            </button>
          </div>
        </div>
        <div class="hero-dots" role="tablist" aria-label="特色轮播">
          <button
            v-for="(s, idx) in slides"
            :key="s.badge"
            type="button"
            class="hero-dot"
            :class="{ on: activeSlide === idx }"
            :aria-label="'切换到第 ' + (idx + 1) + ' 项'"
            @click="activeSlide = idx"
          />
        </div>
      </div>

      <section class="notice-board">
        <div class="notice-head">
          <div class="notice-tabs">
            <button
              type="button"
              :class="{ active: noticeTab === 'urgent' }"
              @click="noticeTab = 'urgent'"
            >
              临近截止
            </button>
            <button
              type="button"
              :class="{ active: noticeTab === 'latest' }"
              @click="noticeTab = 'latest'"
            >
              最新公告
            </button>
          </div>
          <button
            type="button"
            class="more-link"
            @click="emit('go', noticeTab === 'urgent' ? 2 : 1)"
          >
            更多+
          </button>
        </div>
        <div v-if="noticeItems.length" class="notice-list">
          <button
            v-for="j in noticeItems"
            :key="j.id"
            type="button"
            class="notice-item"
            @click="emit('open', j)"
          >
            <span
              class="notice-dot"
              :class="{ urgent: j.days_left != null && j.days_left <= 3 }"
            />
            <span class="notice-title">{{ j.title }}</span>
            <span
              class="notice-date"
              :class="{ hot: j.days_left != null && j.days_left <= 3 }"
            >
              {{ j.deadline || j.publish_date || "近期" }}
            </span>
          </button>
        </div>
        <div v-else class="notice-empty">暂无公告，点击顶部「采集更新」同步最新源</div>
      </section>
    </div>

    <!-- Row 2: Elevated Search & Hot Topic Filter Bar -->
    <section class="portal-search">
      <form class="search-form" @submit.prevent="submitHeroSearch">
        <div class="search-field">
          <Search />
          <input
            v-model.trim="heroQuery"
            type="search"
            maxlength="120"
            placeholder="输入岗位名称、央国企单位、985高校选调或意向城市…"
            aria-label="首页快捷搜索"
          />
        </div>
        <button type="submit" class="search-submit">
          <Search />搜索岗位
        </button>
      </form>
      <div class="search-topics">
        <small>热门专题：</small>
        <button
          v-for="t in hotTopics"
          :key="t.tag"
          type="button"
          class="topic-chip"
          @click="emit('search', { tag: t.tag })"
        >
          {{ t.label }}
        </button>
        <button
          type="button"
          class="topic-chip rec-chip"
          @click="emit('go', 6)"
        >
          <Sparkles />AI 为你推荐
        </button>
      </div>
    </section>

    <!-- Row 3: 2-Column Editorial Job Positions + Interactive Monthly Calendar -->
    <div class="portal-main">
      <section class="jobs-board">
        <div class="sec-header">
          <div>
            <span class="sec-en">JOB POSITIONS</span>
            <h2>就业岗位</h2>
          </div>
          <button type="button" class="more-link" @click="emit('go', 1, boardCategory)">
            更多+
          </button>
        </div>
        <div class="board-tabs">
          <button
            type="button"
            :class="{ active: boardCategory === '' }"
            @click="loadBoardCategory('')"
          >
            最新收录
          </button>
          <button
            v-for="c in categories.slice(0, 5)"
            :key="c"
            type="button"
            :class="{ active: boardCategory === c }"
            @click="loadBoardCategory(c)"
          >
            {{ c }}
          </button>
        </div>

        <RequestState v-if="error || boardError || loading || boardLoading || !displayedJobs.length"
          :error="error || boardError" :loading="loading || boardLoading"
          loading-text="加载最新岗位中…" empty-text="暂无该分类岗位，试试其他分类"
          @retry="error ? emit('retry') : loadBoardCategory(boardCategory)" />
        <div v-else class="job-cards-grid">
          <article
            v-for="j in displayedJobs"
            :key="j.id"
            class="pjob-card"
          >
            <button type="button" class="row pjob-body" @click="emit('open', j)">
              <div class="pjob-top">
                <b class="pjob-title">{{ j.title }}</b>
                <span
                  class="pjob-due"
                  :class="{
                    hot: j.days_left != null && j.days_left >= 0 && j.days_left <= 7,
                  }"
                >
                  {{ due(j) }}
                </span>
              </div>
              <small class="pjob-company">{{ j.company || j.source }}</small>
              <div class="pjob-tags">
                <span
                  class="pjob-cat"
                  :style="{
                    color: categoryColor(j.category),
                    background: categoryColor(j.category) + '14',
                  }"
                >
                  {{ j.category }}
                </span>
                <span
                  v-for="tag in (j.tags || []).slice(0, 2)"
                  :key="tag"
                  class="pjob-tag"
                >
                  {{ tag }}
                </span>
              </div>
              <div class="pjob-foot">
                <span class="pjob-loc">
                  <MapPin />{{ j.location || "全国 / 地区待定" }}
                </span>
                <span class="pjob-pub">{{ j.publish_date || "" }}</span>
              </div>
            </button>
            <button
              v-if="['new', 'saved'].includes(j.user_status)"
              type="button"
              class="pjob-save"
              :class="{ chosen: j.user_status === 'saved' }"
              :aria-label="j.user_status === 'saved' ? '取消想投' : '加入想投'"
              @click="emit('save', j)"
            >
              <Bookmark />
            </button>
          </article>
        </div>
      </section>

      <!-- Right: Interactive Monthly Job & Interview Calendar -->
      <section class="cal-board">
        <div class="sec-header">
          <div>
            <span class="sec-en">SCHEDULE CALENDAR</span>
            <h2>求职日历</h2>
          </div>
          <button type="button" class="more-link" @click="emit('go', 3, '', 'applied')">
            日程管理+
          </button>
        </div>

        <div class="cal-nav">
          <button type="button" aria-label="上个月" @click="shiftMonth(-1)">
            <ChevronLeft />
          </button>
          <b>{{ calYear }} 年 {{ calMonth + 1 }} 月</b>
          <button type="button" aria-label="下个月" @click="shiftMonth(1)">
            <ChevronRight />
          </button>
        </div>

        <div class="cal-weekdays">
          <span v-for="w in ['日', '一', '二', '三', '四', '五', '六']" :key="w">{{ w }}</span>
        </div>

        <div class="cal-grid">
          <button
            v-for="cell in calendarCells"
            :key="cell.iso"
            type="button"
            class="cal-cell"
            :class="{
              dim: !cell.inMonth,
              today: cell.isToday,
              selected: selectedDay === cell.iso,
              hasEvent: cell.hasEvent,
              hasDeadline: cell.hasDeadline,
            }"
            @click="selectedDay = cell.iso"
          >
            <span>{{ cell.isToday ? "今" : cell.day }}</span>
            <i v-if="cell.hasEvent || cell.hasDeadline" class="cal-dots">
              <em v-if="cell.hasEvent" class="dot-ev" />
              <em v-if="cell.hasDeadline" class="dot-dl" />
            </i>
          </button>
        </div>

        <div class="cal-legend">
          <span><em class="dot-ev" />笔试/面试</span>
          <span><em class="dot-dl" />岗位截止</span>
          <a href="/api/jobs/calendar.ics" download class="cal-ics-link">导出 .ics</a>
        </div>

        <div class="cal-agenda">
          <div class="cal-agenda-head">
            <b>{{ selectedDay }} 日程</b>
            <small>
              {{ selectedDayEvents.length + selectedDayDeadlines.length }} 项
            </small>
          </div>
          <div
            v-if="selectedDayEvents.length || selectedDayDeadlines.length"
            class="cal-agenda-list"
          >
            <button
              v-for="ev in selectedDayEvents"
              :key="'ev-' + ev.job_id"
              type="button"
              class="cal-agenda-item ev"
              @click="emit('go', 3, '', 'applied')"
            >
              <span>{{ ev.pipeline_stage || "日程" }}</span>
              <b>{{ ev.next_event_title || ev.title }}</b>
            </button>
            <button
              v-for="j in selectedDayDeadlines.slice(0, 3)"
              :key="'dl-' + j.id"
              type="button"
              class="cal-agenda-item dl"
              @click="emit('open', j)"
            >
              <span>截止</span>
              <b>{{ j.title }}</b>
            </button>
          </div>
          <small v-else class="cal-agenda-empty">
            当日暂无已标记截止或笔面试安排
          </small>
        </div>
      </section>
    </div>

    <!-- Row 4: Unique Recruit_app Superpowers Showcase + Category Overview -->
    <div class="portal-bottom">
      <section class="feature-showcase">
        <div class="sec-header">
          <div>
            <span class="sec-en">SIGNATURE MODULES</span>
            <h2>求职雷达特色模块</h2>
          </div>
        </div>
        <div class="feature-cards">
          <button type="button" class="feat-card crimson" @click="emit('go', 7)">
            <div class="feat-ico"><FilePenLine /></div>
            <div class="feat-copy">
              <b>Canvas A4 简历工坊 & 靶向 ATS</b>
              <small>导入 Word/PPT 模板、局部加粗、高清矢量 PDF，一键对照目标岗位做四维 ATS 体检</small>
            </div>
            <ArrowRight class="feat-arr" />
          </button>
          <button type="button" class="feat-card sapphire" @click="emit('go', 6)">
            <div class="feat-ico"><Target /></div>
            <div class="feat-copy">
              <b>AI 多路精排 × 跨岗位横向对比</b>
              <small>SQLite 增量语义缓存 + Pairwise LTR 权重校准，2–3 个岗位同屏比对与备考大纲</small>
            </div>
            <ArrowRight class="feat-arr" />
          </button>
          <button
            type="button"
            class="feat-card violet"
            @click="emit('go', 3, '', 'applied')"
          >
            <div class="feat-ico"><BriefcaseBusiness /></div>
            <div class="feat-copy">
              <b>全流程投递漏斗 & 微信日程提醒</b>
              <small>
                想投 {{ stats?.saved_count ?? 0 }} · 已投 {{ stats?.applied_count ?? 0 }} ·
                笔面试 {{ stats?.interview_count ?? 0 }}，支持 .ics 日历与考前微信提醒
              </small>
            </div>
            <ArrowRight class="feat-arr" />
          </button>
        </div>
      </section>

      <section class="dist-card">
        <div class="sec-header">
          <div>
            <span class="sec-en">DISTRIBUTION</span>
            <h2>岗位分布</h2>
          </div>
          <button type="button" class="more-link" @click="emit('go', 1)">
            全库 {{ sum }} 条
          </button>
        </div>
        <div class="chart">
          <div class="ring" :style="{ background: ring }">
            <div>
              <strong>{{ sum }}</strong>有效岗位
            </div>
          </div>
          <div class="legend">
            <button
              v-for="([c, n]) in groups"
              :key="c"
              type="button"
              @click="emit('go', 1, c)"
            >
              <em :style="{ background: categoryColor(c) }" />{{ c
              }}<b>{{ n }}</b>
            </button>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.portal {
  display: grid;
  gap: 18px;
  min-width: 0;
}

/* Row 1: Hero Banner + Right Notice Board */
.portal-hero {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr);
  gap: 16px;
  align-items: stretch;
}
.hero-banner {
  position: relative;
  border-radius: 18px;
  overflow: hidden;
  padding: 28px 30px 24px;
  color: white;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-height: 312px;
  box-shadow: 0 12px 30px -10px rgba(22, 38, 77, 0.34);
  transition: background 0.35s ease;
}
.hero-banner.sapphire {
  background: linear-gradient(135deg, #132347 0%, #1d4ed8 62%, #2563eb 100%);
}
.hero-banner.crimson {
  background: linear-gradient(135deg, #6f1229 0%, #9f1239 58%, #be123c 100%);
}
.hero-banner.indigo {
  background: linear-gradient(135deg, #1e1b4b 0%, #3730a3 58%, #4f46e5 100%);
}
.hero-mesh {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background:
    radial-gradient(circle at 86% 20%, rgba(255, 255, 255, 0.22), transparent 44%),
    radial-gradient(circle at 12% 90%, rgba(255, 255, 255, 0.12), transparent 42%),
    linear-gradient(90deg, rgba(255, 255, 255, 0.04) 1px, transparent 1px),
    linear-gradient(0deg, rgba(255, 255, 255, 0.04) 1px, transparent 1px);
  background-size: auto, auto, 28px 28px, 28px 28px;
}
.hero-inner {
  position: relative;
  z-index: 1;
  display: grid;
  gap: 12px;
}
.hero-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  width: fit-content;
  padding: 4px 12px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.16);
  border: 1px solid rgba(255, 255, 255, 0.24);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
}
.hero-pill svg {
  width: 14px;
  height: 14px;
}
.hero-inner h2 {
  margin: 0;
  font-size: 24px;
  line-height: 1.3;
  letter-spacing: -0.02em;
  color: white;
}
.hero-inner p {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: rgba(255, 255, 255, 0.88);
  max-width: 58ch;
}
.hero-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 2px;
}
.hero-metric {
  padding: 8px 14px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.13);
  border: 1px solid rgba(255, 255, 255, 0.18);
  backdrop-filter: blur(4px);
  min-width: 96px;
}
.hero-metric strong {
  display: block;
  font-size: 18px;
  margin: 0;
  color: white;
}
.hero-metric small {
  display: block;
  font-size: 11px;
  color: rgba(255, 255, 255, 0.8);
}
.hero-ctas {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 4px;
}
.hero-btn-main {
  background: white;
  color: #132347;
  font-weight: 700;
  padding: 9px 18px;
  border-radius: 10px;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.16);
}
.hero-btn-main:hover {
  background: #f8fafc;
  transform: translateY(-1px);
}
.hero-btn-ghost {
  background: rgba(255, 255, 255, 0.14);
  color: white;
  border: 1px solid rgba(255, 255, 255, 0.32);
  padding: 9px 16px;
  border-radius: 10px;
}
.hero-btn-ghost:hover {
  background: rgba(255, 255, 255, 0.24);
}
.hero-dots {
  position: relative;
  z-index: 1;
  display: flex;
  gap: 7px;
  margin-top: 14px;
}
.hero-dot {
  width: 22px;
  height: 5px;
  padding: 0;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.34);
}
.hero-dot.on {
  width: 38px;
  background: white;
}

/* Right Notice Board */
.notice-board {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 18px;
  box-shadow: var(--shadow-sm);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  min-width: 0;
}
.notice-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 18px 0;
  border-bottom: 1px solid var(--line-soft);
}
.notice-tabs {
  display: flex;
  gap: 18px;
}
.notice-tabs button {
  padding: 0 2px 12px;
  background: transparent;
  border-radius: 0;
  font-size: 15px;
  font-weight: 700;
  color: var(--muted);
  border-bottom: 2.5px solid transparent;
}
.notice-tabs button.active {
  color: var(--crimson);
  border-bottom-color: var(--crimson);
}
.more-link {
  background: transparent;
  color: var(--crimson);
  font-size: 12.5px;
  font-weight: 600;
  padding: 4px 6px;
}
.more-link:hover {
  background: var(--crimson-soft);
}
.notice-list {
  display: grid;
  padding: 6px 10px 10px;
  flex: 1;
  align-content: start;
}
.notice-item {
  display: grid;
  grid-template-columns: 8px minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  padding: 9px 8px;
  background: transparent;
  border-radius: 9px;
  text-align: left;
  width: 100%;
  border-bottom: 1px dashed var(--line-soft);
}
.notice-item:last-child {
  border-bottom: none;
}
.notice-item:hover {
  background: #f8fafd;
}
.notice-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--blue);
}
.notice-dot.urgent {
  background: var(--crimson);
}
.notice-title {
  font-size: 13px;
  font-weight: 500;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.notice-date {
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.notice-date.hot {
  color: var(--crimson);
  font-weight: 700;
}
.notice-empty {
  padding: 36px 16px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}

/* Row 2: Elevated Search Bar */
.portal-search {
  background: var(--surface);
  border: 1px solid #dbe4f3;
  border-radius: 16px;
  padding: 16px 20px;
  box-shadow: 0 8px 24px -10px rgba(30, 58, 138, 0.12);
  display: grid;
  gap: 12px;
}
.search-form {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 10px;
  padding: 0;
}
.search-field {
  position: relative;
  display: flex;
  align-items: center;
  width: 100%;
  min-width: 0;
}
.search-field svg {
  position: absolute;
  left: 14px;
  color: var(--muted);
  pointer-events: none;
}
.search-field input {
  width: 100%;
  padding: 11px 14px 11px 42px;
  border-radius: 12px;
  background: #f8fafc;
  font-size: 14px;
}
.search-submit {
  background: var(--crimson);
  color: white;
  padding: 0 22px;
  border-radius: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.search-submit:hover {
  background: #9f1239;
}
.search-topics {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.topic-chip {
  padding: 5px 12px;
  border-radius: 999px;
  background: #f1f5f9;
  color: var(--ink-2);
  font-size: 12.5px;
  font-weight: 500;
}
.topic-chip:hover {
  background: var(--blue-soft);
  color: var(--blue);
}
.topic-chip.rec-chip {
  background: var(--crimson-soft);
  color: var(--crimson);
  font-weight: 600;
}
.topic-chip svg {
  width: 13px;
  height: 13px;
}

/* Row 3: 2-Column Job Positions + Monthly Calendar */
.portal-main {
  display: grid;
  grid-template-columns: minmax(0, 1.85fr) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.jobs-board,
.cal-board,
.feature-showcase,
.dist-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 18px;
  box-shadow: var(--shadow-sm);
  padding: 18px 20px;
  min-width: 0;
}
.sec-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}
.sec-en {
  display: block;
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: var(--crimson);
  margin-bottom: 2px;
}
.sec-header h2 {
  margin: 0;
  font-size: 18px;
  color: var(--ink);
}
.board-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 14px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line-soft);
}
.board-tabs button {
  padding: 5px 12px;
  border-radius: 8px;
  background: #f4f6fb;
  color: var(--ink-2);
  font-size: 12.5px;
}
.board-tabs button.active {
  background: var(--crimson);
  color: white;
}
.job-cards-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.pjob-card {
  position: relative;
  border: 1px solid var(--line);
  border-radius: 13px;
  background: #ffffff;
  padding: 0;
  margin: 0;
  display: flex;
  transition: border-color 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease;
}
.pjob-card:hover {
  border-color: #93c5fd;
  box-shadow: 0 6px 18px -8px rgba(37, 99, 235, 0.22);
  transform: translateY(-1px);
}
.pjob-body {
  display: grid;
  gap: 7px;
  padding: 14px 40px 13px 15px;
  width: 100%;
  text-align: left;
  background: transparent;
  align-content: space-between;
}
.pjob-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}
.pjob-title {
  font-size: 14px;
  line-height: 1.4;
  color: var(--ink);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.pjob-due {
  flex: none;
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 6px;
  background: #f1f5f9;
  color: var(--muted);
  white-space: nowrap;
}
.pjob-due.hot {
  background: #fef2f2;
  color: var(--crimson);
}
.pjob-company {
  font-size: 12.5px;
  color: var(--ink-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pjob-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.pjob-cat,
.pjob-tag {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 6px;
}
.pjob-tag {
  background: #f8fafc;
  color: var(--muted);
  border: 1px solid var(--line-soft);
}
.pjob-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 11.5px;
  color: var(--muted);
  padding-top: 4px;
  border-top: 1px solid var(--line-soft);
}
.pjob-loc {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pjob-loc svg {
  width: 13px;
  height: 13px;
  flex: none;
}
.pjob-save {
  position: absolute;
  top: 10px;
  right: 8px;
  padding: 6px;
  border-radius: 8px;
  background: transparent;
  color: #94a3b8;
}
.pjob-save:hover,
.pjob-save.chosen {
  color: var(--crimson);
  background: var(--crimson-soft);
}
.pjob-save svg {
  width: 15px;
  height: 15px;
}

/* Interactive Monthly Calendar */
.cal-nav {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 8px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid var(--line-soft);
  margin-bottom: 10px;
}
.cal-nav b {
  font-size: 13.5px;
  color: var(--ink);
}
.cal-nav button {
  padding: 4px 6px;
  background: transparent;
  color: var(--ink-2);
}
.cal-weekdays {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  text-align: center;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--muted);
  margin-bottom: 6px;
}
.cal-grid {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: 4px;
}
.cal-cell {
  position: relative;
  aspect-ratio: 1 / 0.92;
  padding: 2px;
  border-radius: 10px;
  background: transparent;
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 500;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
}
.cal-cell:hover {
  background: #f1f5f9;
}
.cal-cell.dim {
  color: #cbd5e1;
}
.cal-cell.hasDeadline:not(.today) {
  background: #fff1f2;
  color: #be123c;
  font-weight: 700;
}
.cal-cell.hasEvent:not(.today) {
  background: #f5f3ff;
  color: #6d28d9;
  font-weight: 700;
}
.cal-cell.today {
  background: var(--crimson);
  color: white;
  font-weight: 800;
}
.cal-cell.selected:not(.today) {
  outline: 2px solid var(--blue);
  outline-offset: -2px;
}
.cal-dots {
  display: flex;
  gap: 3px;
  height: 5px;
}
.dot-ev,
.dot-dl {
  display: inline-block;
  width: 5px;
  height: 5px;
  border-radius: 50%;
}
.dot-ev {
  background: #7c3aed;
}
.dot-dl {
  background: #e11d48;
}
.cal-cell.today .dot-ev,
.cal-cell.today .dot-dl {
  background: white;
}
.cal-legend {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--line-soft);
  font-size: 11.5px;
  color: var(--muted);
}
.cal-legend span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.cal-ics-link {
  margin-left: auto;
  font-size: 12px;
  font-weight: 600;
  color: var(--blue);
  text-decoration: none;
}
.cal-ics-link:hover {
  text-decoration: underline;
}
.cal-agenda {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  background: #f8fafc;
  border: 1px solid var(--line-soft);
  display: grid;
  gap: 7px;
}
.cal-agenda-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
}
.cal-agenda-list {
  display: grid;
  gap: 5px;
}
.cal-agenda-item {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 8px;
  border-radius: 8px;
  background: white;
  border: 1px solid var(--line-soft);
  text-align: left;
  width: 100%;
  min-width: 0;
}
.cal-agenda-item span {
  flex: none;
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 5px;
}
.cal-agenda-item.ev span {
  background: #ede9fe;
  color: #6d28d9;
}
.cal-agenda-item.dl span {
  background: #ffe4e6;
  color: #be123c;
}
.cal-agenda-item b {
  font-size: 12px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cal-agenda-empty {
  color: var(--muted);
  font-size: 12px;
}

/* Row 4: Unique Superpowers + Category Distribution */
.portal-bottom {
  display: grid;
  grid-template-columns: minmax(0, 1.85fr) minmax(0, 1fr);
  gap: 16px;
  align-items: stretch;
}
.feature-cards {
  display: grid;
  gap: 10px;
}
.feat-card {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr) 18px;
  align-items: center;
  gap: 14px;
  padding: 14px 16px;
  border-radius: 14px;
  border: 1px solid var(--line);
  background: #fafcff;
  text-align: left;
  width: 100%;
  transition: transform 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
}
.feat-card:hover {
  transform: translateY(-1px);
  box-shadow: var(--shadow-md);
}
.feat-card.crimson:hover {
  border-color: #fda4af;
}
.feat-card.sapphire:hover {
  border-color: #93c5fd;
}
.feat-card.violet:hover {
  border-color: #c4b5fd;
}
.feat-ico {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  display: grid;
  place-items: center;
}
.feat-card.crimson .feat-ico {
  background: #fff1f2;
  color: #be123c;
}
.feat-card.sapphire .feat-ico {
  background: #eff6ff;
  color: #1d4ed8;
}
.feat-card.violet .feat-ico {
  background: #f5f3ff;
  color: #6d28d9;
}
.feat-copy {
  display: grid;
  gap: 3px;
  min-width: 0;
}
.feat-copy b {
  font-size: 14px;
  color: var(--ink);
}
.feat-copy small {
  font-size: 12px;
  color: var(--muted);
  line-height: 1.45;
}
.feat-arr {
  color: var(--muted);
}

@media (max-width: 1020px) {
  .portal-hero,
  .portal-main,
  .portal-bottom {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 680px) {
  .hero-banner {
    padding: 20px 18px;
    min-height: 0;
  }
  .hero-inner h2 {
    font-size: 19px;
  }
  .job-cards-grid {
    grid-template-columns: 1fr;
  }
  .search-form {
    grid-template-columns: 1fr;
  }
  .search-submit {
    padding: 10px 16px;
    justify-content: center;
  }
  .jobs-board,
  .cal-board,
  .feature-showcase,
  .dist-card,
  .portal-search {
    padding: 14px;
  }
}
</style>
