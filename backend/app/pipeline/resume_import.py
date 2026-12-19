"""V1.9.2 High-fidelity in-memory Word (.docx) & PowerPoint (.pptx) resume template importer.

Features:
- Full OOXML theme color resolution (ppt/theme/theme1.xml + lumMod/lumOff/tint/shade)
- Extracts portrait/embedded images from BOTH <p:pic> AND <p:sp><p:spPr><a:blipFill>
- Unwraps <mc:AlternateContent> and nested <p:grpSp> groups
- Downscales large images cleanly via Pillow so high-res ID photos are never dropped
- Exact EMU-to-A4 (794x1123) coordinate & font-size scaling (1 pt = 12700 EMU)
- Non-destructive unique slot assignment (never overwrites tiny label boxes)
"""

from __future__ import annotations

import base64
import colorsys
import io
import math
import posixpath
import re
import zipfile
from typing import Any

from defusedxml import ElementTree as ET

A4_W = 794
A4_H = 1123
MAX_TEMPLATE_BYTES = 8 * 1024 * 1024
MAX_RAW_IMAGE_BYTES = 5_000_000
MAX_ELEMENTS = 160

_ALLOWED_IMG_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

_SECTION_HEADINGS = (
    "教育背景", "教育经历", "专业技能", "核心技能", "技术栈", "技能证书", "职业技能",
    "个人技能", "语言能力", "项目经历", "科研项目", "实习经历", "工作经历", "工作经验",
    "校园经历", "校园实践", "实践经历", "社团经历", "荣誉奖项", "获奖情况",
    "自我评价", "个人总结", "个人优势", "联系方式", "基本信息", "发表论文", "开源项目",
    "EDUCATION", "SKILLS", "PROJECTS", "EXPERIENCE", "SUMMARY", "CONTACT",
)

_SLOT_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("education", ("主修课程", "GPA", "专业前", "学士", "硕士", "博士", "学院", "大学")),
    ("skills", ("熟练掌握", "技术栈", "专业技能", "核心技能", "Python", "Java", "SQL")),
    ("projects", ("项目成果", "项目经历", "核心项目", "代表项目", "负责开发", "架构设计")),
    ("experience", ("实习经历", "工作经历", "内容运营", "用户调研", "负责", "参与")),
    ("summary", ("自我评价", "个人总结", "个人优势", "快速学习", "团队协作")),
)


class TemplateImportError(ValueError):
    """User-facing validation error for resume template imports."""


def _clean_hex(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().lstrip("#")
    if re.fullmatch(r"[0-9A-Fa-f]{6}", s):
        return "#" + s.lower()
    return None


def _is_neutral_color(hex_color: str) -> bool:
    c = hex_color.lstrip("#").lower()
    if len(c) != 6:
        return True
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    if max(r, g, b) < 35 or min(r, g, b) > 225:
        return True
    return (max(r, g, b) - min(r, g, b)) < 22


def _apply_color_transforms(hex_color: str, clr_node) -> str:
    """Apply OOXML lumMod / lumOff / tint / shade modifiers onto a base #rrggbb color."""
    c = hex_color.lstrip("#")
    r, g, b = int(c[0:2], 16) / 255.0, int(c[2:4], 16) / 255.0, int(c[4:6], 16) / 255.0

    # Check tint / shade (RGB linear) and lumMod / lumOff (HLS luminance)
    lum_mod = None
    lum_off = None
    tint = None
    shade = None
    for child in clr_node:
        tag = child.tag.split("}")[-1]
        val_raw = child.attrib.get("val")
        if val_raw is None:
            continue
        try:
            val = float(val_raw) / 100000.0
        except ValueError:
            continue
        if tag == "lumMod":
            lum_mod = val
        elif tag == "lumOff":
            lum_off = val
        elif tag == "tint":
            tint = val
        elif tag == "shade":
            shade = val

    if lum_mod is not None or lum_off is not None:
        h, l, s = colorsys.rgb_to_hls(r, g, b)
        if lum_mod is not None:
            l *= lum_mod
        if lum_off is not None:
            l += lum_off
        l = max(0.0, min(1.0, l))
        r, g, b = colorsys.hls_to_rgb(h, l, s)

    if tint is not None:
        r = r * tint + (1.0 - tint)
        g = g * tint + (1.0 - tint)
        b = b * tint + (1.0 - tint)
    if shade is not None:
        r *= shade
        g *= shade
        b *= shade

    ri = max(0, min(255, int(round(r * 255))))
    gi = max(0, min(255, int(round(g * 255))))
    bi = max(0, min(255, int(round(b * 255))))
    return f"#{ri:02x}{gi:02x}{bi:02x}"


def _looks_like_heading(text: str, font_size: float, bold: bool) -> bool:
    clean = text.strip()
    if not clean or len(clean) > 26 or "\n" in clean:
        return False
    # Key-value lines like "求职意向：市场销售工作" or "工作描述：" are NOT section headings
    if "：" in clean or ":" in clean:
        return False
    compact = re.sub(r"\s+", "", clean)
    upper = compact.upper()
    if any(k in compact or k in upper for k in _SECTION_HEADINGS):
        return True
    if font_size >= 22.0:
        return False
    return bold and font_size >= 14.5 and 4 <= len(compact) <= 14


def _estimate_text_height(text: str, width: float, font_size: float, line_height: float = 1.5) -> int:
    chars_per_line = max(6, int((max(36, width) - 4) / max(font_size * 0.94, 6)))
    total_lines = 0
    for para in (text or "").splitlines() or [""]:
        if not para.strip():
            total_lines += 1
        else:
            eff_len = sum(0.56 if ord(ch) < 128 else 1.0 for ch in para)
            total_lines += max(1, math.ceil(eff_len / chars_per_line))
    return max(20, int(total_lines * font_size * line_height) + 6)


def _image_bytes_to_data_url(raw: bytes, filename: str) -> str | None:
    """Convert embedded photo bytes into a compact, crisp data URL (resizing via Pillow if large)."""
    if not raw or len(raw) > MAX_RAW_IMAGE_BYTES:
        return None
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as img:
            # Resize overly large photos so localStorage stays fast and crisp
            max_edge = 640
            if img.width > max_edge or img.height > max_edge or ext not in _ALLOWED_IMG_MIME:
                img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                out = io.BytesIO()
                has_alpha = img.mode in ("RGBA", "LA") or (
                    img.mode == "P" and "transparency" in img.info
                )
                if has_alpha:
                    img.convert("RGBA").save(out, format="PNG", optimize=True)
                    mime = "image/png"
                else:
                    img.convert("RGB").save(out, format="JPEG", quality=88, optimize=True)
                    mime = "image/jpeg"
                b64 = base64.b64encode(out.getvalue()).decode("ascii")
                return f"data:{mime};base64,{b64}"
    except Exception:
        # Fall back to raw bytes if Pillow cannot decode the format
        pass

    mime = _ALLOWED_IMG_MIME.get(ext)
    if not mime or len(raw) > 1_600_000:
        return None
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


# ---------------------------------------------------------------------------
# PowerPoint (.pptx) High-Fidelity Spatial OOXML Importer
# ---------------------------------------------------------------------------

_NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}

_DEFAULT_THEME = {
    "dk1": "#000000",
    "lt1": "#ffffff",
    "dk2": "#1f2937",
    "lt2": "#f3f4f6",
    "accent1": "#2563eb",
    "accent2": "#0f766e",
    "accent3": "#64748b",
    "accent4": "#d97706",
    "accent5": "#7c3aed",
    "accent6": "#059669",
    "bg1": "#ffffff",
    "tx1": "#000000",
    "bg2": "#f3f4f6",
    "tx2": "#1f2937",
}


def _load_pptx_theme(zf: zipfile.ZipFile) -> dict[str, str]:
    theme = dict(_DEFAULT_THEME)
    theme_paths = [n for n in zf.namelist() if re.fullmatch(r"ppt/theme/theme\d+\.xml", n)]
    if not theme_paths:
        return theme
    try:
        root = ET.fromstring(zf.read(sorted(theme_paths)[0]))
        clr_scheme = root.find(".//a:clrScheme", _NS)
        if clr_scheme is None:
            return theme
        for child in clr_scheme:
            key = child.tag.split("}")[-1]
            srgb = child.find("a:srgbClr", _NS)
            sys_clr = child.find("a:sysClr", _NS)
            val = None
            if srgb is not None:
                val = _clean_hex(srgb.attrib.get("val"))
            elif sys_clr is not None:
                val = _clean_hex(sys_clr.attrib.get("lastClr") or sys_clr.attrib.get("val"))
            if val:
                theme[key] = val
        theme["bg1"] = theme["lt1"]
        theme["tx1"] = theme["dk1"]
        theme["bg2"] = theme["lt2"]
        theme["tx2"] = theme["dk2"]
    except Exception:
        pass
    return theme


def _color_luma(hex_color: str) -> float:
    c = hex_color.lstrip("#")
    if len(c) != 6:
        return 128.0
    return 0.299 * int(c[0:2], 16) + 0.587 * int(c[2:4], 16) + 0.114 * int(c[4:6], 16)


def _format_mixed_runs(paragraphs_runs: list[list[tuple[str, bool]]]) -> tuple[str, bool]:
    """Assemble paragraphs of (text, is_bold) runs; emit **bold** markers only for mixed bold/normal boxes."""
    bold_chars = 0
    total_chars = 0
    for runs in paragraphs_runs:
        for txt, b in runs:
            n = len(txt.strip())
            total_chars += n
            if b:
                bold_chars += n
    if total_chars == 0:
        return "", False
    # All bold (or almost all bold) -> clean plain text with fontWeight: 700
    if bold_chars / total_chars >= 0.85:
        lines = ["".join(t for t, _ in runs).strip() for runs in paragraphs_runs]
        return "\n".join(ln for ln in lines if ln), True
    # No bold at all -> clean plain text with fontWeight: 400
    if bold_chars == 0:
        lines = ["".join(t for t, _ in runs).strip() for runs in paragraphs_runs]
        return "\n".join(ln for ln in lines if ln), False

    # Mixed bold & normal -> merge adjacent same-weight runs and wrap bold spans in **...**
    out_lines: list[str] = []
    for runs in paragraphs_runs:
        merged: list[tuple[str, bool]] = []
        for txt, b in runs:
            if not txt:
                continue
            if merged and merged[-1][1] == b:
                merged[-1] = (merged[-1][0] + txt, b)
            else:
                merged.append((txt, b))
        parts: list[str] = []
        for txt, b in merged:
            if b and txt.strip():
                lead = txt[: len(txt) - len(txt.lstrip())]
                trail = txt[len(txt.rstrip()) :]
                core = txt.strip().replace("**", "")
                parts.append(f"{lead}**{core}**{trail}")
            else:
                parts.append(txt)
        line = "".join(parts).strip()
        if line:
            out_lines.append(line)
    return "\n".join(out_lines), False


def _xml_color_from_container(node, theme: dict[str, str]) -> str | None:
    if node is None:
        return None
    srgb = node.find("a:srgbClr", _NS)
    if srgb is not None:
        base = _clean_hex(srgb.attrib.get("val"))
        return _apply_color_transforms(base, srgb) if base else None
    scheme = node.find("a:schemeClr", _NS)
    if scheme is not None:
        key = scheme.attrib.get("val", "")
        base = theme.get(key)
        return _apply_color_transforms(base, scheme) if base else None
    return None


