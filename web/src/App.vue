<script setup lang="ts">
import RequestState from "./RequestState.vue";
import { ref, computed, onUnmounted } from "vue";
import {
  UserRound,
  LayoutDashboard,
  Compass,
  AlarmClock,
  BriefcaseBusiness,
  Settings2,
  RefreshCw,
  Plus,
  Bookmark,
  Send,
  Layers,
  CalendarDays,
  ArrowRight,
  MapPin,
  Building2,
  Landmark,
  GraduationCap,
  ChevronLeft,
  ChevronRight,
  Download,
  CheckCircle2,
  FilePenLine,
} from "lucide-vue-next";
import SessionExpired from "./SessionExpired.vue";
import {account,logout,expired} from "./session";
import { api, request } from "./api";
import {
  categories,
  colors,
  pipelineStages,
  states,
  due,
  type Job,
  type UpcomingEvent,
} from "./model";
import Drawer from "./Drawer.vue";
import HomePortal from "./HomePortal.vue";
import InboxPanel from "./InboxPanel.vue";
import Recommended from "./Recommended.vue";
import Profile from "./Profile.vue";
import {useCollection} from "./useCollection";
import Settings from "./Settings.vue";
import ResumeStudio from "./ResumeStudio.vue";
import JobFilters from "./JobFilters.vue";
import { useJobRoute } from "./useJobRoute";
import { useJobList } from "./useJobList";
function categoryColor(category: string) {
  return colors[Math.max(0, categories.indexOf(category))];
}
const views = [
  "工作台",
  "岗位探索",
  "临近截止",
  "我的投递",
  "系统设置",
  "个人中心",
  "为你推荐",
  "简历工坊",
];
const icons: Record<number, unknown> = {
  0: LayoutDashboard,
  1: Compass,
  2: AlarmClock,
  3: BriefcaseBusiness,
  4: Settings2,
  5: UserRound,
  7: FilePenLine,
};
const admin=!account||!!account.is_admin;
const navOrder = [0, 1, 2, 3, 7, 4, 5].filter(i=>i!==4||admin);
const titles = [
  "最新岗位",
  "全部岗位",
  "未来 7 天截止",
  "投递记录",
  "系统设置",
];
const targetResumeJobId = ref<number | null>(null),
  revision = ref(0);
const studio = ref<InstanceType<typeof ResumeStudio>>();
const profile = ref<InstanceType<typeof Profile>>();
const drawer = ref<InstanceType<typeof Drawer>>(),
  message = ref("");
