<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch, nextTick } from "vue";
import { Bell, X } from "lucide-vue-next";
import { request } from "./api";
const props = defineProps<{ revision: number }>();
const emit = defineEmits<{ open: [id: number] }>();
type Message = {
  id: number;
  job_id: number;
  title: string;
  kind: string;
  body: string;
  created: string;
  seen: number;
};
const panel = ref<HTMLDialogElement>(),
  items = ref<Message[]>([]),
  page = ref(1),
  total = ref(0),
  unread = ref(0),
  only = ref(false),
  editing = ref(false),
  busy = ref(false),
  error = ref(""),
  zone = ref(""),
  note = ref("");
const prefs = ref({
  deadline_days: 3,
  event_hours: 24,
  keywords: "",
  city: "",
  daily: "08:00",
});
let timer: number,
  seq = 0;
async function load(target = 1, init = false) {
  const id = ++seq;
  try {
    const data = await request<{items:Message[];total:number;unread:number;timezone:string;preferences:typeof prefs.value}>(
      "/api/inbox?page=" + target + "&unread=" + only.value,
    );
    if (id !== seq) return;
    if (!data.items.length && target > 1) return load(1);
    items.value = data.items;
    page.value = target;
    total.value = data.total;
    unread.value = data.unread;
    zone.value = data.timezone;
    if (init) {
      prefs.value = data.preferences;
      editing.value = true;
    }
    error.value = "";
  } catch (e) {
    if (id === seq) error.value = String(e);
  }
}
const visible = ref(false);
async function show() {
  visible.value = true;
  await nextTick();
  panel.value?.showModal();
  editing.value = false;
  note.value = "";
  only.value = false;
  load();
}
async function act(kind: "save" | "read", item?: Message) {
  if (busy.value) return;
  busy.value = true;
  note.value = "";
  try {
    if (kind === "save") {
      await request("/api/inbox/preferences", {
        method: "PUT",
        body: JSON.stringify(prefs.value),
      });
      editing.value = false;
      note.value = "提醒设置已保存";
    } else if (!item || !item.seen) {
      await request(
        "/api/inbox/read" + (item ? "?message_id=" + item.id : ""),
        { method: "POST" },
      );
    }
    if (item) {
      panel.value?.close();
      emit("open", item.job_id);
    }
    await load(page.value);
  } catch (e) {
    error.value = String(e);
  } finally {
    busy.value = false;
  }
}
onMounted(() => {
  load();
  timer = window.setInterval(() => {
    if (!document.hidden && !panel.value?.open) load();
  }, 60000);
});
onUnmounted(() => clearInterval(timer));
watch(
  () => props.revision,
  () => load(),
);
</script>
<template>
  <button
    class="mast-ghost bell"
    aria-label="消息中心"
    title="消息中心"
    @click="show"
  >
    <Bell /><b v-if="unread">{{ unread > 99 ? "99+" : unread }}</b>
  </button>
  <Teleport to="body">
    <dialog
      v-if="visible"
      @close="visible = false"
      ref="panel"
      class="inbox"
      aria-label="消息中心"
    >
      <div class="heading">
        <h2>消息中心 · {{ unread }} 未读</h2>
        <button aria-label="关闭消息" @click="panel?.close()"><X /></button>
      </div>
      <div class="tools">
        <button
          :aria-pressed="!editing && !only"
          @click="
            editing = false;
            only = false;
            load();
          "
        >
          全部</button
        ><button
          :aria-pressed="!editing && only"
          @click="
            editing = false;
            only = true;
            load();
          "
        >
          未读</button
        ><button
          :aria-pressed="editing"
          @click="
            editing = false;
            note = '';
            load(1, true);
          "
        >
          提醒设置
        </button>
      </div>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="note" role="status">{{ note }}</p>
      <form v-if="editing" @submit.prevent="act('save')">
        <label
          >想投岗位提前几天提醒<input
            type="number"
            min="0"
            max="30"
            required
            v-model.number="prefs.deadline_days"
        /></label>
        <label
          >日程提前几小时提醒<input
            type="number"
            min="0"
            max="168"
            required
            v-model.number="prefs.event_hours"
        /></label>
        <small>填 0 关闭对应提醒。消息仅在站内展示。</small>
        <h3>每日新增岗位</h3>
        <label
          >岗位或单位关键词<input
            maxlength="120"
            placeholder="后端、金融科技"
            v-model.trim="prefs.keywords"
        /></label>
        <label
          >工作城市<input
            maxlength="40"
            placeholder="上海、杭州"
            v-model.trim="prefs.city"
        /></label>
        <label
          >每日提醒时间（{{ zone }}）<input
            type="time"
            required
            v-model="prefs.daily"
        /></label>
        <small
          >同一栏用逗号分隔，匹配任一项。两栏都填时须同时匹配，都留空则关闭。更改筛选后只提醒新入库岗位。</small
        >
        <button class="primary" :disabled="busy">保存提醒设置</button>
      </form>
      <template v-else>
        <button class="link" :disabled="busy || !unread" @click="act('read')">
          全部标为已读
        </button>
        <p class="empty" v-if="!items.length && !error">
          {{ only ? "没有未读消息" : "暂无消息，可在提醒设置中订阅新岗位。" }}
        </p>
        <button
          v-for="m in items"
          :key="m.id"
          class="message"
          :disabled="busy"
          @click="act('read', m)"
        >
          <small>{{ m.seen ? "" : "● " }}{{ m.kind }} · {{ m.created }}</small
          ><strong>{{ m.title }}</strong
          ><span>{{ m.body }}</span>
        </button>
        <div class="tools" v-if="total > 15">
          <button :disabled="page <= 1" @click="load(page - 1)">上一页</button
          >{{ page }} / {{ Math.ceil(total / 15)
          }}<button :disabled="page * 15 >= total" @click="load(page + 1)">
            下一页
          </button>
        </div>
      </template>
    </dialog>
  </Teleport>
</template>
<style scoped>
.bell {
  position: relative;
}
.bell b {
  position: absolute;
  right: -5px;
  top: -8px;
  background: var(--crimson);
  color: white;
  border-radius: 14px;
  font-size: 11px;
  padding: 1px 5px;
}
dialog.inbox {
  width: min(500px, 100vw);
  padding: 18px;
  overflow-y: auto;
  color: var(--ink);
}
.tools {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin: 14px 0;
}
.tools button {
  padding: 8px 12px;
}
[aria-pressed="true"] {
  background: var(--crimson-soft);
  color: var(--crimson);
}
.message,
form,
label {
  display: grid;
  gap: 7px;
  text-align: left;
}
.message {
  width: 100%;
  justify-content: stretch;
  margin: 10px 0;
  white-space: normal;
  overflow-wrap: anywhere;
}
form {
  gap: 14px;
}
input {
  min-width: 0;
  width: 100%;
}
small {
  color: var(--muted);
}
[role="alert"] {
  color: var(--danger);
}
[role="status"] {
  color: var(--teal);
}
</style>
