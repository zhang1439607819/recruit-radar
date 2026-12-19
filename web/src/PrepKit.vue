<script setup lang="ts">
import { ref, watch } from "vue";
import { BookOpenCheck, Download, ClipboardPlus, Sparkles } from "lucide-vue-next";
import { request } from "./api";
import { profileKey } from "./rank";
import type { Job } from "./model";

type PrepData = {
  job_id: number;
  title: string;
  company: string;
  track: string;
  track_tags: string[];
  score: number | null;
  facts_count: number;
  resume_alignment: {
    matched_skills: string[];
    focus_keywords: string[];
    bullets: string[];
  };
  exam_syllabus: { module: string; items: string }[];
  interview_questions: { question: string; focus: string; evidence: string }[];
  checklist: string[];
  markdown: string;
  ai_preview: string;
};

type AiPrep = {
  resume_tip: string;
  mock_qa: string;
  study_plan: string;
};

const props = defineProps<{ job: Job }>();
const emit = defineEmits<{ "append-notes": [text: string] }>();

const loading = ref(false);
const error = ref("");
const kit = ref<PrepData | null>(null);
const copied = ref(false);
const aiText = ref("");
const aiBusy = ref(false);
const aiError = ref("");
const aiRes = ref<AiPrep | null>(null);

watch(
  () => props.job.id,
  () => {
    kit.value = null;
    error.value = "";
    copied.value = false;
    aiText.value = "";
    aiError.value = "";
    aiRes.value = null;
  },
);

function readRawProfile() {
  try {
    const raw = JSON.parse(localStorage.getItem(profileKey) || "null");
    return raw?.fields || {};
  } catch {
    return {};
  }
}

async function generate() {
  loading.value = true;
  error.value = "";
  copied.value = false;
  try {
    const f = readRawProfile();
    const res = await request<PrepData>(`/api/recommendations/${props.job.id}/prep`, {
      method: "POST",
      body: JSON.stringify({
        profile: {
          degree: f.degree || "",
          major: f.major || "",
          graduation: f.graduation || "",
          roles: f.roles || "",
          skills: f.skills || "",
          cities: f.cities || "",
          industries: Array.isArray(f.industries) ? f.industries : [],
          channel: f.channel || "",
          projects: f.projects || "",
          experience: f.experience || "",
        },
        strategy: "multi_stage",
      }),
    });
    kit.value = res;
    aiText.value = res.ai_preview || "";
  } catch (e) {
    error.value = String(e);
  } finally {
    loading.value = false;
  }
}

function appendToNotes() {
  if (!kit.value) return;
  const summary = [
    `[备考赛道] ${kit.value.track}`,
    kit.value.resume_alignment.focus_keywords.length
      ? `[重点补强] ${kit.value.resume_alignment.focus_keywords.slice(0, 5).join("、")}`
      : "",
    kit.value.checklist[0] ? `[核对提醒] ${kit.value.checklist[0]}` : "",
  ]
    .filter(Boolean)
    .join("\n");
  emit("append-notes", summary);
  copied.value = true;
}

function downloadMd() {
  if (!kit.value) return;
  const blob = new Blob([kit.value.markdown], {
    type: "text/markdown;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const safeName = (kit.value.title || "prep").replace(/[\\/:*?"<>|]/g, "_").slice(0, 36);
  a.href = url;
  a.download = `备考方案-${safeName}.md`;
  a.click();
  URL.revokeObjectURL(url);
}

async function runAiPrep() {
  if (
    !confirm(
      "确认将上方备考提示词发送给已配置的模型？可能产生费用。请先核对已移除隐私信息。",
    )
  )
    return;
  aiBusy.value = true;
  aiError.value = "";
  try {
    aiRes.value = await request(`/api/recommendations/${props.job.id}/prep/ai`, {
      method: "POST",
      body: JSON.stringify({ text: aiText.value, consent: true }),
    });
  } catch (e) {
    aiError.value = String(e);
  } finally {
    aiBusy.value = false;
  }
}
</script>

