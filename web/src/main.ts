import { createApp } from "vue";
import { restore, watchSession } from "./session";
import "./style.css";
import { decode, transport } from "./http";
async function boot() {
  const { accounts, has_session } = await decode<{
    accounts: boolean;
    has_session: boolean;
  }>(await transport("/api/mode", { cache: "no-store" }));
  if (typeof accounts !== "boolean")
    throw Error("无法确认服务模式，请检查后端版本");
  if (accounts) {
    watchSession();
    if (!has_session || !(await restore())) {
      createApp((await import("./Accounts.vue")).default).mount("#app");
      return;
    }
  }
  createApp((await import("./App.vue")).default).mount("#app");
}
boot().catch((e) => {
  const root = document.querySelector("#app")!;
  const message = document.createElement("p");
  message.setAttribute("role", "alert");
  message.textContent = e instanceof Error ? e.message : "无法连接服务";
  const retry = document.createElement("button");
  retry.textContent = "重新加载";
  retry.onclick = () => location.reload();
  root.replaceChildren(message, retry);
});
if (import.meta.env.PROD && "serviceWorker" in navigator)
  navigator.serviceWorker.register("/sw.js").catch(console.warn);