def _xml_fill_hex(node, theme: dict[str, str]) -> str | None:
    if node is None:
        return None
    if node.find("a:noFill", _NS) is not None:
        return None
    sf = node.find("a:solidFill", _NS)
    if sf is not None:
        return _xml_color_from_container(sf, theme)
    # Gradient fill fallback: use first gradient stop color so gradient banners stay visible
    gf = node.find("a:gradFill", _NS)
    if gf is not None:
        gs = gf.find(".//a:gs", _NS)
        if gs is not None:
            return _xml_color_from_container(gs, theme)
    return None


def _shape_style_ref_hex(shape_el, ref_tag: str, theme: dict[str, str]) -> str | None:
    """Resolve <wps:style>/<p:style> <a:fillRef> or <a:lnRef> color when spPr has no explicit fill."""
    style_node = None
    for ch in shape_el:
        if _w_tag(ch) == "style":
            style_node = ch
            break
    if style_node is None:
        return None
    ref = style_node.find(f"{{{_A_NS}}}{ref_tag}")
    if ref is None:
        return None
    idx = ref.attrib.get("idx", "0")
    if idx == "0":
        return None
    return _xml_color_from_container(ref, theme)


def _parse_pptx_rels(zf: zipfile.ZipFile, xml_path: str) -> dict[str, str]:
    base_dir = posixpath.dirname(xml_path)
    base_name = posixpath.basename(xml_path)
    rels_path = posixpath.join(base_dir, "_rels", f"{base_name}.rels")
    rels: dict[str, str] = {}
    if rels_path not in zf.namelist():
        return rels
    root = ET.fromstring(zf.read(rels_path))
    for rel in root:
        rid = rel.attrib.get("Id")
        target = (rel.attrib.get("Target") or "").replace("\\", "/")
        if not rid or not target or target.startswith(("http://", "https://", "mailto:")):
            continue
        if target.startswith("/"):
            resolved = target.lstrip("/")
        else:
            resolved = posixpath.normpath(posixpath.join(base_dir, target))
        rels[rid] = resolved
    return rels


def _shape_radius(sp_pr, w: int, h: int) -> int:
    if sp_pr is None:
        return 0
    geom = sp_pr.find("a:prstGeom", _NS)
    if geom is None:
        return 0
    prst = geom.attrib.get("prst", "")
    if prst in ("ellipse", "oval"):
        return 999
    if prst == "roundRect":
        return max(4, min(14, int(min(w, h) * 0.12)))
    return 0


