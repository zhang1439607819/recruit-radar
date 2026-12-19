import { apiFetch } from "./session";
import { decode, ApiError } from "./http";
import type { Job, Status, Stats, UpcomingEvent } from "./model";
import type {
  ResumeElement,
  AtsDiagnosis,
  AiTailorResult,
} from "./resume/types";
export type JobQuery = {
  q?: string;
  category?: string;
  location?: string;
  tag?: string;
  page?: number;
  page_size?: number;
  sort_by?: string;
  user_status?: Status | "";
  include_ignored?: boolean;
  include_expired?: boolean;
  only_urgent?: boolean;
};
type JobEdit = Partial<
  Pick<
    Job,
    | "version"
    | "deadline"
    | "category"
    | "notes"
    | "user_status"
    | "pipeline_stage"
    | "next_event_at"
    | "next_event_title"
  >
>;
type JobPage = { items: Job[]; total: number };
type Rules = Record<
  | "preferred_locations"
  | "preferred_categories"
  | "positive_keywords"
  | "negative_keywords",
  string[]
> & { push_channel: string; digest_times: string };
type Digest = {
  title: string;
  preview: string;
  sent?: boolean;
  error?: string;
};
type Source = {
  source_name: string;
  display_name: string;
  enabled: boolean;
  last_error: string;
  last_success_at: string;
  last_fetched_count: number;
  last_new_count: number;
};
type DigestLog = {
  sent_at: string;
  channel: string;
  status: string;
  error_message: string;
};

// Dynamic routes can supply a response type while endpoints migrate to typed methods.
export async function request<T = unknown>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  if (typeof options.body === "string" && !headers.has("Content-Type"))
    headers.set("Content-Type", "application/json");
  return decode<T>(await apiFetch(path, { ...options, headers }));
}

export const api = {
  getStats(signal?: AbortSignal) {
    return request<Stats>("/api/stats", { signal });
  },

  async listJobs(params: JobQuery = {}, signal?: AbortSignal) {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== "") {
        qs.set(k, String(v));
      }
    }
    const page = await request<JobPage>(`/api/jobs?${qs.toString()}`, {
      signal,
    });
    if (
      !Array.isArray(page?.items) ||
      !Number.isInteger(page.total) ||
      page.total < 0
    )
      throw new ApiError("岗位数据格式异常，请重试");
    return page;
  },

  updateJob(id: number, payload: JobEdit) {
    return request<Job>(`/api/jobs/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  deleteJob(id: number) {
    return request<unknown>(`/api/jobs/${id}`, { method: "DELETE" });
  },

  deleteExpiredJobs(keepTracked = true) {
    return request<{
      deleted: number;
      deleted_expired?: number;
      deleted_stale?: number;
      remaining_expired?: number;
    }>(`/api/jobs/expired?keep_tracked=${keepTracked ? "true" : "false"}`, {
      method: "DELETE",
    });
  },

  listUpcomingEvents(days = 30, signal?: AbortSignal) {
    return request<UpcomingEvent[]>(
      `/api/jobs/events?days=${encodeURIComponent(String(days))}`,
      { signal },
    );
  },

  diagnoseResume(jobId: number, elements: ResumeElement[]) {
    return request<AtsDiagnosis>("/api/resumes/diagnose", {
      method: "POST",
      body: JSON.stringify({ job_id: jobId, elements }),
    });
  },

  tailorResumeAi(jobId: number, text: string, consent: boolean) {
    return request<AiTailorResult>("/api/resumes/tailor/ai", {
      method: "POST",
      body: JSON.stringify({ job_id: jobId, text, consent }),
    });
  },

  createManualJob(
    payload: JobEdit & Pick<Job, "title" | "company" | "location" | "url">,
  ) {
    return request<Job>("/api/jobs/manual", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  seedDemo() {
    return request<unknown>("/api/jobs/seed-demo", { method: "POST" });
  },

  listSources() {
    return request<Source[]>("/api/sources");
  },

  toggleSource(sourceName: string, enabled: boolean) {
    return request<unknown>(`/api/sources/${encodeURIComponent(sourceName)}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    });
  },

  getRules() {
    return request<Rules>("/api/rules");
  },

  updateRules(payload: Record<string, string[]>) {
    return request<unknown>("/api/rules", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  previewDigest() {
    return request<Digest>("/api/digest/preview", { method: "POST" });
  },

  sendDigest() {
    return request<Digest>("/api/digest/send", { method: "POST" });
  },

  listDigestLogs() {
    return request<DigestLog[]>("/api/digest/logs");
  },
};
