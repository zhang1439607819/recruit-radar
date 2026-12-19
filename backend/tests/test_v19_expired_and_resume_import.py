"""V1.9.1 tests: expired-job filtering/cleanup & Word (.docx) / PowerPoint (.pptx) resume template import."""

from __future__ import annotations

import io
import zipfile
from datetime import date, timedelta
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

from app.config import FilterRules, Settings
from app.db.schemas import NormalizedJob
from app.main import create_app
from app.pipeline.filters import should_keep_job


def _make_app(tmp_path: Path):
    cfg = Settings(
        database_path=str(tmp_path / "v19.db"),
        rules_path=str(Path(__file__).resolve().parents[2] / "rules" / "rules.yaml"),
        enable_scheduler=False,
        embedding_provider="local",
    )
    return create_app(cfg)


def test_expired_jobs_filter_stats_cleanup_and_ingestion_guard(tmp_path: Path):
    app = _make_app(tmp_path)
    today = date.today()
    past = (today - timedelta(days=5)).isoformat()
    future = (today + timedelta(days=15)).isoformat()

    rules = FilterRules.load(Path(__file__).resolve().parents[2] / "rules" / "rules.yaml")
    expired_job = NormalizedJob(
        dedup_key="iguopin:exp_ingest",
        source="iguopin",
        external_id="exp_ingest",
        title="已过期校招后端岗位",
        company="示例集团",
        category="央国企",
        location="北京",
        deadline=past,
        url="https://www.iguopin.com/job/detail?id=exp_ingest",
    )
    kept, reason = should_keep_job(expired_job, rules)
    assert kept is False
    assert reason.startswith("expired:")

    with TestClient(app) as client:
        ctx = app.state.ctx
        ctx.repo.upsert_jobs(
            [
                NormalizedJob(
                    dedup_key="iguopin:active_1",
                    source="iguopin",
                    external_id="active_1",
                    title="有效后端开发工程师",
                    company="央企研究院",
                    category="央国企",
                    location="北京",
                    deadline=future,
                    url="https://www.iguopin.com/job/detail?id=active_1",
                ),
                NormalizedJob(
                    dedup_key="iguopin:expired_new",
                    source="iguopin",
                    external_id="expired_new",
                    title="已截止未处理岗位",
                    company="示例公司",
                    category="央国企",
                    location="西安",
                    deadline=past,
                    url="https://www.iguopin.com/job/detail?id=expired_new",
                ),
                NormalizedJob(
                    dedup_key="iguopin:expired_saved",
                    source="iguopin",
                    external_id="expired_saved",
                    title="已截止但已收藏岗位",
                    company="中国银行",
                    category="银行",
                    location="上海",
                    deadline=past,
                    url="https://www.iguopin.com/job/detail?id=expired_saved",
                ),
            ]
        )
        all_rows = ctx.repo.list_jobs(include_expired=True, page_size=20).items
        saved_id = next(j.id for j in all_rows if j.external_id == "expired_saved")
        ctx.repo.update_job(saved_id, user_status="saved")

        # Default list hides expired jobs
        default_res = client.get("/api/jobs").json()
        assert default_res["total"] == 1
        assert default_res["items"][0]["external_id"] == "active_1"

        # include_expired=true reveals all 3
        all_res = client.get("/api/jobs?include_expired=true").json()
        assert all_res["total"] == 3

        # Stats report active total and expired_count separately
        stats = client.get("/api/stats").json()
        assert stats["total_jobs"] == 1
        assert stats["expired_count"] == 2

        # Cleanup expired preserves saved/applied by default
        cleaned = client.delete("/api/jobs/expired?keep_tracked=true").json()
        assert cleaned["deleted"] == 1
        assert cleaned["remaining_expired"] == 1

        # Saved expired job still appears in My Applications
        tracked = client.get("/api/jobs?user_status=saved").json()
        assert tracked["total"] == 1
        assert tracked["items"][0]["id"] == saved_id


