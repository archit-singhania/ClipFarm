// Read-only acceptance checks against the existing app. Only disposable browser
// preferences and in-memory video selections change; no write API is called.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright-core');
const base=process.env.PREMIUM_BASE_URL||'http://127.0.0.1:8765';
const root=path.resolve(__dirname,'../..');
const reportFile=process.env.PREMIUM_THEME_REPORT||path.join(root,'docs/premium-ui-theme-checks.json');
const manifest=JSON.parse(fs.readFileSync(path.join(root,'data/exports/cartoon-100/batch-state.json')));
const report={started_at_utc:new Date().toISOString(),base,method:'Installed headless Chrome. Existing owner-scoped app data is read only; all contexts are disposable.',checks:[],errors:[],write_requests:[],limitations:[]};
const themes=['charcoal','forest','navy','oxblood','petrol','ultraviolet','ember','porcelain','matcha','rose'];
const routes=[['generator','#/','#generate'],['music','#/music','#ma-export'],['runs','#/runs','#history'],['effects','#/effects','#sample-launch'],['publishing','#/publishing','#pub-upload'],['library','#/publishing/library','#pub-upload'],['compose','#/publishing/compose','#pub-content'],['queue','#/publishing/queue','[data-queue-view]'],['accounts','#/publishing/accounts','#pub-content'],['history','#/publishing/history','#pub-history-refresh']];
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
let browser;
const save=()=>fs.writeFileSync(reportFile,JSON.stringify(report,null,2));
async function open(width,ambient){
  const context=await browser.newContext({viewport:{width,height:1000},reducedMotion:'no-preference',bypassCSP:true});
  await context.addCookies([{name:'framefold',value:manifest.owner,url:base,httpOnly:true,sameSite:'Strict'}]);
  const p=await context.newPage();
  p.on('pageerror',e=>report.errors.push(e.message));
  await p.route('**/api/**',async route=>{if(!['GET','HEAD','OPTIONS'].includes(route.request().method())){report.write_requests.push({method:route.request().method(),url:route.request().url()});await route.abort();}else await route.continue();});
  await p.goto(base+(ambient?'/?ambient=on':'/?ambient=off')+'#/');
  await p.locator('#generate').waitFor();
  await p.waitForFunction(()=>Boolean(window.ClipFarmMotion));
  if(ambient)await p.waitForFunction(()=>ClipFarmMotion.snapshot().running,{},{timeout:20000});
  await p.addScriptTag({path:require.resolve('axe-core/axe.min.js')});
  return {p,context};
}
async function scan(p,label,width,theme,ambient){
  await p.evaluate(()=>document.activeElement?.blur());
  const dimensions=await p.evaluate(()=>({width:innerWidth,scroll_width:document.documentElement.scrollWidth}));
  assert.ok(dimensions.scroll_width<=width+1,label+' overflow');
  const violations=await p.evaluate(async()=>{const result=await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}});return result.violations.map(v=>({id:v.id,impact:v.impact,targets:v.nodes.map(n=>n.target)}));});
  const severe=violations.filter(v=>['critical','serious'].includes(v.impact));
  const state=await p.evaluate(()=>ClipFarmMotion.snapshot());
  report.checks.push({screen:label,width,theme,ambient_enabled:ambient,dimensions,violations,motion:{status:state.status,canvasCount:state.canvasCount,running:state.running,reasons:state.reasons}});save();
  assert.deepEqual(severe,[],label+' severe accessibility finding');
  if(!ambient)assert.equal(state.canvasCount,0);
}
async function gpu(p){return p.locator('.ambient-canvas').evaluate(canvas=>{
  const gl=canvas.getContext('webgl2'),program=gl.getParameter(gl.CURRENT_PROGRAM),location=gl.getUniformLocation(program,'diffuse');
  return {webgl2:gl instanceof WebGL2RenderingContext,diffuse:[...gl.getUniform(program,location)],css_action:getComputedStyle(document.body).getPropertyValue('--action').trim(),css_canvas:getComputedStyle(document.body).getPropertyValue('--canvas').trim()};
});}
async function main(){
  browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
  const palettes=[];
  for(const ambient of [true,false]){
    const {p,context}=await open(1440,ambient);
    for(const theme of themes){
      await p.evaluate(value=>clipFarmTheme(value),theme);await sleep(100);
      await scan(p,'generator',1440,theme,ambient);
      if(ambient){const palette=await gpu(p);assert.ok(palette.webgl2);palettes.push({theme,...palette});}
    }
    await context.close();
  }
  assert.equal(new Set(palettes.map(p=>JSON.stringify(p.diffuse))).size,10,'All ten palettes must reach the actual GPU material');
  report.gpu_palettes=palettes;console.log('PASS Ten themes with actual WebGL and with ambient disabled at1440px');
  for(const ambient of [true,false]){
    const {p,context}=await open(1024,ambient);
    let selected=false;
    for(const [label,hash,selector] of routes){
      await p.goto(base+(ambient?'/?ambient=on':'/?ambient=off')+hash);await p.locator(selector).first().waitFor();
      if(hash.startsWith('#/publishing'))await p.waitForFunction(()=>!document.querySelector('#pub-content')?.textContent.startsWith('Loading'));
      if(label==='library'&&!selected){const first=p.locator('[data-asset-select]').first();if(await first.count()){await first.check();selected=true;}}
      await scan(p,label,1024,'charcoal',ambient);
    }
    report.checks.push({screen:'tablet-compose-data',ambient_enabled:ambient,selected_existing_video:selected});
    await p.setViewportSize({width:320,height:844});
    await p.goto(base+(ambient?'/?ambient=on':'/?ambient=off')+'#/publishing/queue');await p.locator('[data-queue-view=calendar]').click();
    await p.waitForFunction(()=>!document.querySelector('#pub-queue-view')?.textContent.includes('Loading posting days'));
    await scan(p,'posting-days',320,'charcoal',ambient);
    report.checks.at(-1).existing_post_rows=await p.locator('.pub-calendar-day li').count();
    if(!report.checks.at(-1).existing_post_rows)report.limitations.push('Posting-days320px check used the real empty queue; no API fixture or schedule was created.');
    await context.close();
  }
  assert.deepEqual(report.errors,[]);assert.deepEqual(report.write_requests,[]);
  report.passed=true;report.completed_at_utc=new Date().toISOString();save();console.log(JSON.stringify({passed:true,checks:report.checks.length,report:reportFile}));
}
main().catch(error=>{report.passed=false;report.errors.push(error.stack||String(error));save();console.error(error);process.exitCode=1;}).finally(async()=>{if(browser)await browser.close();});
