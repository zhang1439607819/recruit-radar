<script setup lang="ts">
import { ref } from "vue";
import { X, ExternalLink, Trash2, Target } from "lucide-vue-next";
import { api } from "./api";
import Match from "./Match.vue";
import Analysis from "./Analysis.vue";
import PrepKit from "./PrepKit.vue";
import { categories, pipelineStages, states, type Job } from "./model";
const emit = defineEmits(["changed", "diagnose"]);
const dialog = ref<HTMLDialogElement>(),
  job = ref<Job>(),
  busy = ref(false),
  error = ref("");
let backdropDown = false;
function isOutsideDialog(e: MouseEvent) {
  const el = dialog.value;
  if (!el || e.target !== el) return false;
  const r = el.getBoundingClientRect();
  return (
    e.clientX < r.left ||
    e.clientX > r.right ||
    e.clientY < r.top ||
    e.clientY > r.bottom
  );
}
function onPointerDown(e: PointerEvent) {
  backdropDown = isOutsideDialog(e);
}
function onBackdropClick(e: MouseEvent) {
  const shouldClose = !busy.value && backdropDown && isOutsideDialog(e);
  backdropDown = false;
  if (shouldClose) dialog.value?.close();
}
const blank = {
  title: "",
  company: "",
  location: "",
  category: "央国企",
  deadline: "",
  notes: "",
  url: "",
  pipeline_stage: "",
  next_event_at: "",
  next_event_title: "",
};
const form = ref({ ...blank });
function toLocalInput(dt?: string) {
  const s = (dt || "").trim();
  if (!s) return "";
  if (s.includes("T")) return s.slice(0, 16);
  if (s.includes(" ")) return s.replace(" ", "T").slice(0, 16);
  return `${s.slice(0, 10)}T09:00`;
}
function open(j?: Job) {
  job.value = j;
  form.value = j
    ? {
        ...blank,
        ...j,
        pipeline_stage: j.pipeline_stage || "",
        next_event_at: toLocalInput(j.next_event_at),
        next_event_title: j.next_event_title || "",
      }
    : { ...blank };
  error.value = "";
  dialog.value?.showModal();
  dialog.value?.scrollTo(0, 0);
}
function jumpToDiagnose() {
  if (!job.value) return;
  const id = job.value.id;
  dialog.value?.close();
  emit("diagnose", id);
}
function appendNotes(snippet: string) {
  const existing = (form.value.notes || "").trim();
  form.value.notes = existing ? `${existing}\n\n${snippet}` : snippet;
}
defineExpose({ open });
async function submit(remove = false) {
  if (busy.value || (remove && !confirm("永久删除这条岗位记录？"))) return;
  busy.value = true;
  try {
    const {
      deadline,
      category,
      notes,
      pipeline_stage,
      next_event_at,
      next_event_title,
    } = form.value;
    if (!job.value) await api.createManualJob(form.value);
    else if (remove) await api.deleteJob(job.value.id);
    else
      await api.updateJob(job.value.id, {
        version:job.value.version,
        deadline,
        category,
        notes,
        user_status: (form.value as Job).user_status,
        pipeline_stage,
        next_event_at: next_event_at ? next_event_at.replace("T", " ") : "",
        next_event_title: (next_event_title || "").trim(),
      });
    dialog.value?.close();
    emit("changed");
  } catch (e) {
    error.value = String(e);
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <dialog
    ref="dialog"
    @close="job = undefined"
    @cancel="busy && $event.preventDefault()"
    @pointerdown="onPointerDown"
    @click="onBackdropClick"
    aria-labelledby="drawerTitle"
  >
    <div class="heading">
      <h2 id="drawerTitle">{{ job ? "岗位详情" : "录入岗位" }}</h2>
      <button aria-label="关闭" :disabled="busy" @click="dialog?.close()">
        <X />
      </button>
    </div>
    <form @submit.prevent="submit()">
      <template v-if="job"
        ><h2>{{ job.title }}</h2>
        <p>{{ job.company }} · {{ job.location }}</p>
        <small
          >{{ job.source }}　{{ job.publish_date }}　{{
            job.tags.join(" · ")
          }}</small
        >
        <div class="drawer-links">
          <a
            v-if="/^https?:\/\//i.test(job.url)"
            :href="job.url"
            target="_blank"
            rel="noopener noreferrer"
            >查看原公告 <ExternalLink
          /></a>
          <button
            type="button"
            class="diag-jump-btn"
            @click="jumpToDiagnose"
          >
            <Target />去简历工坊靶向诊断
          </button>
        </div>
        <div class="stage-grid">
          <label
            >投递状态<select v-model="(form as Job).user_status">
              <option v-for="(label, key) in states" :value="key">
                {{ label }}
              </option>
            </select></label
          >
          <label
            >当前环节<select v-model="form.pipeline_stage">
              <option value="">未细分</option>
              <option
                v-for="st in pipelineStages.filter(Boolean)"
                :key="st"
                :value="st"
              >
                {{ st }}
              </option>
            </select></label
          >
        </div>
        <div class="event-box">
          <div class="event-box-head">
            <span>笔试 / 面试日程</span>
            <button
              v-if="form.next_event_at || form.next_event_title"
              type="button"
              class="link-sm"
              @click="
                form.next_event_at = '';
                form.next_event_title = '';
              "
            >
              清空日程
            </button>
          </div>
          <label
            >日程时间<input
              type="datetime-local"
              v-model="form.next_event_at"
          /></label>
          <label
            >日程说明<input
              type="text"
              maxlength="120"
              v-model.trim="form.next_event_title"
              placeholder="如：国家电网统一笔试 / 科技岗技术一面"
          /></label>
        </div></template
      >
      <template v-else>
        <label
          >岗位名称 *<input
            required
            minlength="2"
            maxlength="200"
            v-model.trim="form.title"
        /></label>
        <label
          >招聘单位<input maxlength="120" v-model.trim="form.company"
        /></label>
        <label
          >工作地区<input maxlength="80" v-model.trim="form.location"
        /></label>
        <label
          >公告链接 *<input
            type="url"
            required
            pattern="https?://.+"
            placeholder="https://"
            maxlength="1000"
            v-model.trim="form.url" /></label
      ></template>
      <label
        >岗位分类<select v-model="form.category">
          <option v-for="c in categories">{{ c }}</option>
        </select></label
      >
      <Match v-if="job?.match" :key="job.id" :job="job" :match="job.match" />
      <Analysis
        v-if="job"
        :key="job.id"
        :id="job.id"
        :current="form.deadline"
        @apply="form.deadline = $event"
      />
      <PrepKit
        v-if="job"
        :key="'prep-' + job.id"
        :job="job"
        @append-notes="appendNotes"
      />
      <label>截止日期<input type="date" v-model="form.deadline" /></label>
      <label
        >求职备注<textarea
          rows="5"
          maxlength="1000"
          v-model="form.notes"
          placeholder="记录投递进度、笔面试安排…"
        />
      </label>
      <div class="hot" role="alert">{{ error }}</div>
      <button class="primary" :disabled="busy">保存岗位</button>
      <button
        type="button"
        class="hot"
        v-if="job"
        :disabled="busy"
        @click="submit(true)"
      >
        <Trash2 />删除记录
      </button>
    </form>
  </dialog>
</template>
