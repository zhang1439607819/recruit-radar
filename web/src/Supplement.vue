<script setup lang="ts">


import { computed, ref, watch } from "vue";
import { request } from "./api";
import { Link2, FileSpreadsheet, Upload } from "lucide-vue-next";
type Related = {
  id: number;
  text?: string;
  note?: string;
  source: string;
  publish_date: string;
  url: string;
  title: string;
};
type Trace = {
  portal: string;
  status: string;
  related: Related[];
  candidates: string[];
};
type Row = {
  sheet: string;
  row: number;
  location: string;
  title: string;
  place: string;
  text: string;
};
type Attachment = {
  format: string;
  note?: string;
  title: string;
  url: string;
  rows: Row[];
  error?: string;
};
const props = defineProps<{
  path: string;
  automatic: boolean;
  disabled: boolean;
}>();
const emit = defineEmits<{ use: [text: string, append?: boolean] }>();
const picker = ref<HTMLInputElement>();
async function upload(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  error.value = "";
  const ext = file.name.split(".").pop()?.toLowerCase();
  if (
    !ext ||
    !["pdf", "docx", "doc", "xlsx", "xls"].includes(ext) ||
    file.size > 4000000
  ) {
    error.value = "请选取不超过 4 MB 的 PDF、Word 或 Excel 文件";
    return;
  }
  loading.value = "import";
  try {
    const data = await request<Attachment>(
      props.path + "/attachments/import?ext=" + ext,
      {
        method: "POST",
        body: file,
        headers: { "Content-Type": "application/octet-stream" },
      },
    );
    files.value = [
      { ...data, title: file.name, url: "" },
      ...(files.value || []),
    ].slice(0, 10);
    q.value = "";
  } catch (e) {
    error.value = e instanceof Error ? e.message : "附件导入失败";
  } finally {
    loading.value = "";
  }
}
function select(file: Attachment, r: Row, append = false) {
  const source = file.url || "本地文件";
  emit(
    "use",
    [file.title, r.location, r.text, "来源：" + source].join("\n"),
    append,
  );
}
const trace = ref<Trace>(),
  files = ref<Attachment[]>(),
  loading = ref(""),
  error = ref(""),
  expandMsg = ref(""),
  q = ref("");