def parse_pptx_template(data: bytes, template_name: str = "") -> dict[str, Any]:
    """Parse slide 1 of a .pptx archive with high spatial, color, and photo fidelity."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise TemplateImportError("不是有效的 .pptx 文件（请确保使用新版 PowerPoint .pptx 格式）") from exc

    with zf:
        names = set(zf.namelist())
        slide_candidates = sorted(
            [n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)],
            key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),
        )
        if not slide_candidates:
            raise TemplateImportError("PPT 文件中未找到可用幻灯片")

        theme = _load_pptx_theme(zf)

        slide_cx, slide_cy = 7560000, 10692000  # A4 portrait default
        if "ppt/presentation.xml" in names:
            pres = ET.fromstring(zf.read("ppt/presentation.xml"))
            sld_sz = pres.find("p:sldSz", _NS)
            if sld_sz is not None:
                slide_cx = max(1, int(sld_sz.attrib.get("cx", slide_cx)))
                slide_cy = max(1, int(sld_sz.attrib.get("cy", slide_cy)))

        if slide_cy >= slide_cx:
            sx = A4_W / slide_cx
            sy = A4_H / slide_cy
            off_x, off_y = 0.0, 0.0
        else:
            scale = min((A4_W - 24) / slide_cx, (A4_H - 24) / slide_cy)
            sx = sy = scale
            off_x = (A4_W - slide_cx * scale) / 2.0
            off_y = 24.0

        # Exact EMU-to-canvas-px factor for font points (1 pt = 12700 EMU)
        pt_to_px = 12700.0 * min(sx, sy)

        slide_path = slide_candidates[0]
        rels = _parse_pptx_rels(zf, slide_path)
        slide_root = ET.fromstring(zf.read(slide_path))

        page_bg = "#ffffff"
        bg_pr = slide_root.find(".//p:bg/p:bgPr", _NS)
        bg_col = _xml_fill_hex(bg_pr, theme)
        if bg_col:
            page_bg = bg_col

        elements: list[dict[str, Any]] = []
        accent_votes: list[str] = []
        counter = 0

        def next_id(prefix: str) -> str:
            nonlocal counter
            counter += 1
            return f"ppt_{prefix}_{counter}"

        def map_box(x_emu: float, y_emu: float, cx_emu: float, cy_emu: float) -> tuple[int, int, int, int]:
            x = int(round(off_x + x_emu * sx))
            y = int(round(off_y + y_emu * sy))
            w = max(6, int(round(cx_emu * sx)))
            h = max(3, int(round(cy_emu * sy)))
            return x, y, w, h

        def extract_blip_data_url(parent_node) -> str | None:
            if parent_node is None:
                return None
            blip = parent_node.find(".//a:blip", _NS)
            if blip is None:
                return None
            rid = blip.attrib.get(f"{{{_NS['r']}}}embed")
            media_path = rels.get(rid or "")
            if not media_path or media_path not in names:
                return None
            return _image_bytes_to_data_url(zf.read(media_path), media_path)

        def walk_tree(parent, gx: float = 0.0, gy: float = 0.0, gsx: float = 1.0, gsy: float = 1.0):
            if len(elements) >= MAX_ELEMENTS:
                return
            for child in parent:
                tag = child.tag.split("}")[-1]
                if tag == "AlternateContent":
                    # Prefer mc:Choice if present, else mc:Fallback
                    chosen = None
                    for sub in child:
                        st = sub.tag.split("}")[-1]
                        if st == "Choice":
                            chosen = sub
                            break
                        if st == "Fallback" and chosen is None:
                            chosen = sub
                    if chosen is not None:
                        walk_tree(chosen, gx, gy, gsx, gsy)
                    continue

                if tag == "grpSp":
                    xfrm = child.find("p:grpSpPr/a:xfrm", _NS)
                    nx, ny, nsx, nsy = gx, gy, gsx, gsy
                    if xfrm is not None:
                        off = xfrm.find("a:off", _NS)
                        ext = xfrm.find("a:ext", _NS)
                        ch_off = xfrm.find("a:chOff", _NS)
                        ch_ext = xfrm.find("a:chExt", _NS)
                        ox = float(off.attrib.get("x", 0)) if off is not None else 0.0
                        oy = float(off.attrib.get("y", 0)) if off is not None else 0.0
                        ex = float(ext.attrib.get("cx", 1)) if ext is not None else 1.0
                        ey = float(ext.attrib.get("cy", 1)) if ext is not None else 1.0
                        cox = float(ch_off.attrib.get("x", 0)) if ch_off is not None else 0.0
                        coy = float(ch_off.attrib.get("y", 0)) if ch_off is not None else 0.0
                        cex = float(ch_ext.attrib.get("cx", ex)) if ch_ext is not None else ex
                        cey = float(ch_ext.attrib.get("cy", ey)) if ch_ext is not None else ey
                        local_sx = ex / max(1.0, cex)
                        local_sy = ey / max(1.0, cey)
                        nx = gx + (ox - cox * local_sx) * gsx
                        ny = gy + (oy - coy * local_sy) * gsy
                        nsx = gsx * local_sx
                        nsy = gsy * local_sy
                    walk_tree(child, nx, ny, nsx, nsy)
                elif tag == "sp":
                    sp_pr = child.find("p:spPr", _NS)
                    xfrm = sp_pr.find("a:xfrm", _NS) if sp_pr is not None else None
                    if xfrm is None:
                        continue
                    off = xfrm.find("a:off", _NS)
                    ext = xfrm.find("a:ext", _NS)
                    if off is None or ext is None:
                        continue
                    x_emu = gx + float(off.attrib.get("x", 0)) * gsx
                    y_emu = gy + float(off.attrib.get("y", 0)) * gsy
                    cx_emu = float(ext.attrib.get("cx", 0)) * gsx
                    cy_emu = float(ext.attrib.get("cy", 0)) * gsy
                    x, y, w, h = map_box(x_emu, y_emu, cx_emu, cy_emu)

                    nv_pr = child.find("p:nvSpPr/p:cNvPr", _NS)
                    shape_name = (nv_pr.attrib.get("name") if nv_pr is not None else "") or ""

                    # 1) Check picture-filled shape (<a:blipFill>) — very common for ID photos in PPT templates!
                    blip_fill = sp_pr.find("a:blipFill", _NS) if sp_pr is not None else None
                    if blip_fill is not None:
                        img_url = extract_blip_data_url(blip_fill)
                        if img_url and not (w > A4_W * 0.85 and h > A4_H * 0.85):
                            ln = sp_pr.find("a:ln", _NS)
                            elements.append(
                                {
                                    "id": next_id("ava"),
                                    "kind": "avatar",
                                    "name": shape_name[:20] or "证件照",
                                    "x": x,
                                    "y": y,
                                    "w": max(32, w),
                                    "h": max(32, h),
                                    "radius": _shape_radius(sp_pr, w, h),
                                    "stroke": _xml_fill_hex(ln, theme),
                                    "strokeWidth": 1 if _xml_fill_hex(ln, theme) else 0,
                                    "src": img_url,
                                }
                            )
                            continue

                    fill = _xml_fill_hex(sp_pr, theme)
                    if fill is None and (sp_pr is None or sp_pr.find("a:noFill", _NS) is None):
                        fill = _shape_style_ref_hex(child, "fillRef", theme)
                    ln = sp_pr.find("a:ln", _NS) if sp_pr is not None else None
                    stroke = _xml_fill_hex(ln, theme)
                    if stroke is None and (ln is None or ln.find("a:noFill", _NS) is None):
                        stroke = _shape_style_ref_hex(child, "lnRef", theme)
                    if fill and not _is_neutral_color(fill):
                        accent_votes.append(fill)

                    tx_body = child.find("p:txBody", _NS)
                    para_runs_list: list[list[tuple[str, bool]]] = []
                    run_sizes_pt: list[float] = []
                    run_colors: list[str] = []
                    align = "left"

                    body_pr = tx_body.find("a:bodyPr", _NS) if tx_body is not None else None
                    t_ins_emu = float(body_pr.attrib.get("tIns", 45720)) if body_pr is not None else 45720.0
                    l_ins_emu = float(body_pr.attrib.get("lIns", 91440)) if body_pr is not None else 91440.0
                    v_anchor = (body_pr.attrib.get("anchor") if body_pr is not None else None) or "t"

                    if tx_body is not None:
                        for p in tx_body.findall("a:p", _NS):
                            ppr = p.find("a:pPr", _NS)
                            def_rpr = ppr.find("a:defRPr", _NS) if ppr is not None else None
                            if ppr is not None and ppr.attrib.get("algn"):
                                algn = ppr.attrib["algn"]
                                if algn == "ctr":
                                    align = "center"
                                elif algn == "r":
                                    align = "right"
                            p_runs: list[tuple[str, bool]] = []
                            for r in p.findall("a:r", _NS):
                                t_node = r.find("a:t", _NS)
                                txt_piece = t_node.text if (t_node is not None and t_node.text) else ""
                                rpr = r.find("a:rPr", _NS)
                                active_rpr = rpr if rpr is not None else def_rpr
                                r_bold = False
                                if active_rpr is not None:
                                    r_bold = active_rpr.attrib.get("b") == "1"
                                    if active_rpr.attrib.get("sz"):
                                        run_sizes_pt.append(int(active_rpr.attrib["sz"]) / 100.0)
                                    rc = _xml_fill_hex(active_rpr, theme)
                                    if rc:
                                        run_colors.append(rc)
                                if txt_piece:
                                    p_runs.append((txt_piece, r_bold))
                            if any(t.strip() for t, _ in p_runs):
                                para_runs_list.append(p_runs)

                    full_text, is_bold = _format_mixed_runs(para_runs_list)
                    if full_text:
                        pt = run_sizes_pt[0] if run_sizes_pt else 10.5
                        fsize = round(max(9.5, min(42.0, pt * pt_to_px)), 1)
                        if run_colors:
                            tcolor = run_colors[0]
                        elif fill:
                            # Auto-contrast text if fill is dark
                            fc = fill.lstrip("#")
                            lum = 0.299 * int(fc[0:2], 16) + 0.587 * int(fc[2:4], 16) + 0.114 * int(fc[4:6], 16)
                            tcolor = "#ffffff" if lum < 140 else "#1e293b"
                        else:
                            tcolor = "#1e293b"
                        if tcolor and not _is_neutral_color(tcolor):
                            accent_votes.append(tcolor)

                        # Keep slight horizontal inset / safety margin so macOS PingFang doesn't wrap 1-line PPT titles
                        pad_l = int(round(l_ins_emu * sx)) if not fill else 0
                        pad_t = int(round(t_ins_emu * sy)) if not fill else 0
                        single_line = "\n" not in full_text and len(full_text) <= 28
                        box_x = x + pad_l
                        box_y = y + pad_t
                        box_w = max(44, w - (pad_l if not fill else 0) + (8 if single_line and not fill else 2))
                        if v_anchor == "ctr" and not fill and h > fsize * 1.6 and single_line:
                            box_y = y + max(0, int(round((h - fsize * 1.2) / 2)))
                        est_h = _estimate_text_height(full_text, box_w, fsize, 1.48)
                        box_h = max(h, est_h) if not fill else max(h, int(round(fsize * 1.7)))

                        # Only mark as heading if borderless/filled section title; preserve exact PPT fill (no fake bar!)
                        is_section_hd = _looks_like_heading(full_text, fsize, is_bold) and box_h <= 46
                        if is_section_hd and not fill and stroke:
                            elements.append(
                                {
                                    "id": next_id("hd"),
                                    "kind": "heading",
                                    "name": full_text[:18],
                                    "x": x,
                                    "y": y,
                                    "w": max(80, w),
                                    "h": max(24, min(42, h)),
                                    "text": full_text,
                                    "headingStyle": "underline",
                                    "fontSize": fsize,
                                    "fontWeight": 700,
                                    "color": tcolor,
                                    "accentColor": stroke,
                                }
                            )
                        else:
                            elements.append(
                                {
                                    "id": next_id("txt"),
                                    "kind": "text",
                                    "name": (full_text[:16] if is_section_hd else (shape_name or full_text[:16]))[:24],
                                    "x": x if fill else box_x,
                                    "y": y if fill else box_y,
                                    "w": w if fill else box_w,
                                    "h": box_h,
                                    "text": full_text,
                                    "fontSize": fsize,
                                    "fontWeight": 700 if is_bold else 400,
                                    "color": tcolor,
                                    "align": align,
                                    "lineHeight": 1.48,
                                    "fill": fill or "transparent",
                                    "radius": _shape_radius(sp_pr, w, h) if fill else 0,
                                }
                            )
                    elif h <= 8 and w >= 36:
                        elements.append(
                            {
                                "id": next_id("div"),
                                "kind": "divider",
                                "name": shape_name[:20] or "分割线",
                                "x": x,
                                "y": y,
                                "w": w,
                                "h": max(4, h),
                                "color": stroke or fill or "#cbd5e1",
                                "strokeWidth": 1.5,
                            }
                        )
                    elif fill or stroke:
                        elements.append(
                            {
                                "id": next_id("rect"),
                                "kind": "rect",
                                "name": shape_name[:20] or "装饰色块",
                                "x": x,
                                "y": y,
                                "w": w,
                                "h": h,
                                "fill": fill or "transparent",
                                "stroke": stroke,
                                "strokeWidth": 1 if stroke else 0,
                                "radius": _shape_radius(sp_pr, w, h),
                                "locked": w * h > (A4_W * A4_H * 0.22),
                            }
                        )
                elif tag == "pic":
                    sp_pr = child.find("p:spPr", _NS)
                    xfrm = sp_pr.find("a:xfrm", _NS) if sp_pr is not None else None
                    if xfrm is None:
                        continue
                    off = xfrm.find("a:off", _NS)
                    ext = xfrm.find("a:ext", _NS)
                    if off is None or ext is None:
                        continue
                    data_url = extract_blip_data_url(child)
                    if not data_url:
                        continue
                    x, y, w, h = map_box(
                        gx + float(off.attrib.get("x", 0)) * gsx,
                        gy + float(off.attrib.get("y", 0)) * gsy,
                        float(ext.attrib.get("cx", 0)) * gsx,
                        float(ext.attrib.get("cy", 0)) * gsy,
                    )
                    if w > A4_W * 0.85 and h > A4_H * 0.85:
                        continue
                    nv_pic = child.find("p:nvPicPr/p:cNvPr", _NS)
                    pic_name = (nv_pic.attrib.get("name") if nv_pic is not None else "") or "证件照"
                    elements.append(
                        {
                            "id": next_id("ava"),
                            "kind": "avatar",
                            "name": pic_name[:20] or "证件照",
                            "x": x,
                            "y": y,
                            "w": max(28, w),
                            "h": max(28, h),
                            "radius": _shape_radius(sp_pr, w, h),
                            "src": data_url,
                        }
                    )
                elif tag == "graphicFrame":
                    xfrm = child.find("p:xfrm", _NS)
                    tbl = child.find(".//a:tbl", _NS)
                    if xfrm is None or tbl is None:
                        continue
                    off = xfrm.find("a:off", _NS)
                    ext = xfrm.find("a:ext", _NS)
                    if off is None or ext is None:
                        continue
                    x, y, w, h = map_box(
                        gx + float(off.attrib.get("x", 0)) * gsx,
                        gy + float(off.attrib.get("y", 0)) * gsy,
                        float(ext.attrib.get("cx", 0)) * gsx,
                        float(ext.attrib.get("cy", 0)) * gsy,
                    )
                    rows_txt: list[str] = []
                    for tr in tbl.findall("a:tr", _NS):
                        cells = []
                        for tc in tr.findall("a:tc", _NS):
                            ct = "".join(t.text or "" for t in tc.findall(".//a:t", _NS)).strip()
                            if ct:
                                cells.append(ct)
                        if cells:
                            rows_txt.append("  ｜  ".join(cells))
                    body = "\n".join(rows_txt).strip()
                    if body:
                        elements.append(
                            {
                                "id": next_id("tbl"),
                                "kind": "text",
                                "name": "PPT 表格内容",
                                "x": x,
                                "y": y,
                                "w": max(120, w),
                                "h": max(h, _estimate_text_height(body, max(120, w), 11.8)),
                                "text": body,
                                "fontSize": 11.8,
                                "color": "#1e293b",
                                "lineHeight": 1.5,
                            }
                        )

        sp_tree = slide_root.find(".//p:cSld/p:spTree", _NS)
        if sp_tree is not None:
            walk_tree(sp_tree)

    if not elements:
        raise TemplateImportError("未在 PPT 第一页解析出文本或图形元素，请确认内容不是纯截图图片")

    # Assign unique semantic slots conservatively (ONLY to large body blocks or top name, AT MOST ONCE each!)
    used_slots: set[str] = set()
    top_texts = [
        e for e in elements
        if e["kind"] == "text" and e["y"] < 200 and 2 <= len(e.get("text", "").strip()) <= 8 and "\n" not in e.get("text", "")
    ]
    if top_texts:
        best_name = max(top_texts, key=lambda e: e.get("fontSize", 12))
        if best_name.get("fontSize", 12) >= 18:
            best_name["slot"] = "name"
            used_slots.add("name")

    # Only assign body slots to genuinely wide multi-character blocks (never tiny 80px labels like "本科" or "市场部实习生"!)
    for slot_name, kws in _SLOT_KEYWORDS:
        if slot_name in used_slots:
            continue
        cands = [
            e for e in elements
            if e["kind"] == "text"
            and not e.get("slot")
            and e["w"] >= 320
            and len(e.get("text", "")) >= 30
            and any(k in e.get("text", "") for k in kws)
        ]
        if cands:
            best = max(cands, key=lambda e: len(e.get("text", "")))
            best["slot"] = slot_name
            used_slots.add(slot_name)

    # If the slide had NO detected avatar/photo anywhere, add a discreet editable portrait placeholder in top-right if clear
    has_avatar = any(e["kind"] == "avatar" for e in elements)
    if not has_avatar:
        top_right_busy = any(
            e["x"] + e["w"] > 640 and e["y"] < 170 and not e.get("locked")
            for e in elements
        )
        if not top_right_busy:
            elements.append(
                {
                    "id": next_id("ava"),
                    "kind": "avatar",
                    "name": "证件照",
                    "x": 656,
                    "y": 28,
                    "w": 96,
                    "h": 120,
                    "radius": 6,
                    "fill": "#e2e8f0",
                    "stroke": "#cbd5e1",
                    "strokeWidth": 1,
                }
            )

    theme_color = accent_votes[0] if accent_votes else "#334155"
    clean_name = (template_name or "导入的 PPT 模板").strip().removesuffix(".pptx").removesuffix(".PPTX")[:36]
    return {
        "name": clean_name or "导入的 PPT 模板",
        "tag": "PPT 导入",
        "description": f"由 PowerPoint (.pptx) 高保真转换，共 {len(elements)} 个可编辑画布元素",
        "pageBg": page_bg,
        "themeColor": theme_color,
        "elements": elements[:MAX_ELEMENTS],
    }


# ---------------------------------------------------------------------------
# Word (.docx) Layout-Aware Importer
# ---------------------------------------------------------------------------

def _docx_cell_fill(cell) -> str | None:
    tc_pr = cell._tc.tcPr
    if tc_pr is None:
        return None
    for child in tc_pr:
        if child.tag.endswith("}shd"):
            fill = child.attrib.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}fill") or child.attrib.get("fill")
            c = _clean_hex(fill)
            if c and c != "#ffffff":
                return c
    return None


def _docx_para_style(para) -> tuple[float, bool, str | None, str]:
    size = 12.2
    bold = False
    color: str | None = None
    align = "left"
    if para.alignment is not None:
        a_name = str(para.alignment)
        if "CENTER" in a_name:
            align = "center"
        elif "RIGHT" in a_name:
            align = "right"
    if para.style and para.style.name and "Heading" in para.style.name:
        bold = True
        size = 16.0
    for run in para.runs:
        if not run.text.strip():
            continue
        if run.bold:
            bold = True
        if run.font.size is not None:
            size = max(10.0, min(30.0, round(run.font.size.pt * 1.25, 1)))
        if run.font.color is not None and run.font.color.rgb is not None:
            c = _clean_hex(str(run.font.color.rgb))
            if c:
                color = c
        break
    return size, bold, color, align


def _infer_docx_slot(text: str, heading_context: str = "") -> str | None:
    combined = f"{heading_context} {text}"
    if any(k in combined for k in ("教育背景", "教育经历", "主修课程", "本科", "硕士", "博士", "GPA")):
        return "education"
    if any(k in combined for k in ("专业技能", "核心技能", "技术栈")):
        return "skills"
    if any(k in combined for k in ("项目经历", "科研项目", "核心项目", "代表项目")):
        return "projects"
    if any(k in combined for k in ("实习经历", "工作经历")):
        return "experience"
    if any(k in combined for k in ("联系方式", "电话", "邮箱")):
        return "contact"
    if any(k in combined for k in ("自我评价", "个人总结", "个人优势")):
        return "summary"
    return None


_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _w_tag(node) -> str:
    return node.tag.split("}")[-1] if isinstance(node.tag, str) else ""


def _w_attr(node, name: str) -> str | None:
    return node.attrib.get(f"{{{_W_NS}}}{name}") or node.attrib.get(name)


def _docx_direct_p_text_and_style(p_el) -> tuple[str, float, bool, str | None, str]:
    """Extract direct text & run formatting from a <w:p> element WITHOUT descending into nested textboxes."""
    pieces: list[str] = []
    size = 12.2
    bold = False
    color: str | None = None
    align = "left"
    got_style = False

    ppr = p_el.find(f"{{{_W_NS}}}pPr")
    if ppr is not None:
        jc = ppr.find(f"{{{_W_NS}}}jc")
        if jc is not None:
            v = (_w_attr(jc, "val") or "").lower()
            if v in ("center", "right", "left"):
                align = v
        pstyle = ppr.find(f"{{{_W_NS}}}pStyle")
        if pstyle is not None and "Heading" in (_w_attr(pstyle, "val") or ""):
            bold = True
            size = 16.0

    def walk_runs(node):
        nonlocal size, bold, color, got_style
        for ch in node:
            t = _w_tag(ch)
            if t in ("drawing", "pict", "txbxContent"):
                # Never double-count text inside floating textboxes here
                continue
            if t == "AlternateContent":
                chosen = None
                for sub in ch:
                    st = _w_tag(sub)
                    if st == "Choice":
                        chosen = sub
                        break
                    if st == "Fallback" and chosen is None:
                        chosen = sub
                if chosen is not None:
                    walk_runs(chosen)
                continue
            if t == "r":
                r_texts: list[str] = []
                for rch in ch:
                    rt = _w_tag(rch)
                    if rt in ("drawing", "pict", "txbxContent"):
                        continue
                    if rt == "t" and rch.text:
                        r_texts.append(rch.text)
                    elif rt == "tab":
                        r_texts.append("  ")
                    elif rt in ("br", "cr"):
                        r_texts.append("\n")
                chunk = "".join(r_texts)
                if chunk:
                    pieces.append(chunk)
                    if not got_style and chunk.strip():
                        rpr = ch.find(f"{{{_W_NS}}}rPr")
                        if rpr is not None:
                            b_node = rpr.find(f"{{{_W_NS}}}b")
                            if b_node is not None and (_w_attr(b_node, "val") or "1") not in ("0", "false"):
                                bold = True
                            sz_node = rpr.find(f"{{{_W_NS}}}sz")
                            if sz_node is not None:
                                try:
                                    pt = float(_w_attr(sz_node, "val") or "0") / 2.0
                                    if pt > 0:
                                        size = max(10.0, min(32.0, round(pt * 1.25, 1)))
                                except ValueError:
                                    pass
                            c_node = rpr.find(f"{{{_W_NS}}}color")
                            if c_node is not None:
                                c = _clean_hex(_w_attr(c_node, "val"))
                                if c:
                                    color = c
                        got_style = True
            elif t in ("hyperlink", "smartTag", "ins", "sdt", "sdtContent"):
                walk_runs(ch)

    walk_runs(p_el)
    return "".join(pieces).strip(), size, bold, color, align


def _extract_nested_textboxes(node) -> list[tuple[Any, str | None]]:
    """Find all <w:txbxContent> nodes inside a subtree, deduplicating <mc:AlternateContent>."""
    found: list[tuple[Any, str | None]] = []

    def walk(el, cur_fill: str | None = None):
        for ch in el:
            t = _w_tag(ch)
            if t == "AlternateContent":
                chosen = None
                for sub in ch:
                    st = _w_tag(sub)
                    if st == "Choice":
                        chosen = sub
                        break
                    if st == "Fallback" and chosen is None:
                        chosen = sub
                if chosen is not None:
                    walk(chosen, cur_fill)
                continue
            next_fill = cur_fill
            if t in ("wsp", "sp"):
                for sub in ch:
                    if _w_tag(sub) == "spPr":
                        sf = sub.find(f"{{{_A_NS}}}solidFill")
                        if sf is not None:
                            srgb = sf.find(f"{{{_A_NS}}}srgbClr")
                            if srgb is not None:
                                c = _clean_hex(srgb.attrib.get("val"))
                                if c:
                                    next_fill = c
            elif t == "shape":
                fc = _clean_hex(ch.attrib.get("fillcolor"))
                if fc:
                    next_fill = fc
            if t == "txbxContent":
                found.append((ch, next_fill))
                continue
            walk(ch, next_fill)

    walk(node)
    return found


def _select_best_docx_portrait(doc) -> str | None:
    """Select the most portrait-like embedded image (skipping tiny 16px icons and wide bars)."""
    best_score = -1.0
    best_url: str | None = None
    for rel in doc.part.rels.values():
        if "image" not in (rel.reltype or ""):
            continue
        try:
            blob = rel.target_part.blob
            part_name = str(rel.target_part.partname)
            if not blob or len(blob) > MAX_RAW_IMAGE_BYTES:
                continue
            w, h = 0, 0
            try:
                from PIL import Image

                with Image.open(io.BytesIO(blob)) as im:
                    w, h = im.width, im.height
            except Exception:
                pass
            # Skip tiny icons (e.g. phone/email/calendar 24x24) and ultra-wide decorative bars
            if w and h:
                if min(w, h) < 55:
                    continue
                aspect = w / max(1, h)
                if aspect > 1.85 or aspect < 0.45:
                    continue
                portrait_bonus = 2.0 if 0.62 <= aspect <= 0.92 else 1.0
                score = portrait_bonus * min(w * h, 400_000)
            else:
                score = float(len(blob))
            if score > best_score:
                url = _image_bytes_to_data_url(blob, part_name)
                if url:
                    best_score = score
                    best_url = url
        except Exception:
            continue
    return best_url


def _extract_docx_logical_blocks(body_el) -> list[dict[str, Any]]:
    """Extract ordered logical blocks (paragraphs, tables, floating textboxes, SDT controls) from Word XML."""
    blocks: list[dict[str, Any]] = []
    seen_texts: set[str] = set()

    def parse_container(container, box_fill: str | None = None):
        for ch in container:
            t = _w_tag(ch)
            if t == "sdt":
                sdt_content = ch.find(f"{{{_W_NS}}}sdtContent")
                if sdt_content is not None:
                    parse_container(sdt_content, box_fill)
            elif t == "p":
                # 1) Direct paragraph text
                txt, fsize, bold, pcol, align = _docx_direct_p_text_and_style(ch)
                if txt:
                    blocks.append(
                        {
                            "kind": "p",
                            "text": txt,
                            "fontSize": fsize,
                            "bold": bold,
                            "color": pcol,
                            "align": align,
                            "fill": box_fill,
                        }
                    )
                # 2) Any floating/inline textboxes anchored in this paragraph
                for txbx, fill in _extract_nested_textboxes(ch):
                    parse_container(txbx, fill or box_fill)
            elif t == "tbl":
                rows_data: list[list[str]] = []
                row_fills: list[str | None] = []
                nested_boxes: list[tuple[Any, str | None]] = []
                nested_tables: list[tuple[Any, str | None]] = []
                for tr in ch.findall(f"{{{_W_NS}}}tr"):
                    row_cells: list[str] = []
                    rfill: str | None = None
                    for tc in tr.findall(f"{{{_W_NS}}}tc"):
                        tc_pr = tc.find(f"{{{_W_NS}}}tcPr")
                        if tc_pr is not None and not rfill:
                            shd = tc_pr.find(f"{{{_W_NS}}}shd")
                            if shd is not None:
                                fc = _clean_hex(_w_attr(shd, "fill"))
                                if fc and fc != "#ffffff":
                                    rfill = fc
                        cell_lines: list[str] = []
                        for p in tc.findall(f"{{{_W_NS}}}p"):
                            ptxt, _, _, _, _ = _docx_direct_p_text_and_style(p)
                            if ptxt:
                                cell_lines.append(ptxt)
                            nested_boxes.extend(_extract_nested_textboxes(p))
                        for ntbl in tc.findall(f"{{{_W_NS}}}tbl"):
                            nested_tables.append((ntbl, rfill or box_fill))
                        # Also handle SDTs inside table cells
                        for sdt in tc.findall(f"{{{_W_NS}}}sdt"):
                            sc = sdt.find(f"{{{_W_NS}}}sdtContent")
                            if sc is not None:
                                for p in sc.findall(f"{{{_W_NS}}}p"):
                                    ptxt, _, _, _, _ = _docx_direct_p_text_and_style(p)
                                    if ptxt:
                                        cell_lines.append(ptxt)
                                    nested_boxes.extend(_extract_nested_textboxes(p))
                        ct = "\n".join(cell_lines).strip()
                        if ct:
                            row_cells.append(ct)
                    if row_cells:
                        rows_data.append(row_cells)
                        row_fills.append(rfill)
                if rows_data:
                    sig = "\n".join("|".join(r) for r in rows_data)
                    if sig not in seen_texts:
                        seen_texts.add(sig)
                        blocks.append({"kind": "tbl", "rows": rows_data, "row_fills": row_fills, "fill": box_fill})
                for ntbl, fill in nested_tables:
                    parse_container(ntbl, fill)
                for txbx, fill in nested_boxes:
                    parse_container(txbx, fill or box_fill)

    parse_container(body_el)
    return blocks


def _docx_p_has_bullet(p_el) -> bool:
    ppr = p_el.find(f"{{{_W_NS}}}pPr")
    return ppr is not None and ppr.find(f"{{{_W_NS}}}numPr") is not None


def _load_docx_theme(zf: zipfile.ZipFile) -> dict[str, str]:
    theme = dict(_DEFAULT_THEME)
    theme_paths = [n for n in zf.namelist() if re.fullmatch(r"word/theme/theme\d+\.xml", n)]
    if not theme_paths:
        return theme
    try:
        root = ET.fromstring(zf.read(sorted(theme_paths)[0]))
        clr_scheme = root.find(".//a:clrScheme", _NS)
        if clr_scheme is None:
            return theme
        for child in clr_scheme:
            key = child.tag.split("}")[-1]
            srgb = child.find("a:srgbClr", _NS)
            sys_clr = child.find("a:sysClr", _NS)
            val = None
            if srgb is not None:
                val = _clean_hex(srgb.attrib.get("val"))
            elif sys_clr is not None:
                val = _clean_hex(sys_clr.attrib.get("lastClr") or sys_clr.attrib.get("val"))
            if val:
                theme[key] = val
        theme["bg1"] = theme["lt1"]
        theme["tx1"] = theme["dk1"]
        theme["bg2"] = theme["lt2"]
        theme["tx2"] = theme["dk2"]
    except Exception:
        pass
    return theme


def _docx_p_runs_and_style(p_el) -> tuple[list[tuple[str, bool]], float, str | None, str]:
    """Extract per-run (text, is_bold) tuples & primary style from <w:p> without descending into textboxes."""
    runs_out: list[tuple[str, bool]] = []
    size = 12.2
    default_bold = False
    color: str | None = None
    align = "left"
    got_style = False

    ppr = p_el.find(f"{{{_W_NS}}}pPr")
    if ppr is not None:
        jc = ppr.find(f"{{{_W_NS}}}jc")
        if jc is not None:
            v = (_w_attr(jc, "val") or "").lower()
            if v in ("center", "right", "left"):
                align = v
        pstyle = ppr.find(f"{{{_W_NS}}}pStyle")
        if pstyle is not None and "Heading" in (_w_attr(pstyle, "val") or ""):
            default_bold = True
            size = 16.0

    def walk_runs(node):
        nonlocal size, color, got_style
        for ch in node:
            t = _w_tag(ch)
            if t in ("drawing", "pict", "txbxContent"):
                continue
            if t == "AlternateContent":
                chosen = None
                for sub in ch:
                    st = _w_tag(sub)
                    if st == "Choice":
                        chosen = sub
                        break
                    if st == "Fallback" and chosen is None:
                        chosen = sub
                if chosen is not None:
                    walk_runs(chosen)
                continue
            if t == "r":
                r_texts: list[str] = []
                for rch in ch:
                    rt = _w_tag(rch)
                    if rt in ("drawing", "pict", "txbxContent"):
                        continue
                    if rt == "t" and rch.text:
                        r_texts.append(rch.text)
                    elif rt == "tab":
                        r_texts.append("  ")
                    elif rt in ("br", "cr"):
                        r_texts.append("\n")
                chunk = "".join(r_texts)
                if chunk:
                    r_bold = default_bold
                    rpr = ch.find(f"{{{_W_NS}}}rPr")
                    if rpr is not None:
                        b_node = rpr.find(f"{{{_W_NS}}}b")
                        if b_node is not None:
                            r_bold = (_w_attr(b_node, "val") or "1") not in ("0", "false")
                        if not got_style and chunk.strip():
                            sz_node = rpr.find(f"{{{_W_NS}}}sz")
                            if sz_node is not None:
                                try:
                                    pt = float(_w_attr(sz_node, "val") or "0") / 2.0
                                    if pt > 0:
                                        size = max(10.0, min(32.0, round(pt * 1.25, 1)))
                                except ValueError:
                                    pass
                            c_node = rpr.find(f"{{{_W_NS}}}color")
                            if c_node is not None:
                                c = _clean_hex(_w_attr(c_node, "val"))
                                if c:
                                    color = c
                            got_style = True
                    elif not got_style and chunk.strip():
                        got_style = True
                    runs_out.append((chunk, r_bold))
            elif t in ("hyperlink", "smartTag", "ins", "sdt", "sdtContent"):
                walk_runs(ch)

    walk_runs(p_el)
    return runs_out, size, color, align


def _docx_txbx_content_extract(txbx_el) -> tuple[str, float, bool, str | None, str]:
    """Extract rich text (preserving mixed bold via **...**) + primary typography from <w:txbxContent>."""
    para_runs_list: list[list[tuple[str, bool]]] = []
    sizes: list[float] = []
    colors: list[str] = []
    align = "left"

    def walk(container):
        nonlocal align
        for ch in container:
            t = _w_tag(ch)
            if t == "sdt":
                sc = ch.find(f"{{{_W_NS}}}sdtContent")
                if sc is not None:
                    walk(sc)
            elif t == "p":
                p_runs, fsize, pcol, pal = _docx_p_runs_and_style(ch)
                plain = "".join(s for s, _ in p_runs).strip()
                if plain:
                    if _docx_p_has_bullet(ch) and not plain.startswith(("•", "·", "-", "▪")):
                        p_runs = [("• ", False), *p_runs]
                    para_runs_list.append(p_runs)
                    sizes.append(fsize)
                    if pcol:
                        colors.append(pcol)
                    if pal != "left" and align == "left":
                        align = pal
            elif t == "tbl":
                for tr in ch.findall(f"{{{_W_NS}}}tr"):
                    row_runs: list[tuple[str, bool]] = []
                    for tc in tr.findall(f"{{{_W_NS}}}tc"):
                        cell_runs: list[tuple[str, bool]] = []
                        for p in tc.findall(f"{{{_W_NS}}}p"):
                            p_runs, fsize, pcol, _ = _docx_p_runs_and_style(p)
                            if any(s.strip() for s, _ in p_runs):
                                if cell_runs:
                                    cell_runs.append((" ", False))
                                cell_runs.extend(p_runs)
                                sizes.append(fsize)
                                if pcol:
                                    colors.append(pcol)
                        if cell_runs:
                            if row_runs:
                                row_runs.append(("    ", False))
                            row_runs.extend(cell_runs)
                    if row_runs:
                        para_runs_list.append(row_runs)

    walk(txbx_el)
    full_text, is_bold = _format_mixed_runs(para_runs_list)
    primary_size = sizes[0] if sizes else 12.0
    primary_color = colors[0] if colors else None
    return full_text, primary_size, is_bold, primary_color, align


def _parse_docx_spatial(data: bytes, template_name: str = "") -> dict[str, Any] | None:
    """High-fidelity spatial parser for Word resumes built with floating <wp:anchor> textboxes & shapes.

    Returns a complete ResumeTemplate dict if the document is spatially laid out via floating
    anchors; otherwise returns None so the standard flow/dual-table Word parser handles it.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return None

    with zf:
        names = set(zf.namelist())
        if "word/document.xml" not in names:
            return None

        theme = _load_docx_theme(zf)
        doc_root = ET.fromstring(zf.read("word/document.xml"))
        rels = _parse_pptx_rels(zf, "word/document.xml")

        # Page dimensions & margins in EMU (1 twip = 635 EMU; default A4 11906 x 16838 twips)
        page_w_emu = 11906 * 635
        page_h_emu = 16838 * 635
        mar_l_emu = 1440 * 635
        mar_r_emu = 1440 * 635
        mar_t_emu = 1440 * 635
        mar_b_emu = 1440 * 635

        sect_pr = doc_root.find(f".//{{{_W_NS}}}sectPr")
        if sect_pr is not None:
            pg_sz = sect_pr.find(f"{{{_W_NS}}}pgSz")
            if pg_sz is not None:
                try:
                    w_tw = int(_w_attr(pg_sz, "w") or "11906")
                    h_tw = int(_w_attr(pg_sz, "h") or "16838")
                    if w_tw > 1000 and h_tw > 1000:
                        page_w_emu = w_tw * 635
                        page_h_emu = h_tw * 635
                except ValueError:
                    pass
            pg_mar = sect_pr.find(f"{{{_W_NS}}}pgMar")
            if pg_mar is not None:
                try:
                    mar_l_emu = int(_w_attr(pg_mar, "left") or "1440") * 635
                    mar_r_emu = int(_w_attr(pg_mar, "right") or "1440") * 635
                    mar_t_emu = int(_w_attr(pg_mar, "top") or "1440") * 635
                    mar_b_emu = int(_w_attr(pg_mar, "bottom") or "1440") * 635
                except ValueError:
                    pass

        sx = A4_W / max(1, page_w_emu)
        sy = A4_H / max(1, page_h_emu)
        pt_to_px = 12700.0 * min(sx, sy)

        # Measure how much direct (non-textbox) body text exists vs floating textbox text
        body_el = doc_root.find(f"{{{_W_NS}}}body")
        if body_el is None:
            return None

        direct_body_chars = 0
        raw_items: list[tuple[int, int, int, dict[str, Any]]] = []  # (behind_order, rel_height, seq, el)
        accent_votes: list[str] = []
        counter = 0
        seq_counter = 0

        def next_id(prefix: str) -> str:
            nonlocal counter
            counter += 1
            return f"wsp_{prefix}_{counter}"

        def push_item(behind: int, rel_h: int, el: dict[str, Any]):
            nonlocal seq_counter
            seq_counter += 1
            raw_items.append((behind, rel_h, seq_counter, el))

        def map_box(xe: float, ye: float, cxe: float, cye: float) -> tuple[int, int, int, int]:
            x = int(round(xe * sx))
            y = int(round(ye * sy))
            w = max(6, int(round(cxe * sx)))
            h = max(3, int(round(cye * sy)))
            return x, y, w, h

        def resolve_blip_url(node, active_rels: dict[str, str]) -> tuple[str | None, int, int]:
            blip = node.find(f".//{{{_A_NS}}}blip")
            if blip is None:
                return None, 0, 0
            rid = blip.attrib.get(f"{{{_NS['r']}}}embed")
            media_path = active_rels.get(rid or "")
            if not media_path or media_path not in names:
                return None, 0, 0
            raw = zf.read(media_path)
            iw, ih = 0, 0
            try:
                from PIL import Image

                with Image.open(io.BytesIO(raw)) as im:
                    iw, ih = im.width, im.height
            except Exception:
                pass
            return _image_bytes_to_data_url(raw, media_path), iw, ih

        def emit_shape(
            shape_el,
            x_emu: float,
            y_emu: float,
            cx_emu: float,
            cy_emu: float,
            behind: int,
            rel_h: int,
            active_rels: dict[str, str],
        ):
            if len(raw_items) >= MAX_ELEMENTS:
                return
            x, y, w, h = map_box(x_emu, y_emu, cx_emu, cy_emu)
            sp_pr = None
            txbx_content = None
            shape_name = ""
            for ch in shape_el:
                ct = _w_tag(ch)
                if ct == "spPr":
                    sp_pr = ch
                elif ct == "cNvPr":
                    shape_name = ch.attrib.get("name") or ""
                elif ct == "txbx":
                    txbx_content = ch.find(f"{{{_W_NS}}}txbxContent")

            # Picture-filled shape (e.g. portrait photo in Word shape)
            if sp_pr is not None:
                bf = sp_pr.find(f"{{{_A_NS}}}blipFill")
                if bf is not None:
                    url, iw, ih = resolve_blip_url(bf, active_rels)
                    if url and min(w, h) >= 34 and not (w > A4_W * 0.88 and h > A4_H * 0.88):
                        push_item(
                            behind,
                            rel_h,
                            {
                                "id": next_id("ava"),
                                "kind": "avatar",
                                "name": shape_name[:20] or "证件照",
                                "x": x,
                                "y": y,
                                "w": w,
                                "h": h,
                                "radius": _shape_radius(sp_pr, w, h),
                                "src": url,
                            },
                        )
                        return

            fill = _xml_fill_hex(sp_pr, theme) if sp_pr is not None else None
            if fill is None and (sp_pr is None or sp_pr.find("a:noFill", _NS) is None):
                fill = _shape_style_ref_hex(shape_el, "fillRef", theme)
            ln = sp_pr.find(f"{{{_A_NS}}}ln") if sp_pr is not None else None
            stroke = _xml_fill_hex(ln, theme) if ln is not None else None
            if stroke is None and (ln is None or ln.find("a:noFill", _NS) is None):
                stroke = _shape_style_ref_hex(shape_el, "lnRef", theme)
            if fill and not _is_neutral_color(fill):
                accent_votes.append(fill)

            if txbx_content is not None:
                full_text, fsize_raw, is_bold, tcolor, align = _docx_txbx_content_extract(txbx_content)
                if full_text:
                    pt = fsize_raw / 1.25
                    fsize = round(max(9.5, min(38.0, pt * pt_to_px)), 1)
                    if not tcolor:
                        if fill:
                            tcolor = "#ffffff" if _color_luma(fill) < 145 else "#1e293b"
                        else:
                            tcolor = "#1e293b"
                    if tcolor and not _is_neutral_color(tcolor):
                        accent_votes.append(tcolor)

                    single_line = "\n" not in full_text and len(full_text) <= 28
                    box_w = max(44, w + (8 if single_line and not fill else 2))
                    est_h = _estimate_text_height(full_text.replace("**", ""), box_w, fsize, 1.48)
                    box_h = max(h, est_h) if not fill else max(h, int(round(fsize * 1.65)))
                    # Respect <wps:bodyPr anchor="ctr"> vertical centering for single-line labels on banner shapes
                    body_pr = next((c for c in shape_el if _w_tag(c) == "bodyPr"), None)
                    v_anchor = (body_pr.attrib.get("anchor") if body_pr is not None else None) or "t"
                    box_y = y
                    if not fill and single_line and v_anchor == "ctr" and h > fsize * 1.25:
                        box_y = y + max(0, int(round((h - fsize * 1.15) / 2)))
                    push_item(
                        behind,
                        rel_h,
                        {
                            "id": next_id("txt"),
                            "kind": "text",
                            "name": (shape_name or full_text.replace("**", "")[:16])[:24],
                            "x": x,
                            "y": box_y,
                            "w": w if fill else box_w,
                            "h": box_h,
                            "text": full_text,
                            "fontSize": fsize,
                            "fontWeight": 700 if is_bold else 400,
                            "color": tcolor,
                            "align": align,
                            "lineHeight": 1.48,
                            "fill": fill or "transparent",
                            "radius": _shape_radius(sp_pr, w, h) if fill else 0,
                        },
                    )
                    # Also extract any drawings/anchors nested inside this textbox
                    walk_xml(txbx_content, y_emu, active_rels, False)
                    return
                # Textbox had no direct text, still walk nested drawings inside it
                walk_xml(txbx_content, y_emu, active_rels, False)

            # Pure decorative line or rectangle
            if h <= 8 and w >= 36:
                push_item(
                    behind,
                    rel_h,
                    {
                        "id": next_id("div"),
                        "kind": "divider",
                        "name": shape_name[:20] or "分割线",
                        "x": x,
                        "y": y,
                        "w": w,
                        "h": max(4, h),
                        "color": stroke or fill or "#cbd5e1",
                        "strokeWidth": 1.5,
                    },
                )
            elif fill or stroke:
                # Skip tiny icon-sized vector shapes (e.g. 18-30px graduation-cap / phone icon outlines)
                if max(w, h) <= 32:
                    return
                push_item(
                    behind,
                    rel_h,
                    {
                        "id": next_id("rect"),
                        "kind": "rect",
                        "name": shape_name[:20] or "装饰色块",
                        "x": x,
                        "y": y,
                        "w": w,
                        "h": h,
                        "fill": fill or "transparent",
                        "stroke": stroke,
                        "strokeWidth": 1 if stroke else 0,
                        "radius": _shape_radius(sp_pr, w, h),
                        "locked": w * h > (A4_W * A4_H * 0.22),
                    },
                )

        def process_anchor(anchor_el, para_y_emu: float, active_rels: dict[str, str]):
            behind = 0 if anchor_el.attrib.get("behindDoc") == "1" else 1
            try:
                rel_h = int(anchor_el.attrib.get("relativeHeight", "0"))
            except ValueError:
                rel_h = 0

            ext = None
            pos_h = None
            pos_v = None
            graphic = None
            for ch in anchor_el:
                ct = _w_tag(ch)
                if ct == "extent":
                    ext = ch
                elif ct == "positionH":
                    pos_h = ch
                elif ct == "positionV":
                    pos_v = ch
                elif ct == "graphic":
                    graphic = ch
            if ext is None or graphic is None:
                return

            cx_emu = float(ext.attrib.get("cx", 0))
            cy_emu = float(ext.attrib.get("cy", 0))
            if cx_emu <= 0 or cy_emu <= 0:
                return

            # Horizontal coordinate
            x_emu = float(mar_l_emu)
            if pos_h is not None:
                rf_h = pos_h.attrib.get("relativeFrom", "column")
                off_h = None
                al_h = None
                for ch in pos_h:
                    if _w_tag(ch) == "posOffset" and ch.text:
                        off_h = float(ch.text)
                    elif _w_tag(ch) == "align" and ch.text:
                        al_h = ch.text.strip()
                base_x = 0.0 if rf_h == "page" else float(mar_l_emu)
                avail_w = float(page_w_emu) if rf_h == "page" else float(page_w_emu - mar_l_emu - mar_r_emu)
                if off_h is not None:
                    x_emu = base_x + off_h
                elif al_h == "right":
                    x_emu = base_x + avail_w - cx_emu
                elif al_h == "center":
                    x_emu = base_x + (avail_w - cx_emu) / 2.0
                else:
                    x_emu = base_x

            # Vertical coordinate
            y_emu = float(mar_t_emu)
            if pos_v is not None:
                rf_v = pos_v.attrib.get("relativeFrom", "paragraph")
                off_v = None
                al_v = None
                for ch in pos_v:
                    if _w_tag(ch) == "posOffset" and ch.text:
                        off_v = float(ch.text)
                    elif _w_tag(ch) == "align" and ch.text:
                        al_v = ch.text.strip()
                if rf_v == "page":
                    base_y = 0.0
                    avail_h = float(page_h_emu)
                elif rf_v == "margin":
                    base_y = float(mar_t_emu)
                    avail_h = float(page_h_emu - mar_t_emu - mar_b_emu)
                else:
                    base_y = para_y_emu
                    avail_h = float(page_h_emu - mar_t_emu - mar_b_emu)
                if off_v is not None:
                    y_emu = base_y + off_v
                elif al_v == "bottom":
                    y_emu = base_y + avail_h - cy_emu
                elif al_v == "center":
                    y_emu = base_y + (avail_h - cy_emu) / 2.0
                else:
                    y_emu = base_y

            # Inspect graphicData children (<wps:wsp>, <wpg:wgp>, <pic:pic>)
            gdata = None
            for ch in graphic:
                if _w_tag(ch) == "graphicData":
                    gdata = ch
                    break
            if gdata is None:
                return

            def walk_graphic(
                node,
                gx: float,
                gy: float,
                gsx: float,
                gsy: float,
                in_group: bool = False,
            ):
                for sub in node:
                    st = _w_tag(sub)
                    if st == "AlternateContent":
                        chosen = None
                        for alt in sub:
                            at = _w_tag(alt)
                            if at == "Choice":
                                chosen = alt
                                break
                            if at == "Fallback" and chosen is None:
                                chosen = alt
                        if chosen is not None:
                            walk_graphic(chosen, gx, gy, gsx, gsy, in_group)
                        continue
                    if st == "wsp":
                        if in_group:
                            sp_pr = next((c for c in sub if _w_tag(c) == "spPr"), None)
                            xfrm = sp_pr.find(f"{{{_A_NS}}}xfrm") if sp_pr is not None else None
                            if xfrm is not None:
                                o = xfrm.find(f"{{{_A_NS}}}off")
                                e = xfrm.find(f"{{{_A_NS}}}ext")
                                if o is not None and e is not None:
                                    sx_e = gx + float(o.attrib.get("x", 0)) * gsx
                                    sy_e = gy + float(o.attrib.get("y", 0)) * gsy
                                    scx_e = float(e.attrib.get("cx", 0)) * gsx
                                    scy_e = float(e.attrib.get("cy", 0)) * gsy
                                    emit_shape(sub, sx_e, sy_e, scx_e, scy_e, behind, rel_h, active_rels)
                                    continue
                        emit_shape(sub, x_emu, y_emu, cx_emu, cy_emu, behind, rel_h, active_rels)
                    elif st in ("wgp", "grpSp"):
                        grp_pr = next((c for c in sub if _w_tag(c) == "grpSpPr"), None)
                        xfrm = grp_pr.find(f"{{{_A_NS}}}xfrm") if grp_pr is not None else None
                        if not in_group and st == "wgp":
                            parent_x, parent_y, parent_w, parent_h = x_emu, y_emu, cx_emu, cy_emu
                        else:
                            o = xfrm.find(f"{{{_A_NS}}}off") if xfrm is not None else None
                            e = xfrm.find(f"{{{_A_NS}}}ext") if xfrm is not None else None
                            parent_x = gx + (float(o.attrib.get("x", 0)) if o is not None else 0.0) * gsx
                            parent_y = gy + (float(o.attrib.get("y", 0)) if o is not None else 0.0) * gsy
                            parent_w = (float(e.attrib.get("cx", cx_emu)) if e is not None else cx_emu) * gsx
                            parent_h = (float(e.attrib.get("cy", cy_emu)) if e is not None else cy_emu) * gsy

                        nx, ny, nsx, nsy = parent_x, parent_y, 1.0, 1.0
                        if xfrm is not None:
                            ch_off = xfrm.find(f"{{{_A_NS}}}chOff")
                            ch_ext = xfrm.find(f"{{{_A_NS}}}chExt")
                            cox = float(ch_off.attrib.get("x", 0)) if ch_off is not None else 0.0
                            coy = float(ch_off.attrib.get("y", 0)) if ch_off is not None else 0.0
                            cex = float(ch_ext.attrib.get("cx", parent_w)) if ch_ext is not None else parent_w
                            cey = float(ch_ext.attrib.get("cy", parent_h)) if ch_ext is not None else parent_h
                            nsx = parent_w / max(1.0, cex)
                            nsy = parent_h / max(1.0, cey)
                            nx = parent_x - cox * nsx
                            ny = parent_y - coy * nsy
                        walk_graphic(sub, nx, ny, nsx, nsy, True)
                    elif st == "pic":
                        url, iw, ih = resolve_blip_url(sub, active_rels)
                        if not url:
                            continue
                        px_e, py_e, pcx_e, pcy_e = x_emu, y_emu, cx_emu, cy_emu
                        if in_group:
                            sp_pr = next((c for c in sub if _w_tag(c) == "spPr"), None)
                            xfrm = sp_pr.find(f"{{{_A_NS}}}xfrm") if sp_pr is not None else None
                            if xfrm is not None:
                                o = xfrm.find(f"{{{_A_NS}}}off")
                                e = xfrm.find(f"{{{_A_NS}}}ext")
                                if o is not None and e is not None:
                                    px_e = gx + float(o.attrib.get("x", 0)) * gsx
                                    py_e = gy + float(o.attrib.get("y", 0)) * gsy
                                    pcx_e = float(e.attrib.get("cx", 0)) * gsx
                                    pcy_e = float(e.attrib.get("cy", 0)) * gsy
                        x, y, w, h = map_box(px_e, py_e, pcx_e, pcy_e)
                        if min(w, h) < 28 or (w > A4_W * 0.88 and h > A4_H * 0.88):
                            continue
                        push_item(
                            behind,
                            rel_h,
                            {
                                "id": next_id("ava"),
                                "kind": "avatar",
                                "name": "证件照" if (0.55 <= w / max(1, h) <= 1.25) else "装饰图片",
                                "x": x,
                                "y": y,
                                "w": w,
                                "h": h,
                                "radius": 6 if (0.55 <= w / max(1, h) <= 1.25) else 0,
                                "src": url,
                            },
                        )

            walk_graphic(gdata, x_emu, y_emu, 1.0, 1.0, False)

        def _css_len_to_emu(val: str) -> float | None:
            m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*(pt|in|cm|mm|px)?\s*", val or "", re.I)
            if not m:
                return None
            num = float(m.group(1))
            unit = (m.group(2) or "pt").lower()
            if unit == "pt":
                return num * 12700.0
            if unit == "in":
                return num * 914400.0
            if unit == "cm":
                return num * 360000.0
            if unit == "mm":
                return num * 36000.0
            return num * 9525.0

        def process_vml_pict(pict_el, para_y_emu: float):
            for sh in pict_el.iter():
                st = _w_tag(sh)
                if st not in ("shape", "rect", "roundrect"):
                    continue
                style_str = sh.attrib.get("style") or ""
                css = {}
                for part in style_str.split(";"):
                    if ":" in part:
                        k, v = part.split(":", 1)
                        css[k.strip().lower()] = v.strip()
                w_e = _css_len_to_emu(css.get("width", ""))
                h_e = _css_len_to_emu(css.get("height", ""))
                if not w_e or not h_e or w_e <= 0 or h_e <= 0:
                    continue
                x_e = _css_len_to_emu(css.get("margin-left") or css.get("left") or "")
                y_e = _css_len_to_emu(css.get("margin-top") or css.get("top") or "")
                x_emu = (float(mar_l_emu) + x_e) if x_e is not None else float(mar_l_emu)
                y_emu = (para_y_emu + y_e) if y_e is not None else para_y_emu
                x, y, w, h = map_box(x_emu, y_emu, w_e, h_e)
                fill = _clean_hex(sh.attrib.get("fillcolor"))
                if fill and not _is_neutral_color(fill):
                    accent_votes.append(fill)
                txbx = sh.find(f".//{{{_W_NS}}}txbxContent")
                if txbx is not None:
                    full_text, fsize_raw, is_bold, tcolor, align = _docx_txbx_content_extract(txbx)
                    if full_text:
                        pt = fsize_raw / 1.25
                        fsize = round(max(9.5, min(38.0, pt * pt_to_px)), 1)
                        if not tcolor:
                            tcolor = "#ffffff" if (fill and _color_luma(fill) < 145) else "#1e293b"
                        push_item(
                            1,
                            0,
                            {
                                "id": next_id("vml"),
                                "kind": "text",
                                "name": full_text.replace("**", "")[:18],
                                "x": x,
                                "y": y,
                                "w": max(44, w),
                                "h": max(h, _estimate_text_height(full_text.replace("**", ""), max(44, w), fsize, 1.48)),
                                "text": full_text,
                                "fontSize": fsize,
                                "fontWeight": 700 if is_bold else 400,
                                "color": tcolor,
                                "align": align,
                                "lineHeight": 1.48,
                                "fill": fill or "transparent",
                                "radius": 0,
                            },
                        )
                elif fill and max(w, h) > 32:
                    push_item(
                        0,
                        0,
                        {
                            "id": next_id("vrect"),
                            "kind": "rect",
                            "name": "装饰色块",
                            "x": x,
                            "y": y,
                            "w": w,
                            "h": h,
                            "fill": fill,
                            "radius": 0,
                        },
                    )

        def walk_xml(node, para_y_emu: float, active_rels: dict[str, str], count_body: bool = True):
            nonlocal direct_body_chars
            cur_py = para_y_emu
            for ch in node:
                t = _w_tag(ch)
                if t == "AlternateContent":
                    chosen = None
                    for sub in ch:
                        st = _w_tag(sub)
                        if st == "Choice":
                            chosen = sub
                            break
                        if st == "Fallback" and chosen is None:
                            chosen = sub
                    if chosen is not None:
                        walk_xml(chosen, cur_py, active_rels, count_body)
                    continue
                if t in ("anchor", "inline"):
                    process_anchor(ch, cur_py, active_rels)
                    continue
                if t == "pict":
                    process_vml_pict(ch, cur_py)
                    continue
                if t == "p":
                    if count_body:
                        ptxt, _, _, _, _ = _docx_direct_p_text_and_style(ch)
                        if ptxt:
                            direct_body_chars += len(ptxt)
                            cur_py = min(page_h_emu - mar_b_emu, cur_py + 240000.0)
                    walk_xml(ch, cur_py, active_rels, False)
                    if count_body:
                        cur_py = min(page_h_emu - mar_b_emu, cur_py + 120000.0)
                elif t in ("r", "sdt", "sdtContent", "drawing", "tbl", "tr", "tc", "hyperlink", "smartTag", "ins"):
                    walk_xml(ch, cur_py, active_rels, count_body and t in ("sdt", "sdtContent", "tbl", "tr", "tc"))

        walk_xml(body_el, float(mar_t_emu), rels, True)

        # Also inspect header1/footer1 for top/bottom decorative accent banners
        for hf in sorted(n for n in names if re.fullmatch(r"word/(header|footer)\d+\.xml", n))[:2]:
            try:
                hf_root = ET.fromstring(zf.read(hf))
                hf_rels = _parse_pptx_rels(zf, hf)
                base_y = 0.0 if "header" in hf else float(page_h_emu - mar_b_emu)
                walk_xml(hf_root, base_y, hf_rels, False)
            except Exception:
                continue

        # Sort by exact Word Z-order (behindDoc=1 first, then relativeHeight, preserving group painter order)
        raw_items.sort(key=lambda item: (item[0], item[1], item[2]))
        elements = [item[3] for item in raw_items]

        # Safety net: never let white/near-white banner text become invisible on white paper
        theme_color = accent_votes[0] if accent_votes else "#475569"
        dark_rects = [
            e for e in elements
            if e["kind"] == "rect" and e.get("fill") and e["fill"] != "transparent" and _color_luma(e["fill"]) < 175
        ]
        for el in elements:
            if el["kind"] == "text" and el.get("fill") in (None, "", "transparent") and _color_luma(el.get("color", "#000000")) > 220:
                cx, cy = el["x"] + el["w"] / 2, el["y"] + el["h"] / 2
                has_dark_bg = any(
                    r["x"] - 8 <= cx <= r["x"] + r["w"] + 8 and r["y"] - 8 <= cy <= r["y"] + r["h"] + 8
                    for r in dark_rects
                )
                if not has_dark_bg:
                    el["fill"] = theme_color

        text_els = [e for e in elements if e["kind"] == "text" and (e.get("text") or "").strip()]
        spatial_chars = sum(len(e.get("text") or "") for e in text_els)
        if len(text_els) < 3 or spatial_chars < 40:
            return None
        # Only use pure Spatial Mode if floating textboxes carry the majority of resume text
        if direct_body_chars > spatial_chars * 0.6:
            return None
        ys = [e["y"] for e in text_els]
        if (max(ys) - min(ys)) < 260:
            return None

        # Assign unique semantic slots conservatively (never on small labels!)
        used_slots: set[str] = set()
        top_names = [
            e for e in text_els
            if e["y"] < 200 and 2 <= len(e["text"].strip()) <= 8 and "\n" not in e["text"]
        ]
        if top_names:
            best_n = max(top_names, key=lambda e: e.get("fontSize", 12))
            if best_n.get("fontSize", 12) >= 17:
                best_n["slot"] = "name"
                used_slots.add("name")

        for slot_name, kws in _SLOT_KEYWORDS:
            if slot_name in used_slots:
                continue
            cands = [
                e for e in text_els
                if not e.get("slot")
                and e["w"] >= 300
                and len(e["text"]) >= 28
                and any(k in e["text"] for k in kws)
            ]
            if cands:
                best = max(cands, key=lambda e: len(e["text"]))
                best["slot"] = slot_name
                used_slots.add(slot_name)

        theme_color = accent_votes[0] if accent_votes else "#475569"
        clean_name = (template_name or "导入的 Word 模板").strip().removesuffix(".docx").removesuffix(".DOCX")[:36]
        return {
            "name": clean_name or "导入的 Word 模板",
            "tag": "Word 导入",
            "description": f"由 Word (.docx) 空间坐标高保真转换，共 {len(elements)} 个可编辑画布元素",
            "pageBg": "#ffffff",
            "themeColor": theme_color,
            "elements": elements[:MAX_ELEMENTS],
        }


