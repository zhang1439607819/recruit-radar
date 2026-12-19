import { computed, ref, type Ref } from "vue";
import type { ResumeDoc } from "./types";

export function useResumeHistory(doc: Ref<ResumeDoc>) {
  const stack = ref<string[]>([]);
  const cursor = ref(-1);
  const canUndo = computed(() => cursor.value > 0);
  const canRedo = computed(() => cursor.value < stack.value.length - 1);
  function snapshot() {
    const { templateId, pageBg, themeColor, fontFamily, elements } = doc.value;
    return JSON.stringify({
      templateId,
      pageBg,
      themeColor,
      fontFamily,
      elements,
    });
  }
  function resetHistory() {
    stack.value = [snapshot()];
    cursor.value = 0;
  }
  function commitHistory() {
    const state = snapshot();
    if (stack.value[cursor.value] === state) return;
    stack.value = [...stack.value.slice(0, cursor.value + 1), state].slice(-50);
    cursor.value = stack.value.length - 1;
  }
  function step(delta: -1 | 1) {
    const next = cursor.value + delta;
    if (!stack.value[next]) return;
    cursor.value = next;
    Object.assign(doc.value, JSON.parse(stack.value[next]));
  }
  return { canUndo, canRedo, commitHistory, resetHistory, step };
}
