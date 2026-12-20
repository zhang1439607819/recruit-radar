"""Build the editable Word log from preserved screenshots and issue entries."""
from pathlib import Path
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT

root = Path(__file__).parent
d = Document()
section = d.sections[0]
section.page_width,section.page_height = Inches(8.5), Inches(11)
section.top_margin=section.bottom_margin=section.left_margin=section.right_margin=Inches(1)
for name,size in [('Normal',12),('Title',18),('Heading 1',16),('Heading 2',13),('Caption',10),('Header',10),('Footer',10)]:
    st=d.styles[name]
    st.font.name='Times New Roman'
    st.font.size=Pt(size)
    st.font.color.rgb=RGBColor.from_string('000000' if size>10 else '46566A')
    fonts=st.element.get_or_add_rPr().rFonts
    for k in list(fonts.attrib):
        if 'theme' in k.lower(): del fonts.attrib[k]
    fonts.set(qn('w:eastAsia'),'Hiragino Sans GB')
    st.font.italic=False
    st.paragraph_format.line_spacing=1.1
    st.paragraph_format.space_after=Pt(6)
    st.paragraph_format.space_before=Pt(10 if 'Heading' in name else 0)
    border=st.element.get_or_add_pPr().find(qn('w:pBdr'))
    if border is not None: border.getparent().remove(border)
section.header.paragraphs[0].text='求职雷达    Recruit_app                                      开发记录    2026 年 12 月 18 日'
p=section.footer.paragraphs[0]
p.alignment=1
field=OxmlElement('w:fldSimple')
field.set(qn('w:instr'),'PAGE')
p._p.append(field)

def picture(cell,key,caption,height):
    p=cell.paragraphs[0]
    p.alignment=1
    path = root / 'issues' / f'{key}.png'
    if path.is_file():
        p.add_run().add_picture(str(path), height=Inches(height))
    else:
        p.add_run('截图仅保留在本地')
    cell.add_paragraph(caption,'Caption').alignment=1

def issue(num,title,key,caption,items):
    d.add_heading(num+'    '+title,1).paragraph_format.page_break_before=True
    t=d.add_table(rows=1,cols=2)
    t.autofit=False
    for i,w in enumerate([3.05,3.45]):
        t.columns[i].width=t.cell(0,i).width=Inches(w)
        t.cell(0,i).vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.TOP
    picture(t.cell(0,0),key,caption,5.85)
    c=t.cell(0,1)
    for i,(label,body) in enumerate(items):
        p=c.add_paragraph() if i else c.paragraphs[0]
        p.style='Heading 2'
        p.add_run(label)
        c.add_paragraph(body)

d.add_heading('求职雷达开发问题记录',0)
d.add_paragraph('前四项记录 12 月 13 日的用户反馈。五张截图均来自修复前的实际操作。每条记录分别说明观察到的现象、可确认的原因、处理方法和验证范围。')
d.add_heading('01    党建岗分析前后只有相同的四项信息',1)
d.add_paragraph('岗位 224。点击 AI 解析后，页面只重复岗位、单位、地点和学历。数据库确认模型收到的就是这四行采集字段，原网页的职位详情没有进入请求。')
t=d.add_table(rows=1,cols=2)
picture(t.cell(0,0),'9bea42a3','图 1　解析前，输入框只有四行字段',4.05)
picture(t.cell(0,1),'fa6eb7a8','图 2　解析后，模型返回相同的四项',4.05)
d.add_heading('修复与验证',2)
d.add_paragraph('一键分析先读取职位正文，剔除导航和推荐岗位。只有基础字段时跳过模型。对国家大学生就业服务平台的真实页面复测，读到 269 个字符，发现专业代码、党员要求和岗位职责。概览与正文冲突时提示用户核对。')
issue('02','央行招聘公告读取失败，接口返回 422','16e396fd','图 3　岗位 211 的公告读取失败',[
('现象与复现','打开成方金信招聘公告并点击一键分析。GET /api/jobs/211/analysis 成功，POST /api/jobs/211/notice 返回 422。此时尚未调用模型。'),
('原因','同一公开链接在异步连接阶段报错，同步 HTTPS 请求返回 200。原接口将多种读取异常统一显示为 422。'),
('修复','央行网页改用工作线程读取，保留证书校验、超时与大小限制。只提取公告正文，分别提示网络故障、响应超时和正文问题。'),
('复测通过','本机接口返回 200，获得 3256 个字符。分别识别校招截止日 2026 年 12 月 30 日、社招截止日 2027 年 1 月 10 日。需选择相应批次后保存。')])
issue('03','DeepSeek 返回 200，本地分析接口返回 502','ef2cbb38','图 4　正文已加载，但模型分析失败',[
('现象','岗位 211。20:28:46 日志显示模型接口返回 200，随后本地 POST /api/jobs/211/analysis 返回 502。'),
('原因边界','原程序整体校验响应，一项格式异常就可能导致整批失败。旧日志未记录具体异常，无法断定该次故障是空内容、截断、超时还是字段错误。'),
('修复','逐项校验并核对原文，跳过异常项。区分空输出、截断、JSON 错误和超时。增加响应长度、结束原因和用量日志，不记录密钥。'),
('真实复测通过','经授权使用 deepseek-flash 调用一次。接口返回 200，得到 13 条有效结果，消耗 3100 tokens，未命中缓存。结果已保存。')])
issue('04','总行管培生详情只有五个字','2d9e44ea','图 5　原页面只提示正文过短或过长',[
('现象与原因','徽商银行岗位 205、206 来自不同转载渠道，职位详情均只重复“总行管培生”。旧程序按 60 字门槛直接报错。'),
('修复','区分仅重复标题、有效短文和抓取失败。仅有标题时展示网页概览并跳过模型，自动查找同单位、同岗位、相近发布日期的其他记录。'),
('复测通过','两条网页均返回 200，保留页面薪资、招聘人数、学历、地区和转载来源。岗位 205 找到同名记录 206。'),
('仍待核实','银行官网首页当时没有最新校招公告。未取得可确认同一批次的完整职责和截止时间。页面保留官网链接，不推定岗位已经截止。')])
d.add_heading('05    公告附件中的岗位要求如何补全',1).paragraph_format.page_break_before=True
d.add_paragraph('岗位 211 的网页给出了招聘流程和统一报名时间。各岗位的专业、人数和工作地点放在 Excel 附件中，只解析网页无法回答某个城市招多少人。')
d.add_heading('处理与复核',2)
d.add_paragraph('从公告中识别同站附件，读取 XLSX 工作表。仅对表内明确合并的纵向单元格补齐内容。选择岗位时同时保留附件链接、工作表名称和行号，以便用户核对。')
d.add_paragraph('实际使用“读取附件”接口得到 18 条明细，其中校招 10 条、社招 8 条。下表展示同一岗位代码跨三个城市的核对结果。')
t=d.add_table(rows=0,cols=4)
t.autofit=False
for col,w in zip(t.columns,[2.2,1.5,1.4,1.4]):col.width=Inches(w)
for i,items in enumerate([('校招岗位','工作地点','原表行号','招聘人数'),('X001 系统建设类','北京','6','8'),('X001 系统建设类','上海','7','13'),('X001 系统建设类','贵阳','8','2')]):
    row=t.add_row()
    for j,(cell,x) in enumerate(zip(row.cells,items)):
        cell.text=x
        p=cell.paragraphs[0]
        p.paragraph_format.space_before=Pt(5)
        if j>1:p.alignment=2
        el=OxmlElement('w:shd')
        el.set(qn('w:fill'),'DCE6F2' if not i else ('F2F5F8' if i%2 else 'FFFFFF'))
        cell._tc.get_or_add_tcPr().append(el)
