<script setup lang="ts">


import {
  computed,
  nextTick,
  onMounted,
  onUnmounted,
  ref,
  watch,
} from "vue";
import {
  Undo2,
  Redo2,
  Download,
  Printer,
  Upload,
  Plus,
  Copy,
  Trash2,
  Lock,
  Unlock,
  Layers,
  LayoutTemplate,
  Shapes,
  Type,
  Heading,
  Tags,
  Square,
  Minus,
  Image as ImageIcon,
  UserCheck,
  BookmarkPlus,
  ZoomIn,
  ZoomOut,
  ArrowUp,
  ArrowDown,
  AlignLeft,
  AlignCenter,
  AlignRight,
  FileJson,
  Sparkles,
  Bold,
  RemoveFormatting,
  Save,
  Check,
  Target,
  Wand2,
  X,
} from "lucide-vue-next";
import { api, request } from "./api";
import type { Job } from "./model";
import { profileKey } from "./rank";
import {
  A4_HEIGHT,
  A4_WIDTH,
  type HandleId,
  type HeadingStyle,
  type ResumeElement,
  type ResumeTemplate,
  type SnapGuide,
} from "./resume/types";
import {
  DEFAULT_FONT,
  computeSnap,
  exportResumePngDataUrl,
  hitTestElement,
  hitTestHandle,
  printResumeSinglePagePdf,
  renderResumeCanvas,
} from "./resume/renderer";
import {
  BUILTIN_TEMPLATES,
  applySlotsToElements,
  buildSlotsFromProfile,
  cloneElements,
  extractSlots,
} from "./resume/templates";
import {
  applyThemeColorToDoc,
  createDocFromTemplate,
  deleteTemplateFromServer,
  docToCustomTemplate,
  fetchResumeWorkspace,
  loadCustomTemplates,
  persistTemplateToServer,
  saveCustomTemplates,
  uid,
  validateAndNormalizeTemplate,
} from "./resume/store";

const props = defineProps<{ targetJobId?: number | null }>();
const emit = defineEmits<{ toast: [msg: string] }>();

import type { AtsDiagnosis, AiTailorResult } from "./resume/types";
import { useResumePersistence } from "./resume/useResumePersistence";
import { useResumeHistory } from "./resume/useResumeHistory";
const { docs, activeDoc, activeDocId, ready, initialize, saveState, savedAtLabel,
  saveErrorMsg, unsafe, storageWarning, add, deleteResume, busy, drafts, recover,
  discard, allowLeave, saveActiveDocNow } = useResumePersistence(msg=>emit("toast",msg));
const {canUndo,canRedo,step,commitHistory,resetHistory} = useResumeHistory(activeDoc);
defineExpose({allowLeave});
const loadError = ref(false);
let disposed = false;
const customTemplates = ref<ResumeTemplate[]>(loadCustomTemplates());
const leftTab = ref<"templates" | "elements" | "layers" | "ats">("templates");
const keepContentOnSwitch = ref(true);

// V2.0 Targeted ATS Diagnosis & Opt-in AI Tailoring
const atsJobs = ref<Job[]>([]);
const atsJobId = ref<number | null>(null);
const atsSearch = ref("");
const atsLoading = ref(false);
const atsError = ref("");
const atsResult = ref<AtsDiagnosis | null>(null);
const showAiModal = ref(false);
const aiPromptText = ref("");
const aiConsent = ref(false);
const aiLoading = ref(false);
const aiError = ref("");
const aiResult = ref<AiTailorResult | null>(null);

const canvasRef = ref<HTMLCanvasElement | null>(null);
const stageRef = ref<HTMLDivElement | null>(null);
const inlineEditorRef = ref<HTMLTextAreaElement | null>(null);
const propTextareaRef = ref<HTMLTextAreaElement | null>(null);
const tplFileRef = ref<HTMLInputElement | null>(null);
const avatarFileRef = ref<HTMLInputElement | null>(null);

const zoom = ref(0.78);
const selectedId = ref<string | null>(null);
const hoverId = ref<string | null>(null);
const editingId = ref<string | null>(null);
const editingText = ref("");
const snapGuides = ref<SnapGuide[]>([]);
const clipboard = ref<ResumeElement | null>(null);

// Custom JSON / Word / PPT template import
const showPasteTpl = ref(false);
const pasteTplJson = ref("");
const pasteTplError = ref("");
const importingTpl = ref(false);

const allTemplates = computed<ResumeTemplate[]>(() => [
  ...BUILTIN_TEMPLATES,
  ...customTemplates.value,
]);

const selectedEl = computed<ResumeElement | null>(
  () => activeDoc.value.elements.find((e) => e.id === selectedId.value) || null,
);

const editingEl = computed<ResumeElement | null>(
  () => activeDoc.value.elements.find((e) => e.id === editingId.value) || null,
);

const overflowCount = computed(() =>
  activeDoc.value.elements.filter((e) => e.y + e.h > A4_HEIGHT + 2).length,
);

const THEME_SWATCHES = [
  "#1e3a8a",
  "#2563eb",
  "#0f766e",
  "#047857",
  "#7c3aed",
  "#b91c1c",
  "#b45309",
  "#0f172a",
];

const FONT_OPTIONS = [
  { label: "默认黑体（现代无衬线）", value: DEFAULT_FONT },
  {
    label: "商务宋体（正式公文/学术）",
    value: '"Songti SC", "STSong", "SimSun", Georgia, serif',
  },
  {
    label: "等宽极客（代码/技术风）",
    value: '"JetBrains Mono", "SFMono-Regular", Menlo, "PingFang SC", monospace',
  },
];

function undo() {
  finishInlineEdit();
  step(-1);
}
function redo() {
  finishInlineEdit();
  step(1);
}

function redraw() {
  const canvas = canvasRef.value;
  if (!canvas) return;
  renderResumeCanvas(canvas, activeDoc.value, {
    scale: zoom.value,
    selectedId: selectedId.value,
    hoverId: hoverId.value,
    editingId: editingId.value,
    guides: snapGuides.value,
    onAssetLoad: () => redraw(),
  });
}

function fitZoom() {
  const box = stageRef.value;
  if (!box) return;
  const availW = Math.max(280, box.clientWidth - 48);
  const next = Math.min(1.05, Math.max(0.42, Number((availW / A4_WIDTH).toFixed(2))));
  zoom.value = next;
}

watch(
  [activeDoc, zoom, selectedId, hoverId, editingId, snapGuides],
  () => nextTick(redraw),
  { deep: true },
);

watch(editingText, text => {
  if (editingEl.value) editingEl.value.text = text;
});
watch(activeDocId, () => {
  selectedId.value = null;
  editingId.value = null;
  resetHistory();
  nextTick(redraw);
});

// Pointer drag / resize state
type DragState =
  | {
      mode: "move";
      id: string;
      startPx: number;
      startPy: number;
      origX: number;
      origY: number;
      moved: boolean;
    }
  | {
      mode: "resize";
      id: string;
      handle: HandleId;
      startPx: number;
      startPy: number;
      origX: number;
      origY: number;
      origW: number;
      origH: number;
      moved: boolean;
    };

let drag: DragState | null = null;

function canvasPoint(e: PointerEvent | MouseEvent) {
  const canvas = canvasRef.value!;
  const rect = canvas.getBoundingClientRect();
  return {
    x: (e.clientX - rect.left) / zoom.value,
    y: (e.clientY - rect.top) / zoom.value,
  };
}

function cursorForHandle(h: HandleId | null): string {
  switch (h) {
    case "nw":
    case "se":
      return "nwse-resize";
    case "ne":
    case "sw":
      return "nesw-resize";
    case "n":
    case "s":
      return "ns-resize";
    case "e":
    case "w":
      return "ew-resize";
    default:
      return "default";
  }
}

const canvasCursor = ref("default");