async function expandFile(items: Row[]) {
  if (!items.length || loading.value) return;
  error.value = "";
  expandMsg.value = "";
  loading.value = "expand";
  try {
    const res = await request<{inserted:number;updated:number}>(props.path + "/expand", {
      method: "POST",
      body: JSON.stringify({
        items: items.slice(0, 100).map((r) => ({
          title: r.title,
          place: r.place,
          location: r.location,
          sheet: r.sheet,
          text: r.text,
        })),
      }),
    });
    expandMsg.value =
      "已展开为独立岗位：新增 " +
      res.inserted +
      " 条，更新 " +
      res.updated +
      " 条，已自动纳入推荐池。";
  } catch (e) {
    error.value = String(e);
  } finally {
    loading.value = "";
  }
}
const visible = computed(() =>
  files.value?.map((f) => ({
    ...f,
    items: f.rows.filter((r) =>
      (
        r.sheet
          .replace("校园招聘", "校园招聘校招")
          .replace("社会招聘", "社会招聘社招") + r.text
      )
        .toLowerCase()
        .includes(q.value.trim().toLowerCase()),
    ),
  })),
);
async function load(type: "trace" | "attachments") {
  if (loading.value) return;
  error.value = "";
  loading.value = type;
  try {
    const url = props.path + "/" + type;
    if (type === "trace") trace.value = await request<Trace>(url);
    else files.value = await request<Attachment[]>(url);
  } catch (e) {
    error.value = String(e);
  } finally {
    loading.value = "";
  }
}
watch(
  () => props.automatic,
  (yes) => {
    if (yes && !trace.value) load("trace");
  },
  { immediate: true },
);
</script>
<template>
  <div class="supplement">
    <div class="controls">
      <button type="button" :disabled="!!loading" @click="load('trace')">
        <Link2 />查找来源
      </button>
      <button type="button" :disabled="!!loading" @click="load('attachments')">
        <FileSpreadsheet />读取附件
      </button>
      <input
        hidden
        ref="picker"
        type="file"
        accept=".doc,.docx,.xls,.xlsx,.pdf"
        @change="upload"
      />
      <button
        type="button"
        :disabled="!!loading || disabled"
        @click="picker?.click()"
      >
        <Upload />导入附件
      </button>
    </div>
    <small
      >PDF、Word、Excel，每份上限 4
      MB。文件交给当前后端解析，不保存原文件，不调用模型。</small
    >
    <small v-if="loading">{{
      loading === "import"
        ? "正在解析附件…"
        : loading === "trace"
          ? "核对招聘来源…"
          : "正在查找公告附件…"
    }}</small>
    <small v-if="error" class="hot">{{ error }}</small>
    <template v-if="trace">
      <a
        v-if="trace.portal"
        :href="trace.portal"
        target="_blank"
        rel="noopener noreferrer"
        >招聘单位官网入口 ↗</a
      >
      <small>{{ trace.status }}</small>
      <p v-for="title in trace.candidates">{{ title }}</p>
      <details v-if="trace.related.length" open>
        <summary>同单位同岗位线索（{{ trace.related.length }}）</summary>
        <small
          >发布日期相差不超过 45 天，可能为不同批次。请核对后再使用。</small
        >
        <div v-for="r in trace.related" :key="r.id">
          <a :href="r.url" target="_blank" rel="noopener noreferrer"
            >{{ r.source }}　{{ r.publish_date }}　#{{ r.id }} ↗</a
          >
          <small v-if="r.note">{{ r.note }}</small>
          <details v-if="r.text">
            <summary>核对其他来源的正文</summary>
            <pre>{{ r.text }}</pre>
            <button
              type="button"
              :disabled="disabled"
              @click="emit('use', r.text + '\n来源：' + r.url)"
            >
              使用此来源
            </button>
          </details>
        </div>
      </details>
      <small v-else>库中未找到同期同名岗位。</small>
    </template>
    <template v-if="files">
      <small v-if="!files.length">未发现可直接读取的附件链接。</small>
      <input
        v-if="files.some((f) => f.rows.length)"
        type="search"
        v-model="q"
        placeholder="搜索附件正文、岗位或工作地点"
        aria-label="筛选附件岗位"
      />
      <div v-for="file in visible">
        <b v-if="!file.url">{{ file.title }}</b><a
          v-else
          :href="file.url"
          target="_blank"
          rel="noopener noreferrer"
          >{{ file.title }} ↗</a
        >
        <small v-if="file.note">{{ file.note }}</small>
        <small>{{
          file.error ||
          (file.rows.length
            ? "显示 " +
              file.items.length +
              " / " +
              file.rows.length +
              " 条，展开核对原文"
            : "请打开原附件核对")
        }}</small>
        <div class="controls" v-if="file.items.length">
          <button
            type="button"
            :disabled="!!loading || disabled"
            @click="expandFile(file.items)"
          >
            {{
              loading === "expand"
                ? "正在展开入库…"
                : "一键展开为独立岗位入库（" +
                  Math.min(file.items.length, 100) +
                  " 条）"
            }}
          </button>
        </div>
        <small v-if="expandMsg">{{ expandMsg }}</small>
        <div class="list">
          <details v-for="r in file.items" :key="r.location">
            <summary>
              {{ r.title }}　{{ r.place }}<small>{{ r.location }}</small>
            </summary>
            <pre>{{ r.text }}</pre>
            <div class="controls">
              <button
                type="button"
                :disabled="disabled"
                @click="select(file, r)"
              >
                填入正文，待确认
              </button>
              <button
                type="button"
                :disabled="disabled"
                @click="select(file, r, true)"
              >
                追加至正文
              </button>
            </div>
          </details>
        </div>
      </div>
    </template>
  </div>
</template>
<style scoped>
.supplement {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 7px;
}
.controls {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
button,
a,
input {
  font-size: 13px;
  padding: 7px 10px;
  max-width: 100%;
}
a {
  margin: 5px 0;
  color: var(--blue);
  justify-content: start;
}
.list {
  max-height: 360px;
  overflow: auto;
}
summary {
  font-size: 13px;
  padding: 9px 0;
  border-bottom: 1px solid #dfe5f2;
}
pre {
  font: inherit;
  font-size: 13px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
