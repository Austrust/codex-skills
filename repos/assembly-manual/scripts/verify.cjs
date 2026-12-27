// Offline smoke test for the generated handbook. Use a rendering workstation.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const { pathToFileURL } = require('node:url');
const assert = require('node:assert/strict');

// The browser context is disposable. Never write test entries into a user's copy.
async function checkRecords(page, steps) {
  const menu=page.locator('#am-menu'), confirm=page.locator('#am-confirm');
  const completed=async()=>parseInt(await page.textContent('#am-progress'),10);
  await menu.selectOption('0');
  for(let i=1;i<=steps;i++) {
    const step=page.locator(`#am${i}`);
    assert(await step.isVisible());
    await step.locator('.am-do input').evaluateAll(inputs=>inputs.forEach(input=>input.click()));
    for(const row of await step.locator('.am-record tbody tr').all()) {
      const pass=row.locator('[type=checkbox]');
      assert(await confirm.isDisabled() && await pass.isDisabled(), '空行可通过');
      await row.locator('[type=text]').evaluateAll(inputs=>inputs.forEach(input=>{
        input.value=input.dataset.expected||'TEST';
        input.dispatchEvent(new Event('input'));
      }));
      await pass.check();
      const field=row.locator('[type=text]').first(), valid=await field.inputValue();
      await field.fill(valid==='未测'?'不合格':'未测');
      assert(await pass.isDisabled() && !await pass.isChecked(), '改写后仍保留旧的通过标记');
      if(await field.getAttribute('data-expected')) {
        await field.fill(valid+'?');
        assert(await pass.isDisabled(), '编号不符仍可确认');
      }
      await field.fill(valid);
      await pass.check();
    }
    await confirm.click();
    assert.equal(await completed(),i);
  }
  await page.reload();
  assert.equal(await completed(),steps,'进度恢复有误');
  await menu.selectOption('0');
  await confirm.click();
  assert.equal(await completed(),0,'撤销首步后仍有已验收工序');
  await menu.selectOption(String(steps-1));
  if(steps>1)assert(await confirm.isDisabled(), '可跳过未验收的前步');
}

async function verify(browser, file, width, mode) {
  const page = await browser.newPage({ offline: true, javaScriptEnabled: mode !== 'paper',
    hasTouch: true, viewport: {width, height: 820} });
  const problems = [];
  page.setDefaultTimeout(8000);
  page.on('pageerror', e => problems.push(e.message));
  page.on('request', req => { if (/^https?:/.test(req.url())) problems.push('联网请求'); });
  if (mode === 'fallback') await page.addInitScript(() => {
    const get = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (name, ...args) {
      return name.includes('webgl') ? null : get.call(this, name, ...args);
    };
  });
  await page.goto(pathToFileURL(file).href);
  await page.evaluate(() => Promise.all([...document.images].map(im => im.decode())));
  assert.equal(await page.locator('#am-proof').count(), 0, '预览尚未定稿');
  const steps = await page.locator('.am-page').count();
  assert(steps > 0 && await page.locator('#am-cover').count() === 1, '手册缺少总览或工序');
  if (mode === 'paper') {
    await page.emulateMedia({media:'print'});
    assert.equal(await page.locator('.am-page:visible').count(), steps);
    assert(await page.locator('#am-bom').isVisible());
    assert.equal(await page.locator('.am-still:visible').count(), steps+1);
  } else {
    for(let i=-1; i<steps; i++) {
      const section=page.locator(i<0?'#am-cover':`#am${i+1}`);
      assert(await section.isVisible(), `导航错误 ${i+1}`);
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`整页横向溢出 ${i+1}`);
      const detailed=await section.locator('.am-still [data-frame]').count();
      if (detailed && mode==='live') assert(await section.locator('canvas').isVisible(),`缺少交互图 ${i+1}`);
      if (detailed && mode==='fallback') assert(await section.locator('.am-still').isVisible(),`缺少静图 ${i+1}`);
      if (i>=0) assert(await page.isDisabled('#am-confirm'),`未操作即可验收 ${i+1}`);
      if (mode==='live' && await section.locator('[data-end]').isVisible()) {
        await section.locator('[data-end]').tap();
        assert.equal(await section.locator('input[type=range]').inputValue(),'100');
        await section.locator('[data-start]').tap();
        assert.equal(await section.locator('input[type=range]').inputValue(),'0');
      }
      if(i<steps-1) await page.tap('#am-next');
    }
    assert(await page.isDisabled('#am-next'));
    if(mode==='live' && width===390 && await page.locator('.am-record').count())
      await checkRecords(page,steps);
  }
  assert.deepEqual(problems, []);
  console.log(`PASS ${mode} ${width}px, ${steps} steps`);
  await page.close();
}

(async()=>{
  const file=process.argv[2];
  assert(file, 'verify.cjs handbook.html');
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH || undefined,
    args:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
  try {
    for(const width of [360,390,1120]) await verify(browser,file,width,'live');
    await verify(browser,file,390,'fallback');
    await verify(browser,file,800,'paper');
  } finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
