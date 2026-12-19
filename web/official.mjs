// Only navigate the public recruitment index. No credentials, cookies or arbitrary URLs.
import { chromium } from "playwright";
const browser = await chromium.launch({ channel: "chrome", timeout: 7000 });
try {
  const page = await browser.newPage({
    acceptDownloads: false,
    serviceWorkers: "block",
  });
  await page.goto("https://rczp.hsbank.com.cn/pc/", {
    waitUntil: "networkidle",
    timeout: 12500,
  });
  const text = await page.locator("body").innerText();
  const section = text
    .split(/\n\s*校园招聘\s*\n/)
    .at(-1)
    .split("网站声明")[0];
  const titles = await page.locator("a").allInnerTexts();
  console.log(
    JSON.stringify({
      empty: section.trim().startsWith("暂无最新招聘公告"),
      titles: titles.slice(0, 60),
    }),
  );
} finally {
  await browser.close();
}
