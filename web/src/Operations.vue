<script setup lang="ts">
import { ref, onMounted } from "vue";
import { request } from "./api";
type Overview = {
  uptime: number;
  scheduler: boolean;
  collecting: boolean;
  retry: number;
  jobs: number;
  orphans: number;
  sources: number;
  free: number;
  copies: string[];
  tasks: { id: string; next: string }[];
  issues: {
    source_name: string;
    consecutive_failures: number;
    last_run_at: string;
  }[];
  incidents: { time: string; job: string; detail: string }[];
  runs: { started: string; origin: string; status: string; failed: string }[];
};
const info = ref<Overview>(),
  busy = ref(false),
  error = ref(""),
  note = ref(""),
  choice = ref("");
const labels: Record<string, string> = {
  watch_sources: "公共岗位采集",
  account_reminders: "个人提醒",
  retry_sources: "失败来源重试",
  backup: "创建备份",
  check: "完整性检查",
  verify: "恢复演练",
  quarantine: "隔离失效缓存",
};
const date = (s: string) =>
  s ? new Date(s).toLocaleString("zh-CN") : "暂无计划";
async function run(action = "") {
  if (busy.value) return;
  if (
    action === "quarantine" &&
    !confirm(
      "将把主库中找不到岗位的向量移入隔离表，保留原始数据。建议先完成备份和恢复演练。确认隔离？",
    )
  )
    return;
  if (
    action === "backup" &&
    !confirm(
      "将在服务器本地备份主库和全部账户工作区。备份含私人资料，请妥善保管。继续？",
    )
  )
    return;
  busy.value = true;
  error.value = "";
  note.value = "";
  try {
    if (action) {
      const result = await request<{files:number;bytes:number;id?:string;quarantined?:number}>("/api/admin/operations", {
        method: "POST",
        body: JSON.stringify({ action, snapshot: choice.value }),
      });
      note.value =
        action === "quarantine"
          ? `已隔离 ${result.quarantined} 条失效缓存，请重新检查完整性。`
          : labels[action] +
            "成功，共 " +
            result.files +
            " 个数据库，" +
            (result.bytes / 1048576).toFixed(1) +
            " MB。" +
            (result.id || "");
      if (action === "backup" && result.quarantined)
        note.value += ` 仅在备份副本中隔离了 ${result.quarantined} 条失效缓存，原库未改动。`;
      if (result.id) choice.value = result.id;
    }
    const data: Overview = await request("/api/admin/operations");
    info.value = data;
    if (!data.copies.includes(choice.value))
      choice.value = data.copies[0] || "";
  } catch (e) {
    error.value = e instanceof Error ? e.message : "请稍后重试";
  } finally {
    busy.value = false;
  }
}
onMounted(() => run());
</script>
<template>
  <section class="ops">
    <div class="line">
      <h2>系统运行</h2>
      <button :disabled="busy" @click="run()">刷新状态</button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="info">
      <div class="metrics">
        <div>
          服务运行<strong
            >{{ Math.floor(info.uptime / 3600) }} 时
            {{ Math.floor(info.uptime / 60) % 60 }} 分</strong
          >
        </div>
        <div>
          主库岗位<strong>{{ info.jobs.toLocaleString() }}</strong>
        </div>
        <div>
          启用来源<strong>{{ info.sources }} 个</strong>
        </div>
        <div>
          磁盘可用<strong>{{ (info.free / 1073741824).toFixed(1) }} GB</strong>
        </div>
      </div>
      <h3>任务调度 · {{ info.scheduler ? "运行中" : "已关闭" }}</h3>
      <p>
        {{ info.collecting ? "正在采集" : "采集空闲" }}，{{ info.retry }}
        个来源等待重试
      </p>
      <div v-for="task in info.tasks" :key="task.id" class="line">
        {{ labels[task.id] || task.id
        }}<small>下次 {{ date(task.next) }}</small>
      </div>
      <h3>数据库维护</h3>
      <div v-if="info.orphans">
        <p role="alert">
          主库有
          {{
            info.orphans
          }}
          条向量缓存找不到对应岗位。请先创建备份并完成恢复演练，再隔离并复查。
        </p>
        <button :disabled="busy" @click="run('quarantine')">
          隔离失效缓存
        </button>
      </div>
      <p>
        检查主库和账户工作区。备份保存在服务器本地，恢复演练只写入临时目录。
      </p>
      <div class="tools">
        <button :disabled="busy" @click="run('check')">完整性检查</button
        ><button class="primary" :disabled="busy" @click="run('backup')">
          创建备份
        </button>
      </div>
      <div v-if="choice" class="tools">
        <select aria-label="选择备份（UTC）" v-model="choice" :disabled="busy">
          <option v-for="id in info.copies" :key="id">{{ id }}</option></select
        ><button :disabled="busy" @click="run('verify')">恢复演练</button>
      </div>
      <p v-else>暂无本地备份</p>
      <p role="status">{{ busy ? "正在执行，请稍候…" : note }}</p>
      <h3>异常记录</h3>
      <p>
        当前异常来源 {{ info.issues.length }} 个 · 本次启动以来运行异常
        {{ info.incidents.length }} 条（最多保留 50 条）
      </p>
      <div v-for="s in info.issues" :key="s.source_name" class="line">
        {{ s.source_name
        }}<small>连续失败 {{ s.consecutive_failures }} 次</small>
      </div>
      <div v-for="(e, i) in info.incidents" :key="i" class="line">
        {{ labels[e.job] || e.job }} · {{ e.detail
        }}<small>{{ date(e.time) }}</small>
      </div>
      <details>
        <summary>近期未正常完成的采集（{{ info.runs.length }}）</summary>
        <p v-for="r in info.runs">
          {{ date(r.started.replace(" ", "T") + "Z") }} · {{ r.origin }} ·
          {{ r.status }} {{ r.failed }}
        </p>
      </details>
    </template>
  </section>
</template>
<style scoped>
.ops {
  padding: clamp(12px, 3vw, 26px);
  overflow-wrap: anywhere;
}
.metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(140px, 100%), 1fr));
  gap: 10px;
  margin-top: 15px;
}
.metrics div {
  background: var(--surface-alt);
  border-radius: 10px;
  padding: 13px;
  color: var(--muted);
}
strong {
  display: block;
  font-size: 20px;
  color: var(--ink);
}
.line,
.tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 0;
}
.line {
  justify-content: space-between;
  border-bottom: 1px solid var(--line);
}
h3,
details {
  margin-top: 22px;
}
small,
p {
  color: var(--muted);
  margin: 6px 0;
}
select {
  min-width: 0;
  max-width: 100%;
}
[role="alert"] {
  color: var(--crimson);
}
[role="status"] {
  color: var(--teal);
}
</style>