def test_import_docx_dual_column_and_single_column_templates(tmp_path: Path):
    app = _make_app(tmp_path)

    # Build an authentic 2-column Word resume template in memory
    doc = Document()
    tbl = doc.add_table(rows=1, cols=2)
    left = tbl.cell(0, 0)
    left.text = "林知远\n联系方式\n电话：13800000000\n邮箱：lin@example.edu.cn\n核心技能\nPython、MySQL、Redis"
    right = tbl.cell(0, 1)
    right.text = (
        "教育背景\n示例大学 计算机科学与技术 硕士 2024-2027\n"
        "项目经历\n求职雷达多路召回系统：负责后端与向量检索引擎设计，NDCG@5 达 98.2%。\n"
        "实习经历\n某银行金融科技中心后端实习生，优化慢查询与对账批处理。"
    )
    buf = io.BytesIO()
    doc.save(buf)

    with TestClient(app) as client:
        resp = client.post(
            "/api/resumes/import-template?ext=docx&name=双栏Word模板.docx",
            content=buf.getvalue(),
            headers={"Content-Type": "application/octet-stream"},
        )
        assert resp.status_code == 200
        tpl = resp.json()
        assert tpl["name"] == "双栏Word模板"
        assert tpl["tag"] == "Word 导入"
        assert len(tpl["elements"]) >= 6
        assert any(el["kind"] == "rect" for el in tpl["elements"])
        assert any(el.get("slot") == "projects" for el in tpl["elements"])

        bad = client.post(
            "/api/resumes/import-template?ext=exe&name=bad.exe",
            content=b"not valid",
        )
        assert bad.status_code == 422


def test_import_pptx_spatial_template(tmp_path: Path):
    app = _make_app(tmp_path)
    from PIL import Image

    # Create a tiny real portrait PNG in memory
    img_buf = io.BytesIO()
    Image.new("RGB", (120, 150), (180, 195, 210)).save(img_buf, format="PNG")

    pres_xml = """<?xml version="1.0" encoding="UTF-8"?>
<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:sldSz cx="7560000" cy="10692000"/>
</p:presentation>"""

    theme_xml = """<?xml version="1.0" encoding="UTF-8"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <a:themeElements>
    <a:clrScheme name="Office">
      <a:dk1><a:srgbClr val="111827"/></a:dk1>
      <a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>
      <a:accent1><a:srgbClr val="1E3A8A"/></a:accent1>
    </a:clrScheme>
  </a:themeElements>
</a:theme>"""

    rels_xml = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdPhoto1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="/ppt/media/portrait.png"/>
</Relationships>"""

    slide_xml = """<?xml version="1.0" encoding="UTF-8"?>
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
       xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
       xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <p:cSld>
    <p:spTree>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="姓名"/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="400000" y="250000"/><a:ext cx="2400000" cy="520000"/></a:xfrm>
        </p:spPr>
        <p:txBody>
          <a:p><a:r><a:rPr sz="2800" b="1"><a:solidFill><a:schemeClr val="dk1"/></a:solidFill></a:rPr><a:t>周明远</a:t></a:r></a:p>
        </p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="3" name="证件照形状"/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="5800000" y="240000"/><a:ext cx="1200000" cy="1500000"/></a:xfrm>
          <a:blipFill><a:blip r:embed="rIdPhoto1"/></a:blipFill>
        </p:spPr>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="4" name="高级灰教育栏"/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="400000" y="1900000"/><a:ext cx="6700000" cy="340000"/></a:xfrm>
          <a:solidFill><a:schemeClr val="bg1"><a:lumMod val="92000"/></a:schemeClr></a:solidFill>
        </p:spPr>
        <p:txBody>
          <a:p><a:r><a:rPr sz="1300" b="1"><a:solidFill><a:schemeClr val="dk1"/></a:solidFill></a:rPr><a:t>教育背景</a:t></a:r></a:p>
        </p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="5" name="小标签本科"/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="3200000" y="2320000"/><a:ext cx="800000" cy="240000"/></a:xfrm>
        </p:spPr>
        <p:txBody>
          <a:p><a:r><a:rPr sz="1050" b="1"/><a:t>本科</a:t></a:r></a:p>
        </p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="6" name="教育正文"/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="400000" y="2620000"/><a:ext cx="6700000" cy="900000"/></a:xfrm>
        </p:spPr>
        <p:txBody>
          <a:p><a:r><a:rPr sz="1050"/><a:t>主修课程：计算机科学与技术、操作系统、分布式系统，GPA 3.8/4.0（专业前10%）。</a:t></a:r></a:p>
        </p:txBody>
      </p:sp>
    </p:spTree>
  </p:cSld>
