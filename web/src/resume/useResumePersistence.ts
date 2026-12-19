import { computed, reactive, ref, watch, onBeforeUnmount } from "vue";
import { storageKey } from "../session";
import {
  deleteDocFromServer,
  loadActiveResumeId,
  loadResumes,
  persistDocToServer,
  saveActiveResumeId,
  uid,
} from "./store";
import type { ResumeDoc } from "./types";

const prefix = storageKey("recruit.resume.pending.v1") + ":";
type Draft = { key: string; doc: ResumeDoc };
type Entry = {
  version: string;
  key: string;
  generation: number;
  timer?: number;
  writing?: Promise<void>;
  deleting?: boolean;
  state: "saving" | "saved" | "error" | "dirty";
  error: string;
  unsafe: boolean;
};

export function useResumePersistence(toast: (msg: string) => void) {
  const docs = ref<ResumeDoc[]>(loadResumes());
  const activeDocId = ref(docs.value[0].id);
  const activeDoc = computed(
    () => docs.value.find((d) => d.id === activeDocId.value) || docs.value[0],
  );
  const ready = ref(false);
  const entries = new Map<string, Entry>();
  const drafts = ref<Draft[]>([]);
  const storageWarning = ref("");
  const busy = ref(false);
  let disposed = false;

  function entry(doc: ResumeDoc): Entry {
    let item = entries.get(doc.id);
    if (!item) {
      item = reactive<Entry>({
        version: "new",
        key: prefix + uid("edit"),
        generation: 0,
        state: "saved",
        error: "",
        unsafe: false,
      });
      entries.set(doc.id, item);
    }
    return item;
  }
  const current = computed(() => entry(activeDoc.value));
  const saveState = computed(() => current.value.state);
  const saveErrorMsg = computed(() => current.value.error);
  const unsafe = computed(() => docs.value.some((d) => entry(d).unsafe));
  const savedAtLabel = computed(() =>
    new Date(activeDoc.value.updatedAt).toLocaleTimeString("zh-CN", {
      hour12: false,
    }),
  );

  function remove(key: string, expected?: ResumeDoc) {
    try {
      if (!expected || localStorage.getItem(key) === JSON.stringify(expected))
        localStorage.removeItem(key);
    } catch {
      storageWarning.value = "浏览器无法清除旧草稿，请检查存储权限。";
      return;
    }
    drafts.value = drafts.value.filter((d) => d.key !== key);
  }

  function onStorage(event: StorageEvent) {
    // Another tab may have saved or continued editing a draft we offered.
    if (!event.key || drafts.value.some((d) => d.key === event.key)) {
      drafts.value = drafts.value.filter(
        (d) => event.key && d.key !== event.key,
      );
    }
  }

  function readDrafts() {
    try {
      for (const key of Object.keys(localStorage)) {
        if (!key.startsWith(prefix)) continue;
        try {
          const doc = JSON.parse(localStorage.getItem(key) || "null");
          if (
            !doc ||
            typeof doc.id !== "string" ||
            typeof doc.title !== "string" ||
            !Array.isArray(doc.elements)
          )
            throw Error();
          drafts.value.push({ key, doc });
        } catch {
          storageWarning.value = "有草稿无法读取，原始数据仍保留在浏览器中。";
        }
      }
    } catch {
      storageWarning.value = "浏览器存储不可用，请确认数据库保存成功后再离开。";
    }
  }

  function mark(doc: ResumeDoc, immediate = false) {
    const item = entry(doc);
    item.generation++;
    item.state = "dirty";
    item.error = "";
    try {
      localStorage.setItem(
        item.key,
        JSON.stringify({ ...doc, updatedAt: new Date().toISOString() }),
      );
      item.unsafe = false;
    } catch {
      item.unsafe = true;
    }
    clearTimeout(item.timer);
    if (immediate) void write(doc);
    else item.timer = window.setTimeout(() => void write(doc), 450);
  }

  // Only one PUT per document at a time. The next snapshot uses the revision
  // returned by its predecessor, even if the user switched to another version.
  async function write(doc: ResumeDoc, notify = false): Promise<void> {
    const item = entry(doc);
    if (item.deleting) return;
    clearTimeout(item.timer);
    if (item.writing) {
      await item.writing;
      if (item.state === "dirty") return write(doc, notify);
      return;
    }
    const generation = item.generation;
    item.state = "saving";
    item.error = "";
    item.writing = persistDocToServer(doc, item.version)
      .then((version) => {
        doc.updatedAt = item.version = version;
        if (item.generation !== generation) return;
        item.state = "saved";
        item.unsafe = false;
        remove(item.key);
        if (notify && !disposed) toast("简历已保存到数据库");
      })
      .catch((e) => {
        if (item.generation !== generation) return;
        item.state = "error";
        item.error =
          e instanceof TypeError
            ? "连接失败，请检查网络后重试"
            : String(e.message || e);
      })
      .finally(() => {
        item.writing = undefined;
      });
    await item.writing;
  }

  function initialize(remote: ResumeDoc[]) {
    readDrafts();
    if (remote.length) {
      docs.value = remote;
      for (const doc of remote) entry(doc).version = doc.updatedAt;
    } else {
      for (const doc of docs.value) mark(doc, true);
    }
    const preferred = loadActiveResumeId();
    activeDocId.value =
      docs.value.find((d) => d.id === preferred)?.id || docs.value[0].id;
    ready.value = true;
  }
  watch(activeDocId, saveActiveResumeId);
  watch(
    () => {
      if (!ready.value) return null;
      const { updatedAt, ...body } = activeDoc.value;
      return { id: body.id, text: JSON.stringify(body) };
    },
    (next, prev) => {
      if (next && prev && next.id === prev.id && next.text !== prev.text)
        mark(activeDoc.value);
    },
  );

  function add(doc: ResumeDoc) {
    docs.value.unshift(doc);
    activeDocId.value = doc.id;
    mark(activeDoc.value, true);
  }

  async function recover(draft: Draft) {
    if (busy.value) return;
    busy.value = true;
    try {
      const copy = {
        ...draft.doc,
        id: uid("doc"),
        title: draft.doc.title.slice(0, 70) + "（恢复副本）",
      };
      copy.updatedAt = await persistDocToServer(copy, "new");
      entry(copy).version = copy.updatedAt;
      docs.value.unshift(copy);
      activeDocId.value = copy.id;
      remove(draft.key, draft.doc);
      toast("已恢复为独立副本，原简历保留");
    } catch {
      toast("恢复失败，草稿仍保留，请重试");
    } finally {
      busy.value = false;
    }
  }
  function discard(draft: Draft) {
    if (confirm("确定丢弃此浏览器草稿？此操作无法撤销。"))
      remove(draft.key, draft.doc);
  }
  async function deleteResume() {
    const doc = activeDoc.value;
    if (
      busy.value ||
      docs.value.length <= 1 ||
      !confirm("确定删除当前简历及其未保存的修改？")
    )
      return;
    busy.value = true;
    const item = entry(doc);
    item.deleting = true;
    clearTimeout(item.timer);
    try {
      await item.writing;
      await deleteDocFromServer(doc.id, item.version);
      docs.value = docs.value.filter((d) => d.id !== doc.id);
      activeDocId.value = docs.value[0].id;
      remove(item.key);
      entries.delete(doc.id);
    } catch (e) {
      item.deleting = false;
      if (item.state === "dirty") mark(doc);
      toast(String(e));
    } finally {
      busy.value = false;
    }
  }
  function warn(e: BeforeUnloadEvent) {
    if (unsafe.value) {
      e.preventDefault();
      e.returnValue = true;
    }
  }
  function allowLeave() {
    return (
      !unsafe.value ||
      confirm("浏览器无法暂存部分修改，离开可能丢失内容。仍要离开？")
    );
  }
  window.addEventListener("beforeunload", warn);
  window.addEventListener("storage", onStorage);
  onBeforeUnmount(() => {
    disposed = true;
    window.removeEventListener("beforeunload", warn);
    window.removeEventListener("storage", onStorage);
    for (const doc of docs.value) {
      if (entry(doc).state === "dirty") void write(doc);
    }
  });
  return {
    docs,
    activeDoc,
    activeDocId,
    ready,
    initialize,
    saveState,
    savedAtLabel,
    saveErrorMsg,
    unsafe,
    storageWarning,
    add,
    deleteResume,
    busy,
    drafts,
    recover,
    discard,
    allowLeave,
    saveActiveDocNow: (notify = false) => write(activeDoc.value, notify),
  };
}
