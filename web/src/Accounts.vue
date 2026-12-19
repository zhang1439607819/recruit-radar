<script setup lang="ts">
import { ref } from "vue";
import { authenticate, notifyChange } from "./session";
const user = ref(""),
  password = ref(""),
  register = ref(false),
  error = ref(""),
  busy = ref(false);
async function submit() {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    const send = (action:"login"|"register") => authenticate(action,user.value.trim(),password.value);
    if (register.value) {
      await send("register");
      register.value = false;
    }
    await send("login");
    notifyChange();
  } catch (e) {
    error.value = e instanceof Error ? e.message : "连接失败，请重试";
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <div class="gate">
    <form @submit.prevent="submit">
      <div class="brand">
        <img src="/assets/icon.svg" width="42" height="42" />求职雷达
      </div>
      <h1>{{ register ? "创建账户" : "登录求职雷达" }}</h1>
      <p>查找岗位、打磨简历，在工作台跟踪每一次投递。</p>
      <label
        >用户名<input
          v-model.trim="user"
          required
          autocomplete="username"
          pattern="[a-zA-Z0-9_一-龥]{2,24}"
          placeholder="2–24 位汉字、字母、数字或下划线"
      /></label>
      <label
        >密码<input
          type="password"
          v-model="password"
          :autocomplete="register ? 'new-password' : 'current-password'"
          required
          minlength="10"
          maxlength="128"
          placeholder="至少 10 位"
      /></label>
      <span v-if="error" role="alert">{{ error }}</span>
      <button class="primary" :disabled="busy">
        {{ busy ? "请稍候…" : register ? "注册并进入工作台" : "登录" }}
      </button>
      <button
        type="button"
        :disabled="busy"
        @click="
          register = !register;
          password = '';
          error = '';
        "
      >
        {{ register ? "返回登录" : "创建新账户" }}
      </button>
    </form>
  </div>
</template>
<style scoped>
.gate {
  min-height: 100dvh;
  background: linear-gradient(155deg, #fff1f2, #f6f8fc 55%);
  display: grid;
  place-items: center;
  padding: 18px;
}
form {
  width: min(100%, 426px);
  min-width: 0;
  display: grid;
  gap: 16px;
  background: white;
  border: 1px solid var(--line);
  border-top: 5px solid var(--crimson);
  border-radius: 18px;
  padding: clamp(20px, 4vw, 38px);
  box-shadow: var(--shadow-md);
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-weight: 800;
  font-size: 21px;
}
.brand,
[role="alert"] {
  color: var(--crimson);
}
.gate .primary {
  background: var(--crimson);
  border-color: var(--crimson);
}
p {
  color: var(--muted);
}
label {
  display: grid;
  gap: 6px;
  min-width: 0;
}
input {
  width: 100%;
  min-width: 0;
}
</style>