</p:sld>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ppt/presentation.xml", pres_xml)
        zf.writestr("ppt/theme/theme1.xml", theme_xml)
        zf.writestr("ppt/slides/_rels/slide1.xml.rels", rels_xml)
        zf.writestr("ppt/slides/slide1.xml", slide_xml)
        zf.writestr("ppt/media/portrait.png", img_buf.getvalue())

    with TestClient(app) as client:
        resp = client.post(
            "/api/resumes/import-template?ext=pptx&name=11-高级灰简历.pptx",
            content=buf.getvalue(),
            headers={"Content-Type": "application/octet-stream"},
        )
        assert resp.status_code == 200
        tpl = resp.json()
        assert tpl["name"] == "11-高级灰简历"
        assert tpl["tag"] == "PPT 导入"
        els = tpl["elements"]
        # 1) Picture-filled shape extracted as editable avatar with data:image/ URL
        avatars = [e for e in els if e["kind"] == "avatar"]
        assert len(avatars) == 1
        assert avatars[0]["src"].startswith("data:image/")
        # 2) Theme schemeClr + lumMod resolved to exact light-gray bar without fake heading bar
        gray_bar = next(e for e in els if e.get("text") == "教育背景")
        assert gray_bar["fill"] == "#ebebeb"
        assert gray_bar["kind"] == "text"
        # 3) Tiny label "本科" MUST NOT be given a body slot; large body gets unique education slot
        tiny = next(e for e in els if e.get("text") == "本科")
        assert tiny.get("slot") is None
        edu_body = next(e for e in els if "主修课程" in (e.get("text") or ""))
        assert edu_body.get("slot") == "education"
        # 4) Name slot cleanly assigned
        assert any(e.get("slot") == "name" and e["text"] == "周明远" for e in els)


