<script setup lang="ts">
import { ref, onMounted } from "vue";
import { account, renew } from "./session";
const dialog = ref<HTMLDialogElement>();
const password = ref(""),
  busy = ref(false),
  error = ref("");
onMounted(() => dialog.value?.showModal());
async function submit() {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    await renew(password.value);
  } catch (e) {
    error.value = e instanceof Error ? e.message : "登录失败，请重试";
  } finally {
    password.value = "";
    busy.value = false;
  }
}
function reopen() {
  if (confirm("重新打开门户会离开当前页面，尚未保存的输入可能丢失。继续？"))
    location.reload();
}
</script>
<template>
  <dialog ref="dialog" aria-labelledby="expired-title" @cancel.prevent @keydown.stop>
    <form @submit.prevent="submit">
      <h2 id="expired-title">登录已过期或已切换</h2>
      <p>重新登录后可继续编辑。请手动重试刚才失败的操作。</p>
      <label
        >当前账户<input
          readonly
          autocomplete="username"
          :value="account?.username"
      /></label>
      <label
        >登录密码<input
          v-model="password"
          type="password"
          autocomplete="current-password"
          required
          autofocus
      /></label>
      <span v-if="error" role="alert">{{ error }}</span>
      <button class="primary" :disabled="busy">
        {{ busy ? "正在登录…" : "重新登录" }}
      </button>
      <button type="button" :disabled="busy" @click="reopen">
        重新打开门户
      </button>
    </form>
  </dialog>
</template>
<style scoped>
dialog {
  position: fixed;
  inset: 0;
  margin: auto;
  width: min(390px, 94vw);
  height: fit-content;
  max-height: 92dvh;
  border: 1px solid var(--line);
  border-radius: 18px;
  padding: 22px;
  color: var(--ink-2);
  background: var(--surface);
}
dialog::backdrop {
  background: #101931e8;
}
form,
label {
  display: grid;
  gap: 10px;
  min-width: 0;
}
form {
  gap: 16px;
}
input {
  min-width: 0;
  width: 100%;
}
h2,
p {
  margin: 0;
}
[role="alert"] {
  color: var(--crimson);
}
</style>
