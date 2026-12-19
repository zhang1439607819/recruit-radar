import { reactive, ref, watch, onUnmounted } from "vue";
import { categories, type Status } from "./model";

const routes = [
  "home",
  "jobs",
  "urgent",
  "tracker",
  "settings",
  "profile",
  "recommended",
  "resume",
];
export const topics = [
  "计算机匹配",
  "运营商",
  "银行科技",
  "电网",
  "烟草",
  "校招",
];
export const defaults = {
  q: "",
  category: "",
  location: "",
  tag: "",
  sort_by: "latest",
  include_expired: false,
  page: 1,
};
export type Filters = typeof defaults;
const tracked = ["saved", "applied", "ignored"];
const isList = (i: number) => i >= 1 && i <= 3;

function parse(hash: string, admin: boolean) {
  const [path, query] = hash.slice(1).split("?");
  const [name, state] = path.split("/");
  const i =
    name === "settings" && !admin ? 0 : Math.max(0, routes.indexOf(name));
  const status = (
    i === 3 && tracked.includes(state) ? state : "saved"
  ) as Status;
  const filters = { ...defaults };
  if (isList(i)) {
    const params = new URLSearchParams(query);
    const get = (key: string) => (params.get(key) || "").trim();
    filters.q = Array.from(get("q")).slice(0, 120).join("");
    filters.location = Array.from(get("location")).slice(0, 120).join("");
    if (categories.includes(get("category")))
      filters.category = get("category");
    if (topics.includes(get("tag"))) filters.tag = get("tag");
    if (i !== 2 && get("sort_by") === "deadline") filters.sort_by = "deadline";
    filters.include_expired = i === 1 && get("include_expired") === "true";
    const page = Number(get("page"));
    if (Number.isInteger(page) && page > 0 && page <= 1000000)
      filters.page = page;
  }
  return { i, status, filters };
}

function encode(i: number, status: Status, filters: Filters) {
  const path = "#" + routes[i] + (i === 3 ? "/" + status : "");
  if (!isList(i)) return path;
  const params = new URLSearchParams();
  for (const key of Object.keys(defaults) as (keyof Filters)[]) {
    if (filters[key] !== defaults[key]) params.set(key, String(filters[key]));
  }
  return params.size ? path + "?" + params : path;
}

export function useJobRoute(
  admin: boolean,
  allowLeave: (target: number) => boolean,
) {
  const view = ref(0),
    status = ref<Status>("saved"),
    f = reactive({ ...defaults });
  const hash = () => encode(view.value, status.value, f);
  // A history entry restores the entire filter set, including its original page.
  function restore() {
    const next = parse(location.hash, admin);
    if (!allowLeave(next.i)) {
      history.pushState(null, "", hash());
      return;
    }
    apply(next);
  }
  function apply(next: ReturnType<typeof parse>) {
    view.value = next.i;
    status.value = next.status;
    Object.assign(f, next.filters);
    if (location.hash !== hash()) history.replaceState(null, "", hash());
  }
  function navigate(target: string) {
    if (location.hash !== target) history.pushState(null, "", target);
    apply(parse(target, admin));
    window.scrollTo(0, 0);
  }
  function go(
    i: number,
    category = "",
    s: Status = "saved",
    extra: { q?: string; tag?: string } = {},
  ) {
    if (!allowLeave(i)) return;
    navigate(
      encode(i, s, {
        ...defaults,
        category,
        q: extra.q || "",
        tag: extra.tag || "",
      }),
    );
  }
  function page(n: number) {
    navigate(encode(view.value, status.value, { ...f, page: f.page + n }));
  }
  function update(filters: Partial<Filters>) {
    Object.assign(f, filters, { page: 1 });
  }
  restore();
  window.addEventListener("popstate", restore);
  onUnmounted(() => window.removeEventListener("popstate", restore));
  watch(hash, (value) => {
    if (value !== location.hash) history.replaceState(null, "", value);
  });
  return { view, status, f, go, page, update };
}