function onCanvasPointerDown(e: PointerEvent) {
  if (editingId.value) finishInlineEdit();
  const pt = canvasPoint(e);

  // Check resize handle on currently selected element first
  if (selectedEl.value) {
    const handle = hitTestHandle(selectedEl.value, pt.x, pt.y, 8 / zoom.value);
    if (handle) {
      drag = {
        mode: "resize",
        id: selectedEl.value.id,
        handle,
        startPx: pt.x,
        startPy: pt.y,
        origX: selectedEl.value.x,
        origY: selectedEl.value.y,
        origW: selectedEl.value.w,
        origH: selectedEl.value.h,
        moved: false,
      };
      (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
      return;
    }
  }

  const hit = hitTestElement(activeDoc.value.elements, pt.x, pt.y);
  if (!hit) {
    selectedId.value = null;
    drag = null;
    return;
  }
  selectedId.value = hit.id;
  if (hit.locked) {
    drag = null;
    return;
  }
  drag = {
    mode: "move",
    id: hit.id,
    startPx: pt.x,
    startPy: pt.y,
    origX: hit.x,
    origY: hit.y,
    moved: false,
  };
  (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
}

function onCanvasPointerMove(e: PointerEvent) {
  const pt = canvasPoint(e);
  if (!drag) {
    if (selectedEl.value) {
      const h = hitTestHandle(selectedEl.value, pt.x, pt.y, 8 / zoom.value);
      if (h) {
        canvasCursor.value = cursorForHandle(h);
        return;
      }
    }
    const hit = hitTestElement(activeDoc.value.elements, pt.x, pt.y);
    hoverId.value = hit?.id || null;
    canvasCursor.value = hit ? (hit.locked ? "not-allowed" : "move") : "default";
    return;
  }

  const el = activeDoc.value.elements.find((x) => x.id === drag!.id);
  if (!el) return;
  const dx = pt.x - drag.startPx;
  const dy = pt.y - drag.startPy;
  if (Math.abs(dx) > 1 || Math.abs(dy) > 1) drag.moved = true;

  if (drag.mode === "move") {
    const snapped = computeSnap(
      el,
      activeDoc.value.elements,
      drag.origX + dx,
      drag.origY + dy,
    );
    el.x = snapped.x;
    el.y = snapped.y;
    snapGuides.value = snapped.guides;
  } else {
    let x = drag.origX;
    let y = drag.origY;
    let w = drag.origW;
    let h = drag.origH;
    const minW = el.kind === "divider" ? 16 : 36;
    const minH = el.kind === "divider" ? 4 : 18;

    if (drag.handle.includes("e")) w = Math.max(minW, Math.round(drag.origW + dx));
    if (drag.handle.includes("s")) h = Math.max(minH, Math.round(drag.origH + dy));
    if (drag.handle.includes("w")) {
      const nextW = Math.max(minW, Math.round(drag.origW - dx));
      x = drag.origX + (drag.origW - nextW);
      w = nextW;
    }
    if (drag.handle.includes("n")) {
      const nextH = Math.max(minH, Math.round(drag.origH - dy));
      y = drag.origY + (drag.origH - nextH);
      h = nextH;
    }
    el.x = x;
    el.y = y;
    el.w = w;
    el.h = h;
    snapGuides.value = [];
  }
  redraw();
}

function onCanvasPointerUp() {
  if (drag?.moved) {
    commitHistory();
  }
  drag = null;
  snapGuides.value = [];
  redraw();
}

function onCanvasDblClick(e: MouseEvent) {
  const pt = canvasPoint(e);
  const hit = hitTestElement(activeDoc.value.elements, pt.x, pt.y);
  if (!hit || hit.locked) return;
  if (hit.kind === "text" || hit.kind === "heading" || hit.kind === "tags") {
    selectedId.value = hit.id;
    editingId.value = hit.id;
    editingText.value = hit.text || "";
    nextTick(() => {
      inlineEditorRef.value?.focus();
    });
  } else if (hit.kind === "avatar") {
    selectedId.value = hit.id;
    avatarFileRef.value?.click();
  }
}

function finishInlineEdit() {
  if (!editingId.value) return;
  const el = activeDoc.value.elements.find((x) => x.id === editingId.value);
  if (el) {
    el.text = editingText.value;
    commitHistory();
  }
  editingId.value = null;
  redraw();
}

/** Toggle **bold** around the selected substring in a textarea (supports multiline selection & unwrap). */
function toggleBoldInTextarea(
  ta: HTMLTextAreaElement | null,
  getVal: () => string,
  setVal: (v: string) => void,
) {
  if (!ta) return;
  const val = getVal();
  const start = ta.selectionStart ?? val.length;
  const end = ta.selectionEnd ?? val.length;

  if (start === end) {
    const placeholder = "加粗文字";
    const next = val.slice(0, start) + `**${placeholder}**` + val.slice(end);
    setVal(next);
    nextTick(() => {
      ta.focus();
      ta.setSelectionRange(start + 2, start + 2 + placeholder.length);
    });
    return;
  }

  const sel = val.slice(start, end);
  // Case 1: markers sit directly outside the selection
  if (start >= 2 && val.slice(start - 2, start) === "**" && val.slice(end, end + 2) === "**") {
    const next = val.slice(0, start - 2) + sel + val.slice(end + 2);
    setVal(next);
    nextTick(() => {
      ta.focus();
      ta.setSelectionRange(start - 2, end - 2);
    });
    return;
  }
  // Case 2: selection itself starts & ends with **
  if (sel.startsWith("**") && sel.endsWith("**") && sel.length > 4) {
    const inner = sel.slice(2, -2);
    const next = val.slice(0, start) + inner + val.slice(end);
    setVal(next);
    nextTick(() => {
      ta.focus();
      ta.setSelectionRange(start, start + inner.length);
    });
    return;
  }
  // Case 3: wrap each non-empty line in the selection cleanly with **...**
  const wrapped = sel
    .split("\n")
    .map((ln) => {
      if (!ln.trim()) return ln;
      const lead = ln.slice(0, ln.length - ln.trimStart().length);
      const trail = ln.slice(ln.trimEnd().length);
      const core = ln.trim().replace(/\*\*/g, "");
      return `${lead}**${core}**${trail}`;
    })
    .join("\n");
  const next = val.slice(0, start) + wrapped + val.slice(end);
  setVal(next);
  nextTick(() => {
    ta.focus();
    ta.setSelectionRange(start, start + wrapped.length);
  });
}

function toggleBoldSelectedProp() {
  const el = selectedEl.value;
  if (!el || el.kind !== "text") return;
  toggleBoldInTextarea(
    propTextareaRef.value,
    () => el.text || "",
    (v) => {
      el.text = v;
      commitHistory();
      redraw();
    },
  );
}

function clearInlineBoldProp() {
  const el = selectedEl.value;
  if (!el || el.kind !== "text" || !el.text) return;
  const cleaned = el.text.replace(/\*\*/g, "");
  if (cleaned !== el.text) {
    el.text = cleaned;
    commitHistory();
    redraw();
  }
}

function onPropTextareaKeyDown(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "b") {
    if (selectedEl.value?.kind === "text") {
      e.preventDefault();
      toggleBoldSelectedProp();
    }
  }
}

function onInlineEditorKeyDown(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "b") {
    if (editingEl.value?.kind === "text") {
      e.preventDefault();
      toggleBoldInTextarea(
        inlineEditorRef.value,
        () => editingText.value,
        (v) => {
          editingText.value = v;
        },
      );
    }
  }
}

const inlineEditorStyle = computed(() => {
  const el = editingEl.value;
  if (!el) return {};
  return {
    left: `${el.x * zoom.value}px`,
    top: `${el.y * zoom.value}px`,
    width: `${Math.max(80, el.w * zoom.value)}px`,
    height: `${Math.max(32, el.h * zoom.value + 16)}px`,
    fontSize: `${(el.fontSize ?? 13) * zoom.value}px`,
    fontWeight: String(el.fontWeight ?? 400),
    lineHeight: String(el.lineHeight ?? 1.55),
    textAlign: el.align || "left",
    color: el.color === "#ffffff" ? "#0f172a" : el.color || "#0f172a",
    fontFamily: el.fontFamily || activeDoc.value.fontFamily || DEFAULT_FONT,
  };
});

// Template operations
function applyTemplate(
  tpl: ResumeTemplate,
  preserve = keepContentOnSwitch.value,
  fromUserClick = false,
) {
  if (
    fromUserClick &&
    activeDoc.value.templateId === tpl.id &&
    !confirm(
      `当前简历「${activeDoc.value.title}」已使用模板「${tpl.name}」。\n重新套用会重置当前排版布局（可按 ⌘Z 撤销）。确认重置？`,
    )
  ) {
    return;
  }
  editingId.value = null;
  selectedId.value = null;
  const slots = preserve
    ? extractSlots(activeDoc.value.elements)
    : undefined;
  const base = cloneElements(tpl.elements);
  activeDoc.value.templateId = tpl.id;
  activeDoc.value.pageBg = tpl.pageBg;
  activeDoc.value.themeColor = tpl.themeColor;
  activeDoc.value.fontFamily = tpl.fontFamily || DEFAULT_FONT;
  activeDoc.value.elements = slots ? applySlotsToElements(base, slots) : base;
  commitHistory();
  void nextTick(() => saveActiveDocNow());
  emit("toast", `已套用模板「${tpl.name}」，正在保存`);
}

function saveAsCustomTemplate() {
  const name = prompt("为当前自定义模板起个名字：", `${activeDoc.value.title} 模板`);
  if (!name || !name.trim()) return;
  const tpl = docToCustomTemplate(activeDoc.value, name);
  customTemplates.value = [tpl, ...customTemplates.value];
  saveCustomTemplates(customTemplates.value);
  void persistTemplateToServer(tpl).catch(() => {});
  leftTab.value = "templates";
  emit("toast", `已保存到自定义模板库：「${tpl.name}」`);
}

async function deleteCustomTemplate(id: string) {
  if (!confirm("删除这个自定义模板？不影响已创建的简历。")) return;
  try { await deleteTemplateFromServer(id); }
  catch(e) { emit("toast",String(e)); return; }
  customTemplates.value = customTemplates.value.filter((t) => t.id !== id);
  saveCustomTemplates(customTemplates.value);

  emit("toast", "已删除自定义模板");
}