def parse_docx_template(data: bytes, template_name: str = "") -> dict[str, Any]:
    """Parse a .docx Word resume template (spatial floating anchors, dual tables, or flow paragraphs)."""
    # 1) Try high-fidelity spatial anchor parser first (for commercial Word templates like 稳重单页10.docx)
    spatial = _parse_docx_spatial(data, template_name=template_name)
    if spatial is not None:
        return spatial

    try:
        from docx import Document
    except ImportError as exc:
        raise TemplateImportError("服务端缺少 python-docx 依赖") from exc

    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise TemplateImportError("不是有效的 .docx 文件（若为旧版 .doc 请先另存为 .docx）") from exc

    elements: list[dict[str, Any]] = []
    accent_votes: list[str] = []
    used_slots: set[str] = set()
    counter = 0

    def next_id(prefix: str) -> str:
        nonlocal counter
        counter += 1
        return f"doc_{prefix}_{counter}"

    def claim_slot(candidate: str | None) -> str | None:
        if candidate and candidate not in used_slots:
            used_slots.add(candidate)
            return candidate
        return None

    avatar_src = _select_best_docx_portrait(doc)

    # Check for an explicit 2-column resume layout table first
    dual_table = None
    for tbl in doc.tables:
        if len(tbl.columns) == 2 and len(tbl.rows) >= 1:
            left_text = "\n".join(r.cells[0].text.strip() for r in tbl.rows if r.cells[0].text.strip())
            right_text = "\n".join(r.cells[1].text.strip() for r in tbl.rows if r.cells[1].text.strip())
            if len(left_text) >= 15 and len(right_text) >= 40:
                dual_table = tbl
                break

    if dual_table is not None:
        left_fill = _docx_cell_fill(dual_table.rows[0].cells[0]) or "#1e293b"
        if not _is_neutral_color(left_fill):
            accent_votes.append(left_fill)
        r_c = int(left_fill[1:3], 16)
        g_c = int(left_fill[3:5], 16)
        b_c = int(left_fill[5:7], 16)
        dark_sidebar = (0.299 * r_c + 0.587 * g_c + 0.114 * b_c) < 140
        left_text_color = "#f1f5f9" if dark_sidebar else "#1e293b"
        left_hd_color = "#93c5fd" if dark_sidebar else "#1d4ed8"

        elements.append(
            {
                "id": next_id("bg"),
                "kind": "rect",
                "name": "Word 左侧栏底色",
                "x": 0,
                "y": 0,
                "w": 244,
                "h": A4_H,
                "fill": left_fill,
                "locked": True,
            }
        )

        ly = 36
        elements.append(
            {
                "id": next_id("ava"),
                "kind": "avatar",
                "name": "证件照",
                "x": 72,
                "y": ly,
                "w": 100,
                "h": 122,
                "radius": 10,
                "fill": "#334155" if dark_sidebar else "#e2e8f0",
                "stroke": "#60a5fa" if dark_sidebar else "#cbd5e1",
                "strokeWidth": 1.5,
                **({"src": avatar_src} if avatar_src else {}),
            }
        )
        ly += 140

        seen_cells: set[int] = set()
        for col_idx, (col_x, col_w, is_left) in enumerate(((24, 196, True), (274, 484, False))):
            cy = ly if is_left else 36
            cur_section = ""
            buf_lines: list[str] = []

            def flush_buf():
                nonlocal cy, buf_lines
                if not buf_lines:
                    return
                txt = "\n".join(buf_lines).strip()
                buf_lines = []
                if not txt:
                    return
                fsize = 11.8 if is_left else 12.2
                h = _estimate_text_height(txt, col_w, fsize)
                elements.append(
                    {
                        "id": next_id("txt"),
                        "kind": "text",
                        "name": (cur_section or txt[:14])[:22],
                        "slot": claim_slot(_infer_docx_slot(txt, cur_section)),
                        "x": col_x,
                        "y": cy,
                        "w": col_w,
                        "h": h,
                        "text": txt,
                        "fontSize": fsize,
                        "color": left_text_color if is_left else "#1e293b",
                        "lineHeight": 1.6,
                    }
                )
                cy += h + 10

            for row in dual_table.rows:
                cell = row.cells[col_idx]
                if id(cell._tc) in seen_cells:
                    continue
                seen_cells.add(id(cell._tc))
                for p in cell.paragraphs:
                    raw_lines = [ln.strip() for ln in p.text.splitlines() if ln.strip()]
                    if not raw_lines:
                        continue
                    fsize, bold, pcol, align = _docx_para_style(p)
                    if pcol and not _is_neutral_color(pcol):
                        accent_votes.append(pcol)
                    for t in raw_lines:
                        if is_left and cy <= 210 and len(t) <= 12 and not _looks_like_heading(t, fsize, bold):
                            flush_buf()
                            elements.append(
                                {
                                    "id": next_id("name"),
                                    "kind": "text",
                                    "name": "姓名",
                                    "slot": claim_slot("name"),
                                    "x": col_x,
                                    "y": cy,
                                    "w": col_w,
                                    "h": 38,
                                    "text": t,
                                    "fontSize": 24,
                                    "fontWeight": 700,
                                    "color": "#ffffff" if dark_sidebar else "#0f172a",
                                    "align": "center",
                                }
                            )
                            cy += 44
                        elif _looks_like_heading(t, fsize, bold):
                            flush_buf()
                            cur_section = t
                            if is_left:
                                elements.append(
                                    {
                                        "id": next_id("hd"),
                                        "kind": "text",
                                        "name": t[:18],
                                        "x": col_x,
                                        "y": cy,
                                        "w": col_w,
                                        "h": 24,
                                        "text": t,
                                        "fontSize": 14,
                                        "fontWeight": 700,
                                        "color": left_hd_color,
                                    }
                                )
                                cy += 28
                            else:
                                elements.append(
                                    {
                                        "id": next_id("hd"),
                                        "kind": "heading",
                                        "name": t[:18],
                                        "x": col_x,
                                        "y": cy,
                                        "w": col_w,
                                        "h": 28,
                                        "text": t,
                                        "headingStyle": "left-bar",
                                        "fontSize": 15.5,
                                        "fontWeight": 700,
                                        "color": pcol or "#0f172a",
                                    }
                                )
                                cy += 36
                        else:
                            buf_lines.append(t)
            flush_buf()
    else:
        # Full OOXML extraction: supports standard paragraphs, tables, SDTs, AND floating textboxes!
        blocks = _extract_docx_logical_blocks(doc.element.body)

        # Collect dominant accent color from textbox/table fills or colored headings
        for blk in blocks:
            for col in (blk.get("fill"), blk.get("color")):
                if col and not _is_neutral_color(col):
                    accent_votes.append(col)
            for rf in blk.get("row_fills") or []:
                if rf and not _is_neutral_color(rf):
                    accent_votes.append(rf)
        detected_theme = accent_votes[0] if accent_votes else "#475569"

        cur_y = 38
        cur_section = ""
        buf_lines: list[str] = []
        content_x = 42
        content_w = A4_W - 84
        is_first_line = True

        # Top decorative accent bar if document had colored banner/accent
        elements.append(
            {
                "id": next_id("top"),
                "kind": "rect",
                "name": "顶部装饰条",
                "x": 0,
                "y": 0,
                "w": A4_W,
                "h": 10,
                "fill": detected_theme,
                "locked": True,
            }
        )

        # Crisp editable portrait box in top-right (auto-filled with Word's best portrait photo!)
        elements.append(
            {
                "id": next_id("ava"),
                "kind": "avatar",
                "name": "证件照",
                "x": A4_W - 142,
                "y": 32,
                "w": 100,
                "h": 124,
                "radius": 6,
                "fill": "#e2e8f0",
                "stroke": "#cbd5e1",
                "strokeWidth": 1,
                **({"src": avatar_src} if avatar_src else {}),
            }
        )

        def flush_single():
            nonlocal cur_y, buf_lines
            if not buf_lines or len(elements) >= MAX_ELEMENTS:
                buf_lines = []
                return
            txt = "\n".join(buf_lines).strip()
            buf_lines = []
            if not txt:
                return
            w = (content_w - 120) if cur_y < 156 else content_w
            h = _estimate_text_height(txt, w, 12.2, 1.55)
            slot = claim_slot(_infer_docx_slot(txt, cur_section)) if len(txt) >= 18 else None
            elements.append(
                {
                    "id": next_id("txt"),
                    "kind": "text",
                    "name": (cur_section or txt[:16])[:24],
                    "slot": slot,
                    "x": content_x,
                    "y": cur_y,
                    "w": w,
                    "h": h,
                    "text": txt,
                    "fontSize": 12.2,
                    "color": "#1e293b",
                    "lineHeight": 1.55,
                }
            )
            cur_y += h + 10

        def push_heading(title: str, fill_hint: str | None = None, col_hint: str | None = None):
            nonlocal cur_y, cur_section
            flush_single()
            cur_section = title
            # Avoid colliding with top-right portrait
            if cur_y < 164:
                cur_y = 168
            hd_accent = fill_hint or detected_theme
            elements.append(
                {
                    "id": next_id("hd"),
                    "kind": "heading",
                    "name": title[:18],
                    "x": content_x,
                    "y": cur_y,
                    "w": content_w,
                    "h": 30,
                    "text": title,
                    "headingStyle": "pill" if (fill_hint and not _is_neutral_color(fill_hint)) else "ribbon",
                    "fontSize": 14.5,
                    "fontWeight": 700,
                    "accentColor": hd_accent,
                    "color": col_hint if (col_hint and col_hint != "#ffffff") else hd_accent,
                    "fill": "#f1f5f9",
                }
            )
            cur_y += 38

        for blk in blocks:
            if len(elements) >= MAX_ELEMENTS:
                break
            if blk["kind"] == "p":
                raw_lines = [ln.strip() for ln in blk["text"].splitlines() if ln.strip()]
                fsize = float(blk.get("fontSize") or 12.2)
                bold = bool(blk.get("bold"))
                pcol = blk.get("color")
                bfill = blk.get("fill")
                for t in raw_lines:
                    if is_first_line and len(t) <= 14 and not _looks_like_heading(t, fsize, bold):
                        is_first_line = False
                        elements.append(
                            {
                                "id": next_id("name"),
                                "kind": "text",
                                "name": "姓名",
                                "slot": claim_slot("name"),
                                "x": content_x,
                                "y": cur_y,
                                "w": content_w - 124,
                                "h": 42,
                                "text": t,
                                "fontSize": max(24.0, min(30.0, fsize)),
                                "fontWeight": 700,
                                "color": pcol if (pcol and pcol != "#ffffff") else "#0f172a",
                                "align": "left",
                            }
                        )
                        cur_y += 46
                    elif _looks_like_heading(t, fsize, bold) or (bfill and len(t) <= 16):
                        is_first_line = False
                        push_heading(t, bfill, pcol)
                    else:
                        is_first_line = False
                        buf_lines.append(t)
            elif blk["kind"] == "tbl":
                rows = blk["rows"]
                rfills = blk.get("row_fills") or []
                for idx, r_vals in enumerate(rows):
                    rf = rfills[idx] if idx < len(rfills) else None
                    joined = "  ｜  ".join(v.replace("\n", " ") for v in r_vals)
                    if len(r_vals) == 1 and _looks_like_heading(r_vals[0], 15.0, True):
                        is_first_line = False
                        push_heading(r_vals[0], rf)
                    elif is_first_line and len(r_vals) == 1 and len(r_vals[0]) <= 14:
                        is_first_line = False
                        elements.append(
                            {
                                "id": next_id("name"),
                                "kind": "text",
                                "name": "姓名",
                                "slot": claim_slot("name"),
                                "x": content_x,
                                "y": cur_y,
                                "w": content_w - 124,
                                "h": 42,
                                "text": r_vals[0],
                                "fontSize": 26.0,
                                "fontWeight": 700,
                                "color": "#0f172a",
                            }
                        )
                        cur_y += 46
                    else:
                        is_first_line = False
                        buf_lines.append(joined)
                flush_single()
        flush_single()

    text_count = sum(1 for e in elements if e["kind"] in ("text", "heading", "tags"))
    if text_count == 0:
        raise TemplateImportError("Word 文档中未找到可识别的文字内容（可能为纯图片扫描件）")

    max_bottom = max((el["y"] + el["h"] for el in elements if not el.get("locked")), default=0)
    if max_bottom > A4_H - 28:
        ratio = (A4_H - 48) / max(1, max_bottom)
        for el in elements:
            if el.get("locked") or el["kind"] == "avatar":
                continue
            el["y"] = max(24, int(round(el["y"] * ratio)))
            el["h"] = max(18, int(round(el["h"] * ratio)))
            if el.get("fontSize") and el["fontSize"] > 10.5:
                el["fontSize"] = round(max(10.0, el["fontSize"] * max(0.84, ratio)), 1)

    theme_color = accent_votes[0] if accent_votes else "#475569"
    for el in elements:
        if el["kind"] == "heading" and not el.get("accentColor"):
            el["accentColor"] = theme_color

    clean_name = (template_name or "导入的 Word 模板").strip().removesuffix(".docx").removesuffix(".DOCX")[:36]
    return {
        "name": clean_name or "导入的 Word 模板",
        "tag": "Word 导入",
        "description": f"由 Word (.docx) 自动解析转换，共 {len(elements)} 个可编辑画布元素",
        "pageBg": "#ffffff",
        "themeColor": theme_color,
        "elements": elements[:MAX_ELEMENTS],
    }


def parse_resume_template_file(data: bytes, ext: str, filename: str = "") -> dict[str, Any]:
    kind = ext.lower().lstrip(".")
    if kind == "docx":
        return parse_docx_template(data, template_name=filename)
    if kind == "pptx":
        return parse_pptx_template(data, template_name=filename)
    raise TemplateImportError("仅支持导入 .docx（Word）或 .pptx（PowerPoint）模板文件")
