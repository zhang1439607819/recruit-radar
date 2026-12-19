<script setup lang="ts">
import { ref, onMounted } from "vue";
import { request } from "./api";
const actions = {
  admin: "设为管理员",
  member: "改为普通用户",
  enable: "启用",
  disable: "停用",
};
type Action = keyof typeof actions;
type User = {
  id: number;
  username: string;
  is_admin: number;
  enabled: number;
  revision: number;
  self: number;
};
type EventRow = {
  actor: string | null;
  target: string;
  created: string;
  action: Action;
  revoked: number;
};
const data = ref<{ items: User[]; total: number; recent: EventRow[] }>({
  items: [],
  total: 0,
  recent: [],
});
const busy = ref(false),
  page = ref(1),
  q = ref(""),
  error = ref(""),
  notice = ref("");
async function load(target = 1, user?: User, action?: Action) {
  if (busy.value) return;
  if (
    user &&
    action &&
    !confirm(
      "确认对「" +
        user.username +
        "」执行“" +
        actions[action] +
        "”？该账户的所有会话将失效，个人资料将保留。",
    )
  )
    return;
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    if (user && action) {
      await request("/api/admin/users/" + user.id, {
        method: "PATCH",
        body: JSON.stringify({ revision: user.revision, action }),
      });
      notice.value = "已更新 " + user.username + " 的账户";
    }
    data.value = await request(
      "/api/admin/users?page=" + target + "&q=" + encodeURIComponent(q.value),
    );
    page.value = target;
  } catch (e) {
    error.value = e instanceof Error ? e.message : "无法加载，请重试";
  } finally {
    busy.value = false;
  }
}
onMounted(() => load());
</script>
<template>
  <section class="users">
    <h2>用户管理</h2>
    <p>变更权限或停用账户后，原有会话失效。启用账户会保留原角色。</p>
    <form @submit.prevent="load()">
      <input
        aria-label="搜索用户名"
        v-model.trim="q"
        maxlength="24"
        placeholder="搜索用户名"
        type="search"
      /><button :disabled="busy">查询</button
      ><button
        :disabled="busy"
        type="button"
        @click="
          q = '';
          load();
        "
      >
        刷新
      </button>
    </form>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <small>{{ busy ? "正在加载…" : "共 " + data.total + " 个账户" }}</small>
    <div class="member" v-for="u in data.items" :key="u.id">
      <div>
        <b>{{ u.username }}</b> {{ u.self ? "（当前账户）" : "" }}
        <p>
          {{ u.is_admin ? "管理员" : "普通用户" }} ·
          <span :class="{ off: !u.enabled }">{{
            u.enabled ? "已启用" : "已停用"
          }}</span>
        </p>
      </div>
      <div v-if="!u.self" class="ops">
        <button
          v-if="u.enabled"
          :disabled="busy"
          @click="load(page, u, u.is_admin ? 'member' : 'admin')"
        >
          {{ u.is_admin ? "改为普通用户" : "设为管理员" }}
        </button>
        <button
          :class="{ off: u.enabled }"
          :disabled="busy"
          @click="load(page, u, u.enabled ? 'disable' : 'enable')"
        >
          {{ u.enabled ? "停用" : "启用" }}
        </button>
      </div>
    </div>
    <div class="ops" v-if="data.total > 15 || page > 1">
      <button :disabled="busy || page === 1" @click="load(page - 1)">
        上一页</button
      >第 {{ page }} 页<button
        :disabled="busy || page * 15 >= data.total"
        @click="load(page + 1)"
      >
        下一页
      </button>
    </div>
    <details>
      <summary>最近管理操作（最多 20 条）</summary>
      <p v-if="!data.recent.length">暂无操作记录</p>
      <div class="member" v-for="(e, i) in data.recent" :key="i">
        <div>
          {{ e.actor || "本机命令行" }} → {{ e.target }} ·
          {{ actions[e.action] }}
          <p>
            {{
              new Date(e.created.replace(" ", "T") + "Z").toLocaleString(
                "zh-CN",
              )
            }}
            · 撤销 {{ e.revoked }} 条会话
          </p>
        </div>
      </div>
    </details>
  </section>
</template>
<style scoped>
.users {
  padding: clamp(14px, 3vw, 28px);
  overflow-wrap: anywhere;
}
.member,
form,
.ops {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.member {
  justify-content: space-between;
  border-bottom: 1px solid var(--line);
  padding: 14px 0;
}
form,
details {
  margin: 18px 0;
}
input {
  flex: 1;
  min-width: 100px;
}
p {
  color: var(--muted);
  margin-top: 4px;
}
summary {
  cursor: pointer;
  font-weight: 600;
}
.off,
[role="alert"] {
  color: var(--crimson);
}
[role="status"] {
  color: var(--teal);
}
</style>
