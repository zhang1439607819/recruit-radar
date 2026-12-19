import { computed, ref, watch, onUnmounted, type Ref } from "vue";
import { request } from "./api";
import { expired } from "./session";

export type Step = {
  source_name: string;
  display_name: string;
  status: string;
  elapsed_ms: number | null;
  fetched: number;
  inserted: number;
  updated: number;
  filtered: number;
  reason: string;
  parent_id: number | null;
  attempt: number;
  pending: number;
  enabled: number;
  latest: number;
};
export type Run = {
  id: number;
  started: string;
  finished: string | null;
  origin: string;
  status: string;
  inserted: number;
  failed: string;
  steps: Step[];
};
export type History = {
  enabled: boolean;
  minutes: number;
  auto_retry: boolean;
  runs: Run[];
};
export function completed(run: Run) {
  return run.steps.filter((s) => ["完成", "失败", "中断"].includes(s.status))
    .length;
}

export function useCollection(
  admin: boolean,
  view: Ref<number>,
  toast: (text: string) => void,
  changed: () => void,
) {
  const history = ref<History>();
  const error = ref("");
  const posting = ref(false);
  const tracking = ref<number>();
  const syncing = computed(() => posting.value || tracking.value !== undefined);
  const progress = computed(() => {
    const run = history.value?.runs.find((r) => r.id === tracking.value);
    return run?.steps.length
      ? `采集中 ${completed(run)}/${run.steps.length}`
      : "采集中";
  });
  let timer: number | undefined;
  let reader: AbortController | undefined;
  let disposed = false;
  function stop() {
    clearTimeout(timer);
    reader?.abort();
  }
  async function refresh() {
    stop();
    if (!admin || expired.value || disposed || posting.value) return;
    reader = new AbortController();
    const { signal } = reader;
    try {
      const data = await request<History>("/api/sources/tasks/history", {
        signal,
      });
      if (signal.aborted) return;
      const previous = history.value?.runs[0]?.id;
      const watched = data.runs.find((r) => r.id === tracking.value);
      const active = data.runs.find((r) => r.status === "运行中");
      const finished =
        tracking.value !== undefined &&
        (!watched || watched.status !== "运行中");
      history.value = data;
      error.value = "";
      tracking.value = active?.id;
      if (finished && watched)
        toast(
          `采集 #${watched.id} ${watched.status}，新增 ${watched.inserted} 条`,
        );
      if (
        finished ||
        (previous !== undefined && previous !== data.runs[0]?.id && !active)
      )
        changed();
    } catch (e) {
      if (!signal.aborted) error.value = String(e);
    } finally {
      if (
        !signal.aborted &&
        (tracking.value !== undefined || view.value === 4)
      ) {
        timer = window.setTimeout(
          refresh,
          error.value ? 6000 : tracking.value !== undefined ? 1500 : 15000,
        );
      }
    }
  }
  async function sync(name?: string, parent?: number) {
    if (syncing.value || !admin) return;
    stop();
    posting.value = true;
    try {
      const { id } = await request<{ id: number }>("/api/sources/tasks", {
        method: "POST",
        body: JSON.stringify({ source_name: name, retry_of: parent }),
      });
      tracking.value = id;
      toast(`采集 #${id} 已启动，可在系统设置查看进度`);
    } catch (e) {
      toast(String(e));
    } finally {
      posting.value = false;
      void refresh();
    }
  }
  watch([() => view.value === 4, expired], () => void refresh(), {
    immediate: true,
  });
  onUnmounted(() => {
    disposed = true;
    stop();
  });
  return { history, error, syncing, progress, sync, refresh };
}
