import { ref, watch, type Ref } from "vue";
import type { Job, Stats, Status, UpcomingEvent } from "./model";
import type { Filters } from "./useJobRoute";
import { api } from "./api";
function latestPreview(items: Job[]) {
  const seen = new Set<string>();
  return items
    .filter((j) => {
      const key = JSON.stringify([j.company, j.title, j.location]);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .slice(0, 6);
}

export function useJobList(
  view: Ref<number>,
  status: Ref<Status>,
  f: Filters,
  revision: Ref<number>,
) {
  const stats = ref<Stats>(),
    jobs = ref<Job[]>([]),
    urgent = ref<Job[]>([]),
    upcomingEvents = ref<UpcomingEvent[]>([]),
    total = ref(0),
    loading = ref(false),
    error = ref("");
  watch(
    () => [view.value, status.value, { ...f }, revision.value],
    (_, __, cleanup) => {
      const controller = new AbortController();
      const { signal } = controller;
      error.value = "";
      loading.value = true;
      const t = setTimeout(
        async () => {
          try {
            const i = view.value;
            if (i >= 4) return;
            const [list, summary, soon, events] = await Promise.all([
              api.listJobs(
                {
                  ...f,
                  page_size: i ? 15 : 30,
                  user_status: i === 3 ? status.value : "",
                  include_ignored: i === 3 && status.value === "ignored",
                  include_expired: i === 1 ? f.include_expired : i === 3,
                  only_urgent: i === 2,
                  sort_by: i === 2 ? "deadline" : f.sort_by,
                },
                signal,
              ),
              i !== 0 && i !== 1 && i !== 3 ? null : api.getStats(signal),
              i
                ? null
                : api.listJobs(
                    {
                      only_urgent: true,
                      sort_by: "deadline",
                      page_size: 20,
                    },
                    signal,
                  ),
              i === 0 || i === 3 ? api.listUpcomingEvents(45, signal) : null,
            ]);
            if (signal.aborted) return;
            if (!list.items.length && f.page > 1) {
              f.page = Math.max(1, Math.ceil(list.total / 15));
              return;
            }
            jobs.value = i ? list.items : latestPreview(list.items);
            total.value = list.total;
            if (summary) stats.value = summary;
            if (soon) urgent.value = soon.items;
            if (events) upcomingEvents.value = events;
          } catch (e) {
            if (!signal.aborted)
              error.value =
                e instanceof TypeError
                  ? "网络连接失败，请检查服务后重试"
                  : e instanceof Error
                    ? e.message
                    : "岗位加载失败";
          } finally {
            if (!signal.aborted) loading.value = false;
          }
        },
        f.q || f.location ? 230 : 0,
      );
      cleanup(() => {
        clearTimeout(t);
        controller.abort();
      });
    },
    { immediate: true },
  );

  return { stats, jobs, urgent, upcomingEvents, total, loading, error };
}
