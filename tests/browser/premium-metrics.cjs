// Read-only current-build responsiveness comparison. No source uploads or social actions.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {performance}=require('node:perf_hooks');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'../..');
const base=process.env.PREMIUM_BASE_URL||'http://127.0.0.1:8765';
const headed = process.env.PREMIUM_HEADED === '1';
const reportPath=process.env.PREMIUM_METRICS_REPORT||path.join(root,'docs/premium-ui-performance.json');
const baseline=JSON.parse(fs.readFileSync(path.join(root,'docs/premium-ui-baseline.json')));
const manifest=JSON.parse(fs.readFileSync(path.join(root,'data/exports/cartoon-100/batch-state.json')));
const summary=s=>({samples_ms:s,median_ms:[...s].sort((a,b)=>a-b)[Math.floor(s.length/2)],p95_ms:[...s].sort((a,b)=>a-b)[Math.ceil(s.length*.95)-1]});
const report={recorded_at_utc:new Date().toISOString(),browser:headed ? 'installed Chrome, visible window' : 'installed Chrome, headless',base,modes:[],screenshots:[],errors:[],mutations_blocked:[],limitations:[
  'Classic is the current build with premium styles and ambient scene disabled using ?classic=1, not the original application build.',
  'Five repeatable browser-automation samples per viewport and mode include Playwright overhead; they are not isolated native input latency.',
  'Original baseline has one route-timing sample per viewport, no layout-shift observations and a separate recording date; deltas are descriptive, not a controlled regression gate.',
  'Chrome runs on the target Mac with an emulated phone viewport. Other work on the Mac can affect timing.'
]};
let browser;
const save=()=>fs.writeFileSync(reportPath,JSON.stringify(report,null,2));
async function waitPublishing(page){await page.locator('.pub-tabs').waitFor();await page.waitForFunction(()=>!!document.querySelector('#pub-content')&&!document.querySelector('#pub-content .meta')?.textContent?.startsWith('Loading'));}
async function main(){
  browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:!headed});
  for(const viewport of [{name:'desktop',width:1440,height:1000},{name:'mobile',width:390,height:844}])for(const mode of ['classic','premium']){
    const context=await browser.newContext({viewport:{width:viewport.width,height:viewport.height},reducedMotion:'no-preference',...(viewport.name==='mobile'?{isMobile:true,hasTouch:true}:{})});
    await context.addCookies([{name:'framefold',value:manifest.owner,url:base,httpOnly:true,sameSite:'Strict'}]);
    await context.route('**/api/**',async route=>{
      if(!['GET','HEAD'].includes(route.request().method())){report.mutations_blocked.push({url:route.request().url(),method:route.request().method()});return route.abort();}
      await route.continue();
    });
    await context.addInitScript(()=>{window.__premiumCLS=0;window.__premiumLS=[];new PerformanceObserver(list=>{for(const e of list.getEntries())if(!e.hadRecentInput){window.__premiumCLS+=e.value;window.__premiumLS.push({value:e.value,time:e.startTime});}}).observe({type:'layout-shift',buffered:true});});
    const page=await context.newPage(),mediaRequests=[];page.on('pageerror',e=>report.errors.push(e.message));
    page.on('request',r=>{if(/\/api\/publishing\/assets\/[^/]+\/play/.test(r.url()))mediaRequests.push(r.url());});
    // A different query forces a full document navigation, rather than reusing
    // one document's cumulative layout-shift entries across hash routes.
    const sampleURL=i=>base+'/?'+(mode==='classic'?'classic=1&':'')+'qa_sample='+i;
    let prefix=sampleURL(0);
    const nav=[],typing=[],selection=[],selectionDriver=[],effects=[],publishing=[],cls=[];
    for(let i=0;i<5;i++){
      prefix=sampleURL(i);
      let start=performance.now();await page.goto(prefix+'#/');await page.locator('#generate').waitFor();nav.push(performance.now()-start);
      if(viewport.name==='mobile') assert.ok(await page.locator('#link').evaluate(el=>parseFloat(getComputedStyle(el).fontSize)>=16),'Avoid focus zoom on iPhone');
      await page.locator('[data-mode=link]').click();start=performance.now();await page.locator('#link').fill(`https://example.org/local-only-${i}.mp4`);typing.push(performance.now()-start);
      await page.evaluate(()=>document.activeElement.blur());await page.waitForTimeout(1400);cls.push(await page.evaluate(()=>({document_url:location.href,value:window.__premiumCLS,entries:window.__premiumLS})));
      start=performance.now();await page.goto(prefix+'#/effects');await page.getByRole('heading',{name:'Effects preview.'}).waitFor();effects.push(performance.now()-start);
      start=performance.now();await page.goto(prefix+'#/publishing/library');await waitPublishing(page);publishing.push(performance.now()-start);
      const firstVideo = page.locator('[data-asset-select]').first();
      await firstVideo.scrollIntoViewIfNeeded();
      await firstVideo.evaluate(input => {
        window.__selectionPaint = new Promise(resolve => {
          input.addEventListener('pointerdown', event => {
            const started = event.timeStamp;
            input.addEventListener('change', () => {
              requestAnimationFrame(() => requestAnimationFrame(() => resolve(performance.now() - started)));
            }, {once:true});
          }, {once:true});
        });
      });
      start = performance.now();
      await firstVideo.click();
      selectionDriver.push(performance.now() - start);
      assert.equal(await firstVideo.isChecked(), true);
      selection.push(await page.evaluate(() => window.__selectionPaint));
      await firstVideo.uncheck();
    }
    const generatorBaseline=baseline.routes.find(r=>r.route==='generator'&&r.viewport_name===viewport.name);
    const previews = await page.locator('.pub-preview-play').count();
    const players = await page.locator('.pub-video-frame video').count();
    assert.equal(previews, 100, 'All 100 library previews must be available');
    assert.equal(players, 0, 'Players are created when a preview is opened');
    assert.equal(mediaRequests.length, 0, 'Opening the library must not download videos');
    assert.equal(new Set(cls.map(s=>s.document_url)).size, 5);
    const search = page.locator('#pub-search');
    const selectAll = page.locator('#pub-select-all');
    await selectAll.check();
    const selected = page.locator('[data-asset-select]:checked');
    assert.equal(await selected.count(),100);
    const name = await page.locator('.pub-video-card').last().getAttribute('data-name');
    await search.fill(name);
    const matches = await page.locator('.pub-video-card:not([hidden])').count();
    assert.ok(matches>0 && matches<100);
    await search.fill('');
    assert.equal(await selected.count(),100);
    await selectAll.uncheck();
    assert.equal(await selected.count(),0);
    assert.equal(await page.locator('.pub-video-frame video').count(),0);
    assert.equal(mediaRequests.length,0,'Filtering and selection must leave all videos idle');
    const result={mode,viewport:viewport.name,width:viewport.width,navigation_first_usable:summary(nav),typing_fill_completion:summary(typing),effects_route:summary(effects),publishing_route:summary(publishing),layout_shift:{method:'Five independent full-document generator navigations; query sample index forces a new document.',samples:cls,max:Math.max(...cls.map(s=>s.value))},initial_library:{videos:previews,initial_players:players,media_requests:mediaRequests.length},original_baseline:{recorded_at_utc:baseline.recorded_at_utc,generator_first_usable_ms:generatorBaseline.first_usable_ms,typing:summary(generatorBaseline.interaction.samples_ms)},overflow:await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1)};
    result.original_baseline.generator_delta_ms=result.navigation_first_usable.median_ms-generatorBaseline.first_usable_ms;
    result.initial_library.selection_and_filter_verified = true;
    result.selection_completion = summary(selection);
    result.selection_completion.method = 'Pointer press through the paint following the checkbox change. Scrolling happens before the timing starts.';
    result.selection_driver_completion = summary(selectionDriver);
    result.budgets={typing_p95_under_100ms:result.typing_fill_completion.p95_ms<100,layout_shift_under_002:result.layout_shift.max<.02};
    report.modes.push(result);save();console.log(JSON.stringify({mode,viewport:viewport.name,navigation:result.navigation_first_usable.median_ms,typing:result.typing_fill_completion.p95_ms,cls:result.layout_shift.max}));
    if(mode==='premium'){
      const count=await page.locator('[data-asset-select]').count();
      if(count){for(let i=0;i<Math.min(3,count);i++)await page.locator('[data-asset-select]').nth(i).check();await page.locator('#pub-compose-selected').click();await page.locator('#pub-compose').waitFor();
        if(viewport.name==='mobile') assert.ok(await page.locator('[name=caption]').evaluate(el=>parseFloat(getComputedStyle(el).fontSize)>=16),'Caption input must avoid focus zoom');
        await page.locator('[name=caption]').fill('A little imagination goes a long way. Which moment would you replay?');await page.locator('[name=hashtags]').fill('#animation #shorts #reels');await page.evaluate(()=>{document.activeElement.blur();window.scrollTo(0,0);});
        const file=`/tmp/clipfarm-premium-final-compose-${viewport.name}.png`;await page.screenshot({path:file,fullPage:true});report.screenshots.push({file,route:'composer',fixture:'live local assets; unsaved browser-only post text',selected:Math.min(3,count)});
      }
      await page.goto(prefix+'#/publishing/queue');await waitPublishing(page);await page.locator('[data-queue-view=calendar]').click();await page.waitForTimeout(150);const file=`/tmp/clipfarm-premium-final-queue-${viewport.name}.png`;await page.screenshot({path:file,fullPage:true});report.screenshots.push({file,route:'queue posting days',fixture:'live read-only queue'});
    }
    await context.close();
  }
  report.same_build_comparisons=['desktop','mobile'].map(viewport=>{const classic=report.modes.find(r=>r.mode==='classic'&&r.viewport===viewport),premium=report.modes.find(r=>r.mode==='premium'&&r.viewport===viewport);return {viewport,median_first_usable_increase_ms:premium.navigation_first_usable.median_ms-classic.navigation_first_usable.median_ms,maximum_cls_increase:premium.layout_shift.max-classic.layout_shift.max,first_usable_100ms_budget_passed:premium.navigation_first_usable.median_ms-classic.navigation_first_usable.median_ms<100};});
  assert.deepEqual(report.errors,[]);assert.deepEqual(report.mutations_blocked,[]);assert.ok(report.modes.every(r=>!r.overflow));
  const premiumModes = report.modes.filter(result => result.mode === 'premium');
  report.budget_misses = [];
  for(const result of premiumModes){
    for(const metric of ['typing_fill_completion','selection_completion','effects_route','publishing_route']){
      if(result[metric].p95_ms >= 100) report.budget_misses.push({viewport:result.viewport,metric,p95_ms:result[metric].p95_ms});
    }
  }
  for(const result of report.same_build_comparisons){
    if(!result.first_usable_100ms_budget_passed) report.budget_misses.push({viewport:result.viewport,metric:'first_usable',increase_ms:result.median_first_usable_increase_ms});
    if(result.maximum_cls_increase >= .02) report.budget_misses.push({viewport:result.viewport,metric:'layout_shift',increase:result.maximum_cls_increase});
  }
  report.completed_at_utc=new Date().toISOString();
  assert.deepEqual(report.budget_misses, [], 'Premium UI performance budgets');
  report.passed=true;save();
}
main().catch(e=>{report.passed=false;report.errors.push(e.stack||String(e));save();console.error(e);process.exitCode=1;}).finally(async()=>{
  // Some installed-Chrome versions leave a Playwright transport handle after close.
  // Bound shutdown only after the report is saved and each context is closed.
  const shutdown=setTimeout(()=>process.exit(process.exitCode||0),5000);shutdown.unref();
  await browser?.close();
  process.exit(process.exitCode||0);
});