def test_import_docx_floating_textboxes_and_sdt(tmp_path: Path):
    """Simulate a Chinese Word resume template (like 稳重单页10.docx) whose text lives inside floating textboxes & SDTs."""
    app = _make_app(tmp_path)
    from PIL import Image
    from docx.oxml import parse_xml

    doc = Document()
    # Add a tiny 20x20 icon first, then a real 120x160 portrait photo — parser MUST pick the portrait!
    icon_buf = io.BytesIO()
    Image.new("RGB", (20, 20), (80, 90, 100)).save(icon_buf, format="PNG")
    icon_buf.seek(0)
    portrait_buf = io.BytesIO()
    Image.new("RGB", (120, 160), (200, 210, 225)).save(portrait_buf, format="PNG")
    portrait_buf.seek(0)
    doc.add_picture(icon_buf)
    doc.add_picture(portrait_buf)

    # Inject a floating DrawingML textbox wrapped in mc:AlternateContent (with duplicate VML Fallback)
    txbx_p = parse_xml(
        """<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
                xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
                xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
                xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
          <w:r>
            <mc:AlternateContent>
              <mc:Choice Requires="wps">
                <w:drawing>
                  <wps:wsp>
                    <wps:spPr><a:solidFill><a:srgbClr val="596678"/></a:solidFill></wps:spPr>
                    <wps:txbx>
                      <w:txbxContent>
                        <w:p><w:r><w:rPr><w:b/><w:sz w:val="44"/></w:rPr><w:t>林博文</w:t></w:r></w:p>
                        <w:p><w:r><w:t>求职意向：市场销售工作</w:t></w:r></w:p>
                        <w:p><w:r><w:b/><w:t>工 作 经 历</w:t></w:r></w:p>
                        <w:tbl>
                          <w:tr>
                            <w:tc><w:p><w:r><w:t>2014.05-2015.05</w:t></w:r></w:p></w:tc>
                            <w:tc><w:p><w:r><w:t>罗氏诊断产品有限公司</w:t></w:r></w:p></w:tc>
                            <w:tc><w:p><w:r><w:t>实习生</w:t></w:r></w:p></w:tc>
                          </w:tr>
                        </w:tbl>
                      </w:txbxContent>
                    </wps:txbx>
                  </wps:wsp>
                </w:drawing>
              </mc:Choice>
              <mc:Fallback>
                <w:pict>
                  <v:shape xmlns:v="urn:schemas-microsoft-com:vml">
                    <v:textbox>
                      <w:txbxContent>
                        <w:p><w:r><w:t>林博文_DUPLICATE_FALLBACK</w:t></w:r></w:p>
                      </w:txbxContent>
                    </v:textbox>
                  </v:shape>
                </w:pict>
              </mc:Fallback>
            </mc:AlternateContent>
          </w:r>
        </w:p>"""
    )
    doc.element.body.append(txbx_p)

    # Also inject a <w:sdt> Content Control section
    sdt = parse_xml(
        """<w:sdt xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:sdtContent>
            <w:p><w:r><w:b/><w:t>自我评价</w:t></w:r></w:p>
            <w:p><w:r><w:t>工作积极认真，细心负责，熟练运用办公自动化软件与数据分析工具。</w:t></w:r></w:p>
          </w:sdtContent>
        </w:sdt>"""
    )
    doc.element.body.append(sdt)

    buf = io.BytesIO()
    doc.save(buf)

    with TestClient(app) as client:
        resp = client.post(
            "/api/resumes/import-template?ext=docx&name=稳重单页10.docx",
            content=buf.getvalue(),
            headers={"Content-Type": "application/octet-stream"},
        )
        assert resp.status_code == 200
        tpl = resp.json()
        els = tpl["elements"]
        texts = [e.get("text") or "" for e in els]
        joined = "\n".join(texts)
        assert "林博文" in joined
        assert "DUPLICATE_FALLBACK" not in joined
        assert "罗氏诊断产品有限公司" in joined
        assert "工作积极认真" in joined
        assert any(e["kind"] == "heading" and "工 作 经 历" in e.get("text", "") for e in els)
        assert any(e["kind"] == "heading" and "自我评价" in e.get("text", "") for e in els)
        assert any(e["kind"] == "avatar" and (e.get("src") or "").startswith("data:image/") for e in els)


def test_import_docx_spatial_anchors_preserve_order_and_coords(tmp_path: Path):
    """Verify scrambled XML-order floating <wp:anchor> textboxes in Word map to exact A4 (x, y) coords."""
    app = _make_app(tmp_path)
    from PIL import Image

    portrait_buf = io.BytesIO()
    Image.new("RGB", (140, 180), (190, 205, 220)).save(portrait_buf, format="PNG")

    rels_xml = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdP1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/photo.png"/>
