<script setup lang="ts">
import { ref } from "vue";
import { request } from "./api";
type Coverage = { total: number; known: number };
type Check = {
  id: number;
  title: string;
  company: string;
  url: string;
  checked: string;
  token: string;
  day: string;
  reason: string;
  notes: string[];
  applied: string | null;
  evidence: { day: string; quote: string; origin: string; url: string }[];
};
type Report = { items: Check[]; coverage: Coverage; scanned?: number[] };
const props = defineProps<{ source: string }>();
const emit = defineEmits<{ changed: [message: string] }>();
const path = "/api/sources/" + encodeURIComponent(props.source) + "/deadlines";
const busy = ref(""),
  error = ref(""),
  report = ref<Report>();
function coverage(c: Coverage) {
  return c.total
    ? `${c.known} / ${c.total}（${((100 * c.known) / c.total).toFixed(1)}%）`
    : "暂无岗位";
}
async function run(action: "scan" | "history" | "confirm", item?: Check) {
  if (busy.value) return;
  if (
    item &&
    !confirm(
      `请核对原文中的岗位、批次和截止时间。将「${item.title}」的公共报名截止日期填为 ${item.day}，并同步到未自行修改日期的账户。确认写入？`,
    )
  )
    return;
  busy.value = action;
  error.value = "";
  try {
    if (item) {
      const result = await request<{
        before: Coverage;
        after: Coverage;
        deadline: string;
      }>(path + "/confirm", {
        method: "POST",
        body: JSON.stringify({ token: item.token }),
      });
      emit(
        "changed",
        `已回填「${item.title}」至 ${result.deadline}。该来源截止覆盖率从 ${coverage(result.before)} 提升到 ${coverage(result.after)}。`,
      );
    } else {
      report.value =
        action === "scan"
          ? await request<Report>(path + "/scan", { method: "POST" })
          : await request<Report>(path);
    }
  } catch (e) {
    error.value = String(e);
  } finally {
    busy.value = "";
  }
}
</script>
<template>
  <div class="review">
    <h3>公共截止日期核对</h3>
    <p>
      每次优先检查 5 条未核对、缺少日期的岗位，再复查最早检查的记录。{{
        source === "ncss"
          ? "读取 NCSS 职位详情。"
          : "读取公告及同站前三个支持的附件。"
      }}不调用模型，确认前不改岗位。
    </p>
    <div class="actions">
      <button
        class="primary"
        type="button"
        :disabled="!!busy"
        @click="run('scan')"
      >
        {{ busy === "scan" ? "正在读取公告…" : "检查缺失日期" }}
      </button>
      <button type="button" :disabled="!!busy" @click="run('history')">
        最近核对记录
      </button>
    </div>
    <p role="alert" v-if="error">{{ error }}</p>
    <template v-if="report">
      <p role="status">
        当前截止覆盖 {{ coverage(report.coverage) }} · 最近
        {{ report.items.length }} 条记录<span v-if="report.scanned">
          · 本次检查 {{ report.scanned.length }} 条</span
        >
      </p>
      <details
        v-for="item in report.items"
        :key="item.token"
        :open="!!item.day && !item.applied && report.scanned?.includes(item.id)"
      >
        <summary>
          {{ item.title }} ·
          {{ item.applied ? "已回填 " + item.day : item.day || item.reason }}
        </summary>
        <p>
          {{ item.company }} ·
          {{
            new Date(item.checked.replace(" ", "T") + "Z").toLocaleString(
              "zh-CN",
            )
          }}
        </p>
        <a
          v-if="/^https?:\/\//.test(item.url)"
          :href="item.url"
          target="_blank"
          rel="noopener noreferrer"
          >查看原公告</a
        >
        <p v-if="item.notes.length">{{ item.notes.join(" · ") }}</p>
        <blockquote v-for="ev in item.evidence" :key="ev.day">
          <a :href="ev.url" target="_blank" rel="noopener noreferrer">{{
            ev.origin
          }}</a>
          <p>{{ ev.quote }}</p>
        </blockquote>
        <p v-if="!item.day">{{ item.reason }}</p>
        <button
          v-else-if="!item.applied"
          type="button"
          :disabled="!!busy"
          @click="run('confirm', item)"
        >
          确认回填 {{ item.day }}
        </button>
      </details>
    </template>
  </div>
</template>
<style scoped>
.review {
  background: var(--surface-alt);
  border-radius: 12px;
  padding: 14px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
h3,
p {
  margin: 0 0 8px;
}
p {
  font-size: 13px;
  color: var(--muted);
}
details {
  border-top: 1px solid var(--line);
  padding: 10px 0;
}
summary {
  cursor: pointer;
  font-weight: 600;
}
blockquote {
  margin: 8px 0;
  padding: 8px 12px;
  background: white;
  border-left: 3px solid var(--teal);
}
blockquote p {
  color: var(--ink);
}
[role="alert"] {
  color: var(--crimson);
}
[role="status"] {
  margin-top: 12px;
}
</style>
