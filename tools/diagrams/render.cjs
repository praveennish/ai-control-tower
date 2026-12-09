// Renders every docs/diagrams/src/*.mmd (Mermaid) file to docs/diagrams/png/*.png.
//
// Usage:
//   cd tools/diagrams && npm ci && node render.cjs            # all diagrams
//   node render.cjs uc-01                                     # only files whose name contains "uc-01"
//
// Requires Playwright with Chromium. MERMAID_JS may point to a mermaid.min.js file to use instead
// of the local node_modules copy.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const root = path.resolve(__dirname, '../..');
const srcDir = path.join(root, 'docs/diagrams/src');
const outDir = path.join(root, 'docs/diagrams/png');
const mermaidJs =
  process.env.MERMAID_JS || require.resolve('mermaid/dist/mermaid.min.js', { paths: [__dirname] });

(async () => {
  const filter = process.argv[2];
  const files = fs
    .readdirSync(srcDir)
    .filter((f) => f.endsWith('.mmd'))
    .filter((f) => !filter || f.includes(filter))
    .sort();

  const browser = await chromium.launch();
  const page = await browser.newPage({ deviceScaleFactor: 2, viewport: { width: 1800, height: 1200 } });
  await page.setContent(
    '<html><body style="background:#ffffff;margin:0">' +
      '<div id="c" style="display:inline-block;padding:24px;background:#ffffff"></div></body></html>'
  );
  await page.addScriptTag({ path: mermaidJs });
  await page.evaluate(() =>
    window.mermaid.initialize({
      startOnLoad: false,
      theme: 'default',
      securityLevel: 'strict',
      fontFamily: 'Arial, Helvetica, sans-serif',
      sequence: { showSequenceNumbers: true },
    })
  );

  for (const f of files) {
    const text = fs.readFileSync(path.join(srcDir, f), 'utf8');
    const svg = await page.evaluate(async (t) => {
      const id = 'd' + Math.random().toString(36).slice(2);
      const { svg } = await window.mermaid.render(id, t);
      return svg;
    }, text);
    await page.evaluate((s) => {
      const c = document.getElementById('c');
      c.innerHTML = s;
      const el = c.querySelector('svg');
      el.style.maxWidth = 'none';
    }, svg);
    const box = await page.$('#c');
    await box.screenshot({ path: path.join(outDir, f.replace(/\.mmd$/, '.png')) });
    console.log('rendered', f);
  }
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