</Relationships>"""

    # Intentionally place "自我评价" and "工作经历" BEFORE "林博文" in XML order,
    # with real page-relative posOffset coordinates (EMU) — spatial parser MUST restore visual order!
    doc_xml = """<?xml version="1.0" encoding="UTF-8"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
            xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
            xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
            xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"
            xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <w:body>
    <w:p>
      <w:r>
        <w:drawing>
          <wp:anchor behindDoc="0" relativeHeight="251660000">
            <wp:positionH relativeFrom="page"><wp:posOffset>450000</wp:posOffset></wp:positionH>
            <wp:positionV relativeFrom="page"><wp:posOffset>8200000</wp:posOffset></wp:positionV>
            <wp:extent cx="6600000" cy="360000"/>
            <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
              <wps:wsp>
                <wps:cNvPr id="10" name="自我评价栏"/>
                <wps:spPr><a:solidFill><a:srgbClr val="596678"/></a:solidFill></wps:spPr>
                <wps:txbx><w:txbxContent>
                  <w:p><w:r><w:rPr><w:b/><w:sz w:val="26"/><w:color w:val="FFFFFF"/></w:rPr><w:t>自我评价</w:t></w:r></w:p>
                </w:txbxContent></wps:txbx>
              </wps:wsp>
            </a:graphicData></a:graphic>
          </wp:anchor>
        </w:drawing>
        <w:drawing>
          <wp:anchor behindDoc="0" relativeHeight="251659000">
            <wp:positionH relativeFrom="page"><wp:posOffset>450000</wp:posOffset></wp:positionH>
            <wp:positionV relativeFrom="page"><wp:posOffset>4500000</wp:posOffset></wp:positionV>
            <wp:extent cx="6600000" cy="1800000"/>
            <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
              <wps:wsp>
                <wps:cNvPr id="11" name="工作正文"/>
                <wps:spPr/>
                <wps:txbx><w:txbxContent>
                  <w:p><w:r><w:rPr><w:b/><w:sz w:val="21"/></w:rPr><w:t>2014.05-2015.05 罗氏诊断产品有限公司 实习生</w:t></w:r></w:p>
                  <w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:rPr><w:sz w:val="20"/></w:rPr><w:t>参与制定年度员工培训计划，完成培训成本核算与数据分析。</w:t></w:r></w:p>
                </w:txbxContent></wps:txbx>
              </wps:wsp>
            </a:graphicData></a:graphic>
          </wp:anchor>
        </w:drawing>
        <w:drawing>
          <wp:anchor behindDoc="0" relativeHeight="251658000">
            <wp:positionH relativeFrom="page"><wp:posOffset>450000</wp:posOffset></wp:positionH>
            <wp:positionV relativeFrom="page"><wp:posOffset>2600000</wp:posOffset></wp:positionV>
            <wp:extent cx="6600000" cy="360000"/>
            <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
              <wps:wsp>
                <wps:cNvPr id="12" name="教育背景栏"/>
                <wps:spPr><a:solidFill><a:srgbClr val="596678"/></a:solidFill></wps:spPr>
                <wps:txbx><w:txbxContent>
                  <w:p><w:r><w:rPr><w:b/><w:sz w:val="26"/><w:color w:val="FFFFFF"/></w:rPr><w:t>教育背景</w:t></w:r></w:p>
                </w:txbxContent></wps:txbx>
              </wps:wsp>
            </a:graphicData></a:graphic>
          </wp:anchor>
        </w:drawing>
        <w:drawing>
          <wp:anchor behindDoc="0" relativeHeight="251657000">
            <wp:positionH relativeFrom="page"><wp:posOffset>450000</wp:posOffset></wp:positionH>
            <wp:positionV relativeFrom="page"><wp:posOffset>700000</wp:posOffset></wp:positionV>
            <wp:extent cx="2400000" cy="500000"/>
            <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
              <wps:wsp>
                <wps:cNvPr id="13" name="姓名"/>
                <wps:spPr/>
                <wps:txbx><w:txbxContent>
                  <w:p><w:r><w:rPr><w:b/><w:sz w:val="48"/></w:rPr><w:t>林博文</w:t></w:r></w:p>
                </w:txbxContent></wps:txbx>
              </wps:wsp>
            </a:graphicData></a:graphic>
          </wp:anchor>
        </w:drawing>
        <w:drawing>
          <wp:anchor behindDoc="0" relativeHeight="251656000">
            <wp:positionH relativeFrom="page"><wp:posOffset>5800000</wp:posOffset></wp:positionH>
            <wp:positionV relativeFrom="page"><wp:posOffset>650000</wp:posOffset></wp:positionV>
            <wp:extent cx="1100000" cy="1450000"/>
            <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
              <pic:pic>
                <pic:blipFill><a:blip r:embed="rIdP1"/></pic:blipFill>
              </pic:pic>
            </a:graphicData></a:graphic>
          </wp:anchor>
        </w:drawing>
      </w:r>
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>
    </w:sectPr>
  </w:body>
