<script setup lang="ts">
import { ref } from "vue";
import { Sparkles, ThumbsUp, ThumbsDown } from "lucide-vue-next";
import { request } from "./api";
import { getProfile, type Match } from "./rank";
import type { Job } from "./model";

const props = defineProps<{ job: Job; match: Match }>();
const p = getProfile();
const busy = ref(false),
  error = ref(""),
  advice = ref<{ fit: string; gap: string; action: string }>(),
  fbSent = ref<"" | "useful" | "not_fit">(""),
  fbError = ref("");

const text = ref(
  [
    "岗位：" + props.job.title,
    "工作地点：" + props.job.location,
    "岗位资料：" + JSON.stringify(props.job.requirements || {}).slice(0, 2500),
    "候选人：" +
      [p?.degree, p?.major, p?.graduation, p?.roles, p?.cities, p?.skills]
        .filter(Boolean)
        .join("，")
        .slice(0, 1400),
    "需核对：" + [...props.match.blocked, ...props.match.checks].join("；"),
  ].join("\n"),
);

async function sendFeedback(action: "useful" | "not_fit") {
  fbError.value = "";
  try {
    await request("/api/recommendations/feedback", {
      method: "POST",
      body: JSON.stringify({
        job_id: props.job.id,
        action,
        strategy: props.match.channels ? "multi_stage" : "semantic",
        score: props.match.score,
        channels: props.match.channels || {},
      }),
    });
    fbSent.value = action;
  } catch (e) {
    fbError.value = String(e);
  }
}

async function analyze() {
  if (!confirm("确认将上方文本发送给已配置的模型？可能产生费用。")) return;
  busy.value = true;
  error.value = "";
  try {
    advice.value = await request(
      "/api/recommendations/" + props.job.id + "/advice",
      {
        method: "POST",
        body: JSON.stringify({ text: text.value, consent: true }),
      },
    );
  } catch (e) {
    error.value = String(e);
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <div class="match">
    <div class="head">
      <b>匹配分 {{ match.score }} / 100</b>
      <small v-if="match.rrf_score != null"
        >RRF {{ (match.rrf_score * 100).toFixed(1) }} · 完整度
        {{ match.quality_score ?? "—" }}</small
      >
    </div>
    <p v-if="match.blocked.length" class="hot">
      条件冲突　{{ match.blocked.join("；") }}
    </p>
    <small>{{ match.reasons.join("　") || "缺少匹配依据" }}</small>
    <div v-if="match.channels" class="channels">
      <span :class="{ on: match.channels.semantic.hit }">
        语义
        {{
          match.channels.semantic.hit
            ? "#" + match.channels.semantic.rank + " (" + match.channels.semantic.score + ")"
            : "未命中"
        }}
      </span>
      <span :class="{ on: match.channels.skill.hit }">
        技能
        {{
          match.channels.skill.hit
            ? match.channels.skill.matched.join("/") || "#" + match.channels.skill.rank
            : "未命中"
        }}
      </span>
      <span :class="{ on: match.channels.city.hit }">
        城市 {{ match.channels.city.matched || "待确认" }}
      </span>
      <span :class="{ on: match.channels.quality.hit }">
        公告质量 {{ match.channels.quality.completeness }} 分
      </span>
    </div>
    <p v-if="match.checks.length">待核对　{{ match.checks.join("；") }}</p>
    <p v-if="match.gaps.length">
      岗位提到、画像未列的技能　{{ match.gaps.join("、") }}
    </p>
    <div class="fb">
      <small>这条推荐有帮助吗？</small>
      <button
        type="button"
        :class="{ chosen: fbSent === 'useful' }"
        @click="sendFeedback('useful')"
      >
        <ThumbsUp />准确
      </button>
      <button
        type="button"
        :class="{ chosen: fbSent === 'not_fit' }"
        @click="sendFeedback('not_fit')"
      >
        <ThumbsDown />不太匹配
      </button>
      <small v-if="fbSent">已记入评测看板</small>
      <small v-if="fbError" class="hot">{{ fbError }}</small>
    </div>
    <details>
      <summary>AI 投递建议</summary>
      <small>请先核对发送内容。不会自动附加项目经历或简历原件。</small>
      <textarea
        aria-label="建议请求内容"
        rows="6"
        v-model="text"
        maxlength="5000"
        :disabled="busy"
        @input="advice = undefined"
      />
      <button
        type="button"
        :disabled="busy || text.length < 4 || text.length > 5000"
        @click="analyze"
      >
        <Sparkles />{{ busy ? "正在生成…" : "确认并生成建议" }}
      </button>
      <small v-if="error" class="hot">{{ error }}</small>
      <template v-if="advice"
        ><p>匹配点　{{ advice.fit }}</p>
        <p>差距　{{ advice.gap }}</p>
        <p>建议　{{ advice.action }}</p></template
      >
    </details>
  </div>
</template>
<style scoped>
.match {
  background: linear-gradient(135deg, #f5f8ff 0%, #f0f9ff 100%);
  border: 1px solid #dbe7ff;
  border-radius: 14px;
  padding: 16px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
}
.channels {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}
.channels span {
  font-size: 12px;
  padding: 3px 9px;
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.75);
  border: 1px solid #e2e8f0;
  color: var(--muted);
}
.channels span.on {
  background: #e0e7ff;
  border-color: #c7d2fe;
  color: #3730a3;
  font-weight: 550;
}
.fb {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed #cbd5e1;
}
.fb button {
  font-size: 12px;
  padding: 5px 11px;
  border-radius: 8px;
}
.fb button.chosen {
  background: var(--blue);
  border-color: var(--blue);
  color: white;
}
p,
summary {
  margin-top: 9px;
  font-size: 13px;
}
summary,
b {
  color: var(--blue);
}
textarea {
  width: 100%;
  margin: 10px 0;
}
</style>
