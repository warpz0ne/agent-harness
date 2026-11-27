#!/usr/bin/env node
// Full-page screenshot of one URL. Usage: node shot.mjs URL OUT.png [WIDTH] [HEIGHT]
import { createRequire } from "node:module";

const [url, out, width = "1280", height = "800"] = process.argv.slice(2);
if (!url || !out) {
  console.error("usage: node shot.mjs URL OUT.png [WIDTH] [HEIGHT]");
  process.exit(64);
}

let chromium;
try {
  ({ chromium } = createRequire(import.meta.url)("playwright"));
} catch {
  console.error("playwright is not installed; see tools/browser/README.md");
  process.exit(69);
}

const browser = await chromium.launch();
let failed = false;
try {
  const page = await browser.newPage({ viewport: { width: Number(width), height: Number(height) } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const response = await page.goto(url, { waitUntil: "load", timeout: 30_000 });
  await page.waitForTimeout(500);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  await page.screenshot({ path: out, fullPage: true });
  const status = response ? response.status() : 0;
  console.log(JSON.stringify({ url, out, status, title: await page.title(), overflow, errors }));
  failed = errors.length > 0 || status >= 400;
} catch (e) {
  console.error(`could not load ${url}: ${e.message}`);
  failed = true;
} finally {
  await browser.close();
}
process.exit(failed ? 1 : 0);
