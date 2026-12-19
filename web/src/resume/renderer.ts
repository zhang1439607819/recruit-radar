/**
 * Canvas 2D HiDPI Renderer, Hit-Testing, Snap-Guide Solver & Export Helpers
 * Inspired by WindRunnerMax/CanvasEditor (strict single-page A4 794x1123).
 */
import {
  A4_HEIGHT,
  A4_WIDTH,
  type HandleId,
  type ResumeDoc,
  type ResumeElement,
  type SnapGuide,
} from "./types";

export const DEFAULT_FONT =
  '"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", -apple-system, sans-serif';

export interface RichSegment {
  text: string;
  bold: boolean;
}

export interface RichLine {
  segments: RichSegment[];
  width: number;
}

/** Parse Markdown-style **bold** spans inside a single paragraph line. */
export function parseInlineBold(line: string, baseBold = false): RichSegment[] {
  if (!line) return [{ text: "", bold: baseBold }];
  const segs: RichSegment[] = [];
  const re = /\*\*([^*\n]+?)\*\*/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(line)) !== null) {
    if (m.index > last) {
      segs.push({ text: line.slice(last, m.index), bold: baseBold });
    }
    segs.push({ text: m[1], bold: true });
    last = m.index + m[0].length;
  }
  if (last < line.length) {
    segs.push({ text: line.slice(last), bold: baseBold });
  }
  return segs.length ? segs : [{ text: "", bold: baseBold }];
}

export function wrapRichLines(
  ctx: CanvasRenderingContext2D,
  text: string,
  maxWidth: number,
  fontSize: number,
  baseWeight: number,
  family: string,
): RichLine[] {
  const safeWidth = Math.max(24, maxWidth);
  const baseBold = baseWeight >= 650;
  const boldWeight = Math.max(700, baseWeight);
  const paragraphs = (text || "").replace(/\r\n/g, "\n").split("\n");
  const lines: RichLine[] = [];

  for (const para of paragraphs) {
    if (!para) {
      lines.push({ segments: [], width: 0 });
      continue;
    }
    const spans = parseInlineBold(para, baseBold);
    let curSegs: RichSegment[] = [];
    let curW = 0;

    for (const span of spans) {
      const wgt = span.bold ? boldWeight : baseWeight;
      ctx.font = `${wgt} ${fontSize}px ${family}`;
      for (const ch of span.text) {
        const chW = ctx.measureText(ch).width;
        if (curW > 0 && curW + chW > safeWidth) {
          lines.push({ segments: curSegs, width: curW });
          curSegs = [{ text: ch, bold: span.bold }];
          curW = chW;
        } else {
          if (curSegs.length && curSegs[curSegs.length - 1].bold === span.bold) {
            curSegs[curSegs.length - 1].text += ch;
          } else {
            curSegs.push({ text: ch, bold: span.bold });
          }
          curW += chW;
        }
      }
    }
    lines.push({ segments: curSegs, width: curW });
  }
  return lines.length ? lines : [{ segments: [], width: 0 }];
}

export function wrapLines(
  ctx: CanvasRenderingContext2D,
  text: string,
  maxWidth: number,
): string[] {
  const safeWidth = Math.max(24, maxWidth);
  const paragraphs = (text || "").replace(/\r\n/g, "\n").split("\n");
  const lines: string[] = [];

  for (const para of paragraphs) {
    if (!para) {
      lines.push("");
      continue;
    }
    let current = "";
    for (const ch of para) {
      const next = current + ch;
      if (current && ctx.measureText(next).width > safeWidth) {
        lines.push(current);
        current = ch;
      } else {
        current = next;
      }
    }
    if (current) lines.push(current);
  }
  return lines.length ? lines : [""];
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
) {
  const radius = Math.max(0, Math.min(r, w / 2, h / 2));
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.arcTo(x + w, y, x + w, y + h, radius);
  ctx.arcTo(x + w, y + h, x, y + h, radius);
  ctx.arcTo(x, y + h, x, y, radius);
  ctx.arcTo(x, y, x + w, y, radius);
  ctx.closePath();
}

const imageCache = new Map<string, HTMLImageElement>();

