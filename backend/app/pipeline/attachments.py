"""Local extraction of public recruitment documents, without model calls."""
import re
import shutil
import subprocess
from io import BytesIO
from zipfile import ZipFile

import pdfplumber
import xlrd
from docx import Document
from docx.table import Table
from openpyxl import load_workbook
from pypdf import PdfReader

MAX_BYTES = 4_000_000
FORMATS = {"pdf", "docx", "doc", "xlsx", "xls"}
POSITION = {"岗位", "招聘岗位", "岗位名称", "职位名称", "招聘职位", "岗位类别", "职位", "招聘岗位名称"}


class DocumentError(ValueError):
    pass


def check_zip(data):
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 400 or sum(e.file_size for e in entries) > 12_000_000:
            raise DocumentError("文件解压后过大，请拆分后读取")


def blocks(text, location):
    text = text.replace("\x00", "").strip()
    for start in range(0, len(text), 18000):
        chunk = text[start:start + 18000].strip()
        if chunk:
            part = f" 第 {start // 18000 + 1} 段" if len(text) > 18000 else ""
            yield dict(title=chunk.splitlines()[0][:48], place="", sheet=location,
                       location=location + part, row=0, text=chunk)


def table_rows(values, sheet, merges=()):
    for header, row in enumerate(values[:15]):
        names = [re.sub(r"\s", "", x) for x in row]
        pos = next((i for i, x in enumerate(names) if x in POSITION), None)
        if pos is not None:
            break
    else:
        return
    for start, stop, col, end in merges:
        if end == col + 1 and start > header and stop <= len(values) and col < len(values[start]):
            for n in range(start + 1, stop):
                values[n][col] = values[start][col]
    for idx, row in enumerate(values[header + 1:], header + 2):
        if (len(row) <= pos or not row[pos] or row[pos] in {"合计", "小计", "总计"}
                or len(set(filter(None, row))) < 2):
            continue
        fields = [(k, v) for k, v in zip(names, row) if k and v and k != "序号"]
        text = "\n".join(f"{k}：{v}" for k, v in fields)
        place = next((v for k, v in fields if k in ("工作地点", "地点", "工作地区")), "")
        yield dict(sheet=sheet, row=idx, title=row[pos], place=place, text=text,
                   location=f"{sheet} 第{idx}行")


def excel(data, ext):
    if ext == "xlsx":
        check_zip(data)
        book = load_workbook(BytesIO(data), data_only=True, keep_links=False)
        for sheet in book.worksheets[:10]:
            if sheet.sheet_state != "visible" or sheet.max_column > 100 or sheet.max_row > 2000:
                continue
            values = [[str(v).strip() if v is not None else "" for v in row] for row in sheet.values]
            merges = [(a.min_row-1, a.max_row, a.min_col-1, a.max_col) for a in sheet.merged_cells.ranges]
            yield from table_rows(values, sheet.title, merges)
    else:
        book = xlrd.open_workbook(file_contents=data, formatting_info=True, on_demand=True)
        try:
            for i in range(min(book.nsheets, 10)):
                sheet = book.sheet_by_index(i)
                if sheet.visibility or sheet.nrows > 2000 or sheet.ncols > 100:
                    continue
                values = []
                for n in range(sheet.nrows):
                    row = []
                    for cell in sheet.row(n):
                        v = cell.value
                        if cell.ctype == xlrd.XL_CELL_DATE:
                            v = xlrd.xldate_as_datetime(v, book.datemode).isoformat(" ")
                        elif isinstance(v, float) and v.is_integer():
                            v = int(v)
                        row.append(str(v).strip())
                    values.append(row)
                yield from table_rows(values, sheet.name, sheet.merged_cells)
        finally:
            book.release_resources()


def word(data):
    check_zip(data)
    doc = Document(BytesIO(data))
    paragraphs = []
    start = 1
    table_no = 0
    for n, item in enumerate(doc.iter_inner_content(), 1):
        if not isinstance(item, Table):
            if item.text.strip():
                paragraphs.append(item.text.strip())
            continue
        yield from blocks("\n".join(paragraphs), f"Word 正文块 {start}–{n-1}")
        paragraphs.clear()
        start = n+1
        table_no += 1
        if len(item.rows) > 2000 or len(item.columns) > 100:
            raise DocumentError("Word 表格过大，请拆分文件")
        values = [[c.text.strip() for c in r.cells] for r in item.rows]
        label = f"Word 表 {table_no}"
        positions = list(table_rows(values, label))
        if positions:
            yield from positions
        else:
            yield from blocks("\n".join("　".join(r) for r in values), label)
    if paragraphs:
        yield from blocks("\n".join(paragraphs), f"Word 正文块 {start}–{n}")


def legacy_word(data):
    tool = shutil.which("textutil")
    if not tool or not data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        raise DocumentError("无法读取旧版 DOC，请转存为 DOCX")
    proc = subprocess.run([tool, "-convert", "txt", "-format", "doc", "-stdin", "-stdout",
                           "-encoding", "UTF-8"], input=data, capture_output=True, timeout=8, check=True)
    yield from blocks(proc.stdout.decode("utf-8"), "DOC 正文")


def pdf(data, notes):
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise DocumentError("PDF 已加密，请提供可直接阅读的版本")
    if len(reader.pages) > 80:
        notes.append("仅提取前 80 页")
    blank = []
    with pdfplumber.open(BytesIO(data), pages=range(1, 81)) as document:
        for i, page in enumerate(document.pages):
            try:
                # Reassemble Chinese runs by coordinates rather than PDF stream order.
                text = page.extract_text(x_tolerance=4, y_tolerance=7).strip()
            except Exception:
                text = ""
            if not text:
                try:
                    text = reader.pages[i].extract_text().strip()
                except Exception:
                    text = ""
            if not text:
                blank.append(str(i+1))
            else:
                yield from blocks(text, f"PDF 第 {i+1} 页")
            page.close()
    if blank:
        notes.append("第 " + "、".join(blank) + " 页未识别到文字，请核对扫描页或空白页")


def parse_file(data, ext):
    if ext not in FORMATS or not data or len(data) > MAX_BYTES:
        raise DocumentError("文件为空、格式不支持或超过 4 MB")
    notes = []
    try:
        if ext == "pdf":
            items = pdf(data, notes)
        elif ext in ("xls", "xlsx"):
            items = excel(data, ext)
        elif ext == "docx":
            items = word(data)
        else:
            items = legacy_word(data)
        rows = []
        size = 0
        for item in items:
            size += len(item["text"])
            if len(rows) >= 200 or size > 300000:
                notes.append("达到提取上限，剩余内容请查看原件")
                break
            rows.append(item)
    except DocumentError:
        raise
    except Exception as exc:
        raise DocumentError("文件损坏、加密或与扩展名不符，请核对原件") from exc
    if not rows:
        if ext == "pdf":
            raise DocumentError("PDF 没有可提取的文字，扫描件需先进行 OCR 识别")
        if ext in ("xls", "xlsx"):
            raise DocumentError("未找到可读取的岗位表，请核对表头和工作表大小")
        raise DocumentError("未找到可读取的正文或表格")
    return {"rows": rows, "format": ext.upper(), "note": "。".join(notes)}
