import { ref } from "vue";
import { ApiError, decode, transport } from "./http";
export const expired = ref(false);
type Account = {
  username: string;
  workspace: string;
  is_admin: number;
  session: string;
};
export let account: Account | undefined;
export function storageKey(key: string) {
  return account ? key + "." + account.workspace : key;
}
async function readAccount() {
  const response = await transport("/api/auth/me", { cache: "no-store" });
  if (response.status === 401) return;
  const user = await decode<Account>(response);
  if (!user?.session || !user.workspace || !user.username)
    throw new ApiError("无法确认当前账户");
  return user;
}
export async function restore() {
  account = await readAccount();
  return !!account;
}

export async function authenticate(
  action: "login" | "register",
  username: string,
  password: string,
) {
  return decode<{ session?: string }>(
    await transport("/api/auth/" + action, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Radar-Client": "web" },
      body: JSON.stringify({ username, password }),
    }),
  );
}

export async function renew(password: string) {
  if (!account) return;
  const result = await authenticate("login", account.username, password);
  const next = await readAccount();
  if (
    !next ||
    next.session !== result.session ||
    next.username !== account.username ||
    next.workspace !== account.workspace ||
    next.is_admin !== account.is_admin
  ) {
    throw new ApiError("账户或权限已变化，请重新打开门户");
  }
  account = next;
  signalSessionChange();
  expired.value = false;
}

export async function apiFetch(path: string, init: RequestInit = {}) {
  const url = new URL(path, location.origin);
  if (url.origin !== location.origin || !url.pathname.startsWith("/api/"))
    throw new ApiError("无效请求地址");
  if (expired.value) throw new ApiError("请重新登录后重试", 401);
  const headers = new Headers(init.headers);
  const session = account?.session;
  if (session) {
    headers.set("X-Radar-Client", "web");
    headers.set("X-Radar-Session", session);
  }
  const response = await transport(url, {
    ...init,
    headers,
    cache: "no-store",
  });
  if (session && response.status === 401 && account?.session === session)
    expired.value = true;
  return response;
}
function signalSessionChange() {
  try {
    localStorage.setItem("radar.auth.changed", String(Date.now()));
  } catch {
    /* other tabs will check their own session */
  }
}
export function notifyChange() {
  signalSessionChange();
  history.replaceState(null, "", "/#home");
  location.reload();
}
export async function logout() {
  try {
    const r = await apiFetch("/api/auth/logout", { method: "POST" });
    if (r.status === 401) return;
    if (!r.ok) throw Error();
    notifyChange();
  } catch {
    alert("退出失败，请检查连接后重试");
  }
}
export function watchSession() {
  window.addEventListener("storage", (e) => {
    if (e.key === "radar.auth.changed") {
      if (!account) location.reload();
      else {
        // A sibling tab may have renewed the same workspace. Never replace
        // credentials in a tab that belongs to a different workspace.
        const previous = account;
        expired.value = true;
        readAccount()
          .then((next) => {
            if (
              account !== previous ||
              !next ||
              next.username !== previous.username ||
              next.workspace !== previous.workspace ||
              next.is_admin !== previous.is_admin
            )
              return;
            account = next;
            expired.value = false;
          })
          .catch(() => {});
      }
    }
  });
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) location.reload();
  });
  document.addEventListener("click", async (e) => {
    const a =
      e.target instanceof Element
        ? e.target.closest<HTMLAnchorElement>('a[download][href^="/api/"]')
        : null;
    if (!a) return;
    e.preventDefault();
    try {
      const r = await apiFetch(a.href);
      if (r.status === 401) return;
      if (!r.ok) throw Error();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await r.blob());
      link.download =
        a.download ||
        (a.href.includes(".ics")
          ? "求职日程.ics"
          : a.href.includes("fmt=md")
            ? "投递记录.md"
            : "投递记录.csv");
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch {
      alert("导出失败，请重试");
    }
  });
}
