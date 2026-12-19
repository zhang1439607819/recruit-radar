import { api } from "./api.js";

const state = {
  view: "feed", // feed | urgent | tracker | settings
  category: "全部",
  tag: "",
  q: "",
  location: "",
  sortBy: "latest",
  trackerStatus: "saved",
  page: 1,
  pageSize: 18,
  total: 0,
  syncing: false,
  jobsCache: new Map(),
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

let toastTimer = null;
function showToast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.hidden = true;
  }, 3000);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function safeHref(url) {
  try {
    const u = new URL(url);
    if (u.protocol === "http:" || u.protocol === "https:") {
      return u.toString();
    }
  } catch {
    // fallback
  }
  return "#";
}

function formatDeadlinePill(job) {
  if (!job.deadline) {
    return `<span class="pill">截止未标注</span>`;
  }
  if (job.urgency === "expired") {
    return `<span class="pill">已截止 ${escapeHtml(job.deadline)}</span>`;
  }
  if (job.urgency === "critical") {
    const label = job.days_left === 0 ? "今日截止!" : `剩 ${job.days_left} 天截止`;
    return `<span class="pill pill-critical">🔴 ${label} · ${escapeHtml(job.deadline)}</span>`;
  }
  if (job.urgency === "soon") {
    return `<span class="pill pill-soon">🟡 剩 ${job.days_left} 天 · ${escapeHtml(job.deadline)}</span>`;
  }
  return `<span class="pill">截止 ${escapeHtml(job.deadline)}</span>`;
}

function renderJobCard(job) {
  const savedCls = job.user_status === "saved" ? "btn-active-saved" : "btn-secondary";
  const appliedCls = job.user_status === "applied" ? "btn-active-applied" : "btn-secondary";
  const cardCls = `job-card urgency-${job.urgency}`;
  const tagsHtml = (job.tags || [])
    .slice(0, 6)
    .map((t) => {
      let cls = "tag";
      if (t.includes("计算机匹配")) cls = "tag tag-cs";
      else if (t.includes("运营商")) cls = "tag tag-carrier";
      else if (t.includes("银行科技")) cls = "tag tag-banktech";
      else if (t.includes("电网")) cls = "tag tag-grid";
      else if (t.includes("烟草")) cls = "tag tag-tobacco";
      else if (t.includes("校招")) cls = "tag tag-campus";
      return `<span class="${cls}">${escapeHtml(t)}</span>`;
    })
    .join("");
  const notesHtml = job.notes
    ? `<div class="job-notes">📝 ${escapeHtml(job.notes)}</div>`
    : "";

  return `
    <article class="${cardCls}" data-job-id="${job.id}">
      <div class="job-top">
        <div class="badge-group">
          <span class="pill pill-cat">${escapeHtml(job.category)}</span>
          ${formatDeadlinePill(job)}
          ${job.user_status === "applied" ? `<span class="pill pill-applied">已投递</span>` : ""}
        </div>
        <span class="pill">${escapeHtml(job.source)}</span>
      </div>

      <h3 class="job-title">
        <a href="${escapeHtml(safeHref(job.url))}" target="_blank" rel="noopener noreferrer">
          ${escapeHtml(job.title)}
        </a>
      </h3>

      <div class="job-meta">
        ${job.company ? `<span>🏢 ${escapeHtml(job.company)}</span>` : ""}
        ${job.location ? `<span>📍 ${escapeHtml(job.location)}</span>` : ""}
        ${job.publish_date ? `<span>🗓 发布 ${escapeHtml(job.publish_date)}</span>` : ""}
      </div>

      ${tagsHtml ? `<div class="job-tags">${tagsHtml}</div>` : ""}
      ${notesHtml}

      <div class="job-actions">
        <button class="btn btn-xs ${savedCls}" data-action="toggle-saved" data-id="${job.id}">
          ${job.user_status === "saved" ? "★ 已想投" : "☆ 想投"}
        </button>
        <button class="btn btn-xs ${appliedCls}" data-action="toggle-applied" data-id="${job.id}">
          ${job.user_status === "applied" ? "✓ 已投递" : "标记已投"}
        </button>
        <button class="btn btn-xs btn-ghost" data-action="edit-notes" data-id="${job.id}">
          备注
        </button>
        <button class="btn btn-xs btn-ghost" data-action="ignore" data-id="${job.id}">
          ${job.user_status === "ignored" ? "恢复" : "忽略"}
        </button>
      </div>
    </article>
  `;
}

