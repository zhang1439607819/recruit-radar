<script setup lang="ts">
import { ref } from "vue";
import { ShieldCheck } from "lucide-vue-next";
import { request } from "./api";
import { account, notifyChange } from "./session";
const props = defineProps<{ allowLeave: () => boolean }>();
type Session = {
  client: string;
  current: boolean;
  login_at: number;
  expires: number;
};
const sessions = ref<Session[]>([]),
  busy = ref(false),
  message = ref(""),
  error = ref("");
const old = ref(""),
  next = ref(""),
  repeat = ref("");
const date = (seconds: number) =>
  new Date(seconds * 1000).toLocaleString("zh-CN");
async function run(action: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    await action();
  } catch (e) {
    error.value = e instanceof Error ? e.message : "操作失败，请重试";
  } finally {
    busy.value = false;
  }
}
async function load() {
  sessions.value = await request("/api/auth/sessions");
}
function toggle(event: Event) {
  if ((event.target as HTMLDetailsElement).open) run(load);
  else old.value = next.value = repeat.value = "";
}
function revoke() {
  if (!confirm("其他登录会话将失效，未保存的修改可能丢失。确认继续？")) return;
  run(async () => {
    const result = await request<{removed:number}>("/api/auth/logout-others", { method: "POST" });
    message.value = "已退出 " + result.removed + " 个其他会话";
    await load();
  });
}
function change() {
  run(async () => {
    if (next.value !== repeat.value) throw Error("两次输入的新密码不一致");
    if (old.value === next.value || !next.value.trim())
      throw Error("新密码不能与原密码相同或全为空格");
    if (
      !props.allowLeave() ||
      !confirm("修改后所有会话都将退出，请用新密码重新登录。确认修改？")
    )
      return;
    await request("/api/auth/password", {
      method: "POST",
      body: JSON.stringify({
        current_password: old.value,
        new_password: next.value,
      }),
    });
    old.value = next.value = repeat.value = "";
    alert("密码已更新，请重新登录。");
    notifyChange();
  });
}
</script>
<template>
  <details class="security" @toggle="toggle">
    <summary>
      <ShieldCheck />账户安全 · {{ account?.username }}
      <small>修改密码与管理登录会话</small>
    </summary>
    <div class="panels">
      <form @submit.prevent="change">
        <h3>修改密码</h3>
        <input
          type="hidden"
          autocomplete="username"
          :value="account?.username"
        />
        <label
          >当前密码<input
            type="password"
            required
            autocomplete="current-password"
            v-model="old"
            minlength="10"
            maxlength="128"
        /></label>
        <label
          >新密码<input
            type="password"
            required
            autocomplete="new-password"
            v-model="next"
            minlength="10"
            maxlength="128"
            placeholder="10–128 位"
        /></label>
        <label
          >确认新密码<input
            type="password"
            required
            autocomplete="new-password"
            v-model="repeat"
            minlength="10"
            maxlength="128"
        /></label>
        <button class="primary" :disabled="busy">修改密码并退出</button>
      </form>
      <div>
        <h3>登录会话（{{ sessions.length }}）</h3>
        <p v-for="(item, i) in sessions" :key="i">
          <b>{{ item.client }}{{ item.current ? " · 当前会话" : "" }}</b>
          <small>{{ date(item.login_at) }} 登录</small
          ><small>{{ date(item.expires) }} 到期</small>
        </p>
        <button :disabled="busy" @click="run(load)">刷新会话</button>
        <button :disabled="busy || sessions.length < 2" @click="revoke">
          退出其他会话
        </button>
      </div>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="message" role="status">{{ message }}</p>
  </details>
</template>
<style scoped>
.security {
  background: white;
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 16px;
  margin-bottom: 16px;
}
summary {
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  color: var(--crimson);
  font-weight: 700;
  overflow-wrap: anywhere;
}
.panels {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr));
  gap: 24px;
  margin-top: 20px;
}
form,
label {
  display: grid;
  gap: 8px;
  min-width: 0;
}
input {
  min-width: 0;
  width: 100%;
}
small {
  display: block;
  font-weight: 400;
  color: var(--muted);
}
p {
  padding: 10px 0;
}
button {
  margin: 6px 5px 0 0;
}
[role="alert"] {
  color: var(--danger);
}
</style>
