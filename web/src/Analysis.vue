<script setup lang="ts">
import Quality, { type Report } from "./Quality.vue";
import { computed, onMounted, ref, watch } from "vue";
import { Sparkles, FileText, ChevronDown, CircleAlert } from "lucide-vue-next";
import Supplement from "./Supplement.vue";
import { request } from "./api";
const props = defineProps<{ id: number; current: string }>();
const emit = defineEmits<{ apply: [value: string] }>();
type Fact = { field: string; value: string; quote: string; position: string };
type Analysis = {
  text: string;
  facts: Fact[];
  created_at: string;
  model: string;
  cached?: boolean;
  warnings?: string[];
  tokens?: number;
  version?: number;
};
const path = "/api/jobs/" + props.id;
const preview = ref<{ overview: string; hint: string }>();
const result = ref<Analysis>(),
  source = ref(""),
  model = ref(""),
  draft = ref(""),
  busy = ref(""),
  error = ref(""),
  editing = ref(false);
const quality = ref<Report>();
const checked = ref("");
const paused = ref(false);
const ready = ref(false);
const scoreError = ref(false);
async function evaluate(text: string) {
  const report: Report = await request(path + "/quality", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
  if (draft.value.trim() === text) {
    scoreError.value = false;
    quality.value = report;
    checked.value = text;
  }
  return report;
}
watch(draft, (_, __, cleanup) => {
  paused.value = false;
  if (!ready.value || checked.value === draft.value.trim()) return;
  const timer = setTimeout(
    () =>
      evaluate(draft.value.trim()).catch(() => {
        scoreError.value = true;
      }),
    350,
  );
  cleanup(() => clearTimeout(timer));
});
const changed = computed(
  () => !!result.value && draft.value.trim() !== result.value.text,
);
const groups = computed(() => {
  const sets = [
    { title: "岗位职责", fields: ["岗位职责"] },
    {
      title: "任职条件",
      fields: [
        "学历",
        "专业",
        "经验",
        "政治面貌",
        "资格证书",
        "毕业届别",
        "其他要求",
      ],
    },
    { title: "技能与优先条件", fields: ["技能", "优先条件"] },
    {
      title: "报名与流程",
      fields: ["截止日期", "报名方式", "招聘流程", "招聘类型"],
    },
  ];
  return sets
    .map((g) => ({
      ...g,
      items:
        result.value?.facts.filter((f) => g.fields.includes(f.field)) || [],
    }))
    .filter((g) => g.items.length);
});
const basic = computed(
  () =>
    result.value?.facts.filter((f) =>
      ["单位", "岗位", "地点"].includes(f.field),
    ) || [],
);
async function run(label: string, action: () => Promise<void>) {
  if (busy.value) return;
  busy.value = label;
  error.value = "";
  try {
    await action();
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e);
    editing.value = true;
  } finally {
    busy.value = "";
  }
}
onMounted(() =>
  run("加载已存结果", async () => {
    const data = await request<{source:string;model:string;result?:Analysis;quality?:Report}>(path + "/analysis");
    source.value = data.source;
    model.value = data.model;
    result.value = data.result;
    draft.value = data.result?.text || "";
    quality.value = data.quality;
    checked.value = draft.value.trim();
    ready.value = true;
  }),
);
const lookup = ref(false);
function useRow(text: string, append = false) {
  if (append && draft.value.trim()) {
    if (draft.value.includes(text)) {
      error.value = "这段内容已在正文中";
      return;
    }
    text = draft.value.trim() + "\n\n" + text;
  }
  if (text.length > 24000) {
    error.value = "正文过长，请手动选取关键段落";
    return;
  }
  if (
    !append &&
    draft.value.trim() &&
    draft.value !== result.value?.text &&
    !confirm("替换尚未保存的正文？")
  )
    return;
  draft.value = text;
  preview.value = undefined;
  editing.value = true;
  error.value = "";
}
async function read() {
  const response = await request<{text:string;overview:string;hint:string}>(path + "/notice", { method: "POST" }).catch(
    (e) => {
      lookup.value = true;
      throw e;
    },
  );
  if (response.hint) lookup.value = true;
  preview.value = response.hint ? response : undefined;
  if (preview.value) return false;
  draft.value = response.text;
  return true;
}
function parse(auto: boolean, useModel: boolean) {
  if (
    auto &&
    draft.value.trim() &&
    (!result.value || changed.value) &&
    !confirm("自动读取会替换尚未解析的文本，继续吗？")
  )
    return;
  run(auto ? "正在读取招聘详情" : "正在解析", async () => {
    if (auto && !(await read())) return;
    if (
      auto &&
      useModel &&
      result.value?.model === model.value &&
      result.value?.text === draft.value.trim() &&
      result.value?.version
    ) {
      result.value.cached = true;
      return;
    }
    if (useModel) {
      const text = draft.value.trim();
      const report = await evaluate(text);
      if (!report.allowed || (auto && !report.auto)) {
        lookup.value = true;
        paused.value = report.allowed;
        editing.value = !report.allowed;
        return;
      }
    }
    paused.value = false;
    busy.value = useModel ? "正在核验岗位要求" : "正在本地解析";
    result.value = await request(path + "/analysis", {
      method: "POST",
      body: JSON.stringify({
        text: draft.value.trim(),
        mode: useModel ? "model" : "local",
      }),
    });
    preview.value = undefined;
    draft.value = result.value!.text;
    editing.value = false;
  });
}
</script>
<template>
  <div class="analysis">
    <div class="title">
      <Sparkles />岗位分析<small>{{ model || "本地模式" }}</small>
    </div>
    <Quality v-if="quality && checked === draft.trim()" :report="quality" />
    <small v-else-if="scoreError">评分暂不可用，重新编辑正文后再试。</small>
    <small v-else-if="ready">正在更新完整度…</small>
    <button
      v-if="paused"
      type="button"
      class="primary"
      :disabled="!!busy"
      @click="parse(false, true)"
    >
      继续分析当前正文
    </button>
    <article v-if="preview" aria-live="polite">
      <b>原网页信息</b>
      <blockquote>{{ preview.overview }}</blockquote>
      <small>{{ preview.hint }}</small>
    </article>
    <small v-if="!result && !preview && !paused && !draft"
      >自动读取招聘详情，提取职责、任职条件与报名时间。</small
    >
    <template v-if="result">
      <small v-if="result.text.includes('来源：')"
        >补充资料出处见「查看或粘贴正文」末尾。</small
      >
      <small
        >{{ result.model || "本地规则" }} ·
        {{ new Date(result.created_at).toLocaleString("zh-CN") }}
        {{ result.cached ? " · 已复用，未再次调用" : "" }}</small
      >
      <small v-if="result.tokens">原分析用量 {{ result.tokens }} tokens</small>
      <p v-if="!result.version" class="warning">
        旧版解析记录。点击下方按钮读取完整职位详情。
      </p>
      <p v-if="changed" class="warning">正文已变化，当前显示上次保存的结果。</p>
      <p v-for="warning in result.warnings" class="warning">
        <CircleAlert />{{ warning }}
      </p>
      <article v-for="g in groups" :key="g.title">
        <b>{{ g.title }}</b>
        <div v-for="fact in g.items" class="item">
          <small v-if="fact.position">{{ fact.position }}</small>
          <span v-if="fact.field !== g.title">{{ fact.field }} · </span
          >{{ fact.value }}
          <details>
            <summary>原文依据</summary>
            <blockquote>{{ fact.quote }}</blockquote>
          </details>
          <button
            type="button"
            v-if="fact.field === '截止日期' && !changed"
            :disabled="!!busy || fact.value === current"
            @click="emit('apply', fact.value)"
          >
            {{ fact.value === current ? "与表单一致" : "填入截止日期" }}
          </button>
        </div>
      </article>
      <details v-if="basic.length">
        <summary>基础信息 · {{ basic.length }} 项</summary>
        <small v-for="f in basic">{{ f.field }} · {{ f.value }}</small>
      </details>
      <small v-if="result.facts.some((f) => f.field === '截止日期')"
        >核对日期后请保存岗位，提醒才会更新。</small
      >
      <small v-else>未提取到明确的报名截止日期。</small>
    </template>
    <p v-if="error" role="alert" class="hot">{{ error }}</p>
    <small v-if="busy" role="progressbar">{{ busy }}…</small>
    <small v-if="model"
      >智能分析会将招聘正文发送给模型，可能产生费用。信息不足时不调用。</small
    >
    <small v-else>当前使用本地规则，配置模型后可开启智能分析。</small>
    <small v-if="draft.includes('来源：') && draft !== result?.text"
      >已选择补充资料。展开下方正文，点击「分析此正文」。</small
    >
    <button
      type="button"
      class="primary"
      v-if="!paused"
      :disabled="!!busy"
      @click="parse(true, !!model)"
    >
      <Sparkles />{{
        model
          ? preview
            ? "重新读取网页"
            : result?.version
              ? "更新网页并分析"
              : "一键智能分析"
          : "读取网页并本地解析"
      }}
    </button>
    <Supplement
      :path="path"
      :automatic="lookup"
      :disabled="!!busy"
      @use="useRow"
    />
    <details
      :open="editing"
      @toggle="editing = ($event.target as HTMLDetailsElement).open"
      class="editor"
    >
      <summary><FileText />查看或粘贴正文<ChevronDown /></summary>
      <small
        >可粘贴公开招聘公告，解析后会保存文本及结果。请勿输入个人隐私。</small
      >
      <textarea
        aria-label="公告正文"
        v-model="draft"
        :disabled="!!busy"
        maxlength="24000"
        rows="6"
        placeholder="粘贴岗位职责、专业要求、报名时间等…"
      />
      <div class="actions">
        <button
          type="button"
          :disabled="!!busy || !draft.trim()"
          @click="parse(false, false)"
        >
          本地解析
        </button>
        <button
          v-if="model"
          type="button"
          :disabled="
            !!busy ||
            !draft.trim() ||
            (checked === draft.trim() && quality && !quality.allowed)
          "
          @click="parse(false, true)"
        >
          分析此正文
        </button>
        <button
          type="button"
          :disabled="!!busy"
          @click="
            run('读取中', async () => {
              await read();
            })
          "
        >
          仅读取网页
        </button>
      </div>
      <details>
        <summary>查看采集字段</summary>
        <blockquote>{{ source }}</blockquote>
      </details>
    </details>
  </div>