async function loadStats() {
  try {
    const s = await api.getStats();
    $("#stat-new-today").textContent = s.new_today;
    $("#stat-urgent-3d").textContent = s.urgent_3d;
    $("#stat-saved").textContent = s.saved_count;
    $("#stat-applied").textContent = s.applied_count;
    const badge = $("#nav-urgent-badge");
    badge.textContent = s.urgent_3d;
    badge.hidden = s.urgent_3d <= 0;
  } catch (err) {
    console.error("Failed to load stats:", err);
  }
}

async function loadJobs() {
  const params = {
    q: state.q,
    location: state.location,
    tag: state.tag,
    page: state.page,
    page_size: state.pageSize,
  };

  if (state.view === "feed") {
    params.category = state.category;
    params.sort_by = state.sortBy;
  } else if (state.view === "urgent") {
    params.category = state.category;
    params.only_urgent = true;
    params.sort_by = "deadline";
  } else if (state.view === "tracker") {
    params.user_status = state.trackerStatus;
    params.include_ignored = state.trackerStatus === "ignored";
    params.sort_by = state.sortBy;
  }

  try {
    const res = await api.listJobs(params);
    state.total = res.total;
    state.jobsCache.clear();
    res.items.forEach((j) => state.jobsCache.set(j.id, j));

    const listEl = $("#jobs-list");
    const emptyEl = $("#empty-state");
    const pagEl = $("#pagination");

    if (!res.items.length) {
      listEl.innerHTML = "";
      emptyEl.hidden = false;
      pagEl.hidden = true;
      if (state.view === "urgent") {
        $("#empty-title").textContent = "未来 7 天内暂无未处理的临近截止岗位";
        $("#empty-desc").textContent = "干得漂亮！已投递或忽略的岗位不会在此重复提醒。";
      } else if (state.view === "tracker") {
        $("#empty-title").textContent = "当前清单还没有岗位";
        $("#empty-desc").textContent = "在岗位流中点击「想投」或「标记已投」，或点击右上角「+ 速录」手动添加。";
      } else {
        $("#empty-title").textContent = "暂无匹配的岗位记录";
        $("#empty-desc").textContent = "点击「立即采集一次」从国聘网/国家大学生就业服务平台拉取最新校招，或导入演示数据体验完整流程。";
      }
      return;
    }

    emptyEl.hidden = true;
    listEl.innerHTML = res.items.map(renderJobCard).join("");

    const totalPages = Math.max(1, Math.ceil(res.total / state.pageSize));
    pagEl.hidden = totalPages <= 1;
    $("#page-info").textContent = `第 ${state.page} / ${totalPages} 页（共 ${res.total} 条）`;
    $("#btn-prev-page").disabled = state.page <= 1;
    $("#btn-next-page").disabled = state.page >= totalPages;
  } catch (err) {
    showToast(`加载岗位失败：${err.message}`);
  }
}

async function loadSettingsView() {
  try {
    const [sources, rules, logs] = await Promise.all([
      api.listSources(),
      api.getRules(),
      api.listDigestLogs(),
    ]);

    const srcEl = $("#sources-list");
    srcEl.innerHTML = sources
      .map((s) => {
        const statusPill = !s.enabled
          ? `<span class="pill">已停用</span>`
          : s.consecutive_failures > 0
          ? `<span class="pill pill-critical">异常 (${s.consecutive_failures}次)</span>`
          : `<span class="pill pill-applied">正常</span>`;
        const errHtml = s.last_error
          ? `<div class="source-sub source-err">最近错误：${escapeHtml(s.last_error)}</div>`
          : "";
        return `
          <div class="source-row">
            <div class="source-meta">
              <div class="source-name">
                <span>${escapeHtml(s.display_name)}</span>
                <span class="pill">${escapeHtml(s.tier.toUpperCase())}</span>
                ${statusPill}
              </div>
              <div class="source-sub">
                标识：${escapeHtml(s.source_name)} · 最近抓取：${s.last_fetched_count} 条（新增 ${s.last_new_count} 条）
                ${s.last_success_at ? ` · 成功于 ${escapeHtml(s.last_success_at.slice(0, 16).replace("T", " "))}` : ""}
              </div>
              ${errHtml}
            </div>
            <div class="source-actions">
              <button class="btn btn-xs btn-secondary" data-run-source="${escapeHtml(s.source_name)}">抓取</button>
              <button class="btn btn-xs ${s.enabled ? "btn-ghost" : "btn-primary"}" data-toggle-source="${escapeHtml(s.source_name)}" data-enabled="${s.enabled}">
                ${s.enabled ? "停用" : "启用"}
              </button>
            </div>
          </div>
        `;
      })
      .join("");

    $("#push-channel-info").textContent =
      `推送渠道：${rules.push_channel} · Watch 每 ${rules.watch_interval_minutes} 分钟 · Digest 定时：${rules.digest_times}`;

    $("#rule-locations").value = (rules.preferred_locations || []).join(", ");
    $("#rule-categories").value = (rules.preferred_categories || []).join(", ");
    $("#rule-positive").value = (rules.positive_keywords || []).join(", ");
    $("#rule-negative").value = (rules.negative_keywords || []).join(", ");

    const logsEl = $("#digest-logs");
    if (!logs.length) {
      logsEl.innerHTML = `<div class="muted">暂无推送记录，点击「预览简报」可查看摘要效果。</div>`;
    } else {
      logsEl.innerHTML = logs
        .slice(0, 8)
        .map(
          (l) => `
          <div class="log-item">
            <span>${escapeHtml(l.sent_at.slice(0, 16).replace("T", " "))} · ${escapeHtml(l.channel)}</span>
            <span>新增 ${l.new_count} / 紧急 ${l.urgent_count} · ${l.status === "success" ? "✅" : "❌"}</span>
          </div>
        `
        )
        .join("");
    }
  } catch (err) {
    showToast(`加载设置失败：${err.message}`);
  }
}

