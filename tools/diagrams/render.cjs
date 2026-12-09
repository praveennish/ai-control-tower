// Renders every docs/diagrams/src/*.mmd (Mermaid) file to docs/diagrams/png/*.png (3x, for slides
// and chat) and docs/diagrams/svg/*.svg (vector, zoomable).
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
const svgDir = path.join(root, 'docs/diagrams/svg');
fs.mkdirSync(svgDir, { recursive: true });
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
  const page = await browser.newPage({ deviceScaleFactor: 3, viewport: { width: 2400, height: 1600 } });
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
      htmlLabels: false,
      fontFamily: 'Arial, Helvetica, sans-serif',
      themeVariables: { fontSize: '20px', fontFamily: 'Arial, Helvetica, sans-serif' },
      flowchart: { htmlLabels: false, nodeSpacing: 60, rankSpacing: 80, padding: 18, wrappingWidth: 420 },
      sequence: {
        showSequenceNumbers: true, actorFontSize: 20, messageFontSize: 18, noteFontSize: 17,
        actorMargin: 90, messageMargin: 48, boxMargin: 12, wrap: true, width: 220,
      },
    })
  );

  for (const f of files) {
    const text = fs.readFileSync(path.join(srcDir, f), 'utf8');
    const svg = await page.evaluate(async (t) => {
      const id = 'd' + Math.random().toString(36).slice(2);
      const { svg } = await window.mermaid.render(id, t);
      return svg;
    }, text);
    // Mermaid emits width="100%" + max-width, which lets the browser shrink the diagram to the
    // container. Pin the SVG to its natural (viewBox) size so nothing is scaled down.
    const sized = await page.evaluate((s) => {
      const c = document.getElementById('c');
      c.innerHTML = s;
      const el = c.querySelector('svg');
      const vb = el.viewBox.baseVal;
      el.removeAttribute('style');
      el.setAttribute('width', String(Math.ceil(vb.width)));
      el.setAttribute('height', String(Math.ceil(vb.height)));
      el.setAttribute('style', 'background:#ffffff');
      return el.outerHTML;
    }, svg);
    // Vector copy: sharp at any zoom level. Self-contained SVG text (htmlLabels off).
    fs.writeFileSync(path.join(svgDir, f.replace(/\.mmd$/, '.svg')), sized);
    const box = await page.$('#c');
    await box.screenshot({ path: path.join(outDir, f.replace(/\.mmd$/, '.png')) });
    console.log('rendered', f);
  }
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