<template>
  <div class="prep-box">
    <div class="prep-head">
      <div class="prep-title">
        <BookOpenCheck class="prep-ico" />
        <div>
          <strong>笔面试备考方案</strong>
          <small>基于公告核验事实与个人画像本地生成（零费用）</small>
        </div>
      </div>
      <button
        type="button"
        class="prep-gen"
        :disabled="loading"
        @click="generate"
      >
        {{ loading ? "生成中…" : kit ? "重新生成" : "生成方案" }}
      </button>
    </div>

    <p v-if="error" class="hot">{{ error }}</p>

    <div v-if="kit" class="prep-body">
      <div class="prep-track">
        <span class="track-pill">{{ kit.track }}</span>
        <small>
          已引用 {{ kit.facts_count }} 条公告事实
          <template v-if="kit.score != null"> · 匹配分 {{ kit.score }}</template>
        </small>
      </div>

      <div class="prep-sec">
        <b>一、简历重点对齐</b>
        <div class="prep-tags" v-if="kit.resume_alignment.matched_skills.length || kit.resume_alignment.focus_keywords.length">
          <span
            v-for="s in kit.resume_alignment.matched_skills"
            :key="'m-' + s"
            class="tag-hit"
            >命中：{{ s }}</span
          >
          <span
            v-for="g in kit.resume_alignment.focus_keywords"
            :key="'g-' + g"
            class="tag-gap"
            >可突出/补强：{{ g }}</span
          >
        </div>
        <ul>
          <li v-for="(b, idx) in kit.resume_alignment.bullets" :key="idx">
            {{ b }}
          </li>
        </ul>
      </div>

      <div class="prep-sec">
        <b>二、笔面试考点大纲</b>
        <div class="syl-list">
          <div class="syl-item" v-for="(s, idx) in kit.exam_syllabus" :key="idx">
            <span>{{ s.module }}</span>
            <p>{{ s.items }}</p>
          </div>
        </div>
      </div>

      <div class="prep-sec">
        <b>三、高频模拟追问（附证据依据）</b>
        <ol class="q-list">
          <li v-for="(q, idx) in kit.interview_questions" :key="idx">
            <p>{{ q.question }}</p>
            <small>{{ q.focus }} · {{ q.evidence }}</small>
          </li>
        </ol>
      </div>

      <div class="prep-sec">
        <b>四、投递前核对清单</b>
        <ul>
          <li v-for="(c, idx) in kit.checklist" :key="idx">{{ c }}</li>
        </ul>
      </div>

      <div class="prep-acts">
        <button type="button" @click="appendToNotes">
          <ClipboardPlus />{{ copied ? "已写入备注" : "写入求职备注" }}
        </button>
        <button type="button" @click="downloadMd">
          <Download />导出 Markdown
        </button>
      </div>

      <details class="prep-ai">
        <summary><Sparkles class="ai-ico" /> AI 备考精修（STAR 改写与模拟答辩 · 需确认）</summary>
        <small>下方内容可自由编辑；确认后才会发送到已配置的模型。</small>
        <textarea
          v-model="aiText"
          rows="5"
          maxlength="4000"
          aria-label="备考精修提示词"
        />
        <button
          type="button"
          class="primary"
          :disabled="aiBusy || !aiText.trim()"
          @click="runAiPrep"
        >
          {{ aiBusy ? "精修中…" : "确认并生成 AI 精修" }}
        </button>
        <p v-if="aiError" class="hot">{{ aiError }}</p>
        <div v-if="aiRes" class="ai-res">
          <p><b>简历 STAR 改写重点：</b>{{ aiRes.resume_tip }}</p>
          <p><b>模拟高频追问与答题思路：</b>{{ aiRes.mock_qa }}</p>
          <p><b>投递前 7 天冲刺计划：</b>{{ aiRes.study_plan }}</p>
        </div>
      </details>
    </div>
  </div>
</template>

<style scoped>
.prep-box {
  border: 1px solid #d7e3fc;
  background: linear-gradient(180deg, #f8faff 0%, #ffffff 100%);
  border-radius: 13px;
  padding: 13px 14px;
  display: grid;
  gap: 10px;
}
.prep-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.prep-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.prep-ico {
  width: 18px;
  height: 18px;
  color: var(--blue);
  flex: none;
}
.prep-title strong {
  font-size: 14px;
  margin: 0;
  color: var(--ink);
}
.prep-title small {
  font-size: 11.5px;
  margin-top: 1px;
}
.prep-gen {
  flex: none;
  padding: 6px 11px;
  font-size: 12.5px;
  background: var(--blue-soft);
  border-color: #bfdbfe;
  color: var(--blue);
}
.prep-body {
  display: grid;
  gap: 11px;
  border-top: 1px solid var(--line-soft);
  padding-top: 10px;
}
.prep-track {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px;
}
.track-pill {
  background: #eef2ff;
  color: #3730a3;
  font-size: 12px;
  font-weight: 650;
  padding: 3px 9px;
  border-radius: 999px;
}
.prep-sec {
  display: grid;
  gap: 6px;
}
.prep-sec b {
  font-size: 13px;
  color: var(--ink);
}
.prep-sec ul,
.prep-sec ol {
  margin: 0;
  padding-left: 18px;
  display: grid;
  gap: 5px;
  font-size: 12.5px;
  color: var(--ink-2);
  line-height: 1.5;
}
.prep-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.tag-hit,
.tag-gap {
  font-size: 11.5px;
  padding: 2px 8px;
  border-radius: 6px;
  font-weight: 550;
}
.tag-hit {
  background: #ecfdf5;
  color: #047857;
}
.tag-gap {
  background: #fffbeb;
  color: #b45309;
}
.syl-list {
  display: grid;
  gap: 6px;
}
.syl-item {
  background: white;
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 8px 10px;
}
.syl-item span {
  display: block;
  font-size: 12px;
  font-weight: 650;
  color: var(--blue);
  margin-bottom: 2px;
}
.syl-item p {
  font-size: 12.5px;
  color: var(--ink-2);
  line-height: 1.45;
}
.q-list p {
  font-size: 12.5px;
  color: var(--ink);
  font-weight: 500;
}
.q-list small {
  font-size: 11.5px;
  color: var(--muted);
}
.prep-acts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.prep-acts button {
  padding: 6px 10px;
  font-size: 12.5px;
}
.prep-acts svg,
.ai-ico {
  width: 14px;
  height: 14px;
}
.prep-ai {
  border-top: 1px solid var(--line-soft);
  padding-top: 8px;
}
.prep-ai summary {
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--blue);
  font-size: 12.5px;
  font-weight: 600;
}
.prep-ai textarea {
  width: 100%;
  margin: 8px 0;
  font-size: 12px;
}
.ai-res {
  margin-top: 8px;
  background: var(--blue-soft);
  border: 1px solid #dbeafe;
  border-radius: 9px;
  padding: 10px;
  display: grid;
  gap: 6px;
  font-size: 12.5px;
}
</style>