function switchView(view, subStatus = null) {
  state.view = view;
  state.page = 1;
  if (subStatus) {
    state.trackerStatus = subStatus;
  }

  $$(".nav-item").forEach((btn) => {
    const active = btn.dataset.view === view;
    btn.classList.toggle("active", active);
    if (active) btn.setAttribute("aria-current", "page");
    else btn.removeAttribute("aria-current");
  });

  const titles = {
    feed: ["岗位信息流", "央国企 · 银行 · 公务员 · 事业编 · 教资"],
    urgent: ["临近截止倒计时", "未来 7 天内未投递岗位，3 天内自动标红"],
    tracker: ["我的投递看板", "追踪想投清单、已投递记录与笔试面试备注"],
    settings: ["数据源与推送设置", "管理采集源健康状态、过滤关键词与每日简报"],
  };
  $("#page-title").textContent = titles[view][0];
  $("#page-subtitle").textContent = titles[view][1];

  const isSettings = view === "settings";
  $("#view-jobs").hidden = isSettings;
  $("#view-settings").hidden = !isSettings;

  $("#category-chips").hidden = view === "tracker";
  $("#quick-filters").hidden = view === "tracker";
  $("#tracker-subtabs").hidden = view !== "tracker";

  if (view === "tracker") {
    $$("#tracker-subtabs .subtab").forEach((b) =>
      b.classList.toggle("active", b.dataset.status === state.trackerStatus)
    );
  }

  if (isSettings) {
    loadSettingsView();
  } else {
    loadJobs();
  }
}

async function triggerSync(sourceName = null) {
  if (state.syncing) return;
  state.syncing = true;
  $("#sync-spinner").hidden = false;
  $("#btn-sync-top").disabled = true;
  showToast(sourceName ? `正在抓取 ${sourceName}...` : "正在从已启用数据源采集...");
  try {
    const res = await api.runSources(sourceName);
    const failed = (res.reports || []).filter((r) => !r.ok);
    if (failed.length && res.total_fetched === 0) {
      showToast(`采集完成，但有 ${failed.length} 个源暂不可达（可在源监控页查看详情）`);
    } else {
      showToast(`采集完成：抓取 ${res.total_fetched} 条，新增入库 ${res.total_inserted} 条`);
    }
    await loadStats();
    if (state.view === "settings") await loadSettingsView();
    else await loadJobs();
  } catch (err) {
    showToast(`采集失败：${err.message}`);
  } finally {
    state.syncing = false;
    $("#sync-spinner").hidden = true;
    $("#btn-sync-top").disabled = false;
  }
}

function splitList(raw) {
  return raw
    .split(/[,，\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function wireDialogDismiss(dialog) {
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) dialog.close();
  });
  dialog.querySelectorAll("[data-close-dialog]").forEach((btn) => {
    btn.addEventListener("click", () => dialog.close());
  });
}