export function preloadAvatar(
  src: string,
  onLoad: () => void,
): HTMLImageElement | null {
  if (!src) return null;
  const cached = imageCache.get(src);
  if (cached) return cached.complete ? cached : null;
  const img = new Image();
  img.onload = onLoad;
  img.src = src;
  imageCache.set(src, img);
  return null;
}

export function drawElement(
  ctx: CanvasRenderingContext2D,
  el: ResumeElement,
  doc: ResumeDoc,
  onAssetLoad?: () => void,
) {
  ctx.save();
  ctx.globalAlpha = el.opacity ?? 1;
  const family = el.fontFamily || doc.fontFamily || DEFAULT_FONT;
  const accent = el.accentColor || doc.themeColor || "#1d4ed8";

  if (el.kind === "rect") {
    drawRoundedRect(ctx, el.x, el.y, el.w, el.h, el.radius ?? 0);
    if (el.fill && el.fill !== "transparent") {
      ctx.fillStyle = el.fill;
      ctx.fill();
    }
    if (el.stroke && (el.strokeWidth ?? 0) > 0) {
      ctx.strokeStyle = el.stroke;
      ctx.lineWidth = el.strokeWidth ?? 1;
      ctx.stroke();
    }
  } else if (el.kind === "divider") {
    ctx.beginPath();
    ctx.strokeStyle = el.color || "#cbd5e1";
    ctx.lineWidth = Math.max(1, el.strokeWidth ?? 1.5);
    if (el.dashed) ctx.setLineDash([5, 4]);
    if (el.w >= el.h) {
      const cy = el.y + el.h / 2;
      ctx.moveTo(el.x, cy);
      ctx.lineTo(el.x + el.w, cy);
    } else {
      const cx = el.x + el.w / 2;
      ctx.moveTo(cx, el.y);
      ctx.lineTo(cx, el.y + el.h);
    }
    ctx.stroke();
  } else if (el.kind === "heading") {
    const size = el.fontSize ?? 16;
    const weight = el.fontWeight ?? 700;
    const style = el.headingStyle || "underline";
    const text = el.text || "分节标题";
    ctx.font = `${weight} ${size}px ${family}`;
    ctx.textBaseline = "middle";

    if (style === "left-bar") {
      drawRoundedRect(ctx, el.x, el.y + 4, 4, Math.max(14, el.h - 8), 2);
      ctx.fillStyle = accent;
      ctx.fill();
      ctx.fillStyle = el.color || "#0f172a";
      ctx.fillText(text, el.x + 12, el.y + el.h / 2);
      // Subtle rule extending to the right
      const tw = ctx.measureText(text).width;
      const lineStart = el.x + 12 + tw + 12;
      if (lineStart < el.x + el.w - 8) {
        ctx.beginPath();
        ctx.strokeStyle = "#e2e8f0";
        ctx.lineWidth = 1;
        ctx.moveTo(lineStart, el.y + el.h / 2);
        ctx.lineTo(el.x + el.w, el.y + el.h / 2);
        ctx.stroke();
      }
    } else if (style === "pill") {
      const tw = ctx.measureText(text).width;
      const pillW = Math.min(el.w, tw + 26);
      drawRoundedRect(ctx, el.x, el.y + 2, pillW, Math.max(24, el.h - 4), 13);
      ctx.fillStyle = accent;
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.fillText(text, el.x + 13, el.y + el.h / 2);
      if (el.x + pillW + 10 < el.x + el.w) {
        ctx.beginPath();
        ctx.strokeStyle = accent;
        ctx.globalAlpha = (el.opacity ?? 1) * 0.28;
        ctx.lineWidth = 1.5;
        ctx.moveTo(el.x + pillW + 8, el.y + el.h / 2);
        ctx.lineTo(el.x + el.w, el.y + el.h / 2);
        ctx.stroke();
      }
    } else if (style === "ribbon") {
      drawRoundedRect(ctx, el.x, el.y, el.w, el.h, el.radius ?? 6);
      ctx.fillStyle = el.fill || "#eff6ff";
      ctx.fill();
      drawRoundedRect(ctx, el.x, el.y, 4, el.h, 2);
      ctx.fillStyle = accent;
      ctx.fill();
      ctx.fillStyle = el.color || accent;
      ctx.fillText(text, el.x + 14, el.y + el.h / 2);
    } else {
      // underline (classic academic / formal)
      ctx.fillStyle = el.color || accent;
      ctx.fillText(text, el.x, el.y + el.h / 2 - 2);
      ctx.beginPath();
      ctx.strokeStyle = accent;
      ctx.lineWidth = 1.8;
      ctx.moveTo(el.x, el.y + el.h - 2);
      ctx.lineTo(el.x + el.w, el.y + el.h - 2);
      ctx.stroke();
    }
  } else if (el.kind === "text") {
    const hasBg = Boolean(el.fill && el.fill !== "transparent");
    if (hasBg) {
      drawRoundedRect(ctx, el.x, el.y, el.w, el.h, el.radius ?? 0);
      ctx.fillStyle = el.fill!;
      ctx.fill();
    }
    const size = el.fontSize ?? 13;
    const baseWeight = el.fontWeight ?? 400;
    const boldWeight = Math.max(700, baseWeight);
    const lh = Math.round(size * (el.lineHeight ?? 1.55));
    const align = el.align || "left";
    ctx.fillStyle = el.color || "#1e293b";

    const padX = hasBg ? 12 : 0;
    const contentW = el.w - padX * 2;
    const richLines = wrapRichLines(ctx, el.text || "", contentW, size, baseWeight, family);
    // Single-line filled bar (e.g. gray/navy section header bar) vertically centers cleanly
    const centerBar = hasBg && richLines.length === 1 && el.h <= size * 2.6;
    const padY = centerBar ? Math.max(0, (el.h - size) / 2) : hasBg ? 6 : 0;

    ctx.textBaseline = "top";
    ctx.textAlign = "left";
    ctx.beginPath();
    ctx.rect(el.x, el.y, el.w, el.h + 4);
    ctx.clip();

    let curY = el.y + padY;
    for (const rline of richLines) {
      if (curY > el.y + el.h) break;
      let cx =
        align === "center"
          ? el.x + padX + Math.max(0, (contentW - rline.width) / 2)
          : align === "right"
            ? el.x + el.w - padX - rline.width
            : el.x + padX;
      for (const seg of rline.segments) {
        ctx.font = `${seg.bold ? boldWeight : baseWeight} ${size}px ${family}`;
        ctx.fillText(seg.text, cx, curY);
        cx += ctx.measureText(seg.text).width;
      }
      curY += lh;
    }
  } else if (el.kind === "tags") {
    const items = (el.text || "")
      .split(/[,，、；;\n]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const size = el.fontSize ?? 11.5;
    const chipH = Math.round(size + 11);
    const gapX = 7;
    const gapY = 7;
    ctx.font = `${el.fontWeight ?? 500} ${size}px ${family}`;
    ctx.textBaseline = "middle";
    let cx = el.x;
    let cy = el.y;

    for (const tag of items) {
      const tw = ctx.measureText(tag).width;
      const chipW = Math.min(el.w, Math.round(tw + 18));
      if (cx > el.x && cx + chipW > el.x + el.w) {
        cx = el.x;
        cy += chipH + gapY;
      }
      if (cy + chipH > el.y + el.h + 4) break;
      drawRoundedRect(ctx, cx, cy, chipW, chipH, el.radius ?? 6);
      ctx.fillStyle = el.fill || "#eff6ff";
      ctx.fill();
      if (el.stroke) {
        ctx.strokeStyle = el.stroke;
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      ctx.fillStyle = el.color || accent;
      ctx.fillText(tag, cx + 9, cy + chipH / 2 + 0.5);
      cx += chipW + gapX;
    }
  } else if (el.kind === "avatar") {
    const r = el.radius ?? 8;
    drawRoundedRect(ctx, el.x, el.y, el.w, el.h, r);
    ctx.save();
    ctx.clip();
    const img = el.src ? preloadAvatar(el.src, onAssetLoad || (() => {})) : null;
    if (img) {
      // Object-fit: cover
      const scale = Math.max(el.w / img.naturalWidth, el.h / img.naturalHeight);
      const dw = img.naturalWidth * scale;
      const dh = img.naturalHeight * scale;
      ctx.drawImage(img, el.x + (el.w - dw) / 2, el.y + (el.h - dh) / 2, dw, dh);
    } else {
      ctx.fillStyle = el.fill || "#e2e8f0";
      ctx.fillRect(el.x, el.y, el.w, el.h);
      ctx.fillStyle = "#64748b";
      ctx.font = `500 12px ${family}`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("证件照", el.x + el.w / 2, el.y + el.h / 2 - 8);
      ctx.font = `400 10.5px ${family}`;
      ctx.fillText("右侧上传", el.x + el.w / 2, el.y + el.h / 2 + 10);
    }
    ctx.restore();
    if (el.stroke) {
      drawRoundedRect(ctx, el.x, el.y, el.w, el.h, r);
      ctx.strokeStyle = el.stroke;
      ctx.lineWidth = el.strokeWidth ?? 1.5;
      ctx.stroke();
    }
  }

  ctx.restore();
}

export function getHandleRects(el: ResumeElement): Record<HandleId, { x: number; y: number }> {
  const mx = el.x + el.w / 2;
  const my = el.y + el.h / 2;
  return {
    nw: { x: el.x, y: el.y },
    n: { x: mx, y: el.y },
    ne: { x: el.x + el.w, y: el.y },
    e: { x: el.x + el.w, y: my },
    se: { x: el.x + el.w, y: el.y + el.h },
    s: { x: mx, y: el.y + el.h },
    sw: { x: el.x, y: el.y + el.h },
    w: { x: el.x, y: my },
  };
}

export function renderResumeCanvas(
  canvas: HTMLCanvasElement,
  doc: ResumeDoc,
  options: {
    scale?: number;
    selectedId?: string | null;
    hoverId?: string | null;
    editingId?: string | null;
    guides?: SnapGuide[];
    exportMode?: boolean;
    onAssetLoad?: () => void;
  } = {},
) {
  const dpr = options.exportMode ? 3 : Math.max(1, window.devicePixelRatio || 1);
  const scale = options.scale ?? 1;
  const targetW = Math.round(A4_WIDTH * scale * dpr);
  const targetH = Math.round(A4_HEIGHT * scale * dpr);
  if (canvas.width !== targetW || canvas.height !== targetH) {
    canvas.width = targetW;
    canvas.height = targetH;
  }
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  ctx.save();
  ctx.scale(scale * dpr, scale * dpr);

  // Page background
  ctx.fillStyle = doc.pageBg || "#ffffff";
  ctx.fillRect(0, 0, A4_WIDTH, A4_HEIGHT);

  // Render elements in z-order
  for (const el of doc.elements) {
    if (options.editingId && el.id === options.editingId) {
      // Hide canvas text while inline WYSIWYG overlay editor is open on top
      continue;
    }
    drawElement(ctx, el, doc, options.onAssetLoad);
  }

  // Editor-only overlays (hover, selection handles, snap guides)
  if (!options.exportMode) {
    if (options.hoverId && options.hoverId !== options.selectedId) {
      const hEl = doc.elements.find((e) => e.id === options.hoverId);
      if (hEl) {
        ctx.save();
        ctx.strokeStyle = "rgba(37, 99, 235, 0.45)";
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 3]);
        ctx.strokeRect(hEl.x - 1, hEl.y - 1, hEl.w + 2, hEl.h + 2);
        ctx.restore();
      }
    }

    if (options.selectedId) {
      const sel = doc.elements.find((e) => e.id === options.selectedId);
      if (sel) {
        ctx.save();
        ctx.strokeStyle = sel.locked ? "#f59e0b" : "#2563eb";
        ctx.lineWidth = 1.5;
        ctx.strokeRect(sel.x, sel.y, sel.w, sel.h);

        if (!sel.locked) {
          const handles = getHandleRects(sel);
          for (const pt of Object.values(handles)) {
            ctx.fillStyle = "#ffffff";
            ctx.strokeStyle = "#2563eb";
            ctx.lineWidth = 1.5;
            ctx.fillRect(pt.x - 4, pt.y - 4, 8, 8);
            ctx.strokeRect(pt.x - 4, pt.y - 4, 8, 8);
          }
        }
        ctx.restore();
      }
    }

    if (options.guides?.length) {
      ctx.save();
      ctx.strokeStyle = "#ec4899";
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 3]);
      for (const g of options.guides) {
        ctx.beginPath();
        if (g.axis === "x") {
          ctx.moveTo(g.pos, 0);
          ctx.lineTo(g.pos, A4_HEIGHT);
        } else {
          ctx.moveTo(0, g.pos);
          ctx.lineTo(A4_WIDTH, g.pos);
        }
        ctx.stroke();
      }
      ctx.restore();
    }
  }

  ctx.restore();
}

