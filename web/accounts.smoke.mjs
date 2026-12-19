import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch({ channel: "chrome" });
const errors = [];
async function checkFilters(p, click) {
  const search = p.getByPlaceholder("搜索岗位、单位", { exact: true });
  const region = p.getByPlaceholder("工作地区");
  const sort = p.getByLabel("排序", { exact: true });
  const pattern = "**/api/jobs?**";
  let release;
  const slow = new Promise((resolve) => (release = resolve));
  const mock = async (route) => {
    const params = new URL(route.request().url()).searchParams;
    const q = params.get("q");
    if (!q) return route.continue();
    if (q === "旧查询") await slow;
    if (q === "断网") return route.abort();
    const title = q + " 第" + params.get("page") + "页";
    await route.fulfill({
      json: {
        total: 31,
        items: [
          {
            id: 1,
            title,
            location: "河南",
            company: "测试单位",
            category: "银行",
            user_status: "new",
          },
        ],
      },
    });
  };
  await p.route(pattern, mock);
  const started = p.waitForRequest(
    (r) => new URL(r.url()).searchParams.get("q") === "旧查询",
  );
  await search.fill("旧查询");
  await started;
  await search.fill("银行 & 技术");
  await region.fill("河南");
  await sort.selectOption("deadline");
  const row = (n) =>
    p.locator(".row").filter({ hasText: "银行 & 技术 第" + n + "页" });
  await row(1).waitFor();
  release();
  await click("下一页");
  await row(2).waitFor();
  const url = p.url();
  assert.ok(url.includes("page=2"));
  await click("个人中心");
  await p.goBack();
  await row(2).waitFor();
  assert.equal(p.url(), url);
  await p.reload();
  await row(2).waitFor();
  assert.equal(await region.inputValue(), "河南");
  assert.equal(await sort.inputValue(), "deadline");
  await sort.selectOption("latest");
  await row(1).waitFor();
  assert.ok(!p.url().includes("page="));
  await search.fill("断网");
  await p.getByText(/网络连接失败/).waitFor();
  for (const [hash, expected] of [
    [
      "#urgent?q=test&sort_by=latest&page=-2",
      { only_urgent: "true", sort_by: "deadline" },
    ],
    [
      "#tracker/ignored?q=test&include_expired=false",
      {
        user_status: "ignored",
        include_ignored: "true",
        include_expired: "true",
      },
    ],
  ]) {
    const loaded = p.waitForRequest(
      (r) => new URL(r.url()).searchParams.get("q") === "test",
    );
    await p.goto(new URL(hash, p.url()).href);
    const params = new URL((await loaded).url()).searchParams;
    for (const [key, value] of Object.entries(expected))
      assert.equal(params.get(key), value);
    assert.equal(params.get("page"), "1");
    await p.locator(".row").filter({ hasText: "test 第1页" }).waitFor();
    assert.equal(new URL(p.url()).hash, hash.split("&")[0]);
  }
  await p.unroute(pattern, mock);
  await click("岗位探索");
  await click("重置");
  await p.locator(".row").first().waitFor();
  assert.equal(new URL(p.url()).hash, "#jobs");
}
async function enter(name, width) {
  const p = await browser.newPage({
    viewport: { width, height: 850 },
    serviceWorkers: "block",
  });
  p.setDefaultTimeout(8000);
  p.on("pageerror", (err) => errors.push(String(err)));
  let expectedStatus = 0;
  p.on("response", (r) => {
    if (expectedStatus && r.status() === expectedStatus) {
      expectedStatus = 0;
      return;
    }
    if (r.status() >= 400 && !r.url().endsWith("/auth/me"))
      errors.push(r.status() + " " + r.url());
  });
  const click = (name) =>
    p.getByRole("button", { name, exact: true }).first().click();
  await p.goto(process.argv[2]);
  await click("创建新账户");
  const username = name + Date.now();
  await p.getByLabel("用户名").fill(username);
  await p.getByLabel("密码").fill("temporary-demo");
  await click("注册并进入工作台");
  await p.locator(".row").first().waitFor();
  if (width === 1366) {
    const board = p.locator(".board-tabs");
    const byCategory = (url) =>
      url.pathname === "/api/jobs" &&
      url.searchParams.get("category") === "银行" &&
      url.searchParams.get("page_size") === "6";
    let count = 0;
    await p.route(byCategory, (route) => {
      count++;
      if (count === 1)
        return route.fulfill({
          status: 422,
          json: { detail: [{ msg: "分类参数错误" }] },
        });
      if (count === 2)
        return route.fulfill({
          contentType: "text/html",
          body: "<html>unexpected</html>",
        });
      return route.fulfill({ json: { items: [], total: 0 } });
    });
    expectedStatus = 422;
    await board.getByText("银行", { exact: true }).click();
    await p.getByText("分类参数错误").waitFor();
    await click("重试");
    await p.getByText(/服务返回的数据格式异常/).waitFor();
    await click("重试");
    await p.getByText(/暂无该分类岗位/).waitFor();
    await board.getByText("最新收录").click();
    await p.unroute(byCategory);
  }
  await click("消息中心");
  await click("提醒设置");
  await p.getByLabel("岗位或单位关键词").fill("金融科技");
  await click("保存提醒设置");
  await p.getByText("提醒设置已保存").waitFor();
  await click("关闭消息");
  await p.locator(".inbox").waitFor({ state: "detached" });
  assert.equal(await p.evaluate(() => document.body.scrollWidth), width);
  await p.evaluate(async () => {
    const { workspace } = await (await fetch("/api/auth/me")).json();
    const seed = (scope, title) =>
      localStorage.setItem(
        "recruit.resume.pending.v1." + scope + ":sample",
        JSON.stringify({
          id: "sample",
          title,
          elements: [],
          updatedAt: new Date().toISOString(),
        }),
      );
    seed(workspace, "本账户恢复测试");
    seed("another-workspace", "别人的草稿");
  });
  for (const tab of ["简历工坊", "个人中心", "临近截止", "岗位探索"]) {
    await click(tab);
    if (tab === "简历工坊") {
      await p.getByText(/本账户恢复测试/).waitFor();
      assert.equal(await p.getByText(/别人的草稿/).count(), 0);
      await p.locator("canvas.a4-canvas").waitFor();
    }
    await p.locator(".spin").waitFor({ state: "hidden" });
    assert.equal(await p.evaluate(() => document.body.scrollWidth), width, tab);
  }
  await checkFilters(p, click);
  await p.locator(".row").first().click();
  assert.equal(await p.getByLabel("求职备注").inputValue(), "");
  await p.locator("dialog select").first().selectOption("applied");
  await p.getByLabel("求职备注").fill(name);
  if (width === 320) {
    let saves = 0;
    p.on("request", (r) => {
      if (r.method() === "PATCH" && r.url().includes("/api/jobs/")) saves++;
    });
    await p.context().clearCookies();
    expectedStatus = 401;
    await click("保存岗位");
    const gate = p.getByRole("dialog", { name: "登录已过期或已切换" });
    await gate.waitFor();
    assert.equal(expectedStatus, 0);
    expectedStatus = 401;
    await gate.getByLabel("登录密码").fill("wrong-password");
    await gate.getByRole("button", { name: "重新登录" }).click();
    await gate.getByText("用户名或密码错误").waitFor();
    assert.equal(expectedStatus, 0);
    await gate.getByLabel("登录密码").fill("temporary-demo");
    await gate.getByRole("button", { name: "重新登录" }).click();
    await gate.waitFor({ state: "detached" });
    assert.equal(await p.getByLabel("求职备注").inputValue(), name);
    assert.equal(saves, 1);
  }
  await click("保存岗位");
  await p.locator("dialog").waitFor({ state: "hidden" });
  await p.reload();
  await click("我的投递");
  await click("已投递");
  await p.getByText(name, { exact: false }).last().waitFor();
  await p.locator(".row").first().click();
  assert.equal(await p.getByLabel("求职备注").inputValue(), name);
  await click("关闭");
  await click("个人中心");
  await p.locator(".security summary").click();
  await p.getByText(/当前会话/).waitFor();
  assert.equal(await p.evaluate(() => document.body.scrollWidth), width);
  await p.getByLabel("当前密码", { exact: true }).fill("temporary-demo");
  await p.getByLabel("新密码", { exact: true }).fill("another-demo-password");
  await p
    .getByLabel("确认新密码", { exact: true })
    .fill("another-demo-password");
  p.on("dialog", (d) => d.accept());
  await click("修改密码并退出");
  await p.getByText("登录求职雷达").waitFor();
  await p.getByLabel("用户名").fill(username);
  await p.getByLabel("密码").fill("another-demo-password");
  await click("登录");
  await p.locator(".row").first().waitFor();
  await click("我的投递");
  await click("已投递");
  await p.locator(".row").first().click();
  assert.equal(await p.getByLabel("求职备注").inputValue(), name);
  await p.close();
  return username;
}
async function manage(username) {
  const p = await browser.newPage({
    serviceWorkers: "block",
    viewport: { width: 320, height: 850 },
  });
  p.setDefaultTimeout(8000);
  p.on("dialog", (d) => d.accept());
  const click = (name) =>
    p.getByRole("button", { name, exact: true }).first().click();
  await p.goto(process.argv[2]);
  await p.getByLabel("用户名").fill(process.env.TEST_RADAR_ADMIN);
  await p.getByLabel("密码").fill(process.env.TEST_RADAR_PASS);
  await click("登录");
  await p.locator(".row").first().waitFor();
  const submitted = [];
  let phase = "运行中";
  await p.route("**/api/sources/tasks", (route) => {
    submitted.push(route.request().postDataJSON());
    if (submitted.length === 2) phase = "完成";
    return route.fulfill({ status: 202, json: { id: submitted.length } });
  });
  await p.route("**/api/sources/tasks/history", (route) => {
    const retry = phase === "完成";
    const sample = {
      source_name: "bank",
      display_name: "测试银行招聘",
      status: retry ? "完成" : phase === "运行中" ? "采集中" : "失败",
      fetched: 3,
      inserted: 1,
      updated: 2,
      filtered: 0,
      elapsed_ms: 900,
      enabled: 1,
      latest: 1,
      reason: "请求超时，请稍后重试",
      attempt: retry ? 1 : 0,
      parent_id: retry ? 1 : null,
    };
    const steps = retry
      ? [sample]
      : [
          sample,
          {
            ...sample,
            source_name: "other",
            display_name: "测试高校",
            status: "完成",
          },
        ];
    return route.fulfill({
      json: {
        enabled: false,
        auto_retry: false,
        minutes: 30,
        runs: submitted.length
          ? [
              {
                id: submitted.length,
                started: "2026-01-02 12:00:00",
                origin: retry ? "手动重试" : "手动",
                status: phase,
                inserted: 1,
                steps,
              },
            ]
          : [],
      },
    });
  });
  await click("系统设置");
  await click("采集全部启用来源");
  await p.getByText("1 / 2 个来源已结束").waitFor();
  await p.reload();
  await p.getByText("1 / 2 个来源已结束").waitFor();
  assert(
    await p.getByRole("button", { name: "采集全部启用来源" }).isDisabled(),
  );
  phase = "部分失败";
  await p.getByText("请求超时，请稍后重试").waitFor();
  assert.equal(await p.evaluate(() => document.body.scrollWidth), 320);
  await click("重试此来源");
  await p.getByText(/来自 #1/).waitFor();
  assert.deepEqual(submitted, [{}, { source_name: "bank", retry_of: 1 }]);
  await click("来源质量");
  const quality = p.locator(".quality");
  const row = quality.locator(".item").first();
  await row.locator("summary").click();
  await quality.getByText("公共岗位字段").first().waitFor();
  for (const width of [320, 390, 1366]) {
    await p.setViewportSize({ width, height: 850 });
    assert.equal(await p.evaluate(() => document.body.scrollWidth), width);
    assert.equal(
      await quality.evaluate((el) => el.scrollWidth <= el.clientWidth),
      true,
    );
  }
  await p.setViewportSize({ width: 320, height: 850 });
  await p.getByLabel("搜索来源").fill("ncss");
  assert.equal(await quality.locator(".item").count(), 1);
  if (!(await row.evaluate((el) => el.open)))
    await row.locator("summary").click();
  await click("最近核对记录");
  await quality.getByText(/当前截止覆盖/).waitFor();
  const base = "**/api/sources/ncss/deadlines/";
  await p.route(base + "scan", (route) =>
    route.fulfill({
      json: {
        coverage: { known: 1, total: 10 },
        scanned: [32],
        items: [
          {
            id: 32,
            title: "测试研发岗",
            company: "测试单位",
            day: "2027-01-15",
            token: "demo",
            notes: [],
            url: "https://job.ncss.cn/sample",
            checked: "2026-12-18 12:00:00",
            evidence: [
              {
                day: "2027-01-15",
                origin: "职位详情",
                quote: "报名截止时间：2027年1月15日",
                url: "https://job.ncss.cn/sample",
              },
            ],
          },
        ],
      },
    }),
  );
  await p.route(base + "confirm", (route) => {
    assert.deepEqual(route.request().postDataJSON(), { token: "demo" });
    return route.fulfill({
      json: {
        before: { known: 1, total: 10 },
        after: { known: 2, total: 10 },
        deadline: "2027-01-15",
      },
    });
  });
  await click("检查缺失日期");
  await quality.getByText("报名截止时间：2027年1月15日").waitFor();
  assert.equal(await p.evaluate(() => document.body.scrollWidth), 320);
  await click("确认回填 2027-01-15");
  await quality.getByText(/提升到 2 \/ 10/).waitFor();
  await row.waitFor();
  const response = p.waitForResponse((r) =>
    r.url().endsWith("/api/sources/quality?days=30"),
  );
  await p.getByLabel("统计周期").selectOption("30");
  assert.equal((await (await response).json()).days, 30);
  await quality.locator(".item").first().waitFor();
  await p.getByLabel("来源范围").selectOption("alerts");
  assert.equal(await quality.locator(".item:not(:has(.warn))").count(), 0);
  await p.getByLabel("搜索来源").fill("不存在的模拟来源");
  await quality.getByText("当前条件下没有来源").waitFor();
  await click("系统运维");
  await p.getByRole("button", { name: "完整性检查" }).waitFor();
  if (await p.getByRole("button", { name: "隔离失效缓存" }).isVisible()) {
    await click("隔离失效缓存");
    await p.getByText(/已隔离/).waitFor();
  }
  await click("完整性检查");
  await p.getByText(/完整性检查成功/).waitFor();
  await click("创建备份");
  await p.getByText(/创建备份成功/).waitFor();
  await click("恢复演练");
  await p.getByText(/恢复演练成功/).waitFor();
  assert.equal(await p.evaluate(() => document.body.scrollWidth), 320);
  await click("用户管理");
  await p.getByLabel("搜索用户名").fill(username);
  await click("查询");
  await p.getByText("共 1 个账户").waitFor();
  assert.equal(await p.evaluate(() => document.body.scrollWidth), 320);
  for (const [action, next] of [
    ["停用", "启用"],
    ["启用", "设为管理员"],
    ["设为管理员", "改为普通用户"],
    ["改为普通用户", "设为管理员"],
  ]) {
    await click(action);
    await p.getByRole("button", { name: next, exact: true }).waitFor();
  }
  await p.locator(".users summary").click();
  assert.equal((await p.locator(".users details .member").count()) >= 4, true);
}
try {
  const username = await enter("甲的投递", 320);
  await enter("手机测试", 390);
  await enter("乙的投递", 1366);
  await manage(username);
  assert.deepEqual(errors, []);
  console.log("Portal isolation OK");
} finally {
  console.log(errors);
  await browser.close();
}
