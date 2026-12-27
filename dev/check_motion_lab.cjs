// Run with Node and Playwright available, from the repository root.
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

async function check(browser) {
  const page = await browser.newPage({viewport:{width:1440,height:940},reducedMotion:'reduce'});
  const errors = [];
  page.on('pageerror', error => { errors.push(error.message); console.error(error.message); });
  page.setDefaultTimeout(4000);
  const base = pathToFileURL(path.resolve('docs/references/ui-control-library.html')).href;
  const lab = page.locator('#motion-lab');
  const scene = id => lab.locator('[data-scene="'+id+'"]');
  const seek = value => page.locator('#ml-time').fill(String(value));
  await page.goto(base);
  await page.click('#tab-library');
  await page.fill('#search', '文本按钮');
  await page.click('[data-component="TextButtons"]');
  for (const theme of ['dark', 'light']) {
    const sample = page.locator('#showcase [data-theme="'+theme+'"] .refresh-sample');
    const actions = sample.locator('button');
    assert.deepEqual(await actions.allTextContents(), ['稍后', '刷新全部页面', '立即刷新']);
    for (const button of await actions.all()) {
      assert.equal((await button.boundingBox()).height, 34);
      await button.click();
      assert.ok(await button.isDisabled());
      assert.equal(await sample.locator('output').textContent(), '已点击「'+await button.textContent()+'」');
    }
    await sample.locator('button:disabled').first().waitFor({state:'detached'});
  }
  await page.fill('#search', '纯文本按钮');
  await page.click('[data-component="PlainTextButtons"]');
  for (const theme of ['dark', 'light']) {
    const sample = page.locator('#showcase [data-theme="'+theme+'"] .plain-sample');
    const actions = sample.locator('button');
    assert.deepEqual(await actions.allTextContents(), ['点击查看', '加载全部']);
    for (const button of await actions.all()) {
      await page.mouse.move(0, 0);
      const idle = await button.evaluate(b => getComputedStyle(b).color);
      await button.hover();
      const rect = await button.boundingBox();
      assert.equal(rect.height, 24);
      assert.equal(await button.evaluate(b => getComputedStyle(b).backgroundColor), 'rgba(0, 0, 0, 0)');
      assert.notEqual(await button.evaluate(b => getComputedStyle(b).color), idle);
      await page.mouse.down();
      assert.ok(Math.abs((await button.boundingBox()).width / rect.width - .98) < .001);
      await page.mouse.up();
      assert.deepEqual(await button.boundingBox(), rect);
      assert.equal(await sample.locator('output').textContent(), '已点击「'+await button.textContent()+'」');
    }
  }
  await page.click('#tab-motion');
  await lab.waitFor();
  assert.equal(await page.locator('#ml-play').getAttribute('aria-label'),'播放');
  const ids = await lab.locator('nav button').evaluateAll(items => items.map(item=>item.dataset.scene));
  assert.equal(new Set(ids).size,37);
  const image = () => lab.locator('.ml-stage canvas').evaluate(canvas => canvas.toDataURL());
  for (const id of ids) {
    await scene(id).click();
    await seek(110);
    const first = await image();
    await seek(530);
    assert.ok(first !== await image(),'static scene: '+id);
    const input = lab.locator('#ml-params input').first();
    await input.fill('0');
    await page.click('#ml-reset');
    assert.notEqual(await input.inputValue(),'0');
  }
  await scene('genie').click();
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:undefined}));
  await page.click('#ml-copy');
  const copied = JSON.parse(await lab.locator('textarea').inputValue());
  assert.equal(copied.scene,'genie');
  assert.equal(copied.parameters.close,208);
  await lab.locator('[aria-label="展开"]').fill('0');
  await page.click('#ml-play');
  await page.waitForFunction(()=>document.querySelector('#ml-clock').textContent==='0 / 0 ms' &&
    document.querySelector('#ml-play').getAttribute('aria-label')==='播放');
  await page.click('#ml-reset');
  await seek(450);
  const initial = await image();
  await lab.locator('[aria-label="弯曲强度"]').fill('99');
  assert.ok(initial !== await image());
  assert.equal(await page.inputValue('#ml-time'),'450');
  await page.click('#ml-light');
  await page.selectOption('#ml-ease','spring');
  await lab.locator('[aria-label="阻尼比"]').fill('0.5');
  await page.selectOption('#ml-speed','0.1');
  await page.click('#ml-back');
  await page.waitForFunction(()=>Number(document.querySelector('#ml-time').value)<450);
  await page.click('#ml-play');
  await page.click('#ml-loop');
  await page.click('#tab-states');
  await page.waitForFunction(()=>document.querySelector('#ml-play').getAttribute('aria-label')==='播放');
  await page.click('#tab-overview');
  assert.ok(await page.isVisible('#overview'));
  await page.locator('#overview a[href^="#control-"]').first().click();
  await page.locator('#playground-detail').waitFor();
  const detail = page.url();
  await page.click('#tab-motion');
  await page.click('#tab-overview');
  assert.equal(page.url(),detail);
  await page.goto(base+'#motion-lab');
  await lab.waitFor();
  await page.emulateMedia({reducedMotion:'no-preference'});
  await scene('alert').click();
  assert.ok(Number(await page.inputValue('#ml-time'))<400,'water drop should start at the beginning');
  await page.click('#ml-start');
  for (const width of [360,768,1024,1280,1440]) {
    await page.setViewportSize({width,height:920});
    assert.ok(await page.evaluate(()=> document.documentElement.scrollWidth <= innerWidth+1),'overflow: '+width);
  }
  assert.deepEqual(errors,[]);
  console.log('PASS: 37 scenes, controls, scrubbing, navigation and responsive layouts');
}

(async () => {
  const browser = await chromium.launch({executablePath:process.env.DDM_CHROMIUM || undefined});
  try { await check(browser); } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
