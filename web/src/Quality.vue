<script setup lang="ts">
export type Report = {
  profile: string;
  score: number;
  tip: string;
  reason: string;
  missing: string[];
  allowed: boolean;
  auto: boolean;
  warnings: string[];
  weights: Record<string, number>;
  evidence: Record<string, string>;
};
defineProps<{ report: Report }>();
</script>
<template>
  <div class="quality">
    <div class="line">
      <b>信息完整度</b><strong>{{ report.score }} / 100</strong>
    </div>
    <meter
      aria-label="字段完整度"
      :value="report.score"
      min="0"
      max="100"
      low="50"
      high="80"
      optimum="100"
    />
    <small>{{ report.reason }}</small>
    <small v-if="report.missing.length"
      >待核实　{{ report.missing.join("、") }}</small
    >
    <details>
      <summary>{{ report.profile }} · 评分依据</summary>
      <p>{{ report.tip }}</p>
      <div v-for="(w, k) in report.weights" :key="k" class="criterion">
        <span>{{ k }}</span
        ><span>{{ report.evidence[k] || "未识别" }}</span
        ><b>{{ report.evidence[k] ? w : 0 }}/{{ w }}</b>
      </div>
      <small
        >按采集字段和当前正文估算。分数只反映字段覆盖情况，不能证明内容准确或岗位适合你。</small
      >
    </details>
  </div>
</template>
<style scoped>
.quality {
  padding: 12px;
  border-radius: 10px;
  background: white;
  border: 1px solid var(--line);
}
.line {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
strong {
  font-size: 16px;
  color: #384fc5;
  margin: 0;
}
meter {
  width: 100%;
  height: 12px;
  display: block;
  margin: 6px 0;
}
summary {
  font-size: 13px;
  color: var(--blue);
  margin-top: 8px;
}
p {
  margin: 6px 0;
}
.criterion {
  display: grid;
  grid-template-columns: 62px 1fr 36px;
  gap: 6px;
  align-items: start;
  border-top: 1px solid var(--line);
  padding: 6px 0;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.criterion b {
  text-align: right;
}
</style>
