import {storageKey} from "../session";
import {request} from "../api";
/**
 * Local-First Persistence for Resume Drafts & Custom Templates (JSON Import/Export)
 */
import { DEFAULT_FONT } from "./renderer";
import {
  BUILTIN_TEMPLATES,
  applySlotsToElements,
  cloneElements,
  extractSlots,
} from "./templates";
import type { ElementKind, ResumeDoc, ResumeElement, ResumeTemplate } from "./types";

export const RESUMES_KEY = storageKey("recruit.resumes.v1");
export const CUSTOM_TEMPLATES_KEY = storageKey("recruit.resume_templates.v1");
export const ACTIVE_RESUME_KEY = storageKey("recruit.active_resume_id.v1");

export function loadActiveResumeId(): string {
  try {
    return localStorage.getItem(ACTIVE_RESUME_KEY) || "";
  } catch {
    return "";
  }
}

export function saveActiveResumeId(id: string) {
  try {
    localStorage.setItem(ACTIVE_RESUME_KEY, id);
  } catch {
    // ignore
  }
}

export async function fetchResumeWorkspace(): Promise<{
  docs: ResumeDoc[];
  custom_templates: ResumeTemplate[];
} | null> {
  try {
    const data = await request<{docs:ResumeDoc[];custom_templates:ResumeTemplate[]}>("/api/resumes/workspace");
    if (!data || !Array.isArray(data.docs)) return null;
    return {
      docs: data.docs,
      custom_templates: Array.isArray(data.custom_templates) ? data.custom_templates : [],
    };
  } catch {
    return null;
  }
}

export async function persistDocToServer(doc: ResumeDoc, version: string): Promise<string> {
  const data = await request<{saved:boolean;updatedAt:string}>(`/api/resumes/docs/${encodeURIComponent(doc.id)}`, {
    method: "PUT",
    headers: { "X-Resume-Version": version },
    body: JSON.stringify(doc),
  });
  if (!data.saved || !data.updatedAt) throw new Error("未收到保存确认");
  return data.updatedAt;
}

export async function deleteDocFromServer(docId: string, version: string): Promise<void> {
  await request(`/api/resumes/docs/${encodeURIComponent(docId)}`, {
    method: "DELETE", headers: { "X-Resume-Version": version },
  });
}

export async function persistTemplateToServer(tpl: ResumeTemplate): Promise<void> {
  await request(`/api/resumes/templates/${encodeURIComponent(tpl.id)}`, {
    method: "PUT", body: JSON.stringify(tpl),
  });
}

export async function deleteTemplateFromServer(tplId: string): Promise<void> {
  await request(`/api/resumes/templates/${encodeURIComponent(tplId)}`, {method:"DELETE"});
}

const VALID_KINDS = new Set<ElementKind>([
  "text",
  "heading",
  "rect",
  "divider",
  "tags",
  "avatar",
]);

