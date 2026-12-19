<script setup lang="ts">
import { computed } from "vue";
import { completed, type History, type Run } from "./useCollection";
const props = defineProps<{
  history?: History;
  error: string;
  busy: boolean;
}>();
defineEmits<{ refresh: []; sync: [name?: string, parent?: number] }>();
const latest = computed(() => props.history?.runs[0]);
const time = (value: string) =>
  new Date(value.replace(" ", "T") + "Z").toLocaleString("zh-CN");
function summary(run: Run) {
  return `#${run.id} · ${run.origin} · ${run.status} · 新增 ${run.inserted} 条`;
}
</script>
<template>
  <section class="settings collection">
    <div class="line">
      <h2>采集任务中心</h2>
      <button type="button" @click="$emit('refresh')">刷新记录</button>
      <button
        type="button"
        class="primary"
        :disabled="busy"
        @click="$emit('sync')"
      >
        采集全部启用来源
      </button>
    </div>
    <p v-if="error" role="alert">{{ error }}，请刷新记录核对最新进度。</p>
    <template v-if="history">
      <small
        >{{
          history.enabled
            ? "每 " + history.minutes + " 分钟采集"
            : "定时采集已关闭"
        }}{{ history.auto_retry ? " · 定时采集失败后自动补试一次" : "" }}</small
      >
      <div v-if="latest" role="status" class="overview">
        <strong>{{ summary(latest) }}</strong>
        <div v-if="latest.steps.length" class="line">
          <progress
            aria-label="已结束来源数"
            :value="completed(latest)"
            :max="latest.steps.length"
          />
          <span
            >{{ completed(latest) }} /
            {{ latest.steps.length }} 个来源已结束</span
          >
        </div>
      </div>
      <p v-else>暂无执行记录，启动采集后可在这里查看进度。</p>
      <details
        v-for="run in history.runs"
        :key="run.id"
        :open="run.id === latest?.id"
      >
        <summary>
          {{ summary(run)
          }}<small
            >{{ time(run.started)
            }}{{ run.finished ? " 至 " + time(run.finished) : "" }}</small
          >
        </summary>
        <p v-if="!run.steps.length">
          {{ run.failed ? "失败来源 " + run.failed : "旧记录没有逐来源明细" }}
        </p>
        <div v-for="s in run.steps" :key="s.source_name" class="source">
          <div class="line">
            <strong>{{ s.display_name || s.source_name }}</strong>
            <span
              :class="{ hot: s.status === '失败' || s.status === '中断' }"
              >{{ s.status }}</span
            >
            <small v-if="s.elapsed_ms !== null"
              >{{ (s.elapsed_ms / 1000).toFixed(2) }} 秒</small
            >
            <small v-if="s.parent_id"
              >来自 #{{ s.parent_id }} · 第 {{ s.attempt }} 次重试</small
            >
          </div>
          <small v-if="s.status === '完成'"
            >获取 {{ s.fetched }} · 过滤 {{ s.filtered }} · 新增
            {{ s.inserted }} · 更新 {{ s.updated }}</small
          >
          <div v-if="s.status === '失败' || s.status === '中断'" class="line">
            <span>{{ s.reason || "采集未结束，服务已停止" }}</span>
            <small v-if="!s.latest">已有后续任务</small>
            <small v-else-if="!s.enabled">来源已停用</small>
            <template v-else>
              <small v-if="s.pending && history.auto_retry">等待自动补试</small>
              <button
                :disabled="busy"
                @click="$emit('sync', s.source_name, run.id)"
              >
                重试此来源
              </button>
            </template>
          </div>
        </div>
      </details>
    </template>
    <p v-else-if="!error">正在加载采集记录…</p>
  </section>
</template>
<style scoped>
.collection {
  min-width: 0;
  overflow-wrap: anywhere;
  grid-template-columns: minmax(0, 1fr);
}
.line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
h2 {
  margin-right: auto;
}
.overview {
  background: var(--crimson-soft);
  padding: 14px;
  border-radius: 12px;
  display: grid;
  gap: 8px;
}
progress {
  accent-color: var(--crimson);
  flex: 1;
  min-width: 80px;
  max-width: 100%;
}
details {
  border-top: 1px solid var(--line);
  padding-top: 10px;
}
summary {
  cursor: pointer;
  font-weight: 600;
}
summary small {
  display: block;
  margin-top: 4px;
}
small {
  font-weight: 400;
  color: var(--muted);
}
.source {
  padding: 10px 0;
  display: grid;
  gap: 5px;
  border-bottom: 1px solid var(--line);
}
.source strong {
  margin-right: auto;
}
[role="alert"] {
  color: var(--crimson);
}
</style>
