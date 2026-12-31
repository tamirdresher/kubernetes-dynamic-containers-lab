const fs = require('fs');
const http = require('http');
const crypto = require('crypto');
const assert = require('assert');
const {chromium} = require('/opt/playwright-core');
(async () => {
  assert.equal(process.getuid(), 1000);
  assert(!fs.existsSync('/var/run/secrets/kubernetes.io/serviceaccount/token'));
  const marker = fs.readFileSync('/workspace/build.marker', 'utf8').trim();
  assert.equal(marker, 'harmless-toolchain-fixture-v1');
  const bytes = fs.readFileSync('/workspace/index.html');
  const sha256 = crypto.createHash('sha256').update(bytes).digest('hex');
  assert.equal(fs.readFileSync('/workspace/site.sha256', 'utf8').split(/\s+/)[0], sha256);
  const server = http.createServer((req, res) => {
    if (req.url !== '/') {
      res.writeHead(404);
      res.end();
      return;
    }
    res.setHeader('content-type', 'text/html');
    res.end(bytes);
  });
  await new Promise(resolve => server.listen(8080, '127.0.0.1', resolve));
  let browser;
  try {
    browser = await chromium.launch({
      headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage']
    });
    const context = await browser.newContext();
    await context.route('**/*', route =>
      new URL(route.request().url()).origin === 'http://127.0.0.1:8080'
        ? route.continue() : route.abort());
    const page = await context.newPage();
    await page.goto('http://127.0.0.1:8080/', {waitUntil: 'load', timeout: 15000});
    assert.equal(await page.title(), 'Dynamic toolchain fixture');
    assert.equal(await page.locator('#marker').textContent(), marker);
    assert.equal(await page.locator('#result').textContent(), 'Waiting');
    await page.locator('#check').click();
    assert.equal(await page.locator('#result').textContent(), 'Browser executed JavaScript');
    const receipt = {
      result: 'PASS',
      marker,
      sha256,
      uid: process.getuid(),
      playwright: require('/opt/playwright-core/package.json').version,
      chromium: browser.version(),
      checks: ['built-artifact-hash', 'DOM', 'JavaScript-click'],
      endpoint: 'Pod-loopback-only'
    };
    fs.writeFileSync('/workspace/browser.json', JSON.stringify(receipt, null, 2));
    fs.writeFileSync('/workspace/browser.pass', marker+'\n');
    console.log(JSON.stringify(receipt));
    console.log('PLAYWRIGHT_BROWSER_PASS');
  } finally {
    if (browser) {
      await browser.close();
    }
    await new Promise(resolve => server.close(resolve));
  }
})().catch(err => {
  console.error(err);
  process.exitCode = 1;
});