</w:document>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/_rels/document.xml.rels", rels_xml)
        zf.writestr("word/media/photo.png", portrait_buf.getvalue())

    with TestClient(app) as client:
        resp = client.post(
            "/api/resumes/import-template?ext=docx&name=稳重单页10.docx",
            content=buf.getvalue(),
            headers={"Content-Type": "application/octet-stream"},
        )
        assert resp.status_code == 200
        tpl = resp.json()
        assert "空间坐标高保真转换" in tpl["description"]
        els = tpl["elements"]
        by_text = {e["text"]: e for e in els if e.get("text")}
        name_el = by_text["林博文"]
        edu_el = by_text["教育背景"]
        sum_el = by_text["自我评价"]
        exp_el = next(e for e in els if "罗氏诊断" in (e.get("text") or ""))
        ava_el = next(e for e in els if e["kind"] == "avatar")

        # True top-to-bottom visual Y ordering restored despite scrambled XML!
        assert name_el["y"] < edu_el["y"] < exp_el["y"] < sum_el["y"]
        assert name_el.get("slot") == "name"
        assert edu_el["fill"] == "#596678"
        assert edu_el["color"] == "#ffffff"
        # Mixed bold & normal inside the work textbox preserves **...** inline bold!
        assert "**2014.05-2015.05 罗氏诊断产品有限公司 实习生**" in exp_el["text"]
        assert "• 参与制定年度员工培训计划" in exp_el["text"]
        assert ava_el["x"] > 550 and ava_el["src"].startswith("data:image/")