</template>
<style scoped>
.analysis {
  min-width: 0;
  background: linear-gradient(145deg, #eef2ff, #f8faff 45%);
  padding: 15px;
  border: 1px solid #dce4fc;
  border-radius: 14px;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 11px;
  overflow-wrap: anywhere;
}
.title,
.editor > summary,
.actions {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.title {
  font-weight: 650;
  color: #384fc5;
  font-size: 16px;
}
.title small,
.editor > summary svg:last-child {
  margin-left: auto;
}
small {
  margin: 0;
  font-size: 12px;
}
article {
  margin: 0;
  display: block;
  padding: 14px;
  background: white;
  border: 1px solid var(--line);
  border-radius: 10px;
}
.item {
  padding-top: 9px;
  line-height: 1.7;
}
.item + .item {
  margin-top: 8px;
  border-top: 1px solid var(--line);
}
.item span {
  color: #51618e;
}
summary {
  font-size: 13px;
  color: var(--blue);
  padding: 4px 0;
}
blockquote {
  white-space: pre-wrap;
  margin: 4px 0;
  padding: 8px;
  background: #f0f4fc;
  border-left: 2px solid #96a7ee;
  font-size: 13px;
}
textarea {
  width: 100%;
  margin: 8px 0;
}
.actions button,
.item button {
  font-size: 13px;
  padding: 8px;
}
.warning {
  background: #fff3d8;
  color: #824b03;
  padding: 10px;
  border-radius: 8px;
}
.warning svg {
  vertical-align: middle;
  margin-right: 5px;
}
</style>
