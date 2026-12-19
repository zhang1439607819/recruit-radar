import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch({ channel: "chrome" });
try {
  const p = await browser.newPage({
    serviceWorkers: "block",
    viewport: { width: 1366, height: 900 },
  });
  p.setDefaultTimeout(4000);
  p.on("pageerror", (e) => console.log(e));
  const click = (name) =>
    p.getByRole("button", { name, exact: true }).first().click();
  await p.goto(process.argv[2]);
  await p.waitForSelector(".row");
  await p.screenshot({ path: process.argv[3] + "/radar-home.png" });
  // Verify clicking outside job detail drawer closes it, while clicking inside keeps it open
  await p.locator(".row").first().click();
  await p.locator("dialog").waitFor({ state: "visible" });
  await p.locator("dialog #drawerTitle").click();
  assert(await p.locator("dialog").isVisible());
  await p.mouse.click(200, 400);
  await p.locator("dialog").waitFor({ state: "hidden" });
  for (const w of [390, 320]) {
    await p.setViewportSize({ width: w, height: 844 });
    for (const name of [
      "工作台",
      "岗位探索",
      "我的投递",
      "临近截止",
      "简历工坊",
      "系统设置",
      "个人中心",
    ]) {
      await click(name);
      await p.locator(".spin").waitFor({ state: "hidden" });
      assert.equal(await p.evaluate(() => document.body.scrollWidth), w, name);
      if (w === 390 && name === "工作台")
        await p.screenshot({ path: process.argv[3] + "/radar-phone.png" });
    }
  }
  await click("岗位探索");
  await click("银行");
  await p
    .locator(".meta span")
    .first()
    .getByText("银行", { exact: true })
    .waitFor();
  await p.locator(".row").first().click();
  await p.locator("dialog select").first().selectOption("applied");
  await p.getByLabel("求职备注").fill("TEST-8198");
  await click("保存岗位");
  await p.locator("dialog").waitFor({ state: "hidden" });
  await click("我的投递");
  await click("已投递");
  await p.getByText("TEST-8198").first().waitFor();
  await click("录入岗位");
  await p.locator("dialog input").first().fill("录入测试");
  await p
    .locator("dialog input[type=url]")
    .fill("https://example.org/radar" + Date.now());
  await click("保存岗位");
  await p.locator("dialog").waitFor({ state: "hidden" });
  await click("岗位探索");
  await p.locator("input[type=search]").fill("录入测试");
  await p.getByText("录入测试").first().waitFor();
  assert((await p.locator(".row").count()) > 0);
  await p.locator(".row").first().click();
  await p.locator("dialog .editor > summary").click();
  await p.getByLabel("公告正文").fill("学历：硕士。报名截止：2028年1月1日");
  await click("本地解析");
  await click("填入截止日期");
  assert.equal(
    await p.locator("dialog input[type=date]").inputValue(),
    "2028-01-01",
  );
  assert(
    await p
      .locator("dialog")
      .evaluate((el) => el.scrollWidth <= el.clientWidth),
  );
  await click("保存岗位");
  await p.locator("dialog").waitFor({ state: "hidden" });
  await p.getByText("2028-01-01 截止").first().waitFor();
  // Exercise one-click flow without contacting a provider.
  const notice = "负责开发校园招聘系统，任职要求为本科以上学历，熟悉数据库。";
  await p.route("**/api/jobs/*/notice", (r) =>
    r.fulfill({ json: { text: notice } }),
  );
  await p.route("**/api/jobs/*/analysis", (r) => {
    if (r.request().method() === "GET")
      return r.fulfill({
        json: { source: "岗位：录入测试", model: "mock", result: null },
      });
    assert.deepEqual(r.request().postDataJSON(), {
      text: notice,
      mode: "model",
    });
    return r.fulfill({
      json: {
        version: 2,
        text: notice,
        model: "mock",
        tokens: 123,
        created_at: new Date().toISOString(),
        facts: [
          {
            field: "岗位职责",
            value: "负责开发校园招聘系统",
            quote: notice,
            position: "",
          },
        ],
      },
    });
  });
  await click("工作台");
  await p.getByText("录入测试").first().click();
  await p
    .locator(".analysis .title small")
    .filter({ hasText: "mock" })
    .waitFor();
  await p.route("**/api/jobs/*/trace", (r) =>
    r.fulfill({
      json: { related: [], candidates: [], status: "", portal: "" },
    }),
  );
  await click("一键智能分析");
  await p.getByText("信息完整度", { exact: true }).waitFor();
  await click("继续分析当前正文");
  await p.getByText("原分析用量 123 tokens").waitFor();
  await p.locator(".item summary").first().click();
  await p.getByText(notice, { exact: true }).first().waitFor();
  await p
    .locator("input[type=file]")
    .setInputFiles(process.argv[3] + "/test.docx");
  await p.locator(".list summary").first().click();
  await click("追加至正文");
  const merged = await p.getByLabel("公告正文").inputValue();
  assert(
    merged.includes(notice) &&
      merged.includes("后端开发") &&
      merged.includes("Word 正文块"),
  );
  await click("追加至正文");
  await p.getByText("这段内容已在正文中").waitFor();
  assert(
    await p
      .locator("dialog")
      .evaluate((el) => el.scrollWidth <= el.clientWidth),
  );
  await click("关闭");
  await p.unroute("**/api/jobs/*/analysis");
  await click("系统设置");
  await click("监控与评测");
  await p.getByText("推荐评测与向量缓存（V1.6）").waitFor();
  await click("增量更新向量缓存");
  await p.getByText(/向量缓存同步完成/).waitFor();
  const select = p.getByLabel("选择复核岗位");
  await select.waitFor();
  const option = await select
    .locator("option")
    .filter({ hasText: "录入测试" })
    .first()
    .getAttribute("value");
  await select.selectOption(option);
  await p.getByText("原始输入", { exact: true }).waitFor();
  for (const radio of await p.locator(".monitor input[value=correct]").all())
    await radio.check();
  await click("保存复核");
  await p.getByText("已保存复核结果，评测指标已更新。").waitFor();
  assert.equal(await p.evaluate(() => document.body.scrollWidth), 320);
  await click("个人中心");
  await p
    .locator(".profile input[type=file]")
    .setInputFiles("../docs/虚拟简历-林知远-2027届.pdf");
  await click("填入所选字段");
  assert.equal(
    await p.getByLabel("专业", { exact: true }).inputValue(),
    "计算机科学与技术",
  );
  await p.getByLabel("意向城市").fill("上海、杭州");
  p.once("dialog", (d) => d.dismiss());
  await click("岗位探索");
  assert.equal(await p.getByLabel("意向城市").inputValue(), "上海、杭州");
  await click("保存画像");
  await p.reload();
  await p
    .getByText(/保存于/)
    .first()
    .waitFor();
  assert.equal(await p.getByLabel("意向城市").inputValue(), "上海、杭州");
  assert.equal(await p.getByLabel("简历正文").inputValue(), "");
  assert.equal(await p.evaluate(() => document.body.scrollWidth), 320);
  await click("岗位探索");
  await click("为你推荐");
  await p.locator(".rec article .row").first().waitFor();
  await p.locator(".engine-bar").waitFor();
  await click("基础排序");
  assert.equal(await p.getByLabel(/参考投递偏好/).count(), 0);
  await click("语义混排");
  await p.getByLabel(/参考投递偏好/).uncheck();
  await p.getByLabel(/参考投递偏好/).check();
  await click("多路精排");
  await p.locator(".engine-bar").waitFor();
  await click("LTR 精排");
  await p.locator(".engine-bar").waitFor();
  await click("多路精排");
  await p.locator(".cmp-btn").nth(0).click();
  await p.locator(".cmp-btn").nth(1).click();
  await click("横向对比");
  await p.locator(".cmp-dialog .cmp-col").first().waitFor();
  await p.getByRole("button", { name: "关闭对比" }).click();
  console.log(await p.locator(".rec article").first().innerText());
  assert.equal(await p.evaluate(() => document.body.scrollWidth), 320);
  const first = await p.locator(".rec article .row").first().innerText();
  const items = (
    await (
      await p.request.get(new URL("/api/recommendations", p.url()).href)
    ).json()
  ).items;
  const id = items.find((j) => j.title === first.trim()).id;
  const url = "/api/jobs/" + id;
  await p.request.patch(new URL(url, p.url()).href, {
    data: { notes: "NOTE-TEST" },
  });
  await p.locator(".rec article .row").first().click();
  await p.locator("dialog .match").waitFor();
  await click("准确");
  await p.getByText("已记入评测看板").waitFor();
  await click("生成方案");
  await p.getByText("一、简历重点对齐").waitFor();
  assert.equal(await p.getByLabel("求职备注").inputValue(), "NOTE-TEST");
  await p.locator(".match summary").click();
  assert.doesNotMatch(
    await p.getByLabel("建议请求内容").inputValue(),
    /NOTE-TEST|林知远/,
  );
  await click("保存岗位");
  await p.locator("dialog").waitFor({ state: "hidden" });
  assert.equal(
    (await (await p.request.get(new URL(url, p.url()).href)).json()).notes,
    "NOTE-TEST",
  );
  await click("个人中心");
  p.once("dialog", (d) => d.accept());
  await click("清除画像");
  await click("岗位探索");
  await click("为你推荐");
  await p.getByText("完善个人画像").waitFor();
  await click("个人中心");
  await p.reload();
  assert.equal(await p.getByLabel("意向城市").inputValue(), "");
  // V1.9 Canvas Resume Studio E2E check
  await p.setViewportSize({ width: 1366, height: 900 });
  await click("简历工坊");
  await p.locator("canvas.a4-canvas").waitFor({ state: "visible" });
  await p.getByText("清雅蓝条 · 央国企校招").click();
  await p.getByRole("button", { name: "元素" }).click();
  await p.getByRole("button", { name: "正文文本" }).click();
  await p.getByRole("button", { name: "模板", exact: true }).click();
  await p.getByRole("button", { name: "粘贴 JSON" }).click();
  await p.locator(".paste-box textarea").fill(
    JSON.stringify({
      name: "自动化自定义模板",
      themeColor: "#7c3aed",
      elements: [
        { kind: "heading", name: "标题", x: 40, y: 40, w: 400, h: 30, text: "自定义测试模板" },
        { kind: "text", name: "正文", x: 40, y: 90, w: 400, h: 60, text: "导入成功" },
      ],
    }),
  );
  await click("校验并导入");
  await p.getByText("自动化自定义模板").first().waitFor();
  // Verify editing & explicit save persists across a full browser reload (never overwritten by template defaults!)
  await p.getByRole("button", { name: "图层" }).click();
  await p.locator(".layer-item", { hasText: "正文" }).first().click();
  await p.locator(".prop-form textarea").fill("持久化校验 **Python** 核心技能");
  await p.locator(".save-btn").click();
  await p.getByText(/已保存/).first().waitFor();
  await p.reload();
  await p.locator("canvas.a4-canvas").waitFor({ state: "visible" });
  await p.getByRole("button", { name: "图层" }).click();
  await p.locator(".layer-item", { hasText: "正文" }).first().click();
  assert.equal(
    await p.locator(".prop-form textarea").inputValue(),
    "持久化校验 **Python** 核心技能",
  );
  const bodyText = p.locator(".prop-form textarea");
  const original = await p.getByLabel("选择简历版本").inputValue();
  const blockSave = (r) => r.abort();
  await p.route("**/api/resumes/docs/*", blockSave);
  await bodyText.fill("离线编辑的正文");
  await bodyText.blur();
  await click("撤销");
  assert.equal(await bodyText.inputValue(), "持久化校验 **Python** 核心技能");
  await click("重做");
  assert.equal(await bodyText.inputValue(), "离线编辑的正文");
  await p.getByText(/草稿已暂存/).waitFor();
  await p.reload();
  await click("恢复为副本");
  await p.getByText(/恢复失败/).waitFor();
  await p.unroute("**/api/resumes/docs/*", blockSave);
  await click("恢复为副本");
  await p.getByText(/已恢复为独立副本/).waitFor();
  const version = p.getByLabel("选择简历版本");
  const recovered = await version.inputValue();
  assert.notEqual(original, recovered);
  await p.getByRole("button", { name: "图层" }).click();
  const selectBody = () => p.locator(".layer-item", { hasText: "正文" }).first().click();
  await selectBody();
  assert.equal(await bodyText.inputValue(), "离线编辑的正文");
  const png = p.waitForEvent("download");
  await click("3×高清 PNG");
  const download = await png;
  assert.match(download.suggestedFilename(), /\.png$/);
  const bytes = (await import("node:fs")).readFileSync(await download.path());
  assert.equal(bytes.toString("ascii", 1, 4), "PNG");
  assert.equal(bytes.readUInt32BE(16), 794 * 3);
  assert.equal(bytes.readUInt32BE(20), 1123 * 3);
  const savedCopy = p.waitForResponse(r => r.url().endsWith("/docs/"+recovered) && r.ok());
  await bodyText.fill("切换版本前的输入");
  await version.selectOption(original);
  await savedCopy;
  await selectBody();
  assert.equal(await bodyText.inputValue(), "持久化校验 **Python** 核心技能");
  await p.evaluate(() => {
    const set = Storage.prototype.setItem;
    Storage.prototype.setItem = function(key,value) {
      if (key.includes("resume.pending")) throw new DOMException("quota", "QuotaExceededError");
      set.call(this,key,value);
    };
  });
  await p.route("**/api/resumes/docs/*", blockSave);
  await bodyText.fill("空间不足测试");
  await p.getByText(/浏览器空间不足/).waitFor();
  const dismissed = p.waitForEvent("dialog").then(d => d.dismiss());
  await click("岗位探索");
  await dismissed;
  assert.equal(await bodyText.inputValue(),"空间不足测试");
  await p.unroute("**/api/resumes/docs/*", blockSave);
  await p.locator(".save-btn").click();
  await p.getByText(/浏览器空间不足/).waitFor({state:"hidden"});
  // V2.0 Targeted ATS Diagnosis + PII-safe AI preview modal E2E check
  await p.getByRole("button", { name: "诊断", exact: true }).click();
  await p.getByRole("button", { name: "零费用 ATS 诊断" }).click();
  await p.getByText("综合 ATS 匹配度").waitFor();
  await p.getByText("硬条件核验").waitFor();
  await p.getByRole("button", { name: /预览脱敏内容并调用 AI/ }).click();
  await p.locator(".ai-modal textarea").waitFor();
  await p.locator(".ai-modal").getByRole("button", { name: "取消" }).click();
  // V2.0 Tracker pipeline stage & upcoming interview events strip + mobile 320px overflow check
  await p.request.patch(new URL("/api/jobs/" + id, p.url()).href, {
    data: {
      user_status: "applied",
      pipeline_stage: "笔试",
      next_event_at: new Date(Date.now() + 86400_000).toISOString().slice(0, 10) + " 14:00",
      next_event_title: "V2.0 笔试日程回归测试",
    },
  });
  await click("我的投递");
  await p.getByText("V2.0 笔试日程回归测试").first().waitFor();
  await p.getByText("导出日程 .ics").waitFor();
  for (const w of [390, 320]) {
    await p.setViewportSize({ width: w, height: 844 });
    await p.waitForTimeout(150);
    assert.equal(await p.evaluate(() => document.body.scrollWidth), w);
  }
  console.log("OK");
} finally {
  await browser.close();
}