function exportTemplateJson() {
  const tpl = docToCustomTemplate(activeDoc.value, activeDoc.value.title, "导出模板");
  const blob = new Blob([JSON.stringify(tpl, null, 2)], {
    type: "application/json;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `resume-template-${activeDoc.value.title.replace(/[\\/:*?"<>|]/g, "_")}.json`;
  a.click();
  URL.revokeObjectURL(url);
  emit("toast", "已导出模板 JSON 文件，可分享或重新导入");
}

async function importTemplateFile(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  const ext = (file.name.split(".").pop() || "").toLowerCase();

  if (ext === "json") {
    if (file.size > 2_000_000) {
      emit("toast", "JSON 模板文件不能超过 2 MB");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const parsed = JSON.parse(String(reader.result || ""));
        const tpl = validateAndNormalizeTemplate(parsed);
        customTemplates.value = [tpl, ...customTemplates.value];
        saveCustomTemplates(customTemplates.value);
        void persistTemplateToServer(tpl).catch(() => {});
        applyTemplate(tpl, false);
        emit("toast", `已导入并套用自定义模板「${tpl.name}」`);
      } catch (err) {
        emit("toast", "导入失败：" + String(err));
      }
    };
    reader.readAsText(file, "utf-8");
    return;
  }

  if (ext === "docx" || ext === "pptx") {
    if (file.size > 8_000_000) {
      emit("toast", "Word / PPT 模板文件不能超过 8 MB");
      return;
    }
    importingTpl.value = true;
    try {
      const qs = new URLSearchParams({ ext, name: file.name });
      const payload = await request<unknown>(`/api/resumes/import-template?${qs.toString()}`, {
        method: "POST",
        body: file,
        headers: { "Content-Type": "application/octet-stream" },
      });
      const tpl = validateAndNormalizeTemplate(payload);
      customTemplates.value = [tpl, ...customTemplates.value];
      saveCustomTemplates(customTemplates.value);
      void persistTemplateToServer(tpl).catch(() => {});
      // Display imported PPT/Word layout faithfully first without overwriting with previous template slots
      applyTemplate(tpl, false);
      emit(
        "toast",
        `已导入 ${ext.toUpperCase()} 模板「${tpl.name}」（${tpl.elements.length} 个元素，双击文字或照片即可修改）`,
      );
    } catch (err) {
      emit("toast", "导入失败：" + String(err));
    } finally {
      importingTpl.value = false;
    }
    return;
  }

  emit("toast", "仅支持导入 .docx（Word）、.pptx（PowerPoint）或 .json 模板");
}

function importPastedTemplate() {
  pasteTplError.value = "";
  try {
    const parsed = JSON.parse(pasteTplJson.value);
    const tpl = validateAndNormalizeTemplate(parsed);
    customTemplates.value = [tpl, ...customTemplates.value];
    saveCustomTemplates(customTemplates.value);
    void persistTemplateToServer(tpl).catch(() => {});
    applyTemplate(tpl, false);
    pasteTplJson.value = "";
    showPasteTpl.value = false;
    emit("toast", `已导入并套用模板「${tpl.name}」`);
  } catch (err) {
    pasteTplError.value = String(err);
  }
}

// Sync from Profile (localStorage recruit.profile.v1)
function syncFromProfile() {
  try {
    const raw = JSON.parse(localStorage.getItem(profileKey) || "null");
    if (!raw?.fields) {
      emit("toast", "尚未保存个人画像，请先在「个人中心」填写或导入简历");
      return;
    }
    const slots = buildSlotsFromProfile(raw.fields);
    if (!Object.keys(slots).length) {
      emit("toast", "个人画像为空，请先补充院校、专业、技能或项目信息");
      return;
    }
    activeDoc.value.elements = applySlotsToElements(activeDoc.value.elements, slots);
    commitHistory();
    emit("toast", "已将「个人中心」画像同步到当前简历画布");
  } catch {
    emit("toast", "读取个人画像失败");
  }
}

// Resume version management
function createNewResume() {
  const title = prompt("新简历名称（如：银行科技版 / 国家电网版）：", `简历版本 ${docs.value.length + 1}`);
  if (!title || !title.trim()) return;
  const tpl =
    allTemplates.value.find((t) => t.id === activeDoc.value.templateId) ||
    BUILTIN_TEMPLATES[0];
  const slots = extractSlots(activeDoc.value.elements);
  const next = createDocFromTemplate(tpl, title.trim(), slots);
  add(next);
  emit("toast", `已新建简历「${next.title}」`);
}

function renameResume() {
  const next = prompt("重命名当前简历：", activeDoc.value.title);
  if (!next || !next.trim()) return;
  activeDoc.value.title = next.trim().slice(0, 40);
  void nextTick(() => saveActiveDocNow());
}

// Element insertion & manipulation
function addElement(kind: ResumeElement["kind"]) {
  const accent = activeDoc.value.themeColor || "#2563eb";
  const baseY = Math.min(920, 120 + (activeDoc.value.elements.length % 10) * 32);
  let el: ResumeElement;
  if (kind === "heading") {
    el = {
      id: uid("hd"),
      kind: "heading",
      name: "分节标题",
      x: 46,
      y: baseY,
      w: 420,
      h: 30,
      text: "新增分节标题",
      headingStyle: "left-bar",
      fontSize: 16,
      fontWeight: 700,
      accentColor: accent,
      color: "#0f172a",
    };
  } else if (kind === "tags") {
    el = {
      id: uid("tags"),
      kind: "tags",
      name: "技能标签组",
      x: 46,
      y: baseY,
      w: 380,
      h: 68,
      text: "Python, SQL, Redis, Docker, FastAPI",
      fontSize: 11.5,
      fill: "#eff6ff",
      color: accent,
      stroke: "#bfdbfe",
      radius: 6,
    };
  } else if (kind === "rect") {
    el = {
      id: uid("rect"),
      kind: "rect",
      name: "装饰色块",
      x: 46,
      y: baseY,
      w: 260,
      h: 90,
      fill: "#f1f5f9",
      stroke: "#cbd5e1",
      strokeWidth: 1,
      radius: 10,
    };
  } else if (kind === "divider") {
    el = {
      id: uid("div"),
      kind: "divider",
      name: "分割线",
      x: 46,
      y: baseY,
      w: 440,
      h: 6,
      color: "#cbd5e1",
      strokeWidth: 1.5,
    };
  } else if (kind === "avatar") {
    el = {
      id: uid("ava"),
      kind: "avatar",
      name: "证件照",
      x: 640,
      y: 44,
      w: 96,
      h: 118,
      radius: 8,
      fill: "#e2e8f0",
      stroke: accent,
      strokeWidth: 1.5,
    };
  } else {
    el = {
      id: uid("txt"),
      kind: "text",
      name: "文本块",
      x: 46,
      y: baseY,
      w: 420,
      h: 84,
      text: "双击此处直接编辑正文内容，支持自动换行与自由拖拽定位。",
      fontSize: 12.5,
      fontWeight: 400,
      color: "#1e293b",
      lineHeight: 1.6,
      align: "left",
    };
  }
  activeDoc.value.elements.push(el);
  selectedId.value = el.id;
  commitHistory();
}

function duplicateSelected() {
  const el = selectedEl.value;
  if (!el) return;
  const copy: ResumeElement = {
    ...JSON.parse(JSON.stringify(el)),
    id: uid(el.kind),
    name: `${el.name} 副本`,
    x: Math.min(A4_WIDTH - 40, el.x + 18),
    y: Math.min(A4_HEIGHT - 30, el.y + 18),
    locked: false,
  };
  activeDoc.value.elements.push(copy);
  selectedId.value = copy.id;
  commitHistory();
}

function deleteElement(id: string) {
  const idx = activeDoc.value.elements.findIndex((e) => e.id === id);
  if (idx < 0) return;
  activeDoc.value.elements.splice(idx, 1);
  if (selectedId.value === id) selectedId.value = null;
  if (editingId.value === id) editingId.value = null;
  commitHistory();
}

function moveLayer(id: string, delta: number) {
  const els = activeDoc.value.elements;
  const idx = els.findIndex((e) => e.id === id);
  const target = idx + delta;
  if (idx < 0 || target < 0 || target >= els.length) return;
  const [item] = els.splice(idx, 1);
  els.splice(target, 0, item);
  commitHistory();
}

function uploadAvatar(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file || !selectedEl.value || selectedEl.value.kind !== "avatar") return;
  if (file.size > 2_000_000) {
    emit("toast", "照片不能超过 2 MB");
    return;
  }
  const reader = new FileReader();
  reader.onload = () => {
    if (selectedEl.value && selectedEl.value.kind === "avatar") {
      selectedEl.value.src = String(reader.result || "");
      commitHistory();
      redraw();
      emit("toast", "证件照已仅保存在本机画布中");
    }
  };
  reader.readAsDataURL(file);
}

function setThemeColor(color: string) {
  applyThemeColorToDoc(activeDoc.value, color);
  commitHistory();
}

function downloadPng() {
  finishInlineEdit();
  const dataUrl = exportResumePngDataUrl(activeDoc.value);
  const a = document.createElement("a");
  a.href = dataUrl;
  a.download = `${(activeDoc.value.title || "简历").replace(/[\\/:*?"<>|]/g, "_")}.png`;
  a.click();
  emit("toast", "已导出 3× 高清 PNG 简历");
}

function printPdf() {
  finishInlineEdit();
  printResumeSinglePagePdf(activeDoc.value);
}

// V2.0 Targeted ATS Diagnosis & Opt-in AI Tailoring
const filteredAtsJobs = computed(() => {
  const q = atsSearch.value.trim().toLowerCase();
  if (!q) return atsJobs.value;
  return atsJobs.value.filter(
    (j) =>
      j.title.toLowerCase().includes(q) ||
      (j.company || "").toLowerCase().includes(q) ||
      (j.category || "").toLowerCase().includes(q),
  );
});

async function loadAtsCandidates(preferredJobId?: number | null) {
  try {
    const [savedRes, appliedRes, latestRes] = await Promise.all([
      api.listJobs({ user_status: "saved", page_size: 25 }),
      api.listJobs({ user_status: "applied", page_size: 25 }),
      api.listJobs({ page_size: 35, sort_by: "latest" }),
    ]);
    const seen = new Set<number>();
    const merged: Job[] = [];
    for (const grp of [savedRes.items || [], appliedRes.items || [], latestRes.items || []]) {
      for (const item of grp as Job[]) {
        if (!seen.has(item.id)) {
          seen.add(item.id);
          merged.push(item);
        }
      }
    }
    if (preferredJobId && !seen.has(preferredJobId)) {
      try {
        const single = await request<Job>(`/api/jobs/${preferredJobId}`);
        if(single?.id) merged.unshift(single);
      } catch {
        // Ignore single job lookup failure
      }
    }
    atsJobs.value = merged;
    if (preferredJobId && merged.some((j) => j.id === preferredJobId)) {
      atsJobId.value = preferredJobId;
    } else if (!atsJobId.value && merged.length) {
      atsJobId.value = merged[0].id;
    }
  } catch {
    // Non-fatal
  }
}

async function runAtsDiagnosis() {
  if (!atsJobId.value) {
    emit("toast", "请先选择一个目标岗位");
    return;
  }
  atsLoading.value = true;
  atsError.value = "";
  aiResult.value = null;
  try {
    const res = (await api.diagnoseResume(
      atsJobId.value,
      activeDoc.value.elements,
    )) as AtsDiagnosis;
    atsResult.value = res;
    aiPromptText.value = res.ai_prompt_preview || "";
  } catch (e) {
    atsError.value = String(e);
  } finally {
    atsLoading.value = false;
  }
}

function openAtsPanel() {
  leftTab.value = "ats";
  if (!atsJobs.value.length) {
    void loadAtsCandidates(atsJobId.value);
  }
}

function openAiPreviewModal() {
  if (!atsResult.value) return;
  aiPromptText.value = atsResult.value.ai_prompt_preview || "";
  aiConsent.value = false;
  aiError.value = "";
  showAiModal.value = true;
}

async function submitAiTailor() {
  if (!atsResult.value?.job.id || !aiConsent.value || aiLoading.value) return;
  aiLoading.value = true;
  aiError.value = "";
  try {
    const res = (await api.tailorResumeAi(
      atsResult.value.job.id,
      aiPromptText.value,
      true,
    )) as AiTailorResult;
    aiResult.value = res;
    showAiModal.value = false;
    emit("toast", "已生成 AI 靶向改写建议，可一键插入画布");
  } catch (e) {
    aiError.value = String(e);
  } finally {
    aiLoading.value = false;
  }
}

async function copySnippet(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    emit("toast", "已复制到剪贴板");
  } catch {
    emit("toast", "复制失败，请手动选中复制");
  }
}

function insertBulletIntoCanvas(bullet: string) {
  const clean = bullet.trim();
  if (!clean) return;
  const line = clean.startsWith("•") || clean.startsWith("-") ? clean : `• ${clean}`;
  if (selectedEl.value && selectedEl.value.kind === "text") {
    const cur = (selectedEl.value.text || "").trim();
    selectedEl.value.text = cur ? `${cur}\n${line}` : line;
    commitHistory();
    emit("toast", `已追加到「${selectedEl.value.name}」`);
    return;
  }
  const bodyTarget = activeDoc.value.elements.find(
    (e) =>
      e.kind === "text" &&
      (e.slot === "projects" ||
        e.slot === "experience" ||
        /项目|实习|经历/.test(e.name)),
  );
  if (bodyTarget) {
    const cur = (bodyTarget.text || "").trim();
    bodyTarget.text = cur ? `${cur}\n${line}` : line;
    selectedId.value = bodyTarget.id;
    commitHistory();
    emit("toast", `已追加到「${bodyTarget.name}」`);
  } else {
    void copySnippet(line);
  }
}

watch(
  () => props.targetJobId,
  async (jid) => {
    if (!jid) return;
    leftTab.value = "ats";
    await loadAtsCandidates(jid);
    if (atsJobId.value === jid) {
      await runAtsDiagnosis();
    }
  },
);

// Keyboard shortcuts
function onKeyDown(e: KeyboardEvent) {
  if (busy.value) return;
  const target = e.target as HTMLElement | null;
  const inInput =
    target &&
    (target.tagName === "INPUT" ||
      target.tagName === "TEXTAREA" ||
      target.tagName === "SELECT" ||
      target.isContentEditable);

  const mod = e.metaKey || e.ctrlKey;
  if (mod && e.key.toLowerCase() === "s") {
    e.preventDefault();
    void saveActiveDocNow(true);
    return;
  }
  if (e.key === "Escape" && editingId.value) {
    finishInlineEdit();
    return;
  }
  if (inInput) return;
  if (mod && e.key.toLowerCase() === "z") {
    e.preventDefault();
    if (e.shiftKey) redo();
    else undo();
    return;
  }
  if (mod && e.key.toLowerCase() === "d" && selectedEl.value) {
    e.preventDefault();
    duplicateSelected();
    return;
  }
  if (mod && e.key.toLowerCase() === "c" && selectedEl.value) {
    clipboard.value = JSON.parse(JSON.stringify(selectedEl.value));
    return;
  }
  if (mod && e.key.toLowerCase() === "v" && clipboard.value) {
    e.preventDefault();
    const pasted: ResumeElement = {
      ...JSON.parse(JSON.stringify(clipboard.value)),
      id: uid(clipboard.value.kind),
      x: Math.min(A4_WIDTH - 40, clipboard.value.x + 20),
      y: Math.min(A4_HEIGHT - 30, clipboard.value.y + 20),
      locked: false,
    };
    activeDoc.value.elements.push(pasted);
    selectedId.value = pasted.id;
    commitHistory();
    return;
  }

  const el = selectedEl.value;
  if (!el || el.locked) return;
  if (e.key === "Delete" || e.key === "Backspace") {
    e.preventDefault();
    deleteElement(el.id);
    return;
  }
  const step = e.shiftKey ? 10 : 1;
  if (e.key === "ArrowLeft") {
    e.preventDefault();
    el.x -= step;
    commitHistory();
  } else if (e.key === "ArrowRight") {
    e.preventDefault();
    el.x += step;
    commitHistory();
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    el.y -= step;
    commitHistory();
  } else if (e.key === "ArrowDown") {
    e.preventDefault();
    el.y += step;
    commitHistory();
  }
}

async function openWorkspace() {
  loadError.value = false;
  const remote = await fetchResumeWorkspace();
  if (disposed) return;
  if (!remote) {
    loadError.value = true;
    return;
  }
  initialize(remote.docs);
  resetHistory();
  if (remote.custom_templates.length) {
    customTemplates.value = remote.custom_templates;
    saveCustomTemplates(customTemplates.value);
  } else {
    for (const t of customTemplates.value) {
      await persistTemplateToServer(t).catch(() => {});
      if (disposed) return;
    }
  }
  await nextTick();
  if (disposed) return;
  fitZoom();
  redraw();
  void loadAtsCandidates(props.targetJobId).then(() => {
    if (props.targetJobId && atsJobId.value === props.targetJobId) {
      leftTab.value = "ats";
      void runAtsDiagnosis();
    }
  });
  window.addEventListener("keydown", onKeyDown);
}
onMounted(openWorkspace);
onUnmounted(() => {
  disposed = true;
  window.removeEventListener("keydown", onKeyDown);
});
</script>

<template>
  <div v-if="loadError" role="alert">无法读取简历工作区，浏览器草稿仍保留。
    <button @click="openWorkspace">重新加载</button>
  </div>
  <div v-else-if="!ready" role="status">正在读取简历…</div>
  <div v-else class="studio" :inert="busy">
    <div v-for="draft in drafts" :key="draft.key" class="draft-notice">
      <span>发现浏览器草稿「{{draft.doc.title}}」 · {{new Date(draft.doc.updatedAt).toLocaleString("zh-CN")}}</span>
      <button class="primary" @click="recover(draft)">恢复为副本</button>
      <button @click="discard(draft)">丢弃草稿</button>
    </div>
    <div v-if="storageWarning" role="alert">{{storageWarning}}</div>
    <div v-if="unsafe" role="alert">浏览器空间不足或存储被禁用，部分修改尚未备份。请保存成功后再离开。</div>
    <div v-if="saveState==='error'" class="draft-notice" role="alert">
      {{ saveErrorMsg }}。{{ unsafe ? "请勿关闭页面。" : "草稿已暂存在此浏览器，重新打开工坊可恢复为副本。" }}
    </div>
    <!-- Top Studio Toolbar -->
    <div class="studio-bar">
      <div class="bar-group">
        <select
          v-model="activeDocId"
          class="doc-select"
          aria-label="选择简历版本"
        >
          <option v-for="d in docs" :key="d.id" :value="d.id">
            {{ d.title }}
          </option>
        </select>
        <button type="button" title="重命名" @click="renameResume">改名</button>
        <button type="button" title="新建一份简历版本" @click="createNewResume">
          <Plus />新建
        </button>
        <button
          v-if="docs.length > 1"
          type="button"
          class="hot"
          title="删除当前简历"
          @click="deleteResume"
        >
          <Trash2 />
        </button>
      </div>

      <div class="bar-group">
        <button
          type="button"
          :disabled="!canUndo"
          title="撤销 (⌘Z)"
          aria-label="撤销"
          @click="undo"
        >
          <Undo2 />
        </button>
        <button
          type="button"
          :disabled="!canRedo"
          title="重做 (⌘⇧Z)"
          aria-label="重做"
          @click="redo"
        >
          <Redo2 />
        </button>
        <span class="bar-sep" />
        <button
          type="button"
          aria-label="缩小画布"
          @click="zoom = Math.max(0.45, Number((zoom - 0.1).toFixed(2)))"
        >
          <ZoomOut />
        </button>
        <button type="button" class="zoom-lbl" @click="fitZoom">
          {{ Math.round(zoom * 100) }}%
        </button>
        <button
          type="button"
          aria-label="放大画布"
          @click="zoom = Math.min(1.3, Number((zoom + 0.1).toFixed(2)))"
        >
          <ZoomIn />
        </button>
      </div>

      <div class="bar-group">
        <button
          type="button"
          class="save-btn"
          :class="{ dirty: saveState === 'dirty', err: saveState === 'error' }"
          :disabled="saveState === 'saving'"
          :title="saveErrorMsg || '保存当前简历到本地数据库 (⌘S)'"
          @click="saveActiveDocNow(true)"
        >
          <Save v-if="saveState !== 'saved'" />
          <Check v-else />
          {{
            saveState === "saving"
              ? "保存中…"
              : saveState === "dirty"
                ? "保存修改"
                : saveState === "error"
                  ? "重试保存"
                  : savedAtLabel
                    ? `已保存 ${savedAtLabel}`
                    : "保存"
          }}
        </button>
        <button
          type="button"
          class="ats-quick-btn"
          :class="{ active: leftTab === 'ats' }"
          @click="openAtsPanel"
        >
          <Target />靶向诊断
        </button>
        <button type="button" @click="syncFromProfile">
          <UserCheck />同步个人画像
        </button>
        <button type="button" @click="saveAsCustomTemplate">
          <BookmarkPlus />存为模板
        </button>
        <button type="button" @click="downloadPng">
          <Download />3×高清 PNG
        </button>
        <button type="button" class="primary" @click="printPdf">
          <Printer />导出矢量 PDF
        </button>
      </div>
    </div>

    <!-- Main 3-Column Workspace -->
    <div class="studio-body">
      <!-- Left Panel: Templates / Elements / Layers -->
      <aside class="studio-left">
        <div class="panel-tabs">
          <button
            type="button"
            :class="{ active: leftTab === 'templates' }"
            @click="leftTab = 'templates'"
          >
            <LayoutTemplate />模板
          </button>
          <button
            type="button"
            :class="{ active: leftTab === 'elements' }"
            @click="leftTab = 'elements'"
          >
            <Shapes />元素
          </button>
          <button
            type="button"
            :class="{ active: leftTab === 'layers' }"
            @click="leftTab = 'layers'"
          >
            <Layers />图层
          </button>
          <button
            type="button"
            :class="{ active: leftTab === 'ats' }"
            @click="openAtsPanel"
          >
            <Target />诊断
          </button>
        </div>

        <!-- Tab 1: Templates + Custom Template Import/Export -->
        <div v-if="leftTab === 'templates'" class="panel-scroll">
          <label class="keep-check">
            <input type="checkbox" v-model="keepContentOnSwitch" />
            <span>切换模板时保留现有简历文字</span>
          </label>

          <div class="tpl-actions">
            <button
              type="button"
              class="primary"
              :disabled="importingTpl"
              @click="tplFileRef?.click()"
            >
              <Upload />{{ importingTpl ? "解析中…" : "导入 Word / PPT / JSON" }}
            </button>
            <button type="button" @click="showPasteTpl = !showPasteTpl">
              <FileJson />粘贴 JSON
            </button>
            <button type="button" @click="exportTemplateJson">
              <Download />导出当前 JSON
            </button>
            <input
              ref="tplFileRef"
              hidden
              type="file"
              accept=".json,.docx,.pptx,application/json,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.presentationml.presentation"
              @change="importTemplateFile"
            />
          </div>

          <div v-if="showPasteTpl" class="paste-box">
            <small>粘贴自定义模板 JSON（含 name 与 elements 数组）：</small>
            <textarea
              v-model="pasteTplJson"
              rows="5"
              placeholder='{"name":"我的定制模板","themeColor":"#2563eb","elements":[...]}'
            />
            <small v-if="pasteTplError" class="hot">{{ pasteTplError }}</small>
            <div class="row-btns">
              <button
                type="button"
                class="primary"
                :disabled="!pasteTplJson.trim()"
                @click="importPastedTemplate"
              >
                校验并导入
              </button>
              <button type="button" @click="showPasteTpl = false">取消</button>
            </div>
          </div>

          <div class="tpl-list">
            <div
              v-for="tpl in allTemplates"
              :key="tpl.id"
              class="tpl-card"
              :class="{ current: activeDoc.templateId === tpl.id }"
              @click="applyTemplate(tpl, keepContentOnSwitch, true)"
            >
              <div class="tpl-head">
                <span
                  class="tpl-dot"
                  :style="{ background: tpl.themeColor }"
                />
                <b>{{ tpl.name }}</b>
                <button
                  v-if="tpl.custom"
                  type="button"
                  class="tpl-del"
                  aria-label="删除自定义模板"
                  @click.stop="deleteCustomTemplate(tpl.id)"
                >
                  <Trash2 />
                </button>
              </div>
              <span class="tpl-tag">{{ tpl.tag }}</span>
              <small>{{ tpl.description }}</small>
            </div>
          </div>
        </div>

        <!-- Tab 2: Add Canvas Elements -->
        <div v-else-if="leftTab === 'elements'" class="panel-scroll">
          <small class="panel-hint">点击添加到当前 A4 画布，可直接拖拽与缩放：</small>
          <div class="el-grid">
            <button type="button" class="el-btn" @click="addElement('text')">
              <Type /><span>正文文本</span>
            </button>
            <button type="button" class="el-btn" @click="addElement('heading')">
              <Heading /><span>分节标题</span>
            </button>
            <button type="button" class="el-btn" @click="addElement('tags')">
              <Tags /><span>技能标签组</span>
            </button>
            <button type="button" class="el-btn" @click="addElement('rect')">
              <Square /><span>装饰色块</span>
            </button>
            <button type="button" class="el-btn" @click="addElement('divider')">
              <Minus /><span>分割线</span>
            </button>
            <button type="button" class="el-btn" @click="addElement('avatar')">
              <ImageIcon /><span>证件照框</span>
            </button>
          </div>
        </div>

        <!-- Tab 3: Layers -->
        <div v-else-if="leftTab === 'layers'" class="panel-scroll">
          <small class="panel-hint">
            共 {{ activeDoc.elements.length }} 个图层（顶部靠前渲染）
          </small>
          <div class="layer-list">
            <div
              v-for="el in [...activeDoc.elements].reverse()"
              :key="el.id"
              class="layer-item"
              :class="{ on: selectedId === el.id }"
              @click="selectedId = el.id"
            >
              <span class="layer-name">{{ el.name }}</span>
              <div class="layer-acts">
                <button
                  type="button"
                  title="上移图层"
                  @click.stop="moveLayer(el.id, 1)"
                >
                  <ArrowUp />
                </button>
                <button
                  type="button"
                  title="下移图层"
                  @click.stop="moveLayer(el.id, -1)"
                >
                  <ArrowDown />
                </button>
                <button
                  type="button"
                  :title="el.locked ? '解锁' : '锁定'"
                  @click.stop="
                    el.locked = !el.locked;
                    commitHistory();
                  "
                >
                  <Lock v-if="el.locked" /><Unlock v-else />
                </button>
                <button
                  type="button"
                  class="hot"
                  title="删除"
                  @click.stop="deleteElement(el.id)"
                >
                  <Trash2 />
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- Tab 4: V2.0 Targeted ATS Diagnosis & Opt-in AI Tailoring -->
        <div v-else-if="leftTab === 'ats'" class="panel-scroll ats-panel">
          <div class="ats-picker">
            <input
              v-model.trim="atsSearch"
              type="search"
              placeholder="筛选目标岗位（标题/单位）…"
              maxlength="60"
            />
            <select v-model="atsJobId" aria-label="选择目标岗位">
              <option :value="null" disabled>请选择目标岗位</option>
              <option
                v-for="j in filteredAtsJobs"
                :key="j.id"
                :value="j.id"
              >
                {{
                  (j.user_status === "saved"
                    ? "⭐ "
                    : j.user_status === "applied"
                      ? "✅ "
                      : "") +
                  j.title +
                  (j.company ? ` · ${j.company}` : "")
                }}
              </option>
            </select>
            <button
              type="button"
              class="primary"
              :disabled="!atsJobId || atsLoading"
              @click="runAtsDiagnosis"
            >
              <Target />{{ atsLoading ? "诊断中…" : "零费用 ATS 诊断" }}
            </button>
            <small v-if="atsError" class="hot">{{ atsError }}</small>
          </div>

          <div v-if="atsResult" class="ats-report">
            <div class="ats-score-card">
              <div
                class="ats-score-num"
                :class="{
                  good: atsResult.overall_score >= 75,
                  mid: atsResult.overall_score >= 55 && atsResult.overall_score < 75,
                  low: atsResult.overall_score < 55,
                }"
              >
                {{ atsResult.overall_score }}
              </div>
              <div class="ats-score-meta">
                <b>综合 ATS 匹配度</b>
                <small>{{ atsResult.job.title }}</small>
                <small>
                  语义模型：{{ atsResult.semantic_meta.active_backend }}（cos
                  {{ atsResult.semantic_meta.cosine }}）
                </small>
              </div>
            </div>

            <div class="ats-dims">
              <div class="dim-row">
                <span>关键词覆盖</span>
                <div class="dim-bar">
                  <i :style="{ width: atsResult.dimensions.keyword + '%' }" />
                </div>
                <b>{{ atsResult.dimensions.keyword }}</b>
              </div>
              <div class="dim-row">
                <span>语义对齐</span>
                <div class="dim-bar">
                  <i :style="{ width: atsResult.dimensions.semantic + '%' }" />
                </div>
                <b>{{ atsResult.dimensions.semantic }}</b>
              </div>
              <div class="dim-row">
                <span>量化成果</span>
                <div class="dim-bar">
                  <i :style="{ width: atsResult.dimensions.impact + '%' }" />
                </div>
                <b>{{ atsResult.dimensions.impact }}</b>
              </div>
              <div class="dim-row">
                <span>排版完整</span>
                <div class="dim-bar">
                  <i :style="{ width: atsResult.dimensions.layout + '%' }" />
                </div>
                <b>{{ atsResult.dimensions.layout }}</b>
              </div>
            </div>

            <div class="ats-block">
              <b>已命中核心词（{{ atsResult.matched_keywords.length }}）</b>
              <div class="kw-tags">
                <span
                  v-for="k in atsResult.matched_keywords"
                  :key="k"
                  class="kw-ok"
                >
                  ✓ {{ k }}
                </span>
                <small v-if="!atsResult.matched_keywords.length">暂无命中</small>
              </div>
            </div>

            <div class="ats-block">
              <b>岗位关注但简历未体现（{{ atsResult.missing_keywords.length }}）</b>
              <div class="kw-tags">
                <span
                  v-for="k in atsResult.missing_keywords"
                  :key="k"
                  class="kw-miss"
                >
                  + {{ k }}
                </span>
                <small v-if="!atsResult.missing_keywords.length">核心关键词已全部覆盖</small>
              </div>
              <small v-if="atsResult.missing_keywords.length" class="hint-sm">
                若你确实具备相关项目或课程经历，建议在项目首句补充实证，切勿虚构。
              </small>
            </div>

            <div class="ats-block">
              <b>硬条件核验</b>
              <div
                v-for="c in atsResult.requirement_checks"
                :key="c.item"
                class="chk-item"
              >
                <span class="chk-badge" :class="c.status">
                  {{
                    c.status === "matched"
                      ? "已匹配"
                      : c.status === "attention"
                        ? "需关注"
                        : "待核实"
                  }}
                </span>
                <div>
                  <b>{{ c.item }}</b>
                  <small>{{ c.detail }}</small>
                </div>
              </div>
            </div>

            <div
              v-if="atsResult.quant_stats.weak_bullets.length"
              class="ats-block"
            >
              <b>
                可补强量化数据的原句（{{ atsResult.quant_stats.quantified_bullets }}/{{
                  atsResult.quant_stats.total_bullets
                }}
                条已量化）
              </b>
              <ul class="weak-list">
                <li
                  v-for="(w, idx) in atsResult.quant_stats.weak_bullets"
                  :key="idx"
                >
                  {{ w }}
                </li>
              </ul>
            </div>

            <div class="ats-block">
              <b>优先优化建议</b>
              <ul class="weak-list">
                <li v-for="(s, idx) in atsResult.suggestions" :key="idx">{{ s }}</li>
              </ul>
            </div>

            <button
              type="button"
              class="ai-tailor-btn"
              @click="openAiPreviewModal"
            >
              <Wand2 />预览脱敏内容并调用 AI 生成 STAR 改写
            </button>

            <div v-if="aiResult" class="ai-result-card">
              <b>✨ AI 靶向改写建议</b>
              <p>{{ aiResult.summary }}</p>
              <small v-if="aiResult.skill_highlights">
                <b>推荐前置关键词：</b>{{ aiResult.skill_highlights }}
              </small>
              <div
                v-for="(b, idx) in aiResult.rewritten_bullets"
                :key="idx"
                class="ai-bullet"
              >
                <p>{{ b }}</p>
                <div class="ai-bullet-acts">
                  <button
                    type="button"
                    @click="insertBulletIntoCanvas(b)"
                  >
                    插入画布
                  </button>
                  <button type="button" @click="copySnippet(b)">复制</button>
                </div>
              </div>
              <small v-if="aiResult.caution" class="hot">
                ⚠️ {{ aiResult.caution }}
              </small>
            </div>
          </div>

          <div v-else class="ats-empty">
            选择任意「想投 / 已投」或校招岗位，一键对当前 A4 画布简历进行零费用 ATS 关键词、语义对齐、量化 STAR 与单页排版体检。
          </div>
        </div>
      </aside>

      <!-- Center A4 Interactive Canvas Stage -->
      <section class="studio-stage" ref="stageRef">
        <div
          class="canvas-shell"
          :style="{
            width: Math.round(A4_WIDTH * zoom) + 'px',
            height: Math.round(A4_HEIGHT * zoom) + 'px',
          }"
        >
          <canvas
            ref="canvasRef"
            class="a4-canvas"
            :style="{
              width: Math.round(A4_WIDTH * zoom) + 'px',
              height: Math.round(A4_HEIGHT * zoom) + 'px',
              cursor: canvasCursor,
            }"
            @pointerdown="onCanvasPointerDown"
            @pointermove="onCanvasPointerMove"
            @pointerup="onCanvasPointerUp"
            @pointercancel="onCanvasPointerUp"
            @dblclick="onCanvasDblClick"
          />
          <textarea
            v-if="editingEl"
            ref="inlineEditorRef"
            v-model="editingText"
            class="inline-editor"
            :style="inlineEditorStyle"
            aria-label="画布内联文本编辑"
            @keydown="onInlineEditorKeyDown"
            @blur="finishInlineEdit"
          />
        </div>
        <div class="stage-foot">
          <span>A4 单页排版（794 × 1123）</span>
          <span v-if="selectedEl">
            已选：{{ selectedEl.name }}（X:{{ selectedEl.x }} Y:{{
              selectedEl.y
            }}
            · {{ selectedEl.w }}×{{ selectedEl.h }}）
          </span>
          <span v-else>双击文字直接编辑 · 拖拽自动吸附对齐 · ⌘Z 撤销</span>
          <span v-if="overflowCount" class="hot">
            ⚠️ 有 {{ overflowCount }} 个元素超出 A4 底边，建议微调位置
          </span>
          <span v-else class="ok-badge">单页排版合规</span>
        </div>
      </section>

      <!-- Right Property Inspector -->
      <aside class="studio-right">
        <template v-if="selectedEl">
          <div class="prop-head">
            <b>{{ selectedEl.name }}</b>
            <div class="prop-quick">
              <button
                type="button"
                title="复制元素 (⌘D)"
                @click="duplicateSelected"
              >
                <Copy />
              </button>
              <button
                type="button"
                :title="selectedEl.locked ? '解锁' : '锁定'"
                @click="
                  selectedEl.locked = !selectedEl.locked;
                  commitHistory();
                "
              >
                <Lock v-if="selectedEl.locked" /><Unlock v-else />
              </button>
              <button
                type="button"
                class="hot"
                title="删除 (Delete)"
                @click="deleteElement(selectedEl.id)"
              >
                <Trash2 />
              </button>
            </div>
          </div>

          <div class="panel-scroll prop-form">
            <label>
              图层名称
              <input
                v-model="selectedEl.name"
                @change="commitHistory"
              />
            </label>

            <label
              v-if="
                selectedEl.kind === 'text' ||
                selectedEl.kind === 'heading' ||
                selectedEl.kind === 'tags'
              "
            >
              <div class="txt-label-bar">
                <span>{{
                  selectedEl.kind === "tags"
                    ? "技能标签（逗号/顿号分隔）"
                    : "内容文本"
                }}</span>
                <div v-if="selectedEl.kind === 'text'" class="fmt-bar">
                  <button
                    type="button"
                    class="fmt-btn"
                    title="加粗/取消加粗选中文字 (⌘B)"
                    @mousedown.prevent="toggleBoldSelectedProp"
                  >
                    <Bold />加粗选中
                  </button>
                  <button
                    type="button"
                    class="fmt-btn"
                    title="清除本段所有局部加粗标记"
                    @mousedown.prevent="clearInlineBoldProp"
                  >
                    <RemoveFormatting />
                  </button>
                </div>
              </div>
              <textarea
                ref="propTextareaRef"
                v-model="selectedEl.text"
                :rows="selectedEl.kind === 'heading' ? 2 : 6"
                @keydown="onPropTextareaKeyDown"
                @change="commitHistory"
              />
              <small v-if="selectedEl.kind === 'text'" class="fmt-hint">
                选中部分文字点「加粗选中」或按 ⌘B 即可局部加粗（使用 **加粗** 语法）
              </small>
            </label>

            <div v-if="selectedEl.kind === 'avatar'" class="avatar-ctrl">
              <button
                type="button"
                class="primary"
                @click="avatarFileRef?.click()"
              >
                <Upload />{{ selectedEl.src ? "替换本地证件照" : "上传本地证件照" }}
              </button>
              <button
                v-if="selectedEl.src"
                type="button"
                @click="
                  selectedEl.src = '';
                  commitHistory();
                "
              >
                清除照片
              </button>
              <small>照片仅保存在本机浏览器画布中，不会上传服务器。</small>
              <input
                ref="avatarFileRef"
                hidden
                type="file"
                accept="image/png,image/jpeg,image/webp"
                @change="uploadAvatar"
              />
            </div>

            <div class="xy-grid">
              <label>X<input type="number" v-model.number="selectedEl.x" @change="commitHistory" /></label>
              <label>Y<input type="number" v-model.number="selectedEl.y" @change="commitHistory" /></label>
              <label>宽<input type="number" min="8" v-model.number="selectedEl.w" @change="commitHistory" /></label>
              <label>高<input type="number" min="4" v-model.number="selectedEl.h" @change="commitHistory" /></label>
            </div>

            <template
              v-if="
                selectedEl.kind === 'text' ||
                selectedEl.kind === 'heading' ||
                selectedEl.kind === 'tags'
              "
            >
              <div class="xy-grid">
                <label>
                  字号
                  <input
                    type="number"
                    min="9"
                    max="48"
                    step="0.5"
                    v-model.number="selectedEl.fontSize"
                    @change="commitHistory"
                  />
                </label>
                <label>
                  字重
                  <select
                    v-model.number="selectedEl.fontWeight"
                    @change="commitHistory"
                  >
                    <option :value="400">常规 400</option>
                    <option :value="500">中等 500</option>
                    <option :value="600">半粗 600</option>
                    <option :value="700">粗体 700</option>
                  </select>
                </label>
              </div>

              <div v-if="selectedEl.kind === 'text'" class="xy-grid">
                <label>
                  行距
                  <input
                    type="number"
                    min="1.1"
                    max="2.5"
                    step="0.05"
                    v-model.number="selectedEl.lineHeight"
                    @change="commitHistory"
                  />
                </label>
                <label>
                  对齐
                  <div class="align-row">
                    <button
                      type="button"
                      :class="{ active: (selectedEl.align || 'left') === 'left' }"
                      @click="
                        selectedEl.align = 'left';
                        commitHistory();
                      "
                    >
                      <AlignLeft />
                    </button>
                    <button
                      type="button"
                      :class="{ active: selectedEl.align === 'center' }"
                      @click="
                        selectedEl.align = 'center';
                        commitHistory();
                      "
                    >
                      <AlignCenter />
                    </button>
                    <button
                      type="button"
                      :class="{ active: selectedEl.align === 'right' }"
                      @click="
                        selectedEl.align = 'right';
                        commitHistory();
                      "
                    >
                      <AlignRight />
                    </button>
                  </div>
                </label>
              </div>

              <label v-if="selectedEl.kind === 'heading'">
                标题样式
                <select
                  :value="selectedEl.headingStyle || 'underline'"
                  @change="
                    selectedEl.headingStyle = ($event.target as HTMLSelectElement).value as HeadingStyle;
                    commitHistory();
                  "
                >
                  <option value="left-bar">左侧竖条 + 延伸线</option>
                  <option value="ribbon">浅底色带 + 竖条</option>
                  <option value="pill">圆角胶囊</option>
                  <option value="underline">经典下划线</option>
                </select>
              </label>

              <div class="xy-grid">
                <label>
                  文字颜色
                  <input
                    type="color"
                    :value="selectedEl.color || '#1e293b'"
                    @input="
                      selectedEl.color = ($event.target as HTMLInputElement).value
                    "
                    @change="commitHistory"
                  />
                </label>
                <label v-if="selectedEl.kind === 'heading'">
                  装饰色
                  <input
                    type="color"
                    :value="selectedEl.accentColor || activeDoc.themeColor"
                    @input="
                      selectedEl.accentColor = ($event.target as HTMLInputElement).value
                    "
                    @change="commitHistory"
                  />
                </label>
                <label v-else>
                  背景填充
                  <input
                    type="color"
                    :value="
                      selectedEl.fill && selectedEl.fill !== 'transparent'
                        ? selectedEl.fill
                        : '#ffffff'
                    "
                    @input="
                      selectedEl.fill = ($event.target as HTMLInputElement).value
                    "
                    @change="commitHistory"
                  />
                </label>
              </div>
            </template>

            <template
              v-if="
                selectedEl.kind === 'rect' ||
                selectedEl.kind === 'divider' ||
                selectedEl.kind === 'avatar' ||
                selectedEl.kind === 'tags'
              "
            >
              <div class="xy-grid">
                <label v-if="selectedEl.kind !== 'divider'">
                  填充色
                  <input
                    type="color"
                    :value="selectedEl.fill || '#f1f5f9'"
                    @input="
                      selectedEl.fill = ($event.target as HTMLInputElement).value
                    "
                    @change="commitHistory"
                  />
                </label>
                <label v-else>
                  线条色
                  <input
                    type="color"
                    :value="selectedEl.color || '#cbd5e1'"
                    @input="
                      selectedEl.color = ($event.target as HTMLInputElement).value
                    "
                    @change="commitHistory"
                  />
                </label>
                <label>
                  圆角
                  <input
                    type="number"
                    min="0"
                    max="999"
                    v-model.number="selectedEl.radius"
                    @change="commitHistory"
                  />
                </label>
              </div>
            </template>

            <div class="row-btns">
              <button type="button" @click="moveLayer(selectedEl.id, 1)">
                <ArrowUp />上移一层
              </button>
              <button type="button" @click="moveLayer(selectedEl.id, -1)">
                <ArrowDown />下移一层
              </button>
            </div>
          </div>
        </template>

        <!-- Global Page Styling when no element is selected -->
        <template v-else>
          <div class="prop-head">
            <b><Sparkles class="ico-sm" /> 页面全局样式</b>
          </div>
          <div class="panel-scroll prop-form">
            <label>
              一键切换主题色
              <div class="swatches">
                <button
                  v-for="c in THEME_SWATCHES"
                  :key="c"
                  type="button"
                  class="swatch"
                  :class="{ on: activeDoc.themeColor === c }"
                  :style="{ background: c }"
                  :aria-label="'主题色 ' + c"
                  @click="setThemeColor(c)"
                />
                <input
                  type="color"
                  class="swatch-pick"
                  :value="activeDoc.themeColor"
                  @change="
                    setThemeColor(($event.target as HTMLInputElement).value)
                  "
                />
              </div>
            </label>

            <label>
              页面底色
              <input
                type="color"
                :value="activeDoc.pageBg"
                @input="
                  activeDoc.pageBg = ($event.target as HTMLInputElement).value
                "
                @change="commitHistory"
              />
            </label>

            <label>
              全局字体
              <select v-model="activeDoc.fontFamily" @change="commitHistory">
                <option
                  v-for="f in FONT_OPTIONS"
                  :key="f.label"
                  :value="f.value"
                >
                  {{ f.label }}
                </option>
              </select>
            </label>

            <div class="tips-card">
              <b>使用小技巧</b>
              <p>• 点击画布任意元素即可拖拽定位、四角缩放。</p>
              <p>• <b>双击文字</b>可直接在画布原位输入中文。</p>
              <p>• 点击顶部「同步个人画像」可一键填充「个人中心」资料。</p>
              <p>• 点击「存为模板」或「导入 JSON 模板」即可沉淀自己的定制模板库。</p>
              <p>• 所有简历草稿与模板均自动保存在本机 SQLite 数据库中，刷新或重开浏览器不丢失。</p>
            </div>
          </div>
        </template>
      </aside>
    </div>

    <!-- Opt-in PII-Sanitized AI Tailoring Confirmation Modal -->
    <div
      v-if="showAiModal"
      class="ai-modal-mask"
      @click.self="showAiModal = false"
    >
      <div class="ai-modal">
        <div class="ai-modal-head">
          <b><Wand2 class="ico-sm" /> AI 靶向简历改写 · 发送前脱敏确认</b>
          <button
            type="button"
            aria-label="关闭"
            @click="showAiModal = false"
          >
            <X />
          </button>
        </div>
        <small>
          系统已自动遮盖手机号、邮箱、证件号与顶部姓名。你可直接编辑下方文本后再确认发送至已配置的 DeepSeek 模型：
        </small>
        <textarea v-model="aiPromptText" rows="11" maxlength="5000" />
        <label class="consent-row">
          <input type="checkbox" v-model="aiConsent" />
          <span>我已核对上方脱敏内容，确认调用模型生成 STAR 改写建议</span>
        </label>
        <small v-if="aiError" class="hot">{{ aiError }}</small>
        <div class="ai-modal-acts">
          <button type="button" @click="showAiModal = false">取消</button>
          <button
            type="button"
            class="primary"
            :disabled="!aiConsent || !aiPromptText.trim() || aiLoading"
            @click="submitAiTailor"
          >
            {{ aiLoading ? "生成中…" : "确认并生成改写" }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.draft-notice {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 14px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-left: 4px solid #d79729;
  border-radius: 12px;
  overflow-wrap: anywhere;
}
.draft-notice span { flex: 1 1 230px; min-width: 0; }
.studio {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.studio-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 14px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 14px;
  box-shadow: var(--shadow-sm);
}
.bar-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.bar-group button {
  padding: 6px 10px;
  font-size: 12.5px;
}
.bar-group svg {
  width: 15px;
  height: 15px;
}
.doc-select {
  max-width: 190px;
  padding: 6px 10px;
  font-size: 13px;
  font-weight: 600;
}
.bar-sep {
  width: 1px;
  height: 18px;
  background: var(--line);
  margin: 0 2px;
}
.zoom-lbl {
  min-width: 52px;
  font-variant-numeric: tabular-nums;
}
.save-btn {
  background: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
  font-variant-numeric: tabular-nums;
}
.save-btn.dirty {
  background: #fffbeb;
  border-color: #fde68a;
  color: #b45309;
}
.save-btn.err {
  background: #fef2f2;
  border-color: #fecaca;
  color: #b91c1c;
}

.studio-body {
  display: grid;
  grid-template-columns: 268px minmax(0, 1fr) 264px;
  gap: 12px;
  align-items: start;
  min-width: 0;
}
.studio-left,
.studio-right {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 14px;
  box-shadow: var(--shadow-sm);
  display: flex;
  flex-direction: column;
  max-height: calc(100dvh - 190px);
  min-height: 520px;
  overflow: hidden;
  min-width: 0;
}
.panel-tabs {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 3px;
  padding: 7px;
  border-bottom: 1px solid var(--line-soft);
  background: #f8fafc;
}
.panel-tabs button {
  border: none;
  background: transparent;
  padding: 7px 2px;
  gap: 3px;
  font-size: 11.5px;
  white-space: nowrap;
  border-radius: 8px;
  color: var(--muted);
}
.panel-tabs button.active {
  background: white;
  color: var(--blue);
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
}
.panel-tabs svg {
  width: 14px;
  height: 14px;
}
.panel-scroll {
  padding: 12px;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.panel-hint {
  color: var(--muted);
  font-size: 12px;
  margin: 0;
}
.keep-check {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--ink-2);
  cursor: pointer;
}
.keep-check input {
  width: auto;
  accent-color: var(--blue);
}
.tpl-actions {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
}
.tpl-actions button {
  padding: 6px 8px;
  font-size: 11.5px;
}
.tpl-actions button:first-of-type {
  grid-column: 1 / -1;
}
.tpl-actions svg {
  width: 13px;
  height: 13px;
}
.paste-box {
  display: grid;
  gap: 6px;
  padding: 9px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid var(--line);
}
.paste-box textarea {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11.5px;
}
.tpl-list {
  display: grid;
  gap: 8px;
}
.tpl-card {
  border: 1px solid var(--line);
  border-radius: 11px;
  padding: 10px 11px;
  cursor: pointer;
  background: white;
  display: grid;
  gap: 4px;
  transition: border-color 0.14s, box-shadow 0.14s;
}
.tpl-card:hover {
  border-color: #93c5fd;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.08);
}
.tpl-card.current {
  border-color: var(--blue);
  background: #f5f9ff;
  box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14);
}
.tpl-head {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
  color: var(--ink);
}
.tpl-dot {
  width: 10px;
  height: 10px;
  border-radius: 999px;
  flex: none;
}
.tpl-tag {
  justify-self: start;
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 999px;
  background: #f1f5f9;
  color: #475569;
}
.tpl-del {
  margin-left: auto;
  border: none;
  background: transparent;
  color: var(--red);
  padding: 2px;
}
.tpl-del svg {
  width: 13px;
  height: 13px;
}

