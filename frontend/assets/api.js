/**
 * Type-safe client wrapper for Recruit_app FastAPI endpoints.
 */

async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && !(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  const resp = await fetch(path, { ...options, headers });
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { raw: text };
  }
  if (!resp.ok) {
    const detail = data?.detail || data?.message || `请求失败 (${resp.status})`;
    throw new Error(detail);
  }
  return data;
}

export const api = {
  getStats() {
    return request("/api/stats");
  },

  listJobs(params = {}) {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== "") {
        qs.set(k, String(v));
      }
    }
    return request(`/api/jobs?${qs.toString()}`);
  },

  updateJob(id, payload) {
    return request(`/api/jobs/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  deleteJob(id) {
    return request(`/api/jobs/${id}`, { method: "DELETE" });
  },

  createManualJob(payload) {
    return request("/api/jobs/manual", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  seedDemo() {
    return request("/api/jobs/seed-demo", { method: "POST" });
  },

  listSources() {
    return request("/api/sources");
  },

  toggleSource(sourceName, enabled) {
    return request(`/api/sources/${encodeURIComponent(sourceName)}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    });
  },

  runSources(sourceName = null) {
    return request("/api/sources/run", {
      method: "POST",
      body: JSON.stringify({ source_name: sourceName }),
    });
  },

  getRules() {
    return request("/api/rules");
  },

  updateRules(payload) {
    return request("/api/rules", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  previewDigest() {
    return request("/api/digest/preview", { method: "POST" });
  },

  sendDigest() {
    return request("/api/digest/send", { method: "POST" });
  },

  listDigestLogs() {
    return request("/api/digest/logs");
  },
};
