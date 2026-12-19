from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

import pytest
from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject, DictionaryObject

from app.pipeline.attachments import MAX_BYTES, DocumentError, parse_file
from app.pipeline import supplement
from test_api import make_client


def notice():
    doc = Document()
    doc.add_paragraph("网上报名截止时间：2027年3月20日。")
    table = doc.add_table(0, 3)
    for line in [("招聘岗位", "工作地点", "学历要求"), ("开发岗", "上海", "硕士")]:
        for cell, value in zip(table.add_row().cells, line):
            cell.text = value
    doc.add_paragraph("请核对岗位要求。")
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def sample_pdf(text=False, encrypted=False):
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    if text:
        page = writer.add_blank_page(width=200, height=200)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 20 100 Td (Hiring 2027) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
    if encrypted:
        writer.encrypt("example")
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_pdf_page_numbers_and_failure_modes():
    data = parse_file(sample_pdf(True), "pdf")
    assert "Hiring 2027" in data["rows"][0]["text"]
    assert data["rows"][0]["location"] == "PDF 第 2 页" and "1 页" in data["note"]
    with pytest.raises(DocumentError, match="OCR"):
        parse_file(sample_pdf(), "pdf")
    with pytest.raises(DocumentError, match="加密"):
        parse_file(sample_pdf(encrypted=True), "pdf")


def test_upload_preserves_order_and_never_saves(tmp_path):
    client = make_client(tmp_path)
    job = client.post("/api/jobs/manual",json={"title":"示例岗位","url":"https://example.org/j"}).json()
    path = f"/api/jobs/{job['id']}"
    url = path + "/attachments/import?ext=docx"
    rows = client.post(url,content=notice()).json()["rows"]
    assert "报名截止" in rows[0]["text"] and "核对" in rows[2]["text"]
    assert rows[1]["location"] == "Word 表 1 第2行"
    assert rows[1]["place"] == "上海" and "硕士" in rows[1]["text"]
    assert client.post(url,content=b"not a document").status_code == 422
    assert client.post(url,content=b"x"*(MAX_BYTES+1)).status_code == 413
    assert client.get(path+"/analysis").json()["result"] is None


def test_official_files_isolated(monkeypatch):
    data = notice()
    def fetch(url, limit):
        if url.endswith("index.html"):
            return b'<a href="bad.pdf">A</a><a href="a.docx">B</a><a href="https://example.org/x.pdf">X</a>'
        assert "example.org" not in url
        return data if url.endswith(".docx") else b"bad"
    monkeypatch.setattr(supplement,"download",fetch)
    result=supplement.attachments("https://www.pbc.gov.cn/index.html")
    assert len(result)==2 and result[0]["error"]
    assert result[1]["rows"][1]["title"]=="开发岗"
    assert supplement.attachments("https://www.pbc.gov.cn/a.docx")[0]["format"]=="DOCX"


def test_archive_guard():
    data=BytesIO()
    with ZipFile(data,"w",ZIP_DEFLATED) as z:
        z.writestr("content",b"a"*12_000_001)
    with pytest.raises(DocumentError,match="解压"):
        parse_file(data.getvalue(),"docx")