let timer: number;
function toast(s: string) {
  message.value = s;
  clearTimeout(timer);
  timer = window.setTimeout(() => (message.value = ""), 3500);
}
const {view, status, f, go, page, update} = useJobRoute(admin, target => {
  if (target !== 5 && profile.value && !profile.value.allowLeave()) return false;
  return target === 7 || studio.value?.allowLeave() !== false;
});
const {stats, jobs, urgent, upcomingEvents, total, loading, error} = useJobList(view, status, f, revision);
onUnmounted(() => clearTimeout(timer));
function handlePortalSearch(payload: { q?: string; tag?: string; category?: string }) {
  go(1, payload.category || "", "saved", { q: payload.q || "", tag: payload.tag || "" });
}
const cards = computed(() => [
  { label: "岗位总数", value: stats.value?.total_jobs, icon: Layers, to: 1 },
  {
    label: "今日新增",
    value: stats.value?.new_today,
    icon: CalendarDays,
    to: 1,
  },
  { label: "想投岗位", value: stats.value?.saved_count, icon: Bookmark, to: 3 },
  { label: "已投递", value: stats.value?.applied_count, icon: Send, to: 3 },
]);
const groups = computed(() =>
  Object.entries(stats.value?.by_category || {}).sort((a, b) => b[1] - a[1]),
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
const { history:tasks, error:taskError, syncing, progress, sync, refresh:refreshTasks }
  = useCollection(admin,view,toast,()=>revision.value++);
async function openRecommended(j: Job) {
  try {
    const full = await request<Job>("/api/jobs/" + j.id);
    if (view.value === 6) drawer.value?.open({ ...j, ...full });
  } catch (e) {
    toast(String(e));
  }
}
async function save(j: Job) {
  try {
    await api.updateJob(j.id, { version:j.version,
      user_status: j.user_status === "saved" ? "new" : "saved",
    });
    revision.value++;
    toast(j.user_status === "saved" ? "已取消收藏" : "已加入想投");
  } catch (e) {
    toast(String(e));
  }
}
async function markApplied(j: Job) {
  try {
    await api.updateJob(j.id, { version:j.version, user_status: "applied", pipeline_stage: "网申已投" });
    revision.value++;
    toast("已推进为「已投递 · 网申已投」");
  } catch (e) {
    toast(String(e));
  }
}
async function changeStage(j: Job, stage: string) {
  try {
    await api.updateJob(j.id, { version:j.version, pipeline_stage: stage });
    revision.value++;
    toast(stage ? `进度已更新为「${stage}」` : "已清除细分环节");
  } catch (e) {
    toast(String(e));
  }
}
async function openEventJob(jobId: number) {
  try {
    const full = await request<Job>("/api/jobs/" + jobId);
    drawer.value?.open(full);
  } catch (e) {
    toast(String(e));
  }
}
function openResumeDiagnose(jobId: number) {
  targetResumeJobId.value = jobId;
  go(7);
}
async function cleanupExpired() {
  if (
    !confirm(
      "将清理所有已过截止日期、以及无截止日且发布超过 90 天的未投递过期岗位（自动保留「想投递」「已投递」与手动速录记录）。确认清理？",
    )
  )
    return;
  try {
    const res = await api.deleteExpiredJobs(true);
    revision.value++;
    toast(
      res.deleted > 0
        ? `已清理 ${res.deleted} 条过期岗位（已截止 ${res.deleted_expired ?? res.deleted} · 超期无截止 ${res.deleted_stale ?? 0}）` +
            (res.remaining_expired
              ? `，保留 ${res.remaining_expired} 条已追踪记录`
              : "")
        : "没有可清理的未投递过期岗位",
    );
  } catch (e) {
    toast(String(e));
  }
}
const date = new Date().toLocaleDateString("zh-CN", {
  month: "long",
  day: "numeric",
  weekday: "long",
});
</script>
<template>
  <SessionExpired v-if="expired" />
  <div class="top-shell">
    <div class="top-utility">
      <div class="shell-inner">
        <span>求职雷达 · 25 源央国企 / 985·211 工科名校实时聚合 · 数据本机安全存储</span>
        <span>{{ date }}</span>
      </div>
    </div>
    <header class="top-masthead">
      <div class="shell-inner masthead-row">
        <button type="button" class="brand-btn" @click="go(0)">
          <img src="/assets/icon.svg" width="38" height="38" alt="求职雷达" />
          <div class="brand-text">
            <strong>求职雷达</strong>
            <small>央国企 · 银行科技 · 985/211 名校校招智能门户</small>
          </div>
        </button>
        <div class="masthead-acts">
          <InboxPanel v-if="account" :revision="revision" @open="openEventJob"/>
          <button v-if="account" class="mast-ghost" aria-label="退出登录" :title="account.username" @click="logout"><UserRound/><span>{{account.username.slice(0,10)}}</span>退出</button>
          <button
            type="button"
            class="mast-ghost"
            :disabled="syncing"
            @click="sync()"
            v-if="admin" aria-label="采集更新"
          >
            <RefreshCw :class="{ spin: syncing }" /><span>{{
              syncing ? progress : "采集更新"
            }}</span>
          </button>
          <button
            type="button"
            class="mast-cta"
            aria-label="录入岗位"
            @click="drawer?.open()"
          >
            <Plus /><span class="add-label">录入岗位</span>
          </button>
        </div>
      </div>
    </header>
    <nav aria-label="主导航">
      <div class="nav-inner">
        <button
          v-for="i in navOrder"
          :key="views[i]"
          :class="{
            active: i === view || (i === 1 && view === 6),
            featured: i === 7,
          }"
          @click="go(i)"
        >
          <component :is="icons[i]" />{{ views[i] }}
        </button>
      </div>
    </nav>
  </div>
  <main :class="{ wide: view === 7 }">
    <div v-if="view !== 0" class="page-head">
      <div>
        <h1>{{ views[view] }}</h1>
        <small>{{ date }}</small>
      </div>
    </div>
    <div
      v-if="view === 1 || view === 6"
      class="tabs"
      style="margin-bottom: 14px"
    >
      <button :class="{ active: view === 1 }" @click="go(1)">全部岗位</button
      ><button :class="{ active: view === 6 }" @click="go(6)">为你推荐</button>
    </div>
    <HomePortal
      v-if="view === 0"
      :stats="stats"
      :jobs="jobs"
      :urgent="urgent"
      :events="upcomingEvents"
      :loading="loading"
      :error="error"
      @open="drawer?.open($event)"
      @save="save"
      @go="go"
      @search="handlePortalSearch"
      @retry="revision++"
    />
    <Recommended
      v-else-if="view === 6"
      :revision="revision"
      @save="save"
      @profile="go(5)"
      @open="openRecommended"
    />
    <ResumeStudio
      ref="studio"
      v-else-if="view === 7"
      :target-job-id="targetResumeJobId"
      @toast="toast"
    />
    <Profile ref="profile" v-else-if="view === 5" @toast="toast" />
    <Settings
      v-else-if="view === 4"
      :revision="revision"
      :busy="syncing"
      :tasks="tasks"
      :task-error="taskError"
      @refresh-tasks="refreshTasks"
      @sync="sync"
      @toast="toast"
    />
    <template v-else>
      <div>
        <section>
          <div class="heading">
            <h2>
              {{ titles[view] }}
              <small v-if="view && !loading && !error">共 {{ total }} 条</small>
            </h2>
            <button class="link" v-if="!view" @click="go(6)">为你推荐</button
            ><button class="link" v-if="!view" @click="go(1)">
              查看全部 <ArrowRight />
            </button>
            <div v-if="view === 3" class="export-acts">
              <a
                class="export-btn cal-btn"
                href="/api/jobs/calendar.ics"
                download
                ><CalendarDays />导出日程 .ics</a
              >
              <a
                class="export-btn"
                href="/api/jobs/export?status=tracked&fmt=csv"
                download
                ><Download />导出 CSV</a
              >
              <a
                class="export-btn"
                href="/api/jobs/export?status=tracked&fmt=md"
                download
                ><Download />导出 MD</a
              >
            </div>
          </div>
          <div v-if="view === 3 && stats" class="tracker-funnel">
            <button
              type="button"
              class="funnel-card"
              :class="{ on: status === 'saved' }"
              @click="go(3, '', 'saved')"
            >
              <small>待投递（想投）</small>
              <strong>{{ stats.saved_count }}</strong>
            </button>
            <button
              type="button"
              class="funnel-card"
              :class="{ on: status === 'applied' }"
              @click="go(3, '', 'applied')"
            >
              <small>已投递跟踪</small>
              <strong>{{ stats.applied_count }}</strong>
            </button>
            <button
              type="button"
              class="funnel-card interview"
              :class="{ on: status === 'applied' && (stats.interview_count ?? 0) > 0 }"
              @click="go(3, '', 'applied')"
            >
              <small>笔试 / 面试中</small>
              <strong>{{ stats.interview_count ?? 0 }}</strong>
            </button>
            <button
              type="button"
              class="funnel-card urgent"
              @click="go(2)"
            >
              <small>7 天截止 / 日程</small>
              <strong>{{ stats.soon_7d }} / {{ stats.upcoming_events_count ?? 0 }}</strong>
            </button>
          </div>
          <div v-if="view === 3 && upcomingEvents.length" class="events-strip">
            <div class="events-head">
              <b><CalendarDays /> 近期笔试 / 面试日程（{{ upcomingEvents.length }}）</b>
              <small>点击条目编辑日程，右上角可一键导出 .ics 到苹果/系统日历</small>
            </div>
            <div class="events-list">
              <button
                v-for="ev in upcomingEvents.slice(0, 6)"
                :key="ev.job_id + '-' + ev.next_event_at"
                type="button"
                class="ev-chip"
                :class="{ hot: ev.urgent_48h }"
                @click="openEventJob(ev.job_id)"
              >
                <span class="ev-time">{{ ev.next_event_at }}</span>
                <span v-if="ev.pipeline_stage" class="stage-pill">{{ ev.pipeline_stage }}</span>
                <span class="ev-title">{{ ev.next_event_title || ev.title }}</span>
                <small v-if="ev.company">{{ ev.company }}</small>
              </button>
            </div>
          </div>
          <JobFilters v-if="view" :view="view" :filters="f" :status="status"
            :expired="stats?.expired_count ?? 0" @update="update"
            @status="go(3, '', $event)" @cleanup="cleanupExpired" />
          <RequestState v-if="error || loading || !jobs.length"
            :error="error" :loading="loading" empty-text="暂无岗位，试试其他筛选条件"
            @retry="revision++" />
          <article v-else v-for="j in jobs" :key="j.id">
            <button class="row" @click="drawer?.open(j)">
              <i
                :style="{
                  '--tone': categoryColor(j.category),
                }"
                ><component
                  :is="
                    j.category === '银行' || j.category === '公务员'
                      ? Landmark
                      : j.category === '教资'
                        ? GraduationCap
                        : Building2
                  "
              /></i>
              <div class="body">
                <b>{{ j.title }}</b><small>{{ j.company || j.source }}</small>
                <div class="meta">
                  <span>{{ j.category }}</span><MapPin />{{
                    j.location || "地区待定"
                  }}<span
                    :class="{
                      hot:
                        j.days_left != null &&
                        j.days_left >= 0 &&
                        j.days_left <= 7,
                    }"
                    >{{ due(j) }}</span
                  >
                  <span v-if="j.pipeline_stage" class="stage-pill">{{ j.pipeline_stage }}</span>
                  <span v-if="j.next_event_at" class="event-pill">🗓 {{ j.next_event_at }}</span>
                </div>
                <small v-if="view === 3 && (j.next_event_title || j.notes)">
                  {{ [j.next_event_title ? "日程：" + j.next_event_title : "", j.notes].filter(Boolean).join(" · ") }}
                </small>
              </div>
            </button>
            <div class="row-acts">
              <select
                v-if="view === 3 && j.user_status === 'applied'"
                class="stage-select"
                :value="j.pipeline_stage || ''"
                aria-label="切换投递环节"
                @change="changeStage(j, ($event.target as HTMLSelectElement).value)"
              >
                <option value="">环节</option>
                <option
                  v-for="st in pipelineStages.filter(Boolean)"
                  :key="st"
                  :value="st"
                >
                  {{ st }}
                </option>
              </select>
              <button
                v-if="view === 3 && j.user_status === 'saved'"
                type="button"
                class="advance-btn"
                @click="markApplied(j)"
              >
                <CheckCircle2 />标记已投
              </button>
              <button
                v-if="['new', 'saved'].includes(j.user_status)"
                class="mark"
                :class="{ chosen: j.user_status === 'saved' }"
                :aria-label="
                  j.user_status === 'saved' ? '取消想投' : '加入想投'
                "
                @click="save(j)"
              >
                <Bookmark /></button
              ><small v-else>{{ states[j.user_status] }}</small>
            </div>
          </article>
          <footer v-if="view && total > 15 && !loading && !error">
            <button
              :disabled="f.page === 1"
              @click="page(-1)"
              aria-label="上一页"
            >
              <ChevronLeft /></button
            >{{ f.page }} / {{ Math.ceil(total / 15)
            }}<button
              :disabled="f.page * 15 >= total"
              @click="page(1)"
              aria-label="下一页"
            >
              <ChevronRight />
            </button>
          </footer>
        </section>
        <aside v-if="!view">
          <section>
            <div class="heading"><h2>岗位分布</h2></div>
            <div class="chart">
              <div class="ring" :style="{ background: ring }">
                <div>
                  <strong>{{ sum }}</strong>岗位
                </div>
              </div>
              <div class="legend">
                <button v-for="([c, n], i) in groups" @click="go(1, c)">
                  <em :style="{ background: categoryColor(c) }" />{{ c
                  }}<b>{{ n }}</b>
                </button>
              </div>
            </div>
          </section>
          <section>
            <div class="heading">
              <h2>近期截止</h2>
              <button class="link" @click="go(2)">
                未来 7 天 <ArrowRight />
              </button>
            </div>
            <button v-for="j in urgent" class="soon" @click="drawer?.open(j)">
              <small class="hot">{{ due(j) }} · {{ j.deadline }}</small
              >{{ j.title }}
            </button>
            <div v-if="!urgent.length && !loading" class="empty">
              <CalendarDays />{{
                error ? "暂时无法获取" : "未来 7 天暂无截止记录"
              }}
            </div>
          </section>
        </aside>
      </div></template
    >
    <Drawer
      ref="drawer"
      @diagnose="openResumeDiagnose"
      @changed="
        revision++;
        toast('岗位已更新');
      "
    />
    <div v-if="message" class="portal-toast" role="status">{{ message }}</div>
  </main>
</template>