export function hitTestHandle(
  el: ResumeElement,
  px: number,
  py: number,
  tolerance = 7,
): HandleId | null {
  if (el.locked) return null;
  const handles = getHandleRects(el);
  for (const [id, pt] of Object.entries(handles) as [HandleId, { x: number; y: number }][]) {
    if (Math.abs(px - pt.x) <= tolerance && Math.abs(py - pt.y) <= tolerance) {
      return id;
    }
  }
  return null;
}

export function hitTestElement(
  elements: ResumeElement[],
  px: number,
  py: number,
): ResumeElement | null {
  // Reverse order = top-most element first; prefer non-background elements over huge full-height rects
  for (let i = elements.length - 1; i >= 0; i--) {
    const el = elements[i];
    const pad = el.kind === "divider" ? 5 : 2;
    if (
      px >= el.x - pad &&
      px <= el.x + el.w + pad &&
      py >= el.y - pad &&
      py <= el.y + el.h + pad
    ) {
      return el;
    }
  }
  return null;
}

export function computeSnap(
  moving: ResumeElement,
  others: ResumeElement[],
  nextX: number,
  nextY: number,
  threshold = 5,
): { x: number; y: number; guides: SnapGuide[] } {
  const xTargets = [24, 36, A4_WIDTH / 2, A4_WIDTH - 36, A4_WIDTH - 24];
  const yTargets = [24, 36, A4_HEIGHT / 2, A4_HEIGHT - 36, A4_HEIGHT - 24];
  for (const o of others) {
    if (o.id === moving.id) continue;
    xTargets.push(o.x, o.x + o.w / 2, o.x + o.w);
    yTargets.push(o.y, o.y + o.h / 2, o.y + o.h);
  }

  let sx = nextX;
  let sy = nextY;
  const guides: SnapGuide[] = [];

  const myXs = [
    { val: nextX, offset: 0 },
    { val: nextX + moving.w / 2, offset: moving.w / 2 },
    { val: nextX + moving.w, offset: moving.w },
  ];
  let bestDx = threshold + 1;
  let snapXGuide: number | null = null;
  for (const cand of myXs) {
    for (const t of xTargets) {
      const d = Math.abs(cand.val - t);
      if (d < bestDx) {
        bestDx = d;
        sx = t - cand.offset;
        snapXGuide = t;
      }
    }
  }
  if (snapXGuide !== null) guides.push({ axis: "x", pos: snapXGuide });

  const myYs = [
    { val: nextY, offset: 0 },
    { val: nextY + moving.h / 2, offset: moving.h / 2 },
    { val: nextY + moving.h, offset: moving.h },
  ];
  let bestDy = threshold + 1;
  let snapYGuide: number | null = null;
  for (const cand of myYs) {
    for (const t of yTargets) {
      const d = Math.abs(cand.val - t);
      if (d < bestDy) {
        bestDy = d;
        sy = t - cand.offset;
        snapYGuide = t;
      }
    }
  }
  if (snapYGuide !== null) guides.push({ axis: "y", pos: snapYGuide });

  return { x: Math.round(sx), y: Math.round(sy), guides };
}

