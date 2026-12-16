// Real Chrome/WebGL verification. No posts, account changes or saved edits.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'../..');
const base=process.env.PREMIUM_BASE_URL||'http://127.0.0.1:8765';
const reportFile=process.env.PREMIUM_QA_REPORT||'/tmp/clipfarm-premium-qa.json';
const manifest=JSON.parse(fs.readFileSync(path.join(root,'data/exports/cartoon-100/batch-state.json')));
const clip=manifest.clips['1'];
const report={started_at_utc:new Date().toISOString(),base,checks:[],errors:[],limitations:[
  'Headless installed Chrome on this Mac; mobile sizes are emulated, not a real phone.',
  'Hidden-document behavior is explicitly emulated because headless Chrome reports all tabs visible.'
]};
const save=()=>fs.writeFileSync(reportFile,JSON.stringify(report,null,2));
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
// Cover both the shell's 450 ms delay and its 1.8 s idle callback timeout.
const mountWindowMs=2500;
const snapshot=p=>p.evaluate(()=>window.ClipFarmMotion.snapshot());
const frames=s=>s.scene?.actual?.renderedFrames||0;
let browser;
async function check(name,action){const evidence=await action();report.checks.push({name,passed:true,evidence});save();console.log('PASS '+name);}
async function page(options={},setup){
  const context=await browser.newContext({viewport:{width:1440,height:1000},reducedMotion:'no-preference',...options});
  await context.addCookies([{name:'framefold',value:manifest.owner,url:base,httpOnly:true,sameSite:'Strict'}]);
  if(setup)await context.addInitScript(setup);
  await context.addInitScript(()=>{window.__premiumPolicy=[];document.addEventListener('securitypolicyviolation',e=>window.__premiumPolicy.push(e.violatedDirective));});
  const p=await context.newPage();p.on('pageerror',e=>report.errors.push(e.message));
  await p.goto(base+'/#/');await p.locator('#generate').waitFor();
  await p.waitForFunction(()=>!!window.ClipFarmMotion);
  return {p,context};
}
async function running(p){await p.evaluate(()=>document.activeElement?.blur());await p.waitForFunction(()=>ClipFarmMotion.snapshot().running,{},{timeout:20000});}
async function paused(p){await p.waitForFunction(()=>!ClipFarmMotion.snapshot().running);const first=await snapshot(p);await sleep(250);const last=await snapshot(p);assert.equal(frames(last),frames(first));return last;}
async function noOverflow(p){assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));}
function gpu(p){return p.locator('#ambient-background .ambient-canvas').evaluate(canvas=>{
  const gl=canvas.getContext('webgl2'),program=gl?.getParameter(gl.CURRENT_PROGRAM);
  const uniform=name=>{const v=program&&gl.getUniform(program,gl.getUniformLocation(program,name));return ArrayBuffer.isView(v)?[...v]:v;};
  return {webgl2:gl instanceof WebGL2RenderingContext,program:!!program,diffuse:uniform('diffuse'),matrix:uniform('modelViewMatrix')};
});}
async function videoSample(p,milliseconds){
  const video=p.locator('.monitor-image video');
  await video.evaluate(async v=>{v.muted=true;v.loop=true;await v.play();});
  const initial=await video.evaluate(v=>{const q=v.getVideoPlaybackQuality();return {total:q.totalVideoFrames,dropped:q.droppedVideoFrames};});
  const sceneStart=frames(await paused(p)),samples=[],start=performance.now();
  while(performance.now()-start<milliseconds){await sleep(Math.min(30000,milliseconds-(performance.now()-start)));samples.push(await video.evaluate(v=>{const q=v.getVideoPlaybackQuality();return {total:q.totalVideoFrames,dropped:q.droppedVideoFrames,paused:v.paused,error:v.error?.message||null};}));console.log('PERF video '+Math.round((performance.now()-start)/1000)+' seconds');}
  const last=samples.at(-1),sceneEnd=frames(await snapshot(p));
  assert.ok(samples.every(s=>!s.paused&&!s.error));assert.equal(sceneStart,sceneEnd);
  await video.evaluate(v=>v.pause());
  return {elapsed_ms:performance.now()-start,presented:last.total-initial.total,dropped:last.dropped-initial.dropped,drop_fraction:(last.dropped-initial.dropped)/Math.max(1,last.total-initial.total),scene_frames_while_playing:sceneEnd-sceneStart,samples};
}
async function main(){
  browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
  const {p,context}=await page();
  await check('Real WebGL2 scene, measured geometry and pixel budgets',async()=>{
    await running(p);const first=await snapshot(p),before=await gpu(p);await sleep(1250);const after=await snapshot(p),actual=after.scene.actual;
    assert.equal(after.canvasCount,1);assert.equal(after.moduleLoads,1);assert.ok(before.webgl2&&before.program);assert.ok(actual.drawCalls>0&&actual.drawCalls<=8);assert.ok(actual.triangles>0&&actual.triangles<10000);assert.ok(actual.pixels<=1000000&&actual.dpr<=1.25);assert.ok(frames(after)>frames(first));assert.ok(frames(after)-frames(first)<=42);
    assert.notDeepEqual((await gpu(p)).matrix,before.matrix,'Actual GPU transform should move while idle');
    await p.screenshot({path:'/tmp/clipfarm-premium-final-generator-desktop.png'});return after;
  });
  await check('Editing, native modal and declared upload/export activity stop RAF',async()=>{
    await p.locator('[data-mode=link]').click();await p.locator('#link').focus();assert.ok((await paused(p)).reasons.includes('form-editing'));
    await p.locator('#link').fill('https://example.org/local-check.mp4');await p.evaluate(()=>document.activeElement.blur());await running(p);
    await p.evaluate(()=>{const d=document.createElement('dialog');d.id='qa-motion-dialog';d.textContent='Local motion check';document.body.append(d);d.showModal();});assert.ok((await paused(p)).reasons.includes('dialog'));
    await p.evaluate(()=>{const d=document.getElementById('qa-motion-dialog');d.close();d.remove();});await running(p);
    for(const key of ['qa-upload','qa-render']){await p.evaluate(k=>ClipFarmMotion.setActivity(k,true),key);assert.ok((await paused(p)).reasons.includes(key));await p.evaluate(k=>ClipFarmMotion.setActivity(k,false),key);await running(p);}return {native_editing:true,native_dialog:true,upload_and_render_activity_api:true};
  });
  await check('Actual video playback pauses the background and resumes after pause',async()=>{
    await p.locator('[data-mode=upload]').click();await p.locator('#upload').setInputFiles(clip.path);await p.locator('.monitor-image video').waitFor();await running(p);
    const result=await videoSample(p,1500);await running(p);return result;
  });
  await check('Hidden-document event stops and resumes RAF',async()=>{
    await p.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'));});assert.ok((await paused(p)).reasons.includes('hidden'));
    await p.evaluate(()=>{delete document.hidden;document.dispatchEvent(new Event('visibilitychange'));});await running(p);return {visibility_property_and_event_emulated:true};
  });
  await check('Three theme palettes reach actual GPU material uniforms',async()=>{
    await p.evaluate(()=>ClipFarmMotion.setActivity('qa-theme',true));await paused(p);const values=[];
    for(const theme of ['charcoal','forest','navy']){await p.locator('#theme-button').click();await p.locator(`#theme-picker input[value=${theme}]`).check();await p.keyboard.press('Escape');await sleep(100);values.push({theme,gpu:await gpu(p)});}
    assert.equal(new Set(values.map(v=>JSON.stringify(v.gpu.diffuse))).size,3);await p.evaluate(()=>ClipFarmMotion.setActivity('qa-theme',false));await running(p);return values;
  });
  await check('Fifty route changes retain one scene and one current WebGL context',async()=>{
    const init=(await snapshot(p)).rendererInitCount;
    for(let i=0;i<50;i++){await p.goto(base+'/'+['#/','#/runs','#/publishing','#/effects','#/publishing/compose'][i%5]);await p.locator('#main>*').first().waitFor();assert.ok((await snapshot(p)).canvasCount<=1);}
    await p.goto(base+'/#/');await running(p);const state=await snapshot(p);assert.equal(state.rendererInitCount,init);assert.equal(state.canvasCount,1);return state;
  });
  await check('Motion preference UI persists Off without loading WebGL on reload',async()=>{
    await p.locator('#motion-select').selectOption('off');await p.waitForFunction(()=>ClipFarmMotion.snapshot().canvasCount===0);await p.reload();await p.locator('#generate').waitFor();await sleep(mountWindowMs);const off=await snapshot(p);assert.equal(off.preference,'off');assert.equal(off.canvasCount,0);assert.equal(off.moduleLoads,0);
    await p.goto(base+'/#/effects');await p.getByRole('link',{name:'Start sample run'}).click();await sleep(200);assert.equal(await p.locator('.tunnel,.particle-field,.genie-frame').count(),0);await p.locator('#motion-select').selectOption('auto');await p.goto(base+'/#/');await running(p);return off;
  });
  await check('Live OS reduced-motion changes release the scene',async()=>{await p.emulateMedia({reducedMotion:'reduce'});await p.waitForFunction(()=>ClipFarmMotion.snapshot().effectiveMode==='reduced');await p.waitForFunction(()=>ClipFarmMotion.snapshot().canvasCount===0);const reduced=await snapshot(p);await p.emulateMedia({reducedMotion:'no-preference'});await running(p);return reduced;});
  await check('Context loss falls back without breaking the page',async()=>{await p.locator('.ambient-canvas').evaluate(c=>c.getContext('webgl2').getExtension('WEBGL_lose_context').loseContext());await p.waitForFunction(()=>ClipFarmMotion.snapshot().status==='fallback');assert.equal((await snapshot(p)).canvasCount,0);assert.ok(await p.locator('#generate').isVisible());return snapshot(p);});
  assert.deepEqual(await p.evaluate(()=>window.__premiumPolicy),[]);await context.close();
  await check('An in-flight scene import cannot mount after switching motion Off',async()=>{
    const c=await browser.newContext({viewport:{width:1440,height:1000},reducedMotion:'no-preference'});
    const q=await c.newPage();
    q.on('pageerror',e=>report.errors.push(e.message));
    let release;
    const gate=new Promise(resolve=>release=resolve);
    await q.route('**/ambient.bundle.js',async route=>{await gate;await route.continue();});
    try {
      const requested=q.waitForRequest('**/ambient.bundle.js');
      await q.goto(base+'/#/');
      await requested;
      await q.locator('#motion-select').selectOption('off');
      release();
      await q.waitForFunction(()=>ClipFarmMotion.snapshot().moduleLoads===1);
      await sleep(150);
      const off=await snapshot(q);
      assert.equal(off.rendererInitCount,0);
      assert.equal(off.canvasCount,0);
      assert.equal(off.running,false);
      await q.locator('#motion-select').selectOption('auto');
      await running(q);
      const auto=await snapshot(q);
      assert.equal(auto.moduleLoads,1);
      assert.equal(auto.rendererInitCount,1);
      assert.equal(auto.canvasCount,1);
      return {off_renderer_count:off.rendererInitCount,auto_renderer_count:auto.rendererInitCount,module_loads:auto.moduleLoads};
    } finally {release();await c.close();}
  });
  for(const kind of ['reduced','forced-colors','mobile','blocked-webgl','blocked-module'])await check('Safe startup fallback: '+kind,async()=>{
    const opts=kind==='reduced'?{reducedMotion:'reduce'}:kind==='forced-colors'?{forcedColors:'active'}:kind==='mobile'?{viewport:{width:390,height:844},isMobile:true,hasTouch:true}:{};
    const setup=kind==='blocked-webgl'?()=>{const old=HTMLCanvasElement.prototype.getContext;HTMLCanvasElement.prototype.getContext=function(type,...args){return type==='webgl2'?null:old.call(this,type,...args);};}:undefined;
    const c=await browser.newContext({viewport:{width:1440,height:1000},reducedMotion:'no-preference',...opts});if(setup)await c.addInitScript(setup);if(kind==='blocked-module')await c.route('**/ambient.bundle.js',r=>r.abort());const q=await c.newPage();q.on('pageerror',e=>report.errors.push(e.message));await q.goto(base+'/#/');await q.locator('#generate').waitFor();await q.waitForFunction(()=>!!ClipFarmMotion);
    if(kind.startsWith('blocked'))await q.waitForFunction(()=>ClipFarmMotion.snapshot().status==='fallback',{},{timeout:15000});else await sleep(mountWindowMs);
    const state=await snapshot(q);assert.equal(state.canvasCount,0);if(!kind.startsWith('blocked'))assert.equal(state.moduleLoads,0);await noOverflow(q);
    if(kind==='mobile')await q.screenshot({path:'/tmp/clipfarm-premium-final-generator-mobile.png'});await c.close();return state;
  });
  const perfMs=Number(process.env.PREMIUM_PERF_MS||0),videoMs=Number(process.env.PREMIUM_VIDEO_MS||0);
  if(perfMs||videoMs)await check('Measured performance sample',async()=>{
    const {p:q,context:c}=await page();await running(q);const performanceResult={idle:null,video:null};
    if(perfMs){const first=await snapshot(q),start=performance.now();while(performance.now()-start<perfMs){await sleep(Math.min(30000,perfMs-(performance.now()-start)));console.log('PERF idle '+Math.round((performance.now()-start)/1000)+' seconds');}const last=await snapshot(q);performanceResult.idle={elapsed_ms:performance.now()-start,rendered_frames:frames(last)-frames(first),actual:last.scene.actual,p95_budget_passed:last.scene.actual.cpuP95Ms<=2};assert.ok(last.running);assert.ok(performanceResult.idle.rendered_frames>0);}
    if(videoMs){await q.locator('[data-mode=upload]').click();await q.locator('#upload').setInputFiles(clip.path);await q.locator('.monitor-image video').waitFor();await q.evaluate(()=>{document.activeElement.blur();ClipFarmMotion.setAmbientEnabled(false);});const off=await videoSample(q,videoMs);await q.evaluate(()=>ClipFarmMotion.setAmbientEnabled(true));await running(q);const auto=await videoSample(q,videoMs);performanceResult.video={method:'Same-build scene-disabled vs scene-enabled-and-automatically-paused A/B, looped real1080pclip, same headless Mac Chrome; system workload not isolated.',scene_disabled:off,scene_auto_paused:auto,drop_fraction_increase:auto.drop_fraction-off.drop_fraction};assert.ok(auto.drop_fraction<=off.drop_fraction+.01);}
    await c.close();return performanceResult;
  });
  assert.deepEqual(report.errors,[]);report.passed=true;report.completed_at_utc=new Date().toISOString();save();console.log(JSON.stringify({passed:true,checks:report.checks.length,report:reportFile}));
}
main().catch(e=>{report.passed=false;report.errors.push(e.stack||String(e));save();console.error(e);process.exitCode=1}).finally(async()=>{if(browser)await browser.close();});