function bindEvents() {
  // Navigation
  $$(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  // KPI shortcuts
  $$(".stat-card").forEach((card) => {
    card.addEventListener("click", () => {
      const target = card.dataset.jump || "feed";
      if (target.includes(":")) {
        const [v, sub] = target.split(":");
        switchView(v, sub);
      } else {
        switchView(target);
      }
    });
  });

  // Category chips
  $$("#category-chips .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      state.category = chip.dataset.cat;
      state.page = 1;
      $$("#category-chips .chip").forEach((c) => {
        const active = c === chip;
        c.classList.toggle("active", active);
        c.setAttribute("aria-selected", String(active));
      });
      loadJobs();
    });
  });

  // Smart quick filters (CS / Grid / Tobacco / Campus / Target Regions)
  $$("#quick-filters .qchip[data-tag]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const val = btn.dataset.tag;
      state.tag = state.tag === val ? "" : val;
      state.page = 1;
      $$("#quick-filters .qchip[data-tag]").forEach((b) =>
        b.classList.toggle("active", b.dataset.tag === state.tag)
      );
      loadJobs();
    });
  });

  $$("#quick-filters .qchip-loc").forEach((btn) => {
    btn.addEventListener("click", () => {
      const val = btn.dataset.loc;
      state.location = state.location === val ? "" : val;
      $("#location-input").value = state.location;
      state.page = 1;
      $$("#quick-filters .qchip-loc").forEach((b) =>
        b.classList.toggle("active", b.dataset.loc === state.location)
      );
      loadJobs();
    });
  });

  // Tracker subtabs
  $$("#tracker-subtabs .subtab").forEach((tab) => {
    tab.addEventListener("click", () => {
      state.trackerStatus = tab.dataset.status;
      state.page = 1;
      $$("#tracker-subtabs .subtab").forEach((t) =>
        t.classList.toggle("active", t === tab)
      );
      loadJobs();
    });
  });

  // Search & filters (debounced)
  let debounce = null;
  const onFilterChange = () => {
    clearTimeout(debounce);
    debounce = setTimeout(() => {
      state.q = $("#search-input").value.trim();
      state.location = $("#location-input").value.trim();
      state.sortBy = $("#sort-select").value;
      state.page = 1;
      loadJobs();
    }, 220);
  };
  $("#search-input").addEventListener("input", onFilterChange);
  $("#location-input").addEventListener("input", onFilterChange);
  $("#sort-select").addEventListener("change", onFilterChange);

  // Pagination
  $("#btn-prev-page").addEventListener("click", () => {
    if (state.page > 1) {
      state.page -= 1;
      loadJobs();
    }
  });
  $("#btn-next-page").addEventListener("click", () => {
    state.page += 1;
    loadJobs();
  });

  // Sync & Demo Seed
  $("#btn-sync-top").addEventListener("click", () => triggerSync());
  $("#btn-sync-sidebar").addEventListener("click", () => triggerSync());
  $("#btn-empty-sync").addEventListener("click", () => triggerSync());
  $("#btn-run-all-sources").addEventListener("click", () => triggerSync());
  $("#btn-seed-demo").addEventListener("click", async () => {
    try {
      const res = await api.seedDemo();
      showToast(`已导入 ${res.inserted} 条演示岗位`);
      await Promise.all([loadStats(), loadJobs()]);
    } catch (err) {
      showToast(`导入失败：${err.message}`);
    }
  });

  // Job card action delegation
  $("#jobs-list").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    const id = Number(btn.dataset.id);
    const job = state.jobsCache.get(id);
    if (!job) return;
    const action = btn.dataset.action;

    try {
      if (action === "toggle-saved") {
        const next = job.user_status === "saved" ? "new" : "saved";
        await api.updateJob(id, { user_status: next });
        showToast(next === "saved" ? "已加入想投清单" : "已移出想投清单");
      } else if (action === "toggle-applied") {
        const next = job.user_status === "applied" ? "saved" : "applied";
        await api.updateJob(id, { user_status: next });
        showToast(next === "applied" ? "已标记为已投递" : "已改回想投状态");
      } else if (action === "ignore") {
        const next = job.user_status === "ignored" ? "new" : "ignored";
        await api.updateJob(id, { user_status: next });
        showToast(next === "ignored" ? "已忽略该岗位" : "已恢复显示");
      } else if (action === "edit-notes") {
        const dialog = $("#notes-dialog");
        const form = $("#notes-form");
        form.elements.id.value = job.id;
        $("#notes-job-title").textContent = job.title;
        form.elements.user_status.value = job.user_status;
        form.elements.deadline.value = job.deadline || "";
        form.elements.notes.value = job.notes || "";
        dialog.showModal();
        return;
      }
      await Promise.all([loadStats(), loadJobs()]);
    } catch (err) {
      showToast(`操作失败：${err.message}`);
    }
  });

  // Add Job Modal
  const addDialog = $("#add-job-dialog");
  wireDialogDismiss(addDialog);
  const openAdd = () => {
    $("#add-job-form").reset();
    addDialog.showModal();
  };
  $("#btn-open-add-top").addEventListener("click", openAdd);
  $("#btn-open-add-sidebar").addEventListener("click", openAdd);

  $("#add-job-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const payload = {
      title: fd.get("title"),
      company: fd.get("company"),
      category: fd.get("category"),
      location: fd.get("location"),
      deadline: fd.get("deadline"),
      url: fd.get("url"),
      notes: fd.get("notes"),
    };
    try {
      await api.createManualJob(payload);
      addDialog.close();
      showToast("已保存到「想投清单」并纳入截止提醒");
      await Promise.all([loadStats(), loadJobs()]);
    } catch (err) {
      showToast(`保存失败：${err.message}`);
    }
  });

  // Notes Modal
  const notesDialog = $("#notes-dialog");
  wireDialogDismiss(notesDialog);
  $("#notes-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const id = Number(fd.get("id"));
    try {
      await api.updateJob(id, {
        user_status: fd.get("user_status"),
        deadline: fd.get("deadline"),
        notes: fd.get("notes"),
      });
      notesDialog.close();
      showToast("备注与进度已更新");
      await Promise.all([loadStats(), loadJobs()]);
    } catch (err) {
      showToast(`更新失败：${err.message}`);
    }
  });

  $("#btn-delete-job").addEventListener("click", async () => {
    const id = Number($("#notes-form").elements.id.value);
    try {
      await api.deleteJob(id);
      notesDialog.close();
      showToast("岗位已删除");
      await Promise.all([loadStats(), loadJobs()]);
    } catch (err) {
      showToast(`删除失败：${err.message}`);
    }
  });

  // Sources list actions
  $("#sources-list").addEventListener("click", async (e) => {
    const runBtn = e.target.closest("button[data-run-source]");
    if (runBtn) {
      await triggerSync(runBtn.dataset.runSource);
      return;
    }
    const toggleBtn = e.target.closest("button[data-toggle-source]");
    if (toggleBtn) {
      const name = toggleBtn.dataset.toggleSource;
      const nextEnabled = toggleBtn.dataset.enabled !== "true";
      try {
        await api.toggleSource(name, nextEnabled);
        showToast(nextEnabled ? `已启用 ${name}` : `已停用 ${name}`);
        await Promise.all([loadStats(), loadSettingsView()]);
      } catch (err) {
        showToast(`切换失败：${err.message}`);
      }
    }
  });

  // Digest preview & send
  $("#btn-preview-digest").addEventListener("click", async () => {
    try {
      const res = await api.previewDigest();
      const pre = $("#digest-preview");
      pre.textContent = `${res.title}\n\n${res.preview}`;
      pre.hidden = false;
    } catch (err) {
      showToast(`预览失败：${err.message}`);
    }
  });

  $("#btn-send-digest").addEventListener("click", async () => {
    try {
      const res = await api.sendDigest();
      const pre = $("#digest-preview");
      pre.textContent = `${res.title}\n\n${res.preview}`;
      pre.hidden = false;
      showToast(
        res.sent
          ? `推送完成（渠道：${res.channel}）`
          : `推送失败：${res.error || "请检查 .env 推送配置"}`
      );
      await loadSettingsView();
    } catch (err) {
      showToast(`推送出错：${err.message}`);
    }
  });

  // Save filter rules
  $("#btn-save-rules").addEventListener("click", async () => {
    try {
      await api.updateRules({
        preferred_locations: splitList($("#rule-locations").value),
        preferred_categories: splitList($("#rule-categories").value),
        positive_keywords: splitList($("#rule-positive").value),
        negative_keywords: splitList($("#rule-negative").value),
      });
      showToast("过滤规则已保存到 rules/rules.yaml");
    } catch (err) {
      showToast(`保存规则失败：${err.message}`);
    }
  });
}

// Register PWA Service Worker
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}

bindEvents();
Promise.all([loadStats(), loadJobs()]);