export function exportResumePngDataUrl(doc: ResumeDoc): string {
  const offscreen = document.createElement("canvas");
  renderResumeCanvas(offscreen, doc, { scale: 1, exportMode: true });
  return offscreen.toDataURL("image/png");
}

function escHtml(s: string): string {
  return (s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function safeCssColor(c: string | undefined, fallback: string): string {
  if (!c) return fallback;
  const trimmed = c.trim();
  if (/^(#[0-9a-fA-F]{3,8}|transparent|rgba?\([0-9.,\s%]+\))$/.test(trimmed)) {
    return trimmed;
  }
  return fallback;
}

/**
 * Render the scene graph as an exact-coordinate Vector HTML/CSS single-page A4 sheet
 * so browser "Save as PDF" produces infinitely sharp, selectable, ATS-readable text.
 */
export function buildVectorPrintHtml(doc: ResumeDoc): string {
  const docFont = escHtml(doc.fontFamily || DEFAULT_FONT);
  const pageBg = safeCssColor(doc.pageBg, "#ffffff");
  const theme = safeCssColor(doc.themeColor, "#1d4ed8");
  const safeTitle = escHtml(doc.title || "简历");

  const nodes: string[] = [];
  for (const el of doc.elements) {
    const family = escHtml(el.fontFamily || doc.fontFamily || DEFAULT_FONT);
    const accent = safeCssColor(el.accentColor, theme);
    const op = el.opacity ?? 1;
    const baseBox = `position:absolute;left:${el.x}px;top:${el.y}px;width:${el.w}px;height:${el.h}px;opacity:${op};box-sizing:border-box;`;

    if (el.kind === "rect") {
      const bg = safeCssColor(el.fill, "transparent");
      const border =
        el.stroke && (el.strokeWidth ?? 0) > 0
          ? `border:${el.strokeWidth ?? 1}px solid ${safeCssColor(el.stroke, "#cbd5e1")};`
          : "";
      const rad = el.radius ? `border-radius:${el.radius}px;` : "";
      nodes.push(`<div style="${baseBox}background:${bg};${border}${rad}"></div>`);
    } else if (el.kind === "divider") {
      const col = safeCssColor(el.color, "#cbd5e1");
      const sw = Math.max(1, el.strokeWidth ?? 1.5);
      const style = el.dashed ? "dashed" : "solid";
      if (el.w >= el.h) {
        const top = el.y + el.h / 2 - sw / 2;
        nodes.push(
          `<div style="position:absolute;left:${el.x}px;top:${top}px;width:${el.w}px;height:0;border-top:${sw}px ${style} ${col};opacity:${op};"></div>`,
        );
      } else {
        const left = el.x + el.w / 2 - sw / 2;
        nodes.push(
          `<div style="position:absolute;left:${left}px;top:${el.y}px;width:0;height:${el.h}px;border-left:${sw}px ${style} ${col};opacity:${op};"></div>`,
        );
      }
    } else if (el.kind === "heading") {
      const size = el.fontSize ?? 16;
      const weight = el.fontWeight ?? 700;
      const style = el.headingStyle || "underline";
      const text = escHtml(el.text || "分节标题");
      const col = safeCssColor(el.color, "#0f172a");
      if (style === "left-bar") {
        nodes.push(
          `<div style="${baseBox}display:flex;align-items:center;gap:10px;font-family:${family};font-size:${size}px;font-weight:${weight};color:${col};">` +
            `<span style="display:inline-block;width:4px;height:${Math.max(14, el.h - 8)}px;border-radius:2px;background:${accent};flex:none;"></span>` +
            `<span style="flex:none;">${text}</span>` +
            `<span style="flex:1;height:1px;background:#e2e8f0;margin-left:2px;"></span>` +
            `</div>`,
        );
      } else if (style === "pill") {
        nodes.push(
          `<div style="${baseBox}display:flex;align-items:center;gap:8px;font-family:${family};font-size:${size}px;font-weight:${weight};">` +
            `<span style="display:inline-flex;align-items:center;height:${Math.max(24, el.h - 4)}px;padding:0 13px;border-radius:13px;background:${accent};color:#ffffff;flex:none;">${text}</span>` +
            `<span style="flex:1;height:1.5px;background:${accent};opacity:0.28;"></span>` +
            `</div>`,
        );
      } else if (style === "ribbon") {
        const bg = safeCssColor(el.fill, "#eff6ff");
        const rcol = safeCssColor(el.color, accent);
        nodes.push(
          `<div style="${baseBox}display:flex;align-items:center;background:${bg};border-radius:${el.radius ?? 6}px;overflow:hidden;font-family:${family};font-size:${size}px;font-weight:${weight};color:${rcol};">` +
            `<span style="display:inline-block;width:4px;height:100%;background:${accent};flex:none;margin-right:10px;"></span>` +
            `<span>${text}</span>` +
            `</div>`,
        );
      } else {
        const ucol = safeCssColor(el.color, accent);
        nodes.push(
          `<div style="${baseBox}display:flex;align-items:center;border-bottom:1.8px solid ${accent};font-family:${family};font-size:${size}px;font-weight:${weight};color:${ucol};">${text}</div>`,
        );
      }
    } else if (el.kind === "text") {
      const hasBg = Boolean(el.fill && el.fill !== "transparent");
      const size = el.fontSize ?? 13;
      const weight = el.fontWeight ?? 400;
      const lh = el.lineHeight ?? 1.55;
      const align = el.align || "left";
      const col = safeCssColor(el.color, "#1e293b");
      const rawTxt = el.text || "";
      const centerBar = hasBg && !rawTxt.includes("\n") && el.h <= size * 2.6;
      const bg = hasBg
        ? `background:${safeCssColor(el.fill, "transparent")};border-radius:${el.radius ?? 0}px;padding:${centerBar ? "0 12px" : "6px 12px"};${centerBar ? "display:flex;align-items:center;" : ""}`
        : "";
      const richHtml = escHtml(rawTxt).replace(
        /\*\*([^*\n]+?)\*\*/g,
        '<strong style="font-weight:700;">$1</strong>',
      );
      nodes.push(
        `<div style="${baseBox}${bg}font-family:${family};font-size:${size}px;font-weight:${weight};line-height:${lh};text-align:${align};color:${col};white-space:pre-wrap;word-break:break-word;overflow:hidden;">${richHtml}</div>`,
      );
    } else if (el.kind === "tags") {
      const items = (el.text || "")
        .split(/[,，、；;\n]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const size = el.fontSize ?? 11.5;
      const weight = el.fontWeight ?? 500;
      const bg = safeCssColor(el.fill, "#eff6ff");
      const col = safeCssColor(el.color, accent);
      const border = el.stroke ? `border:1px solid ${safeCssColor(el.stroke, "#bfdbfe")};` : "";
      const rad = el.radius ?? 6;
      const chips = items
        .map(
          (t) =>
            `<span style="display:inline-flex;align-items:center;padding:3px 9px;border-radius:${rad}px;background:${bg};color:${col};${border}font-size:${size}px;font-weight:${weight};line-height:1.25;">${escHtml(t)}</span>`,
        )
        .join("");
      nodes.push(
        `<div style="${baseBox}display:flex;flex-wrap:wrap;align-content:flex-start;gap:7px;font-family:${family};overflow:hidden;">${chips}</div>`,
      );
    } else if (el.kind === "avatar") {
      const rad = el.radius ?? 8;
      const border = el.stroke
        ? `border:${el.strokeWidth ?? 1.5}px solid ${safeCssColor(el.stroke, "#cbd5e1")};`
        : "";
      if (el.src && el.src.startsWith("data:image/")) {
        nodes.push(
          `<div style="${baseBox}border-radius:${rad}px;overflow:hidden;${border}"><img src="${el.src}" style="width:100%;height:100%;object-fit:cover;display:block;" alt="证件照" /></div>`,
        );
      } else {
        const bg = safeCssColor(el.fill, "#e2e8f0");
        nodes.push(
          `<div style="${baseBox}border-radius:${rad}px;background:${bg};${border}display:flex;align-items:center;justify-content:center;color:#64748b;font-size:12px;font-family:${family};">证件照</div>`,
        );
      }
    }
  }

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>${safeTitle}</title>
<style>
  @page { size: A4 portrait; margin: 0; }
  * { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    width: 794px;
    height: 1123px;
    overflow: hidden;
    background: ${pageBg};
    font-family: ${docFont};
  }
  .a4-page {
    position: relative;
    width: 794px;
    height: 1123px;
    overflow: hidden;
    background: ${pageBg};
  }
  @media print {
    html, body { width: 210mm; height: 297mm; }
    .a4-page { width: 794px; height: 1123px; transform-origin: top left; }
  }
</style>
</head>
<body>
  <div class="a4-page">${nodes.join("\n")}</div>
  <script>
    window.onload = function () {
      setTimeout(function () { window.print(); }, 160);
    };
  </script>
</body>
</html>`;
}

export function printResumeSinglePagePdf(doc: ResumeDoc) {
  const html = buildVectorPrintHtml(doc);
  const win = window.open("", "_blank", "width=840,height=1160");
  if (!win) {
    // Fallback: download 3x Retina PNG if browser popup blocker intercepted window.open
    const a = document.createElement("a");
    a.href = exportResumePngDataUrl(doc);
    a.download = `${(doc.title || "简历").replace(/[\\/:*?"<>|]/g, "_")}.png`;
    a.click();
    return;
  }
  win.document.open();
  win.document.write(html);
  win.document.close();
}