.el-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.el-btn {
  flex-direction: column;
  padding: 14px 8px;
  gap: 6px;
  font-size: 12px;
  border-radius: 11px;
  background: #f8fafc;
}
.el-btn:hover {
  background: var(--blue-soft);
  border-color: #93c5fd;
  color: var(--blue);
}
.el-btn svg {
  width: 18px;
  height: 18px;
}

.layer-list {
  display: grid;
  gap: 5px;
}
.layer-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 6px 8px;
  border-radius: 8px;
  border: 1px solid var(--line-soft);
  font-size: 12px;
  cursor: pointer;
}
.layer-item.on {
  border-color: var(--blue);
  background: var(--blue-soft);
  color: var(--blue);
}
.layer-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.layer-acts {
  display: flex;
  gap: 2px;
  flex: none;
}
.layer-acts button {
  border: none;
  background: transparent;
  padding: 3px;
}
.layer-acts svg {
  width: 13px;
  height: 13px;
}

/* Center A4 Canvas Stage */
.studio-stage {
  background-color: #e9eef5;
  background-image: radial-gradient(#cbd5e1 1px, transparent 1px);
  background-size: 18px 18px;
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 20px 16px 12px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  overflow: auto;
  min-width: 0;
  max-height: calc(100dvh - 190px);
}
.canvas-shell {
  position: relative;
  flex: none;
  box-shadow: 0 14px 36px rgba(15, 23, 42, 0.16);
  border-radius: 3px;
  background: white;
}
.a4-canvas {
  display: block;
  touch-action: none;
  user-select: none;
}
.inline-editor {
  position: absolute;
  z-index: 5;
  padding: 4px 6px;
  border: 2px solid var(--blue);
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.96);
  box-shadow: 0 6px 18px rgba(37, 99, 235, 0.18);
  resize: none;
  outline: none;
}
.stage-foot {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12px;
  color: #475569;
  padding-top: 4px;
}
.ok-badge {
  color: #047857;
  background: #dcfce7;
  padding: 2px 8px;
  border-radius: 999px;
  font-weight: 600;
}