export function uid(prefix = "el"): string {
  return `${prefix}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
}

export function createDocFromTemplate(
  tpl: ResumeTemplate,
  title = "我的简历（默认版）",
  carrySlots?: ReturnType<typeof extractSlots>,
): ResumeDoc {
  const baseEls = cloneElements(tpl.elements);
  const elements = carrySlots ? applySlotsToElements(baseEls, carrySlots) : baseEls;
  return {
    id: uid("doc"),
    title,
    templateId: tpl.id,
    pageBg: tpl.pageBg,
    themeColor: tpl.themeColor,
    fontFamily: tpl.fontFamily || DEFAULT_FONT,
    elements,
    updatedAt: new Date().toISOString(),
  };
}

export function loadResumes(): ResumeDoc[] {
  try {
    const raw = JSON.parse(localStorage.getItem(RESUMES_KEY) || "null");
    if (Array.isArray(raw) && raw.length) {
      const valid = raw.filter((d) => d && typeof d.id === "string" && Array.isArray(d.elements));
      if (valid.length) return valid;
    }
  } catch {
    // ignore storage parse failure
  }
  return [createDocFromTemplate(BUILTIN_TEMPLATES[0], "技术研发简历（默认）")];
}

export function loadCustomTemplates(): ResumeTemplate[] {
  try {
    const raw = JSON.parse(localStorage.getItem(CUSTOM_TEMPLATES_KEY) || "null");
    if (Array.isArray(raw)) {
      return raw
        .filter((t) => t && typeof t.id === "string" && Array.isArray(t.elements))
        .map((t) => ({ ...t, custom: true }));
    }
  } catch {
    // ignore
  }
  return [];
}

export function saveCustomTemplates(templates: ResumeTemplate[]) {
  try {
    localStorage.setItem(CUSTOM_TEMPLATES_KEY, JSON.stringify(templates));
  } catch {
    // ignore
  }
}

export function validateAndNormalizeTemplate(input: unknown): ResumeTemplate {
  if (!input || typeof input !== "object") {
    throw new Error("模板必须是有效的 JSON 对象");
  }
  const obj = input as Record<string, unknown>;
  const name = typeof obj.name === "string" && obj.name.trim() ? obj.name.trim().slice(0, 40) : "自定义导入模板";
  if (!Array.isArray(obj.elements) || !obj.elements.length) {
    throw new Error("模板缺少 elements 元素数组（至少需要 1 个元素）");
  }
  if (obj.elements.length > 200) {
    throw new Error("单个模板最多支持 200 个画布元素");
  }

  const elements: ResumeElement[] = [];
  for (let i = 0; i < obj.elements.length; i++) {
    const raw = obj.elements[i] as Record<string, unknown>;
    if (!raw || typeof raw !== "object") continue;
    const kind = String(raw.kind || "text") as ElementKind;
    if (!VALID_KINDS.has(kind)) {
      throw new Error(`第 ${i + 1} 个元素类型不受支持：${kind}`);
    }
    const x = Number(raw.x ?? 36);
    const y = Number(raw.y ?? 36);
    const w = Number(raw.w ?? 240);
    const h = Number(raw.h ?? 40);
    if (![x, y, w, h].every((n) => Number.isFinite(n))) {
      throw new Error(`第 ${i + 1} 个元素坐标或尺寸不是有效数字`);
    }
    elements.push({
      id: typeof raw.id === "string" && raw.id.trim() ? raw.id.trim() : uid("el"),
      kind,
      name: typeof raw.name === "string" && raw.name.trim() ? raw.name.trim().slice(0, 32) : `元素 ${i + 1}`,
      x: Math.round(x),
      y: Math.round(y),
      w: Math.max(8, Math.round(w)),
      h: Math.max(4, Math.round(h)),
      locked: Boolean(raw.locked),
      slot: typeof raw.slot === "string" ? (raw.slot as ResumeElement["slot"]) : undefined,
      text: typeof raw.text === "string" ? raw.text : undefined,
      fontSize: typeof raw.fontSize === "number" ? raw.fontSize : undefined,
      fontWeight: typeof raw.fontWeight === "number" ? raw.fontWeight : undefined,
      fontFamily: typeof raw.fontFamily === "string" ? raw.fontFamily : undefined,
      color: typeof raw.color === "string" ? raw.color : undefined,
      align: raw.align === "center" || raw.align === "right" ? raw.align : "left",
      lineHeight: typeof raw.lineHeight === "number" ? raw.lineHeight : undefined,
      headingStyle:
        raw.headingStyle === "underline" ||
        raw.headingStyle === "left-bar" ||
        raw.headingStyle === "pill" ||
        raw.headingStyle === "ribbon"
          ? raw.headingStyle
          : undefined,
      accentColor: typeof raw.accentColor === "string" ? raw.accentColor : undefined,
      fill: typeof raw.fill === "string" ? raw.fill : undefined,
      stroke: typeof raw.stroke === "string" ? raw.stroke : undefined,
      strokeWidth: typeof raw.strokeWidth === "number" ? raw.strokeWidth : undefined,
      radius: typeof raw.radius === "number" ? raw.radius : undefined,
      opacity: typeof raw.opacity === "number" ? Math.min(1, Math.max(0.05, raw.opacity)) : undefined,
      dashed: Boolean(raw.dashed),
      src: typeof raw.src === "string" && raw.src.startsWith("data:image/") ? raw.src : undefined,
    });
  }

  if (!elements.length) {
    throw new Error("未解析出有效的画布元素");
  }

  return {
    id: uid("tpl"),
    name,
    tag: typeof obj.tag === "string" && obj.tag.trim() ? obj.tag.trim().slice(0, 18) : "自定义模板",
    description:
      typeof obj.description === "string" && obj.description.trim()
        ? obj.description.trim().slice(0, 120)
        : "用户导入的自定义 A4 简历模板",
    custom: true,
    pageBg: typeof obj.pageBg === "string" && obj.pageBg.trim() ? obj.pageBg.trim() : "#ffffff",
    themeColor:
      typeof obj.themeColor === "string" && obj.themeColor.trim() ? obj.themeColor.trim() : "#2563eb",
    fontFamily:
      typeof obj.fontFamily === "string" && obj.fontFamily.trim() ? obj.fontFamily.trim() : DEFAULT_FONT,
    elements,
  };
}

export function docToCustomTemplate(doc: ResumeDoc, name: string, tag = "我的模板"): ResumeTemplate {
  return {
    id: uid("tpl"),
    name: name.trim().slice(0, 40) || "我的自定义模板",
    tag: tag.trim().slice(0, 18) || "我的模板",
    description: `基于「${doc.title}」保存的自定义 A4 模板（${doc.elements.length} 个元素）`,
    custom: true,
    pageBg: doc.pageBg,
    themeColor: doc.themeColor,
    fontFamily: doc.fontFamily,
    elements: cloneElements(doc.elements),
  };
}

export function applyThemeColorToDoc(doc: ResumeDoc, nextColor: string) {
  const prev = doc.themeColor;
  doc.themeColor = nextColor;
  for (const el of doc.elements) {
    if (el.accentColor) el.accentColor = nextColor;
    if (el.kind === "heading" && el.color === prev) el.color = nextColor;
    if (el.kind === "tags" && el.color === prev) el.color = nextColor;
    if (el.kind === "rect" && el.fill === prev) el.fill = nextColor;
  }
}
