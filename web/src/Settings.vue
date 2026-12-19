<script setup lang="ts">
import { ref, watch } from "vue";
import SourceQuality from "./SourceQuality.vue";
import Monitor from "./Monitor.vue";
import UserAdmin from "./UserAdmin.vue";
import Operations from "./Operations.vue";
import { account } from "./session";
const tab = ref("settings");
import CollectionTasks from "./CollectionTasks.vue";
import type {History} from "./useCollection";
import { api, request } from "./api";
const props = defineProps<{ revision: number; busy: boolean; tasks?:History; taskError:string }>();
const emit = defineEmits(["toast", "sync", "refreshTasks"]);
const fields = {
  preferred_locations: "偏好地区",
  preferred_categories: "偏好分类",
  positive_keywords: "包含关键词",
  negative_keywords: "排除关键词",
};
const values = ref<Record<string, string>>({}),
  sources = ref<
    {
      source_name: string;
      display_name: string;
      enabled: boolean;
      last_error: string;
      last_success_at: string;
      last_fetched_count: number;
      last_new_count: number;
    }[]
  >([]),
  logs = ref<
    {
      sent_at: string;
      channel: string;
      status: string;
      error_message: string;
    }[]
  >([]),
  info = ref(""),
  preview = ref(""),
  pending = ref(false);
const coverage = ref<
  {
    source: string;
    count: number;
    average: number;
    low: number;
    analyzed: number;
    missing_deadline: number;
  }[]
>([]);
async function load() {
  try {
    const [s, r, l] = await Promise.all([
      api.listSources(),
      api.getRules(),
      api.listDigestLogs(),
    ]);
    sources.value = s;
    coverage.value = await request<typeof coverage.value>("/api/jobs/quality/sources").catch(() => []);
    logs.value = l;
    if (!info.value) for (const k of Object.keys(fields) as (keyof typeof fields)[]) values.value[k] = r[k].join("，");
    info.value =
      r.push_channel +
      (account ? " · 仅手动推送，个人提醒见消息中心" : " · " + r.digest_times);
  } catch (e) {
    emit("toast", String(e));
  }
}
watch(() => props.revision, load, { immediate: true });
async function act(fn: () => Promise<unknown>) {
  pending.value = true;
  try {
    await fn();
    await load();
  } catch (e) {
    emit("toast", String(e));
  } finally {
    pending.value = false;
  }
}
function save() {
  act(async () => {
    await api.updateRules(
      Object.fromEntries(
        Object.entries(values.value).map(([k, v]) => [
          k,
          v
            .split(/[,，\n]/)
            .map((x) => x.trim())
            .filter(Boolean),
        ]),
      ),
    );
    emit("toast", "规则已保存");
  });
}
function digest(send: boolean) {
  if (send && !confirm("立即向配置的渠道发送简报？")) return;
  act(async () => {
    const r = await (send ? api.sendDigest() : api.previewDigest());
    preview.value = r.title + "\n" + r.preview;
    if (send) emit("toast", r.sent ? "已推送" : r.error || "推送失败");
  });
}
function demo() {
  if (confirm("将示例岗位写入当前数据库？"))
    act(async () => {
      await api.seedDemo();
      emit("toast", "示例岗位已导入");
    });
}
</script>
<template>
  <div class="tabs" style="margin-bottom: 16px; flex-wrap: wrap">
    <button :class="{ active: tab === 'settings' }" @click="tab = 'settings'">
      系统配置</button
    ><button :class="{ active: tab === 'monitor' }" @click="tab = 'monitor'">
      监控与评测
    </button>
    <button :class="{ active: tab === 'quality' }" @click="tab = 'quality'">来源质量</button>
    <button
      v-if="account?.is_admin"
      :class="{ active: tab === 'users' }"
      @click="tab = 'users'"
    >
      用户管理
    </button>
    <button
      v-if="account?.is_admin"
      :class="{ active: tab === 'ops' }"
      @click="tab = 'ops'"
    >
      系统运维
    </button>
  </div>
  <SourceQuality v-if="tab === 'quality'" :revision="revision" />
  <Monitor
    v-if="tab === 'monitor'"
    :coverage="coverage"
    :names="
      Object.fromEntries(sources.map((s) => [s.source_name, s.display_name]))
    "
  />
  <UserAdmin v-if="tab === 'users' && account?.is_admin" />
  <Operations v-if="tab === 'ops' && account?.is_admin" />
  <div v-show="tab === 'settings'">
    <CollectionTasks :history="tasks" :busy="busy" :error="taskError"
      @refresh="emit('refreshTasks')" @sync="(name,parent)=>emit('sync',name,parent)" />
    <section class="settings">
      <h2>微信简报</h2>
      <p>{{ info }}</p>
      <div class="flex">
        <button @click="digest(false)" :disabled="pending">预览简报</button
        ><button @click="digest(true)" :disabled="pending">立即推送</button>
      </div>
      <pre>{{ preview }}</pre>
      <details>
        <summary>推送记录</summary>
        <p v-if="!logs.length">暂无记录</p>
        <p v-for="l in logs">
          {{ l.sent_at }} · {{ l.channel }} · {{ l.status }}
          {{ l.error_message }}
        </p>
      </details>
    </section>
    <section class="settings">
      <h2>筛选规则</h2>
      <p>多个值用逗号分隔</p>
      <label v-for="(label, k) in fields"
        >{{ label }}<textarea v-model="values[k]" /></label
      ><button class="primary" @click="save" :disabled="pending || !info">
        保存规则
      </button>
    </section>
    <section class="settings">
      <h2>数据源完整度</h2>
      <p>
        统计未忽略的岗位，结合采集字段与最近保存的正文评分。尚未读取的网页可能包含更多信息。
      </p>
      <details v-if="coverage.length">
        <summary>查看 {{ coverage.length }} 个来源</summary>
        <article v-for="c in coverage" :key="c.source">
          <div class="body">
            {{
              sources.find((s) => s.source_name === c.source)?.display_name ||
              c.source
            }}<small>共 {{ c.count }} 条，已解析 {{ c.analyzed }} 条</small
            ><small
              >低于 50 分 {{ c.low }} 条，缺截止日期
              {{ c.missing_deadline }} 条</small
            >
          </div>
          <b>均分 {{ c.average }}</b>
        </article>
      </details>
      <small v-else>暂无可用统计</small>
    </section>
    <section class="settings">
      <h2>数据源管理</h2>
      <article v-for="s in sources">
        <div class="body">
          {{ s.display_name
          }}<small
            >最近成功 {{ s.last_success_at || "暂无" }} · 采集
            {{ s.last_fetched_count }} 条 · 新增
            {{ s.last_new_count }} 条</small
          ><small class="hot">{{ s.last_error }}</small>
        </div>
        <button :disabled="busy" @click="emit('sync', s.source_name)">
          采集</button
        ><button
          :disabled="pending || busy"
          @click="act(() => api.toggleSource(s.source_name, !s.enabled))"
        >
          {{ s.enabled ? "停用" : "启用" }}
        </button>
      </article>
      <button @click="demo" :disabled="pending">导入示例岗位</button>
    </section>
  </div>
</template>
