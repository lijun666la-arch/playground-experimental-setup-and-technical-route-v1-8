const { chromium } = require('playwright');
const fs = require('node:fs/promises');

async function render() {
  const [source, png, pdf, width, height, scale] = process.argv.slice(2);
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_BIN || undefined,
    headless: true,
  });
  try {
    const context = await browser.newContext({
      javaScriptEnabled: false,
      serviceWorkers: 'block',
      viewport: { width: Math.ceil(Number(width)), height: Math.ceil(Number(height)) },
      deviceScaleFactor: Number(scale),
    });
    await context.route('**/*', (route) => route.abort());
    const page = await context.newPage();
    await page.emulateMedia({ media: 'screen' });
    const svg = (await fs.readFile(source, 'utf8')).replace(/^\s*<\?xml[^?]*\?>/u, '');
    await page.setContent('<!doctype html><meta charset=utf-8>' +
      '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; ' +
      'style-src \'unsafe-inline\'; img-src data:; font-src data:">' +
      '<style>@page{margin:0}html,body{margin:0}#figure>svg{display:block;' +
      'width:' + width + 'px;height:' + height + 'px}</style>' +
      '<div id="figure">' + svg + '</div>');
    const figure = page.locator('#figure > svg');
    if (await figure.count() !== 1) throw new Error('Expected one SVG root');
    const geometry = await figure.evaluate(async (root) => {
      await document.fonts.ready;
      const frame = root.getBoundingClientRect();
      const issues = [];
      let checked = 0;
      const within = (item, region, slack) => item.left >= region.left - slack &&
        item.right <= region.right + slack && item.top >= region.top - slack &&
        item.bottom <= region.bottom + slack;
      for (const text of root.querySelectorAll('text')) {
        if (text.closest('defs, clipPath, mask, symbol, pattern, marker')) continue;
        const style = getComputedStyle(text);
        const box = text.getBoundingClientRect();
        if (!box.width || !box.height || style.visibility === 'hidden' ||
            style.display === 'none' || !text.textContent.trim()) continue;
        checked++;
        const name = text.id || text.textContent.trim().slice(0, 60);
        if (!within(box, frame, 1)) issues.push(name + ' lies outside the SVG canvas');
        if (text.dataset.fit === 'parent') {
          const shape = text.parentElement.firstElementChild.getBoundingClientRect();
          if (!within(box, shape, 1)) issues.push(name + ' lies outside its node');
        }
      }
      return { checked, issues };
    });
    if (geometry.issues.length) throw new Error(geometry.issues.join('; '));
    await figure.screenshot({ path: png, timeout: 12000 });
    await page.pdf({ path: pdf, width: width + 'px', height: height + 'px',
      printBackground: true, pageRanges: '1' });
    process.stdout.write(JSON.stringify({ version: browser.version(), labels_checked: geometry.checked }));
  } finally {
    await browser.close();
  }
}
render().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
