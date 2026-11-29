// Phone layout check for the public report: at a 390px-wide viewport, in light and dark, no table
// may be wider than its container (scrollWidth <= clientWidth for every table and its .tbl box).
// Usage: node tools/arch-doc/phone_tables_check.cjs <report.html path or http(s) URL>
// Needs Playwright with a Chromium (not pinned here; not run in CI, which has no browser).
// Exit 0 when every table fits, 1 when one does not, 2 on a usage error.
const { chromium } = require('playwright');
const path = require('path');

(async () => {
  const target = process.argv[2];
  if (!target) { console.error('usage: phone_tables_check.cjs <report.html|URL>'); process.exit(2); }
  const url = /^https?:\/\//.test(target) ? target : 'file://' + path.resolve(target);
  const browser = await chromium.launch({ args: ['--no-sandbox'] });
  let bad = 0;
  for (const scheme of ['light', 'dark']) {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, colorScheme: scheme });
    await page.goto(url, { waitUntil: 'networkidle' });
    const rows = await page.$$eval('table', ts => ts.map((t, i) => {
      const box = t.closest('.tbl') || t.parentElement;
      return { i, table: t.scrollWidth, tableClient: t.clientWidth, box: box.scrollWidth, boxClient: box.clientWidth };
    }));
    for (const r of rows) {
      const ok = r.table <= r.boxClient && r.box <= r.boxClient;
      if (!ok) { bad++; console.log(`FAIL ${scheme} table ${r.i}: table ${r.table}px, box ${r.box}px in ${r.boxClient}px`); }
    }
    console.log(`${scheme}: ${rows.length} table(s) checked`);
    await page.close();
  }
  await browser.close();
  console.log(bad ? `FAIL: ${bad} table(s) wider than their container at 390px` : 'ok: every table fits at 390px');
  process.exit(bad ? 1 : 0);
})();
