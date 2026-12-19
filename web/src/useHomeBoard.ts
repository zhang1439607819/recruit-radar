import { computed, ref, watch } from "vue";
import { api } from "./api";
import type { Job } from "./model";

export function useHomeBoard(latest: () => Job[]) {
  const boardCategory = ref("");
  const boardLoading = ref(false);
  const boardError = ref("");
  const jobs = ref<Job[]>([]);
  const revision = ref(0);
  const displayedJobs = computed(() =>
    boardCategory.value ? jobs.value : latest().slice(0, 6),
  );
  function loadBoardCategory(category: string) {
    boardCategory.value = category;
    revision.value++;
  }
  watch([boardCategory, revision, latest], async ([category], _, cleanup) => {
    boardError.value = "";
    boardLoading.value = !!category;
    jobs.value = [];
    if (!category) return;
    const controller = new AbortController();
    cleanup(() => controller.abort());
    const { signal } = controller;
    try {
      const page = await api.listJobs(
        { category, page_size: 6, sort_by: "latest" },
        signal,
      );
      if (!signal.aborted) jobs.value = page.items;
    } catch (error) {
      if (!signal.aborted)
        boardError.value =
          error instanceof Error ? error.message : "分类加载失败";
    } finally {
      if (!signal.aborted) boardLoading.value = false;
    }
  });
  return {
    boardCategory,
    boardLoading,
    boardError,
    displayedJobs,
    loadBoardCategory,
  };
}