def test_import_docx_grouped_banners_fillref_and_icon_skip(tmp_path: Path):
    """Verify Word grouped section banners (<wpg:wgp> with chOff=0, <wps:style><a:fillRef>, tiny icon)."""
    app = _make_app(tmp_path)

    doc_xml = """<?xml version="1.0" encoding="UTF-8"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
            xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
            xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
            xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup">
  <w:body>
    <w:p><w:r>
      <w:drawing>
        <wp:anchor behindDoc="0" relativeHeight="100">
          <wp:positionH relativeFrom="page"><wp:posOffset>450000</wp:posOffset></wp:positionH>
          <wp:positionV relativeFrom="page"><wp:posOffset>600000</wp:posOffset></wp:positionV>
          <wp:extent cx="2400000" cy="450000"/>
          <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
            <wps:wsp><wps:spPr/><wps:txbx><w:txbxContent>
              <w:p><w:r><w:rPr><w:b/><w:sz w:val="44"/></w:rPr><w:t>林博文</w:t></w:r></w:p>
            </w:txbxContent></wps:txbx></wps:wsp>
          </a:graphicData></a:graphic>
        </wp:anchor>
      </w:drawing>
      <!-- Grouped section banner with chOff=(0,0) and chExt==ext, style fillRef, and tiny 20px icon -->
      <w:drawing>
        <wp:anchor behindDoc="0" relativeHeight="200">
          <wp:positionH relativeFrom="page"><wp:posOffset>450000</wp:posOffset></wp:positionH>
          <wp:positionV relativeFrom="page"><wp:posOffset>4200000</wp:posOffset></wp:positionV>
          <wp:extent cx="6600000" cy="360000"/>
          <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup">
            <wpg:wgp>
              <wpg:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="6600000" cy="360000"/><a:chOff x="0" y="0"/><a:chExt cx="6600000" cy="360000"/></a:xfrm></wpg:grpSpPr>
              <wpg:grpSp>
                <wpg:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1800000" cy="320000"/><a:chOff x="0" y="0"/><a:chExt cx="1800000" cy="320000"/></a:xfrm></wpg:grpSpPr>
                <wps:wsp>
                  <wps:cNvPr id="21" name="梯形底"/>
                  <wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1800000" cy="320000"/></a:xfrm></wps:spPr>
                  <wps:style><a:fillRef idx="1"><a:srgbClr val="596678"/></a:fillRef></wps:style>
                </wps:wsp>
                <wps:wsp>
                  <wps:cNvPr id="22" name="小图标"/>
                  <wps:spPr><a:xfrm><a:off x="60000" y="60000"/><a:ext cx="190000" cy="190000"/></a:xfrm><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill></wps:spPr>
                </wps:wsp>
                <wps:wsp>
                  <wps:cNvPr id="23" name="标题字"/>
                  <wps:spPr><a:xfrm><a:off x="300000" y="20000"/><a:ext cx="1400000" cy="280000"/></a:xfrm></wps:spPr>
                  <wps:txbx><w:txbxContent>
                    <w:p><w:r><w:rPr><w:b/><w:sz w:val="26"/><w:color w:val="FFFFFF"/></w:rPr><w:t>工作经历</w:t></w:r></w:p>
                  </w:txbxContent></wps:txbx>
                </wps:wsp>
              </wpg:grpSp>
            </wpg:wgp>
          </a:graphicData></a:graphic>
        </wp:anchor>
      </w:drawing>
      <w:drawing>
        <wp:anchor behindDoc="0" relativeHeight="300">
          <wp:positionH relativeFrom="page"><wp:posOffset>450000</wp:posOffset></wp:positionH>
          <wp:positionV relativeFrom="page"><wp:posOffset>8000000</wp:posOffset></wp:positionV>
          <wp:extent cx="6600000" cy="600000"/>
          <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
            <wps:wsp><wps:spPr/><wps:txbx><w:txbxContent>
              <w:p><w:r><w:rPr><w:b/><w:sz w:val="20"/></w:rPr><w:t>工作描述：</w:t></w:r><w:r><w:rPr><w:sz w:val="20"/></w:rPr><w:t>负责大型分布式系统开发、高并发数据库调优与核心检索指标持续优化，推动线上延迟下降 60%。</w:t></w:r></w:p>
            </w:txbxContent></wps:txbx></wps:wsp>
          </a:graphicData></a:graphic>
        </wp:anchor>
      </w:drawing>
    </w:r></w:p>
    <w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>
  </w:body>
</w:document>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)

    with TestClient(app) as client:
        resp = client.post(
            "/api/resumes/import-template?ext=docx&name=分组标题测试.docx",
            content=buf.getvalue(),
            headers={"Content-Type": "application/octet-stream"},
        )
        assert resp.status_code == 200
        els = resp.json()["elements"]
        # 1) style fillRef trapezoid extracted with exact group-child width (~189px, NOT full 693px!)
        trap = next(e for e in els if e["kind"] == "rect" and e["fill"] == "#596678")
        assert 150 <= trap["w"] <= 220
        # 2) tiny 20px white icon shape skipped (no ugly white square!)
        assert not any(e["kind"] == "rect" and e["fill"] == "#ffffff" for e in els)
        # 3) white "工作经历" banner text present at child offset (not overwritten)
        work_hd = next(e for e in els if e.get("text") == "工作经历")
        assert work_hd["x"] > trap["x"]
        # 4) mixed bold prefix preserved in body
        desc = next(e for e in els if "负责大型分布式系统" in (e.get("text") or ""))
        assert "**工作描述：**" in desc["text"]


def test_resume_workspace_sqlite_persistence_roundtrip(tmp_path: Path):
    """Verify resume drafts & custom templates persist across restarts in SQLite without 5MB localStorage limit."""
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        doc_payload = {
            "id": "doc_test_1",
            "title": "国家电网定制简历",
            "templateId": "classic-tech-dual",
            "pageBg": "#ffffff",
            "themeColor": "#1e3a8a",
            "fontFamily": "sans-serif",
            "elements": [
                {"id": "el_1", "kind": "text", "name": "姓名", "x": 40, "y": 40, "w": 200, "h": 40, "text": "已保存用户姓名"},
            ],
        }
        r1 = client.put("/api/resumes/docs/doc_test_1", json=doc_payload)
        assert r1.status_code == 200
        assert r1.json()["saved"] is True

        tpl_payload = {
            "id": "tpl_custom_1",
            "name": "我的高级灰模板",
            "tag": "Word 导入",
            "elements": doc_payload["elements"],
        }
        r2 = client.put("/api/resumes/templates/tpl_custom_1", json=tpl_payload)
        assert r2.status_code == 200

        ws = client.get("/api/resumes/workspace").json()
        assert len(ws["docs"]) == 1
        assert ws["docs"][0]["elements"][0]["text"] == "已保存用户姓名"
        assert len(ws["custom_templates"]) == 1
        assert ws["custom_templates"][0]["name"] == "我的高级灰模板"

        assert client.delete("/api/resumes/docs/doc_test_1").json()["deleted"] is True
        assert client.delete("/api/resumes/templates/tpl_custom_1").json()["deleted"] is True
        ws2 = client.get("/api/resumes/workspace").json()
        assert ws2["docs"] == []
        assert ws2["custom_templates"] == []