/* Right Property Inspector */
.prop-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 11px 12px;
  border-bottom: 1px solid var(--line-soft);
  background: #f8fafc;
  font-size: 13px;
}
.prop-quick {
  display: flex;
  gap: 4px;
}
.prop-quick button {
  padding: 5px;
}
.prop-quick svg,
.ico-sm {
  width: 14px;
  height: 14px;
  vertical-align: -2px;
}
.prop-form label {
  display: grid;
  gap: 5px;
  font-size: 12px;
  font-weight: 550;
  color: var(--ink-2);
}
.txt-label-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.fmt-bar {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.fmt-btn {
  padding: 3px 7px;
  font-size: 11px;
  border-radius: 6px;
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  color: var(--ink);
  gap: 3px;
}
.fmt-btn:hover {
  border-color: var(--blue);
  color: var(--blue);
  background: var(--blue-soft);
}
.fmt-btn svg {
  width: 12px;
  height: 12px;
}
.fmt-hint {
  font-size: 11px;
  font-weight: 400;
  color: var(--muted);
  margin: 0;
}
.prop-form input[type="color"] {
  height: 32px;
  padding: 2px 4px;
  cursor: pointer;
}
.xy-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.align-row {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 4px;
}
.align-row button {
  padding: 6px 4px;
}
.align-row svg {
  width: 14px;
  height: 14px;
}
.row-btns {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
}
.row-btns button {
  font-size: 12px;
  padding: 6px 8px;
}
.row-btns svg {
  width: 13px;
  height: 13px;
}
.avatar-ctrl {
  display: grid;
  gap: 6px;
}
.swatches {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
  margin-top: 2px;
}
.swatch {
  width: 24px;
  height: 24px;
  padding: 0;
  border-radius: 999px;
  border: 2px solid white;
  box-shadow: 0 0 0 1px #cbd5e1;
}
.swatch.on {
  box-shadow: 0 0 0 2px var(--blue);
}
.swatch-pick {
  width: 28px !important;
  height: 26px !important;
  padding: 0 !important;
  border-radius: 6px;
}
.tips-card {
  padding: 11px 12px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid var(--line);
  display: grid;
  gap: 5px;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.5;
}
.tips-card b {
  color: var(--ink);
}
.ats-quick-btn.active {
  border-color: var(--blue);
  background: var(--blue-soft);
  color: var(--blue);
}
.ats-panel {
  display: grid;
  gap: 10px;
  align-content: start;
}
.ats-picker {
  display: grid;
  gap: 7px;
}
.ats-picker input,
.ats-picker select {
  font-size: 12px;
  padding: 6px 8px;
}
.ats-picker button {
  font-size: 12.5px;
  padding: 7px 10px;
}
.ats-picker button svg,
.ai-tailor-btn svg {
  width: 14px;
  height: 14px;
}
.ats-empty {
  padding: 14px 10px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px dashed var(--line);
  font-size: 12px;
  color: var(--muted);
  line-height: 1.55;
}
.ats-report {
  display: grid;
  gap: 10px;
}
.ats-score-card {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px;
  border-radius: 10px;
  background: #f8faff;
  border: 1px solid #dbeafe;
}
.ats-score-num {
  width: 48px;
  height: 48px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  font-size: 20px;
  font-weight: 800;
  flex: none;
  color: white;
}
.ats-score-num.good {
  background: linear-gradient(135deg, #10b981, #059669);
}
.ats-score-num.mid {
  background: linear-gradient(135deg, #3b82f6, #2563eb);
}
.ats-score-num.low {
  background: linear-gradient(135deg, #f59e0b, #ea580c);
}
.ats-score-meta {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.ats-score-meta b {
  font-size: 12.5px;
}
.ats-score-meta small {
  font-size: 11px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ats-dims {
  display: grid;
  gap: 6px;
  padding: 9px 10px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: white;
}
.dim-row {
  display: grid;
  grid-template-columns: 78px 1fr 24px;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
}
.dim-bar {
  height: 6px;
  border-radius: 999px;
  background: #e2e8f0;
  overflow: hidden;
}
.dim-bar i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--blue);
}
.ats-block {
  display: grid;
  gap: 6px;
  padding: 9px 10px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: white;
}
.ats-block > b {
  font-size: 12px;
  color: var(--ink);
}
.kw-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.kw-ok,
.kw-miss {
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 999px;
  font-weight: 600;
}
.kw-ok {
  background: #ecfdf5;
  color: #047857;
  border: 1px solid #a7f3d0;
}
.kw-miss {
  background: #fffbeb;
  color: #b45309;
  border: 1px solid #fde68a;
}
.hint-sm {
  font-size: 11px;
  color: var(--muted);
  line-height: 1.45;
}
.chk-item {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 11.5px;
}
.chk-item b {
  display: block;
  font-size: 11.5px;
}
.chk-item small {
  font-size: 11px;
  color: var(--muted);
  line-height: 1.4;
}
.chk-badge {
  flex: none;
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 6px;
  margin-top: 2px;
}
.chk-badge.matched {
  background: #dcfce7;
  color: #166534;
}
.chk-badge.verify {
  background: #e0f2fe;
  color: #075985;
}
.chk-badge.attention {
  background: #fee2e2;
  color: #b91c1c;
}
.weak-list {
  margin: 0;
  padding-left: 16px;
  display: grid;
  gap: 4px;
  font-size: 11.5px;
  color: var(--ink-2);
  line-height: 1.45;
}
.ai-tailor-btn {
  width: 100%;
  justify-content: center;
  padding: 8px 10px;
  font-size: 12px;
  border-radius: 10px;
  border: 1px solid #c7d2fe;
  background: #eef2ff;
  color: #3730a3;
  font-weight: 600;
}
.ai-tailor-btn:hover {
  background: #e0e7ff;
}
.ai-result-card {
  display: grid;
  gap: 7px;
  padding: 10px;
  border-radius: 10px;
  border: 1px solid #c7d2fe;
  background: #f5f7ff;
  font-size: 12px;
}
.ai-result-card p {
  margin: 0;
  line-height: 1.5;
}
.ai-bullet {
  padding: 7px 8px;
  border-radius: 8px;
  background: white;
  border: 1px solid #e2e8f0;
  display: grid;
  gap: 6px;
}
.ai-bullet-acts {
  display: flex;
  gap: 6px;
}
.ai-bullet-acts button {
  padding: 3px 8px;
  font-size: 11px;
  border-radius: 6px;
}
.ai-modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  backdrop-filter: blur(3px);
  display: grid;
  place-items: center;
  padding: 16px;
  z-index: 60;
}
.ai-modal {
  width: min(640px, 100%);
  max-height: 90vh;
  overflow: auto;
  background: white;
  border-radius: 16px;
  padding: 18px 20px;
  box-shadow: 0 20px 50px rgba(15, 23, 42, 0.25);
  display: grid;
  gap: 10px;
}
.ai-modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.ai-modal-head button {
  padding: 5px;
}
.ai-modal textarea {
  font-size: 12.5px;
  line-height: 1.5;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}
.consent-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  cursor: pointer;
}
.consent-row input {
  width: auto;
  accent-color: var(--blue);
}
.ai-modal-acts {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

@media (max-width: 1180px) {
  .studio-body {
    grid-template-columns: 1fr;
  }
  .studio-left,
  .studio-right {
    max-height: none;
    min-height: 0;
  }
  .studio-stage {
    max-height: none;
    padding: 12px 8px;
  }
}
</style>
