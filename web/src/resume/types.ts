/**
 * V1.9 Canvas Resume Studio — Scene Graph & Template Schema (A4 794x1123 @ 96 DPI)
 */

export const A4_WIDTH = 794;
export const A4_HEIGHT = 1123;

export type ElementKind =
  | "text"
  | "heading"
  | "rect"
  | "divider"
  | "tags"
  | "avatar";

export type HeadingStyle = "underline" | "left-bar" | "pill" | "ribbon";
export type TextAlign = "left" | "center" | "right";

export type ProfileSlot =
  | "name"
  | "subtitle"
  | "contact"
  | "education"
  | "skills"
  | "projects"
  | "experience"
  | "summary";

export interface ResumeElement {
  id: string;
  kind: ElementKind;
  name: string;
  x: number;
  y: number;
  w: number;
  h: number;
  locked?: boolean;
  /** Optional semantic slot so switching templates or syncing profile preserves content */
  slot?: ProfileSlot;

  // Text / heading / tags properties
  text?: string;
  fontSize?: number;
  fontWeight?: number;
  fontFamily?: string;
  color?: string;
  align?: TextAlign;
  lineHeight?: number;
  letterSpacing?: number;

  // Heading / shape / tag styling
  headingStyle?: HeadingStyle;
  accentColor?: string;
  fill?: string;
  stroke?: string;
  strokeWidth?: number;
  radius?: number;
  opacity?: number;
  dashed?: boolean;

  // Avatar (local data URL only, never uploaded)
  src?: string;
}

export interface ResumeDoc {
  id: string;
  title: string;
  templateId: string;
  pageBg: string;
  themeColor: string;
  fontFamily: string;
  elements: ResumeElement[];
  updatedAt: string;
}

export interface ResumeTemplate {
  id: string;
  name: string;
  tag: string;
  description: string;
  custom?: boolean;
  pageBg: string;
  themeColor: string;
  fontFamily: string;
  elements: ResumeElement[];
}

export type HandleId = "nw" | "n" | "ne" | "e" | "se" | "s" | "sw" | "w";

export interface SnapGuide {
  axis: "x" | "y";
  pos: number;
}

export interface AtsDiagnosis {
  job: { id: number; title: string; company: string; category: string; location: string; deadline: string };
  overall_score: number;
  dimensions: { keyword: number; semantic: number; impact: number; layout: number };
  semantic_meta: { cosine: number; model_id: string; active_backend: string };
  matched_keywords: string[];
  missing_keywords: string[];
  resume_skills: string[];
  quant_stats: { total_bullets: number; quantified_bullets: number; weak_bullets: string[] };
  layout: { char_count: number; overflow_count: number; bold_spans: number; issues: string[] };
  requirement_checks: Array<{ item: string; status: string; detail: string }>;
  suggestions: string[];
  ai_prompt_preview: string;
}

export interface AiTailorResult {
  summary: string;
  rewritten_bullets: string[];
  skill_highlights: string;
  caution: string;
}