d.add_paragraph('来源为成方金融信息技术服务有限公司 2027 年度公开招聘岗位信息表，工作表“校园招聘-岗位信息表”。','Caption')
d.add_heading('使用限制',2)
d.add_paragraph('同名岗位只是线索，不能证明是同一批次。选择附件行后先核对工作地点、报名对象及表尾备注，再决定是否分析。单行文本不会自动包含公告中的通用条件。该版本仅列出其他附件的链接。第 7 页记录了后续格式扩展。')
d.add_heading('后续记录方式',2)
d.add_paragraph('每次新增问题时保留原始截图、岗位编号、触发操作和必要日志。未查明原因时标为待定位。解决后补写修改位置、验证步骤、结果和遗留限制。真实调用与模拟测试分开记录。')
d.add_heading('06    字段齐全不等于正文可供分析',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 14 日，V1.2.3。数据源包括国家大学生就业服务平台与中国人民银行。以下为开发复测中发现的问题。')
d.add_heading('问题一　仅有标题的职位仍能达到 50 分',2)
d.add_paragraph('徽商银行总行管培生（岗位 205）的名称、单位、地区、学历、专业和链接合计 50 分。然而网页在职位详情中只重复了岗位名称。现在先判断是否有新增的实质内容，只有标题时不发起付费请求。')
d.add_heading('问题二　公告背景文字被当成岗位条件',2)
d.add_paragraph('成方金信公告（岗位 211）中的“本科专业目录”并未指定岗位学历，“落实工作单位”描述的是毕业生状态。初版误计了学历和职责分。现已排除这两种表述，并保留校招、社招两条带批次的截止日期。')
d.add_heading('处理方法与验证',2)
d.add_paragraph('详情页展示每项得分和依据。正文不足或低于 50 分时，保留本地解析和历史结果，阻止新增付费调用。50 至 79 分时先提示补全。达到 80 分且正文有效、无已识别冲突时，可继续一键分析。')
d.add_paragraph('岗位 211 的已存公告得分为 45 分。测试用例加入模拟的具体岗位、城市、职责与学历后升至 90 分。该结果验证了规则变化，不代表模型准确率。')
d.add_heading('可复现的检查步骤',2)
d.add_paragraph('打开岗位 211，展开评分依据，核对两条截止日期。点击读取附件，选择一个岗位并填入正文，检查分值和待核实项目。仅查看评分不会向模型发送内容。')
d.add_paragraph('测试位置为 backend/tests/test_quality.py。新规则通过本地自动化测试，本轮没有调用付费模型。评分仍依赖规则，后续需用更多来源的人工标注样本校准。')
d.add_heading('07    中文 PDF 字序错乱导致日期无法识别',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 14 日，V1.2.4。来源为本地制作的招聘公告测试样本，文件包含报名时间和一张岗位表。')
d.add_heading('如何发现',2)
d.add_paragraph('同一份 Word 公告转为 PDF 后，首版读取结果把“报名截止时间”拆成了“名截止”和“报 时间”，日期数字与年月日之间也出现了空格。虽然接口返回了文字，系统却无法稳定定位报名时间。')
d.add_heading('原因与修复',2)
d.add_paragraph('页面显示顺序与 PDF 内部文字存储顺序可能不同。改为优先按横纵坐标重组字符，只有单页没有读到文字时才尝试备用提取方式。每页保留原始页码，便于回到原件核对。')
d.add_heading('验证与回归测试',2)
d.add_paragraph('复测得到“网上报名截止时间：2027年3月20日”。该日期与测试 Word 文件一致。另用一份两页样本验证首张空白页不会导致后续页码前移。')
d.add_paragraph('测试 Word 表格可按岗位行读取。岗位 211 的原始 XLSX 与转换后的 XLS 各提取 18 条。浏览器测试验证了导入、追加至已有正文、重复追加提示以及手机端布局。')
d.add_heading('仍需人工核对',2)
d.add_paragraph('扫描件暂不执行 OCR。双栏、跨页表格和图片文字仍可能缺失或错位。旧版 DOC 在当前 Mac 上通过 textutil 提取纯文本，不保留表格结构。导入后先核对日期、工作地点和报名批次，再决定是否发送给模型。')
d.add_paragraph('复测入口为 backend/tests/test_attachments.py 和 web/smoke.py。本轮未调用付费模型。')
d.add_heading('08    提取失败也可能消耗 Token',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 14 日，V1.2.5。复盘第 3 页记录的 502 问题时发现，模型服务返回 200 后，本地仍可能拒绝格式异常的结果。只累计成功保存的结果会漏记用量。')
d.add_heading('为何不能直接累加历史结果',2)
d.add_paragraph('同一岗位重复分析会覆盖上一份结果，同一篇公告又可能跨岗位复用。旧库保留的 6 份结果无法还原请求次数和实际账单，因此仅用于复核。新版从启用时开始逐次记录请求。')
d.add_heading('修复与验证',2)
d.add_paragraph('服务端区分模型请求、缓存命中、本地规则、质量拦截和网页读取。即使响应无法解析，只要服务商返回了用量，就计入已知消耗。未返回用量时保留未知状态。')
d.add_paragraph('模拟测试发起 3 次模型请求。成功请求使用 100 tokens，一次空回复报告 48 tokens，另一次空回复未提供用量。页面应显示已知 148 tokens、1 次用量未知。另一次缓存命中和一次拦截没有计入请求次数。以上均为模拟值。')
d.add_heading('复核结果怎样使用',2)
d.add_paragraph('进入系统设置中的监控与评测，选择已保存的岗位分析，对照原文逐项标记，并补记遗漏事实数。当前版本的复核按模型汇总精确率、召回率与 F1。本地规则单列。无样本时不展示分数。')
d.add_paragraph('结果更新后，旧版本的复核不再计入当前汇总。32 项后端测试通过，手机宽度下已验证保存复核流程。本轮未请求付费模型。')
d.add_heading('09    简历解析如何避免误传和错误覆盖',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 14 日，V1.3。项目可在局域网访问，尚未隔离不同用户。简历含有联系方式及个人经历，不能直接复用公告结果的共享存储方式。')
d.add_heading('导入与隐私检查',2)
d.add_paragraph('文件由当前项目后端提取，不将原件写入应用数据库。对常见手机号、邮箱、证件号及部分带标签的个人信息做规则遮盖。用户应在本机核对文本，删除仍可识别个人的信息。只有确认后才发送给模型。')
d.add_heading('避免误填与覆盖',2)
d.add_paragraph('模型返回的候选值必须能在简历正文中找到。页面只默认勾选空白字段，用户可调整后填入、修改和保存。未保存时切换页面会提示。画像保存在当前站点的浏览器存储中，共享设备上仍须注意清除。')
d.add_heading('复测结果',2)
d.add_paragraph('使用虚构简历测试导入、遮盖和技能识别。模拟模型故意添加简历中没有的院校和技能，系统均予以过滤。未确认或未按规则遮盖的输入未触发模型调用。未使用真实简历或付费接口。')
d.add_paragraph('在手机宽度下导入文本，填写意向城市，取消离开后保留草稿。保存并刷新后可读到画像，原始简历文本框为空。清除并再次刷新，确认意向城市不再显示。')
d.add_heading('仍需核对',2)
d.add_paragraph('规则无法保证所有身份信息都能被遮盖。原文中出现某项技能也不代表本人熟练掌握。学校、学历和毕业年份可能来自不同教育阶段，需在保存前人工确认。')
d.add_heading('10    如何避免把信息缺失误判为不符合',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 14 日  ·  V1.4 个性化推荐  ·  已完成本地复测')
d.add_heading('发现的问题',2)
d.add_paragraph('同一份虚拟简历遇到两类公告。一类列出专业、学历和技能，另一类只提供单位、城市和校招标题。若把没写的要求都视为不符合，可能漏掉值得进一步查看的岗位。')
d.add_paragraph('“前端开发工程师”和“后端开发工程师”有共同的后缀。只看这个后缀会误判岗位方向。技能匹配也有类似问题，例如 Java 是 JavaScript 的一部分。')
d.add_heading('处理方法',2)
d.add_paragraph('在浏览器中按岗位方向、文本相似度、技能和求职偏好计算分数。移除过于宽泛的方向词“开发工程师”，匹配英文技能时检查单词边界。')
d.add_paragraph('信息不足时列为待核实。只有明确的学历门槛或限定届别与画像冲突时，才在单独的列表中展示。多岗位公告中指向其他岗位的解析结果不参与打分。')
d.add_heading('复测结果',2)
d.add_paragraph('导入林知远的虚拟 PDF 简历，填写上海、杭州并保存。测试库中的工行软件开发中心校招公告得到 46 分，其中方向 14 分、文本 7 分、城市 15 分、届别和招聘类型各 5 分。学历仍显示待核实。')
d.add_paragraph('从推荐页打开岗位并保存后，测试备注保持原样。发送预览没有包含该备注或虚拟姓名。使用模拟响应验证了未授权不调用、正常返回和格式异常三种情况。')
d.add_heading('使用边界',2)
d.add_paragraph('分数用于比较当前候选岗位。信息较少的公告可能得分偏低。建议补全正文后重新查看推荐，并以原公告为准。')
d.add_heading('11    同义岗位漏检与行为反馈偏差',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 14 日  ·  V1.5 语义混排  ·  已完成本地复测')
d.add_heading('问题复现',2)
d.add_paragraph('意向填写“反洗钱”时，“可疑交易监测岗”与意向没有重合的字词，基础排序将它过滤掉。若直接用所有收藏岗位推断偏好，刚收藏的岗位还会给自己加分。')
d.add_heading('处理方法',2)
d.add_paragraph('用 27 个职业概念表示意向和岗位，计算向量的余弦相似度。达到阈值后，取语义分与原文本分中较高的一项。对过宽的词缩小匹配范围，避免把“机器学习研究员”归入投资研究方向。')
d.add_paragraph('按想投、已投递和已忽略三类状态调整相似岗位的得分，剔除岗位自身的贡献。最多加减 5 分。用户可以关闭行为偏好，也可以切回基础排序。')
d.add_heading('对比测试',2)
d.add_paragraph('使用 12 组意向和 32 个模拟岗位，每组标注两个相关岗位。关闭行为偏好，保留默认方向筛选。基础排序在前三名中找回 14 个相关岗位，语义混排找回 22 个，召回率分别为 58.3% 和 91.7%。两种方法的首个相关岗位都排在第一。')
d.add_paragraph('已检查收藏自身不加分、相反反馈抵消、分值上限和学历冲突分流。虚拟简历导入、手机端排序切换、偏好开关及备注保留通过浏览器复测。')
d.add_heading('尚未覆盖的情况',2)
d.add_paragraph('“翻译”仍漏掉“英文译审”，“临床医生”仍漏掉“内科医师”。当前向量依赖人工词表。样例结果仅适合回归测试，实际推荐效果还需根据真实公告和独立标注评估。')

d.add_heading('12    多路召回中的方向漂移与评测集词面泄露',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 16 日  ·  V1.6 多路召回与独立评测集  ·  已完成本地复测')
d.add_heading('发现的两个真实问题',2)
d.add_paragraph('问题一（非方向多路共振导致排序漂移）：V1.6 初版引入方向/语义、技能、城市和公告完整度四路召回与 RRF 融合后，在 20 组评测中发现 q18（数据库管理 DBA）的 NDCG@5 反而由 1.000 降至 0.920。一条 Java 后端开发岗位虽未命中语义/方向召回，却凭借通用技能 MySQL、目标城市和高完整度公告拿到了多路 RRF 加分，排到了真实 DBA 岗位之前。')
d.add_paragraph('问题二（评测集词面泄露）：初版评测集在专业和职责字段中直白包含了查询词，导致基础词面规则的 Recall@3 虚高达 96.3%，掩盖了不同召回策略在同义表述和词表外方向上的真实差距。')
d.add_heading('解决策略与实现',2)
d.add_paragraph('在 backend/app/pipeline/retrieval.py 中改为方向门控 RRF：仅当语义/方向召回通道实际命中时，才给予多路召回共振加分（最高 6 分），防止跨方向高完整度岗位仅靠城市和单一通用技能抢占前列。')
d.add_paragraph('在 backend/app/pipeline/eval_dataset.json 建立 21 组候选人意图 × 58 条多来源岗位的独立分级相关性（0/1/2）评测集，涵盖 7 组词表外方向（翻译、临床医生、烟草工艺、生物医药、新能源、5G 通信及极端零重合样本天文观测）、公告质量差异样本和博士/往届硬冲突负例，在 eval_benchmark.py 中统一统计 Recall@K、MRR@3、NDCG@5 及分来源召回率。')
t=d.add_table(rows=0,cols=6)
t.autofit=False
for col,w in zip(t.columns,[1.65,0.9,0.9,0.95,1.0,1.1]):col.width=Inches(w)
for i,items in enumerate([
    ('推荐策略','Recall@3','Recall@5','MRR@3','NDCG@5','OOV R@3'),
    ('基础规则 (V1.4)','70.2%','71.4%','80.9%','73.6%','71.4%'),
    ('词表混排 (V1.5)','86.9%','88.1%','95.2%','89.7%','71.4%'),
    ('多路精排 (V1.6)','96.4%','97.6%','100.0%','98.2%','92.9%'),
]):
    row=t.add_row()
    for j,(cell,x) in enumerate(zip(row.cells,items)):
        cell.text=x
        p=cell.paragraphs[0]
        p.paragraph_format.space_before=Pt(5)
        if j>0:p.alignment=2
        el=OxmlElement('w:shd')
        el.set(qn('w:fill'),'DCE6F2' if not i else ('F2F5F8' if i%2 else 'FFFFFF'))
        cell._tc.get_or_add_tcPr().append(el)
d.add_paragraph('来源：backend/app/pipeline/eval_benchmark.py（v1.6-heldout-1.2，离线模拟数据集，关闭历史偏好，排除硬冲突）。','Caption')
d.add_heading('已识别边界',2)
d.add_paragraph('评测集中故意保留了一组完全零字符重合的跨概念样本（“天文观测”对应“射电望远镜阵列信号反演工程师”）。离线 128 维编码器未能召回该条，说明纯离线子词编码仍有语义上限，需要按需启用预训练 BGE 神经网络模型进一步补足。')

d.add_heading('13    可插拔向量缓存、增量更新与评测看板闭环',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 16 日  ·  V1.6 工程架构与前端可解释看板  ·  已完成端到端回归')
d.add_heading('面临的工程问题',2)
d.add_paragraph('若每次进入「为你推荐」都重算全库岗位向量，延迟会随入库岗位增长线性上升；若直接强绑定第三方 Embedding API 或重量级 PyTorch 依赖，在离线或未配置密钥的本机环境中会导致服务不可用或产生意外费用。')
d.add_heading('架构策略与落地',2)
d.add_paragraph('可插拔编码与优雅降级（backend/app/pipeline/embeddings.py）：通过 EMBEDDING_PROVIDER 支持 bge（可选本地 fastembed / sentence-transformers，如 BAAI/bge-small-zh-v1.5）、openai（显式配置的 /v1/embeddings 接口）和零依赖默认回退 hybrid-local-v1.6（40 职业概念 + 88 维字符 2/3-gram 符号哈希，共 128 维 L2 归一化）。回退原因在界面如实展示，默认运行零费用。')
d.add_paragraph('增量二进制向量缓存（job_embeddings 表）：以 (job_id, model_id) 为主键、SHA-256 content_hash 为变更指纹、IEEE-754 float32 BLOB 存储（128 维仅 512 字节/条）。仅对新增或公告解析变更的岗位增量重算，删除岗位时经外键 CASCADE 自动清理。')
d.add_paragraph('解释日志与反馈闭环：POST /api/recommendations/rank 将匿名汇总（候选数、各路召回数、缓存命中、耗时、Top5 原因）写入 recommendation_logs，不记录姓名、简历或求职备注。详情页提供「准确 / 不太匹配」反馈按钮写入 recommendation_feedback，并在「系统设置 → 监控与评测」新增 V1.6 评测与向量缓存看板。')
d.add_heading('验证结果与后续限制',2)
d.add_paragraph('后端 41 项测试全部通过，验证了冷启动编码、二次 100% 缓存命中、单岗位变更仅 1 次增量重算、删除级联清理、方向门控、反馈落库和看板汇总。前端 npm test、npm run evaluate（Recall@3 100.0%、NDCG@3 99.3%）、npm run build 及 Chrome 320px/390px/1366px 浏览器回归全部通过，本轮未调用付费模型。')
d.add_paragraph('当前局限：本机未预装 fastembed/sentence-transformers 时默认走离线 128 维编码器；多用户隔离与线上点击转化日志仍待后续版本扩展。')

d.add_heading('14    岗位库存偏少根因定位、宽进严出扩容与 V1.7 闭环',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 16 日  ·  V1.7 数据扩容、Pairwise LTR 与跨岗位对比  ·  已完成实测与回归')
d.add_heading('根因诊断',2)
d.add_paragraph('用户反馈站点整体数据量偏少（原库存 245 条）。排查数据库与采集日志后定位到三大瓶颈：（1）采集与偏好耦合过早，filters.py 在入库前用 preferred_locations 硬丢弃了国聘 97%（153 抓仅留 4）与 NCSS 87% 的合法全国岗位；（2）国聘与 NCSS 仅抓前 2 页，未开启国聘应届校招专线（is_graduates=True）及 NCSS 分省 areaCode 定向分页；（3）国资委官网偶发 502 缺少重试，且官方公告附件（如央行成方金信 18 岗表格）在主列表中仅占 1 条。')
d.add_heading('扩容与 V1.7 AI 升级策略',2)
d.add_paragraph('1. 宽进严出解耦（filters.py / digest.py）：采集入库阶段仅拦截负向噪音词，全量保留全国有效岗位入库；preferred_locations 与 preferred_categories 改为作用于微信简报推送与推荐排序加权，兼顾高数据量与低打扰推送。')
d.add_paragraph('2. 深度分页与容错：国聘网改为 6 页常规 + 4 页应届校招专线 + 关键词检索；NCSS 改为 5 页全职 + 河南/陕西/山东/重庆 4 省 areaCode 定向分页 + 行业检索；烟草、河南、重庆人社扩展第 2 页；国资委新增 502/503/504 退避重试。')
d.add_paragraph('3. 公告一拆多展开（POST /api/jobs/{id}/expand）：支持在附件面板一键将表格中的多条岗位明细展开为独立可追踪岗位，幂等入库并立即进入向量缓存和推荐池。')
d.add_paragraph('4. Pairwise LTR 权重校准与跨岗位对比（ltr.py / recommend.py）：基于用户投递与显式反馈，采用 L2 先验锚定的成对逻辑回归校准 8 维特征权重（防小样本过拟合）；并在「为你推荐」新增 2–3 岗横向对比矩阵与需确认的 AI 对比决策建议。回归测试中发现常驻 DOM 的第二处 dialog 会触发无障碍定位冲突，改为按需条件挂载后解决。')
d.add_heading('实测扩容与回归结果',2)
t=d.add_table(rows=0,cols=4)
t.autofit=False
for col,w in zip(t.columns,[2.1,1.45,1.45,1.5]):col.width=Inches(w)
for i,items in enumerate([
    ('统计维度','扩容前','扩容后','变化'),
    ('在库有效岗位总数','245 条','930 条','+685 条 (3.8×)'),
    ('国聘网单次入库留存','4 / 153 条','524 / 527 条','+519 条新增'),
    ('NCSS 单次入库留存','22 / 124 条','126 / 126 条','+121 条新增'),
    ('7 天内临近截止岗位','5 条','18 条','+13 条'),
]):
    row=t.add_row()
    for j,(cell,x) in enumerate(zip(row.cells,items)):
        cell.text=x
        p=cell.paragraphs[0]
        p.paragraph_format.space_before=Pt(5)
        if j>0:p.alignment=2
        el=OxmlElement('w:shd')
        el.set(qn('w:fill'),'DCE6F2' if not i else ('F2F5F8' if i%2 else 'FFFFFF'))
        cell._tc.get_or_add_tcPr().append(el)
d.add_paragraph('来源：2026-12-16 13 个实测数据源并发采集（耗时 16 秒，13/13 成功；930 条向量缓存增量同步耗时 107 ms）。','Caption')
d.add_paragraph('后端 44 项测试全部通过；前端 npm test、npm run build 及 930 岗副本上的 Chrome 320px/390px/1366px 浏览器回归全部通过，未触发收费模型调用。')

d.add_heading('15    跨岗位多选交互修复、对比分数对齐与界面视觉升级',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 16 日  ·  V1.7.1 前端体验重构与交互验收  ·  已完成视觉巡检与全端回归')
d.add_heading('用户反馈与问题根因',2)
d.add_paragraph('用户实测反馈两点核心体验问题：（1）在「为你推荐」无法顺畅勾选 2–3 个岗位发起横向对比；（2）整体前端视觉层次偏平、信息密度与操作反馈不够清晰。')
d.add_paragraph('排查定位到四处具体根因：（1）初版「对比」按钮体积极小且塞在收藏图标下方，点击后卡片本身缺乏明显选中态；（2）已选提示栏固定在列表最上方，向下滚动浏览岗位后完全看不到已选进度和「横向对比」入口；（3）全局样式对 dialog 统一设置了右侧 465px 抽屉尺寸与 height:100%，导致横向对比弹窗被挤压成窄抽屉且底部出现大块空白，同时全局 button:hover 覆盖了「✓ 已选」按钮的蓝底样式；（4）POST /api/recommendations/compare 原先仅对选中的 2–3 条岗位单独跑 rank_candidates，因候选池 IDF 与 RRF 排名依赖全池统计，导致弹窗内的匹配分与推荐列表相差 1–3 分。')
d.add_heading('优化策略与修复',2)
d.add_paragraph('1. 多选与对比交互重构（web/src/Recommended.vue）：每张推荐卡片右侧提供独立「对比 / ✓ 已选」显式切换按钮及整卡蓝色高亮边框；新增底部吸底深色悬浮对比坞（.compare-dock），实时展示已选岗位胶囊（支持单条移除、一键清空）与「横向对比」主按钮；对比弹窗改为居中宽模态框（.rec dialog.cmp-dialog，自适应 fit-content 高度），按列展示最高匹配/最早截止/信息最全徽章、匹配分、完整度与待核实项。')
d.add_paragraph('2. 对比分数全池一致性修复（backend/app/api/recommend.py）：compare_jobs 改为先加载与主推荐流一致的全量候选池与反馈历史（并补齐已投/忽略的目标岗位），按当前前端所选 strategy 与 personalize 跑完排序后再切片提取待对比岗位，确保推荐卡片与对比矩阵内的匹配分 100% 一致。')
d.add_paragraph('3. 现代 SaaS 界面视觉升级（web/src/style.css、Recommended.vue、Match.vue、Monitor.vue）：引入浅灰画布（#f8fafc）与白色高对比卡片层级、柔和阴影与圆角体系、分级色彩匹配分徽章（高/中/低三档）、更清晰的顶部导航与分段策略切换器、移动端 320px/390px 零横向溢出自适应排版。')
d.add_heading('验证结果',2)
d.add_paragraph('通过 Playwright 真实渲染截取首页工作台、推荐多选悬浮坞、居中宽对比弹窗三组高分辨率截图人工逐帧核验，确认「✓ 已选」实心蓝底、弹窗紧凑高度、以及推荐流与对比弹窗分数完全一致；后端 44 项 pytest、前端 vitest/tsc/vite 构建及 Chrome 1366px/390px/320px 端到端回归全部通过。')

d.add_heading('16    零费用公告批量补全、异步传输断连定位与笔面试备考工作台',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 17 日  ·  V1.8 数据补全、备考工作台、投递漏斗与容器化交付  ·  已完成实测与全端回归')
d.add_heading('发现的真实问题',2)
d.add_paragraph('1. 非国聘源元数据稀疏：本地 930 条在库岗位中，仅国聘网（588/588）自带截止日期，而 NCSS、国资委、国家烟草、央行金科、中行及各省人社官网共计 338 条缺少截止日期且尚未解析正文，逐条手动点开分析效率过低。')
d.add_paragraph('2. 跨源批量补全实测中暴露出两大工程问题：（a）初版按入库时间倒序选取待补全岗位，导致高产的 NCSS 单源占满整批 25 条配额，饿死了人社、银行、烟草和国资委公告；（b）在 Python 3.10 + macOS 环境下，analysis.py 的 fetch_notice 使用 httpx.AsyncClient 时，国资委/烟草/河南人社/中行/重庆人社 12 条官网公告出现 100% 连接断开（Server disconnected / ConnectError），仅央行走同步线程回退的 3 条成功。')
d.add_paragraph('3. 详情抽屉与投递后闭环体验：右侧抽屉此前只能点击右上角 × 关闭，无法点击左侧遮罩收起；岗位收藏/投递后缺少面向该岗位考纲、简历对齐与高频追问的备考辅助及离线表格导出。')
d.add_heading('解决策略与 V1.8 落地',2)
d.add_paragraph('1. 公告读取传输自动回退（backend/app/pipeline/analysis.py）：为 fetch_notice 补充标准浏览器请求头，保留白名单域名、TLS 证书校验与禁止任意跳转；当 httpx.AsyncClient 触发 RemoteProtocolError / ConnectError / ConnectTimeout 时自动回退至 asyncio.to_thread(httpx.Client) 同步传输。实测 25 条跨源官网公告批量抓取失败率从 100%（12/12 失败、15.1 秒）降至 4%（1/25 失败、1.97 秒，提速 7.6 倍），且同时修复了单岗位一键分析对上述官网的读取问题。')
d.add_paragraph('2. 零费用跨源轮询批量补全（backend/app/pipeline/enrichment.py、POST /api/jobs/enrich）：优先处理「想投/已投」岗位，再按数据源轮询均衡选取未解析/缺截止公告，本地规则提取已核验事实并安全回填无歧义截止日期（绝不覆盖已有模型分析），随后增量同步向量缓存。监控页新增覆盖率卡片与一键补全按钮。')
d.add_paragraph('3. 证据溯源笔面试备考工作台（backend/app/pipeline/prep.py、web/src/PrepKit.vue）：针对 9 类招录赛道（电网/银行金科/三大运营商/烟草/央国企研发/AI算法/公考/事业编/教资），本地零费用生成简历对齐建议、考点大纲、关联公告事实的高频追问与投递核对表，支持一键写入求职备注、导出 Markdown 及经 PII 脱敏预览确认后的 AI 精修。')
d.add_paragraph('4. 交互与工程交付增强：右侧详情抽屉与对比弹窗新增防拖选误触的点击遮罩自动收起（Drawer.vue / Recommended.vue）；「我的投递」新增投递漏斗汇总条、一键推进「标记已投」及防公式注入的 UTF-8 BOM CSV / Markdown 导出（GET /api/jobs/export）；补充多阶段 Dockerfile、docker-compose.yml 与 macOS launchd 常驻脚本。')
d.add_heading('验证结果',2)
d.add_paragraph('后端 47 项 pytest（含 V1.8 批量补全不覆盖模型分析、CSV 公式防注入导出、备考赛道识别与 PII 脱敏专项测试）全部通过；前端 npm test、npm run build 及 Chrome 1366px/390px/320px 端到端回归（含点击遮罩关闭抽屉与抽屉内生成备考方案校验）全部通过；实测零费用补全在本地库新增 27 条已解析公告与 6 条已核验截止日，未触发收费模型调用。')

d.add_heading('17    基于 Canvas 的单页 A4 在线简历工坊与自定义模板系统',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 17 日  ·  V1.9 在线简历编辑器（参考 CanvasEditor）  ·  已完成视觉巡检与全端回归')
d.add_heading('需求背景与工程设计',2)
d.add_paragraph('用户希望参考开源项目 WindRunnerMax/CanvasEditor，在求职雷达内直接提供所见即所得的在线简历编辑器，并支持引入自定义简历模板。')
d.add_paragraph('为避免引入重型第三方富文本依赖或触发跨浏览器分页错位，基于 HTML5 Canvas 2D + 轻量场景图自研了严格单页 A4（794×1123，支持 HiDPI 2× 渲染）的在线简历工坊（web/src/resume/types.ts、renderer.ts、templates.ts、store.ts、ResumeStudio.vue）：')
d.add_paragraph('1. 直接操控与中文输入体验：实现点击选中、8 向手柄缩放、拖拽智能磁吸对齐辅助线、图层排序与锁定、50 步撤销/重做历史栈及常用快捷键（⌘Z/⌘⇧Z/⌘C/⌘V/⌘D/方向键微调）；双击文本块在画布精准坐标弹出原位透明输入框，完美兼容 macOS/Windows 原生中文 IME 输入法。')
d.add_paragraph('2. 内置模板库与自定义模板引入：内置 4 套面向校招与央国企的精排 A4 模板（经典双栏技术研发、清雅蓝条央国企校招、极简黑白学术算法、现代卡片全栈），支持将当前画布一键「存为自定义模板」、导入/粘贴/导出 JSON 模板文件（带完整 Schema 校验与错误提示），并支持多版本简历切换与一键同步「个人中心」画像。')
d.add_paragraph('3. 视觉巡检发现与修复：Playwright 真实截图巡检中发现，从双栏窄侧栏模板切换至单栏宽通栏模板时，多行换行联系方式会轻微超出单行标题栏高度；在 applySlotsToElements 中新增窄栏/宽栏语义槽位自适应折行（自动在换行与「｜」分隔之间转换），并提升证件照占位对比度。')
d.add_heading('验证结果',2)
d.add_paragraph('前端 TypeScript 类型检查、Vite 生产构建及 Chrome 1366px/390px/320px 端到端回归（覆盖 7 项导航移动端零横向溢出、模板切换、元素插入与 JSON 自定义模板粘贴导入校验）全部通过，2× 高清 PNG 与单页 A4 PDF 打印导出均在浏览器本地完成，简历数据与证件照不上传任何服务器。')

d.add_heading('18    已截止岗位过滤清理、Word/PPT 模板导入与矢量 PDF 清晰度修复',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 17 日  ·  V1.9.1 数据保鲜、多格式简历模板导入与矢量导出  ·  已完成全端测试与验证')
d.add_heading('用户反馈与根因定位',2)
d.add_paragraph('1. 过时岗位污染列表：本地库已有 10 条已过截止日期的历史岗位仍混杂在首页与「岗位探索」中，缺少默认隐藏、采集拦截和一键安全清理机制。')
d.add_paragraph('2. 简历模板格式受限：初版仅支持 JSON 模板，但求职者日常从网络或学校获取的多为 Word（.docx）或 PowerPoint（.pptx）简历模板。')
d.add_paragraph('3. 导出 PDF 文字模糊：初版 printResumeSinglePagePdf 将整页 Canvas 光栅化为 2× PNG 图片后嵌入打印页，导致在 PDF 阅读器放大后文字发虚且无法选中复制、不利于网申系统（ATS）解析。')
d.add_heading('解决策略与实现',2)
d.add_paragraph('1. 过期岗位全链路治理（filters.py / repository.py / jobs.py / App.vue）：采集过滤层新增 drop_expired=True 自动拦截已截止公告；列表查询默认隐藏已截止岗位（GET /api/jobs?include_expired=false），同时在「我的投递」保留用户已追踪记录；新增「显示已截止（N）」复选框与「清理已截止」一键按钮（DELETE /api/jobs/expired?keep_tracked=true，自动保护想投/已投记录）。')
d.add_paragraph('2. 内存级 Word (.docx) & PPT (.pptx) 模板解析器（backend/app/pipeline/resume_import.py、POST /api/resumes/import-template）：.pptx 使用 Python 标准库 zipfile + defusedxml（防 XXE 注入、零新增依赖）按 EMU 真实空间坐标映射第一页幻灯片的色块、标题、文本框、表格与图片至 A4 794×1123 画布；.docx 使用 python-docx 自动识别双栏表格简历与单栏文档，保留分节标题、底色、照片并自动适配单页高度；上传文件仅在内存解析、最大 6 MB、绝不落盘。')
d.add_paragraph('3. 矢量级 PDF 与 3× 高清 PNG 导出（web/src/resume/renderer.ts）：重写 printResumeSinglePagePdf 为 buildVectorPrintHtml，按画布精确像素坐标生成纯 HTML/CSS 矢量单页 A4 打印文档（启用 print-color-adjust: exact 与严格 HTML 转义），导出 PDF 无限放大不发虚且文字完全可选中复制；同时将 PNG 导出提升至 3× Retina（2382×3369）。')
d.add_heading('验证结果',2)
d.add_paragraph('新增 test_v19_expired_and_resume_import.py，后端 50 项 pytest 全部通过（含真实构造双栏 .docx 与 A4 OOXML .pptx 导入测试、过期岗位过滤与保护已追踪记录清理校验）；前端 npm test、vue-tsc/vite 构建及 Chrome 1366px/390px/320px 端到端回归全部通过。')
d.add_paragraph('后续根据用户实测对比真实 PPT 简历（11-高级灰简历.pptx）与导入效果截图，进一步定位并一次性修复了 5 处高保真还原缺陷：（1）导入新 PPT/Word 模板时默认不再用旧模板槽位覆盖原文字，且语义槽位仅唯一绑定至宽正文块，彻底消除「本科」「市场部实习生」等小标签被大段经历覆盖重叠的错位；（2）支持提取形状图片填充（<a:blipFill>）、修正以 /ppt/media/ 开头的 .rels 路径、解包 <mc:AlternateContent> 并通过 Pillow 自动压缩大图，完整还原右上角证件照且支持点击/双击一键替换，若原 PPT 无图且右上角空白则自动补充可编辑证件照占位框；（3）解析 ppt/theme/theme1.xml 及 lumMod/lumOff/tint/shade 还原高级灰分节横条与主题色，不再强加左侧竖条；（4）按 1pt=12700 EMU 精确比例换算字号并居中渲染单行浅底标题栏。')
d.add_paragraph('随后针对用户实测 Word 模板（稳重单页10.docx）先后定位并解决四层根因：（1）初版用 python-docx 的 Paragraph.text/doc.tables 完全漏掉浮动文本框（<w:txbxContent>）与内容控件（<w:sdt>），导致只剩 1 张照片；（2）按 XML 文档顺序流式提取浮动文本框后，由于 Word 中 <wp:anchor> 节点按创建顺序而非视觉上下顺序存储，导致模块上下错序；（3）排查发现 Word 顶层分组为 <wpg:wgp> 而嵌套子分组的 OOXML 标签为 <wpg:grpSp>（非 <wpg:wgp>），导致「工作经历 / 技能证书 / 自我评价」三个嵌套分组标题横条全部被跳过；（4）同时补全了 <wps:style><a:fillRef> / <a:gradFill>、chOff=(0,0) 显式 in_group 变换、<wps:bodyPr anchor="ctr"> 垂直居中与跳过 ≤32px 矢量小图标。最终通过 Playwright 在真实 Chrome 中上传用户本地稳重单页10.docx 实测截图验收，30 个元素（4 个深蓝灰标题横条 + 分割线 + 混排粗体工作描述 + 2×2 联系方式 + 右上角证件照 + 顶底装饰条）实现 1:1 完整还原。')
d.add_paragraph('同时针对用户提出的局部加粗痛点，在 Canvas 2D 渲染器（wrapRichLines）与矢量 PDF 打印引擎（buildVectorPrintHtml）全面支持段落内 **局部加粗** 混排渲染，并在右侧「内容文本」面板与双击画布原位编辑器中新增「B 加粗选中（⌘B）」与「清除局部加粗」工具栏，导入 Word/PPT 时自动保留混排加粗前缀（如「**工作描述：**」「**主修课程：**」）。')
d.add_paragraph('此外针对用户反馈「关闭重开页面后简历修改内容丢失、被模板信息覆盖」的问题，定位到四处根因：（1）初版仅依赖浏览器 5 MB localStorage，导入多份含证件照的 PPT/Word 模板后触发 QuotaExceededError 被静默吞掉；（2）文本框仅在失焦 @change 时保存，直接关闭/刷新页面会丢编辑；（3）未记忆上次编辑的 activeDocId 且缺少显式保存按钮与状态反馈；（4）误点左侧已选模板卡片会直接重置画布。最终升级为本机 SQLite 持久化（新增 resume_docs 与 resume_templates 表及 /api/resumes/workspace CRUD 接口，单份上限 10 MB，跨 localhost/127.0.0.1 与多浏览器一致）+ 450ms 实时防抖自动保存 + 离开/刷新页面 keepalive 兜底落盘 + 顶部「保存（⌘S）」状态按钮 + 重复点击当前模板防误覆盖确认。后端 54 项 pytest 与含整页 reload 持久化校验的 Chrome E2E 全部通过。')

d.add_heading('19    靶向简历 ATS 诊断闭环与全流程笔面试日程看板（V2.0）',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 17 日  ·  V2.0 简历-岗位靶向闭环、精细投递状态机与日历提醒  ·  已完成全端自动化与视觉验收')
d.add_heading('需求背景与闭环补全',2)
d.add_paragraph('V1.9 完成在线简历工坊后，项目已具备「岗位发现（多源采集+多路/LTR推荐）」「投递跟踪」「在线简历制作」三大核心能力，但彼此间仍缺少最后两段关键衔接：（1）制作简历时无法针对具体目标岗位直接对当前 A4 画布正文做 ATS 关键词覆盖、语义对齐与量化 STAR 体检；（2）「我的投递」仅有「想投 / 已投 / 忽略」三态，缺少投递后的「网申已投 → 笔试 → 一面 → 二面 → 终面 → Offer」精细环节、笔面试时间轴、系统日历导出与微信考前提醒。')
d.add_heading('核心工程实现',2)
d.add_paragraph('1. 简历工坊 ↔ 目标岗位零费用 ATS 诊断与可选 AI 定制（backend/app/pipeline/resume_ats.py、POST /api/resumes/diagnose & /tailor/ai、web/src/ResumeStudio.vue、Drawer.vue）：直接按视觉阅读顺序提取画布元素正文，隔离读取目标岗位自身文本与已核验公告事实（绝不跨岗位混淆），零费用输出 0–100 综合 ATS 匹配度与四维明细（关键词覆盖、复用 V1.6 EmbeddingEngine 的实时余弦语义对齐、量化成果 STAR 密度、单页 A4 排版与越界检测），定位缺量化指标的原句并将缺失门槛诚实标注为「待核实」。可选 AI 改写前自动遮盖手机号、邮箱、证件号与顶部姓名，经用户可编辑预览与显式勾选确认后才调用 DeepSeek 生成 3–4 条 STAR 改写建议（支持一键插入当前选中画布文本框，并记入 analysis_events 监控）。岗位详情抽屉新增「去简历工坊靶向诊断」直达入口。')
d.add_paragraph('2. 全流程投递状态机、笔面试日程时间轴与 RFC 5545 日历导出（database.py、repository.py、api/jobs.py、notify/digest.py、App.vue）：采用零破坏幂等迁移（PRAGMA table_info + ALTER TABLE）在 jobs 表追加 pipeline_stage、next_event_at、next_event_title 三列，兼容全部历史数据库；「我的投递」升级为 4 卡片漏斗（待投递 / 已投递跟踪 / 笔试面试中 / 7 天截止与日程）、顶部 48 小时紧急高亮「近期笔试/面试日程」条与行内快捷切换环节下拉；新增 GET /api/jobs/calendar.ics 导出标准 RFC 5545 .ics 日历文件（含提前 24 小时与 2 小时 VALARM 双提醒，可直接导入苹果/系统日历）；微信每日简报 digest.py 自动置顶「未来 3 天笔试 / 面试日程提醒」；CSV/Markdown 导出同步补充「投递环节」与「下次日程」列。')
d.add_heading('开发过程中的问题与验证结果',2)
d.add_paragraph('实现期间通过自动化与视觉巡检顺带捕获并修复了 3 处细节：（1）resume_ats.py 复用 V1.6 EmbeddingEngine 时校验了 encode/cosine_similarity 精确接口；（2）ResumeStudio.vue 左侧面板由 3 页签扩展为 4 页签（模板/元素/图层/诊断）时同步将 Tab 3 的 v-else 改为 v-else-if 并将 .panel-tabs 升级为 4 列紧凑网格；（3）Playwright 视觉巡检截图发现「量化成果 STAR」在 78px 列宽折行，精简为四字标签后四维进度条完全单行对齐。最终后端 58 项 pytest（含旧库无损迁移、RFC 5545 .ics、微信 72h 日程简报、ATS 跨岗位隔离/PII 脱敏与 Mock LLM 监控测试）、前端 npm test / vue-tsc / vite build 及 Chrome 1366px/390px/320px 端到端回归（含 V2.0 靶向诊断与日程时间轴零横向溢出）全部通过。')

d.add_heading('20    数据源扩容（13 源→20 源）与全链路时效保鲜治理（V2.1）',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 17 日  ·  V2.1 高校就业网 + 京沪粤人社源扩容与超期无截止公告治理  ·  已完成实测与全端回归')
d.add_heading('用户反馈与数据库实测诊断',2)
d.add_paragraph('用户明确提出两点诉求：（1）希望继续扩充高质量公开数据源；（2）仍然能看到部分失去时效、已经截止或过时的岗位。对本地 data/recruit.db 实测审计发现三个直接根因：')
d.add_paragraph('1. 无截止日期的「僵尸旧公告」绕过常规截止过滤：库内 350 条 deadline 为空的岗位中，有 72 条发布日期早于 90 天前（甚至可追溯至 2025 年 5 月与 2026 年 3–4 月的春季招聘公告），因缺少 deadline 字段而永久滞留在列表与推荐池中。')
d.add_paragraph('2. 历史已截止记录未在采集周期自动清理：库内残留 10 条已过截止日的历史岗位，同时另有 5 条「拟接收公示 / 报名确认须知 / 拟进入试用期」噪音穿透旧版负向词表。')
d.add_paragraph('3. 数据源覆盖面仍有高价值空白：重点目标省份的 985/211 高校就业网与京/沪/粤三地人社事业单位官网尚未接入，Tier 1 接口尚未覆盖大模型、科研院所、云计算、嵌入式等研究生定向检索词。')
d.add_heading('解决策略与工程落地',2)
d.add_paragraph('1. 新增 7 个实测可用的合规公开数据源（13 源 → 20 源）：自研高校就业网适配器（backend/app/sources/university_career.py，自动剥离卡片浏览量/时间等尾注、过滤中介机构名与已结束场次、兼容异步断连同步回退），接入郑州大学（河南 211）、西安电子科技大学（西安 211）、山东大学（山东 985）、中国科学技术大学（全国 2027 定向选调与引才）；在 rules/rules.yaml 新增北京市人社局（2 页）、上海市人社局（2 页）、广东省人社厅三个实时更新的事业单位公开招聘官网；同步将 6 个新官网域名纳入 analysis.py 公告读取白名单，并扩充国聘网与 NCSS 的大模型/人工智能/大数据/网络安全/科研院所/云计算/嵌入式定向检索词与负向去噪词表。')
d.add_paragraph('2. 四层全链路时效保鲜治理（filters.py / repository.py / runner.py / recommend.py / App.vue）：（a）入库层新增 is_stale_without_deadline（默认 90 天阈值 + 历史年份标题判定），同时拦截已过截止日和超 90 天无截止日旧公告（有明确未来截止日的长期岗位绝不误杀）；（b）全源定时采集 runner.py 结束后自动执行 delete_expired_jobs(keep_tracked=True) 清理未投递的过期与超期旧公告（永久保护想投/已投及手动速录记录）；（c）列表查询、统计面板、微信简报及「为你推荐」统一过滤过期与超期无截止记录；（d）前端「岗位探索」将超期无截止条目清晰标注「已超期（YYYY-MM-DD发布）」，并将按钮升级为「显示已截止/超期（N）」与「一键清理过期」。')
d.add_heading('实测数据与验证结果',2)
d.add_paragraph('执行实网 20 源全量同步（19.2 秒完成）：20/20 已启用数据源全部健康（新增郑大 +37、西电 +16、山大 +22、中科大 +12、北京人社 +24、上海人社 +31、广东人社 +5、国聘扩展检索 +346、NCSS 扩展检索 +49）；旧库历史已截止、超 90 天无截止旧公告及漏网噪音全部清零（Expired/stale remaining: 0）；有效新鲜在库岗位由 930 条跃升至 1,477 条（央国企 1,168 / 事业编 200 / 银行 56 / 公务员 40 / 教资 13），1,477 条增量向量缓存 146 ms 完成 100% 同步。新增 test_v21_sources_and_freshness.py，后端 62 项 pytest、前端构建与 Chrome 1366px/390px/320px 端到端回归全部通过。')

d.add_heading('21    增补 5 所 985 强势工科院校就业网与门户级视觉全面重构（V2.2）',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 17 日  ·  V2.2 25 源工科名校矩阵与参考华师大就业网的门户级视觉升级  ·  已完成视觉巡检与全端回归')
d.add_heading('需求背景',2)
d.add_paragraph('用户提出两项明确升级方向：（1）在已有高校源基础上再增补 5 所强势工科院校就业网；（2）重构前端界面，参考华东师范大学智慧就业网（career.ecnu.edu.cn）的门户质感与信息排布，同时突出本项目的独家亮点（Canvas A4 在线简历工坊、靶向 ATS 诊断、AI 多路/LTR 推荐与全流程笔面试日历）。')
d.add_heading('核心升级与视觉巡检修复',2)
d.add_paragraph('1. 再增 5 所实测可用的 985 强势工科院校就业网（20 源 → 25 源，university_career.py & analysis.py）：横向探测 22+ 所工科名校官网，筛选并接入中南大学（+66）、东北大学（+63）、天津大学（+32）、湖南大学（+20）、华南理工大学（+10）5 所 HTTP 200 稳定源，同步解析反向日期（DD YYYY-MM）、路径日期（/YYYY/MMDD/）与校园招聘企业卡，并将 5 个官网域名加入正文抓取白名单；同时为国家烟草源（tobacco.py）补充 502/503/504 退避重试。库内新鲜有效岗位扩充至 1,661 条（0 过期残留）。')
d.add_paragraph('2. 门户级视觉重构（web/src/HomePortal.vue、App.vue、style.css）：桌面端升级为学术绛红顶栏 + 居中纯白水平主导航（移动端自动切换为底部 7 项 Tab 栏，确保 390px/320px 零横向溢出）；全新首页「工作台」包含：（a）左侧 3 屏特色轮播大横幅（展示 25 源实时规模、Canvas A4 简历工坊与 AI 多路精排）+ 右侧「临近截止 / 最新公告」双标签列表；（b）悬浮全宽检索框与热门专题快捷胶囊；（c）左 66% 双列「JOB POSITIONS · 就业岗位」分类卡片墙 + 右 34% 交互式「SCHEDULE CALENDAR · 求职日历」（按月标注今日、紫点笔面试日程与红点岗位截止日，点击日期即刻预览当日日程并一键导出 .ics）；（d）底部「求职雷达特色模块」三卡片直达区与「岗位分布」环形图。')
d.add_paragraph('3. 真实截图巡检即时捕获并修复两处细节：（a）初版首页搜索框 <input> 缺少 width: 100% 导致桌面端缩窄，补充全宽自适应后与搜索按钮齐平；（b）湖南大学宣讲卡片中以「过 」开头的已过期宣讲会穿透初版过滤，立即在 university_career.py 增加「过 /已过」前缀拦截并清理库内 8 条历史宣讲记录。')
d.add_heading('验证结果',2)
d.add_paragraph('后端 62 项 pytest（含 25+ 源注册校验）、前端 npm test / vue-tsc / vite build 及 Chrome 1366px/390px/320px 端到端回归（含新版首页卡片点击、遮罩关闭、全 7 屏零横向溢出）全部通过，桌面与移动端高分辨率实拍截图均已逐帧核验。')
d.add_heading('22    同一岗位如何分别保存两个人的投递进度',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 18 日，V2.3 账户模式本机预览。')
d.add_heading('问题与影响',2)
d.add_paragraph('旧版把岗位公告、收藏状态、阶段和备注放在同一行。如果两个人共享该行，后保存的人会覆盖前一个人的记录。按备注搜索也可能暴露别人的求职信息。')
d.add_heading('处理方法',2)
d.add_paragraph('账户模式只读取共享岗位的公开字段。投递表用账户和岗位的组合标识一条记录。服务端从会话确定账户，按账户筛选后再检索备注。旧版私人字段保留在原处。')
d.add_paragraph('切换登录后，旧标签页不能继续提交。两个标签页同时修改同一条投递时，服务端核对版本号，拒绝覆盖较新的记录。清理岗位时跳过已经关联账户记录的岗位。')
d.add_heading('验证结果',2)
d.add_paragraph('在临时数据库副本上，两个独立的 Chrome 会话分别收藏同一岗位并写入不同备注。刷新后甲仍只看到自己的备注。接口测试还检查了伪造账户编号、跨账户搜索、并发修改、过期会话和退出后的旧凭据。')
d.add_heading('下一步',2)
d.add_paragraph('账户模式目前用于本机验证。简历、画像、推荐和定时提醒仍待按用户隔离。历史私人数据需由原所有者确认归属后再迁移。')
d.add_heading('23    登录后门户消失，旧标签页报 401 和 404',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 18 日，V2.3 统一账户门户。用户从两个终端启动后，在同一地址打开的页面都只显示简化岗位列表。')
if (root/'issues/63200a00.png').is_file():
    d.add_picture(str(root/'issues/63200a00.png'),width=Inches(6.35))
d.add_paragraph('终端记录显示岗位请求未通过会话校验，统计与日程接口未找到。','Caption')
if (root/'issues/90809910.png').is_file():
    d.add_picture(str(root/'issues/90809910.png'),width=Inches(5.9))
d.add_paragraph('原首页地址仍为 #home，但账户预览版只挂载了简化列表。','Caption')
d.add_heading('原因',2)
d.add_paragraph('两个服务使用同一端口。页面启动时根据服务模式选择不同的前端。旧门户请求缺少账户会话头，预览后端也没有注册统计和日程路由。仅切换标签页无法改变后端服务。')
d.add_heading('23    统一入口后的数据隔离与复测',1).paragraph_format.page_break_before=True
t=d.add_table(rows=1,cols=2)
t.autofit=False
for i,w in enumerate([2.65,3.85]):
    t.columns[i].width=t.cell(0,i).width=Inches(w)
    t.cell(0,i).vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.TOP
picture(t.cell(0,0),'11b8cf6a','修复前的账户预览界面',3.55)
c=t.cell(0,1)
c.paragraphs[0].text='处理方法'
c.paragraphs[0].style='Heading 2'
c.add_paragraph('两个脚本共用启动入口。登录成功后进入原门户。统一发送会话头，按当前用户加载统计、日历、简历与推荐。')
c.add_paragraph('每个账户建立独立的 SQLite 工作区。首次同步导入该账户已有的投递记录。旧版未标记所有者的私人数据保留在原处。')
d.add_heading('验证结果',2)
d.add_paragraph('在临时副本上使用两个测试账户，分别以 320 和 1366 像素宽度进入门户。完成注册、投递、刷新、退出和重新登录，确认各自备注保留。后端测试另行覆盖简历隔离、旧记录导入与管理员权限。')
d.add_heading('使用边界',2)
d.add_paragraph('只启动一个服务。备份时需同时保存主库及账户工作区。普通账户看不到系统设置和采集按钮。自动调度与定时推送仍待按用户配置。')
d.add_heading('24    修改密码后，其他浏览器还能继续使用吗',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 18 日，V2.3 账户安全与旧版资料导入。')
d.add_heading('问题',2)
d.add_paragraph('同一用户可在多个浏览器上登录。若修改密码时只更新密码哈希，原有会话仍能读写个人资料。用户也需要在保留当前登录的同时退出其他会话。')
d.add_heading('处理方法',2)
d.add_paragraph('个人中心列出浏览器类型、登录和到期时间，并标出当前会话。退出其他会话只撤销本人其余会话。修改密码时校验原密码，在同一事务内更新密码及随机盐，并撤销本人的全部会话。')
d.add_paragraph('登录和改密共用每个账户的尝试次数限制。测试时，本机 SQLite 不支持 unixepoch 函数，改用接口连续提交六次错误密码，检查后续请求被限制，并模拟时间窗口结束后重新登录。')
d.add_heading('历史资料归属',2)
d.add_paragraph('旧简历与模板没有账户标记。迁移命令默认只读预览，确认同属一人后才能指定目标并执行。保留原件，跳过同 ID 数据，防止重复执行时覆盖新稿。')
d.add_heading('复测',2)
d.add_paragraph('两个虚拟账户分别在手机宽度和桌面宽度下修改密码，重新登录后投递备注仍然保留。接口测试检查了撤销其他会话、拒绝旧密码、保留其他用户的登录和禁止把同一批旧资料复制给第二个账户。')
d.add_heading('25    停用用户后，如何让已登录的会话失效',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 18 日，V2.3 用户管理。')
d.add_heading('问题',2)
d.add_paragraph('只在登录时检查账号状态，旧会话仍可能继续请求数据。两位管理员同时编辑同一用户时，稍后提交的操作还可能覆盖刚完成的变更。')
d.add_heading('处理方法',2)
d.add_paragraph('每次校验登录会话时检查账户是否启用。修改角色或状态时，服务端在同一事务中核对管理员身份和账户版本，更新账户并撤销目标用户的会话，同时写入操作记录。旧会话下一次请求时会被拒绝。')
d.add_paragraph('管理页禁止修改自己的角色和状态。命令行与页面使用同一套校验，必须保留至少一位启用中的管理员。停用保留原角色和个人资料。')
d.add_heading('复测',2)
d.add_paragraph('在临时数据库中验证普通用户无法查看或修改账户列表。停用后无法登录，恢复后仍能看到本人备注。提交旧版本的修改收到 409，刷新后可按最新状态操作。')
d.add_paragraph('在 320 像素宽度的浏览器中，使用测试管理员搜索虚拟用户，依次停用、启用、授予和撤销管理员权限，并核对最近的操作记录。')
d.add_heading('使用边界',2)
d.add_paragraph('会话撤销不会远程清空浏览器中已经显示的内容。后台只展示账户管理所需字段。登录凭据、简历内容和私人备注不进入用户列表或变更记录。')
d.add_heading('26    新账户已注册，管理列表却返回 404',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 18 日，V2.3 统一账户门户。')
if (root/'issues/b264e10e.png').is_file():
    d.add_picture(str(root/'issues/b264e10e.png'),width=Inches(6.4))
d.add_paragraph('用户管理接口连续返回 404，同一服务的监控和推荐接口仍返回 200。','Caption')
d.add_heading('定位过程',2)
d.add_paragraph('只读检查主库，确认新账户和管理员账户均存在。磁盘上的代码已注册用户管理路由，8000 端口的服务却仍返回 404，主库也没有新版启动时添加的字段。旧进程继续运行，浏览器已加载新页面。')
d.add_heading('修复与验证',2)
d.add_paragraph('先在数据库副本上加载新版，再用虚拟管理员请求列表。接口返回 200，能够找到两个账户。核对旧进程的工作目录、端口及响应后，平滑重启本机服务。启动脚本增加了对 backend/app 下 Python 代码的自动重载。')
d.add_paragraph('重启后健康检查返回 200，未携带凭据的列表请求返回 401，说明路由已加载且仍需登录。主库中两个账户均已启用，原有角色不变。')
d.add_heading('再次遇到时',2)
d.add_paragraph('先区分状态码。404 时检查后端版本和路由，401 时检查登录会话，403 时核对管理权限。只有列表成功返回空结果时，才优先检查搜索条件和分页。')
d.add_heading('27    多账户如何共享采集，分别接收提醒',1).paragraph_format.page_break_before=True
d.add_paragraph('2026 年 12 月 18 日，V2.3 定时任务和站内消息。')
d.add_heading('问题',2)
d.add_paragraph('旧启动脚本强制关闭调度。恢复定时任务后，若按账户分别采集，会重复访问同一来源。后台扫描和用户打开消息中心也可能同时命中同一场面试。')
d.add_heading('处理方法',2)
d.add_paragraph('公共岗位统一采集，手动和定时任务共享一把进程内锁。管理员可查看执行记录。定时采集失败的来源进入重试队列，每轮最多补试一次。')
d.add_paragraph('每个账户独立保存消息、未读状态和订阅条件。用岗位、消息类型和提醒对应的时间或事件标识去重。更改订阅条件后只检查新入库岗位，避免历史岗位集中触发通知。')
d.add_paragraph('已投递岗位的截止提醒以及已改期的日程提醒自动标为已读。账户模式不自动向共用的外部渠道发送私人提醒。')
d.add_heading('复测结果与边界',2)
d.add_paragraph('使用模拟来源验证任务互斥、失败重试和日志。测试账户验证消息隔离、每日筛选、重复扫描去重与改期处理。手机和桌面宽度下都能打开消息中心并保存订阅。')
d.add_paragraph('定时执行依赖本机服务持续运行。当前使用单进程调度，重启会丢失待重试队列，已生成的消息保存在数据库中。')
d.add_heading('28    备份演练发现失效向量缓存',1).paragraph_format.page_break_before=True
d.add_heading('问题与定位',2)
d.add_paragraph('管理员在系统运维中检查数据库时，主库的 SQLite 文件结构正常，但外键检查发现 8 条向量缓存指向已经不存在的岗位。两个账户工作区均通过检查。现有证据无法确定这些记录产生的时间和原因。')
d.add_heading('处理方法',2)
d.add_paragraph('管理员先创建备份，再选择备份编号进行恢复演练。系统在副本中将失效向量连同原始字段和隔离时间保存到 orphan_embeddings 表，并清除登录会话。恢复演练会检查文件清单、哈希、表结构、外键和工作区归属。')
d.add_paragraph('演练成功后，管理员可确认隔离原库中的失效缓存，随后重新检查完整性。隔离操作在事务中执行，若发现其他外键异常则回滚。')
d.add_heading('复测结果与边界',2)
d.add_paragraph('使用主库和两个账户库的临时副本复测，隔离 8 条记录后，三个数据库均通过检查。原库保持不变。自动化测试覆盖普通账户越权、重复隔离、篡改备份及拒绝覆盖已有目录。')
d.add_paragraph('在 320 像素宽度下，用户管理的状态提示遮挡了最近管理操作。已将悬浮样式限定到全局通知，页面内反馈随正文排列。')
d.add_heading('29    返回岗位列表时丢失筛选和页码',1).paragraph_format.page_break_before=True
d.add_heading('复现与原因',2)
d.add_paragraph('按关键词和地区搜索，将排序改为截止优先，打开第二页，再进入个人中心。原页面只在地址中记录栏目和投递状态，返回或刷新时会重置筛选，用户需要重新查找刚才的岗位。')
d.add_heading('处理方法',2)
d.add_paragraph('将筛选界面、浏览器历史管理和列表请求分别拆出。关键词、地区、分类、专题、排序、过期选项及页码按栏目写入地址。修改条件时回到第一页，翻页时新增历史记录，返回时整组恢复。')
d.add_paragraph('连续输入时取消上一组请求，并在更新界面前再次核对请求是否已取消。连接中断时提示检查服务并提供重试入口。')
d.add_heading('验证与边界',2)
d.add_paragraph('在 320、390 和 1366 像素宽度下模拟旧查询延迟返回、断网、跨页返回和刷新。测试包含中文、空格和特殊符号。简历持久化和投递日程也已完成回归。')
d.add_paragraph('链接记录查询条件。岗位结果由当前账户和实时数据决定。浏览器历史可能保留搜索词，分享前应检查地址。')
d.add_heading('30    简历保存失败后如何找回修改',1).paragraph_format.page_break_before=True
d.add_heading('问题与原因',2)
d.add_paragraph('在简历工坊修改正文，保存时断开连接，再刷新页面。原流程会用数据库版本覆盖浏览器中的内容。多份简历共用一个定时器，快速切换版本还可能导致前一份简历漏存。')
d.add_heading('保存与恢复',2)
d.add_paragraph('每份简历独立排队保存。编辑时先暂存在当前浏览器，收到数据库确认后再清除对应草稿。多个页面编辑同一份简历时，服务端在同一事务内核对版本并写入。版本过期时拒绝覆盖或删除。')
d.add_paragraph('遇到断网可以重试保存。若已关闭页面或遇到版本冲突，恢复连接后重新打开工坊，选择“恢复为副本”。确认副本已创建后再对照原版本。浏览器存储空间不足时，页面会提示保留当前窗口。')
d.add_heading('验证与限制',2)
d.add_paragraph('使用临时数据库模拟断网、恢复失败、存储空间不足和切换版本。验证撤销与重做、离开确认、原文保留及三倍分辨率 PNG 导出。接口测试另行验证过期版本无法覆盖新版、删除新版或重新写回已删除的简历。')
d.add_paragraph('浏览器临时草稿按工作区区分，仅在当前浏览器和站点保留。清理站点数据会删除草稿，数据库备份无法恢复未同步的编辑。')
d.add_heading('31    会话过期打断编辑，分类请求失败却显示空列表',1).paragraph_format.page_break_before=True
d.add_heading('复现与定位',2)
d.add_paragraph('打开岗位详情，填写备注，清除测试浏览器的登录 Cookie，再点击保存。原逻辑收到 401 后立即刷新，未保存的备注会丢失。工作台的分类请求失败后会清空数组，用户无法判断该分类是否确实没有岗位。')
d.add_heading('修复方法',2)
d.add_paragraph('会话失效时在当前页面请求重新登录。登录成功后核对账户、工作区和权限，再恢复操作。用户可以查看原来的输入，手动重试失败的保存，避免重复提交。若权限或工作区已变更，需要重新打开门户。')
d.add_paragraph('工作台分类、岗位列表和推荐列表共用加载、错误与空结果提示。切换分类会取消旧请求。接口层统一解析校验错误和非 JSON 响应，异常时显示重试入口。')
d.add_heading('复测结果与限制',2)
d.add_paragraph('在 320 像素宽度下模拟登录过期，先输入错误密码，再使用正确密码。岗位备注仍在，系统没有自动重复提交。手动保存后刷新并确认备注。桌面端依次模拟参数校验失败、异常网页响应和空列表，页面分别给出相应提示。')
d.add_paragraph('登录弹窗保留当前页面状态。主动刷新或关闭页面仍可能丢失尚未保存的表单输入。')
d.add_heading('32    采集过程中如何定位失败来源',1).paragraph_format.page_break_before=True
d.add_heading('问题与原因',2)
d.add_paragraph('原手动采集需等所有来源处理完毕才返回，刷新后只能查看整批结果。定时采集失败后的补试名单保存在内存中，服务重启会丢失名单。')
d.add_heading('处理方法',2)
d.add_paragraph('后台先登记任务和来源清单，返回任务编号，再并发执行采集。任务中心按来源显示等待、采集中、完成、失败和中断状态，并记录执行耗时、获取量、过滤量、新增量和更新量。')
d.add_paragraph('失败或中断的来源可以单独重试。服务端核对原任务编号、来源是否启用、是否已有新记录，拒绝重复或过期请求。账户模式下的定时失败补试计划改为存入 SQLite，最多自动补试一次。')
d.add_heading('复测结果与边界',2)
d.add_paragraph('在临时数据库中模拟一个来源成功、另一个连接失败，验证进度、任务互斥和单独重试。重新创建应用后验证待补试记录仍有效，调度关闭时也会标记未完成的任务。浏览器使用模拟接口检查手机宽度下的刷新恢复和重试请求。')
d.add_paragraph('测试没有访问真实招聘网站。关闭页面后服务仍可继续采集，停止服务则会打断执行。当前依赖单进程互斥，未支持多进程调度。')
d.add_heading('33    如何区分来源缺失和 AI 解析失败',1).paragraph_format.page_break_before=True
d.add_heading('问题与定位',2)
d.add_paragraph('同样点击智能分析，有的网页仅返回岗位名，有的能读取完整正文但模型输出无法核验。若将所有情况合并为一次失败，就很难确定应当修改采集器、补充材料还是检查模型。')
d.add_heading('解决方法',2)
d.add_paragraph('在系统设置的来源质量页按来源分开统计采集、正文读取、公开附件提取和模型解析。采集与岗位字段使用公共库，正文、附件和 AI 使用当前账户的请求记录。模型统计排除本地解析、缓存命中和调用前拦截。')
d.add_paragraph('综合分只使用公共数据。采集成功率与五项字段平均完整率各占一半。至少 3 次采集结果和 5 条岗位才评分。缺少样本时说明还需积累的数据量。')
d.add_heading('验证结果与待查事项',2)
d.add_paragraph('测试验证了账户隔离、上期对比、异常分类及样本不足的处理。在现有数据库副本上，国聘网 1,265 条岗位都有格式有效的截止日期，NCSS 的 313 条中只有 1 条。该结果反映检查时的库内字段覆盖，不能据此判定原网站是否提供日期。')
d.add_paragraph('后续需要抽查 NCSS 原公告、原始字段和日期转换过程。检查时尚无逐来源采集明细，未推算历史成功率或综合分。')
d.add_heading('34    NCSS 缺少截止日期，如何核对公共岗位',1).paragraph_format.page_break_before=True
d.add_heading('检查结果',2)
d.add_paragraph('检查 313 条 NCSS 记录，发现 220 条可展示招聘人数，277 条可展示单位性质，308 条可展示中文信息来源。发布时间和更新时间无法证明报名截止日期。原有的批量补全写入个人工作区，公共来源看板不会随之变化。')
d.add_heading('处理方法',2)
d.add_paragraph('管理员在来源质量页展开来源，检查缺失日期。系统读取 NCSS 职位详情，或检查支持的官方公告和同站附件，显示候选日期、原文摘录及出处。每次最多检查 5 条，管理员核对具体岗位和批次后逐条确认。')
d.add_paragraph('日期冲突、过期或超过未来 540 天时不提供回填。确认时再次检查岗位版本、日期空值及候选有效期。写入公共库后显示覆盖率变化，同步时保留个人设置的不同日期。')
d.add_heading('复测与限制',2)
d.add_paragraph('使用模拟网页和附件验证日期跨行、笔试时间排除、多个渠道冲突、重复提交和跨账户同步。浏览器在手机宽度下验证了原文展示与确认操作。此次未对真实网站执行批量检查，也未向实际公共库写入日期，线上覆盖率变化仍需实测。')
d.add_heading('35    岗位查询变慢，推荐名次随进程变化',1).paragraph_format.page_break_before=True
d.add_heading('发现问题',2)
d.add_paragraph('在临时数据库中生成 4,000 条模拟岗位。工作台每次请求执行 11 条查询，最新岗位列表还需要临时排序。首次复测发现，推荐接口虽然返回成功，但两次运行的结果摘要不同。')
d.add_heading('定位和修复',2)
d.add_paragraph('对比相同输入在不同 Python 哈希种子下的响应，发现语义召回名次与融合分数发生变化。固定词项和向量特征的累加顺序后，三个种子的推荐结果一致。')
d.add_paragraph('为最新、分类和临期列表增加索引。工作台按类别汇总各项指标，再读取来源状态，共执行 2 条查询。推荐先排除过期岗位，在同一请求内复用查询概念和词权重。')
d.add_heading('复测结果与适用范围',2)
d.add_paragraph('工作台并发 4，预热后 80 次请求的 P95 从 14.89 毫秒降至 9.57 毫秒。推荐有 850 个候选，并发 2，预热后 20 次请求的 P95 从 912.02 毫秒降至 327.03 毫秒。')
d.add_paragraph('五组响应摘要与基线一致。测试使用进程内接口和本地编码器，未测公网、账户同步或外部模型耗时。复测方法和查询计划保存在 docs/performance 目录。')
d.add_heading('36    排序分数下降，为什么测试仍然通过',1).paragraph_format.page_break_before=True
d.add_heading('发现问题',2)
d.add_paragraph('前端评测打印了六项分数，但即使排序效果下降，命令仍然返回成功。后端已有不同策略之间的比较，当所有策略同时退步时，相对顺序仍可能不变。')
d.add_heading('解决方法',2)
d.add_paragraph('建立本地 Git 版本基线，将账户数据库、密钥、截图和简历排除在版本库之外。新增统一检查脚本，供开发者和 GitHub Actions 共用。后端测试使用临时数据库和离线编码器。')
d.add_paragraph('前端在检查模式下逐项比较六项指标，后端为多阶段排序增加三项最低分。分数与报告保持相同精度。低于门槛时，日志会显示具体指标和分数，命令返回失败。')
d.add_heading('复测方法与边界',2)
d.add_paragraph('从本地提交导出干净副本，按锁文件安装前端依赖并执行检查。另在临时副本中将基础 Recall@3 门槛从 0.583 提至 0.999，实测分数为 0.583，命令按预期返回退出码 1。')
d.add_paragraph('本轮验证在本机完成。远程工作流尚未运行，浏览器端到端测试仍需准备独立演示数据。')
d.add_heading('37    容器能启动，数据库能否真正恢复',1).paragraph_format.page_break_before=True
d.add_heading('部署时遇到的问题',2)
d.add_paragraph('本机残留的 Docker 命令链接指向已不存在的应用。安装命令行工具并启动临时 Colima 虚拟机后，构建又因域名解析和镜像仓库认证超时而失败。')
d.add_paragraph('检查发现，虚拟机的解析配置指向不存在的文件。使用虚拟机网络分配的 DNS，并分别为临时引擎和构建客户端设置本机已有代理，排除本地回环请求后，基础镜像和依赖下载成功。')
d.add_heading('如何判断恢复成功',2)
d.add_paragraph('原健康检查只能确认进程响应。新增就绪接口只读查询核心表，主库缺失时返回 503，避免探针创建空库。旧版表结构连续初始化两次后，已有备注仍保留。')
d.add_paragraph('用模拟账户写入私人备注，强制停止容器后重新创建。确认未结束的采集任务被标为中断，再备份并修改备注，将快照恢复到新目录。原库保留修改，恢复副本保留备份时的内容。')
d.add_heading('验证结果',2)
d.add_paragraph('2026 年 12 月 20 日，本机进程和 Docker Compose 演练均通过。容器三次启动均达到就绪状态，恢复后旧会话失效，重新登录可读取原备注，主库和账户库通过完整性检查。没有使用真实账户数据。')
d.save(root/'求职雷达开发问题记录.docx')
