// Verify the real final batch through the live read-only gallery, without posting.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');
const root = path.resolve(__dirname, '../..');
const manifest = JSON.parse(fs.readFileSync(path.join(root, 'data/exports/cartoon-100/batch-state.json')));
const clips = Object.entries(manifest.clips).sort((a,b)=>+a[0]-+b[0]).map(([number,r])=>({...r,number:+number}));
const base = process.env.CLIPFARM_GALLERY_URL || 'http://127.0.0.1:8877';
const reportPath = process.env.CLIPFARM_GALLERY_REPORT || '/tmp/clipfarm-audit-gallery.json';
const report = {checked_at_utc:new Date().toISOString(),base,clips:[],errors:[],filters:[]};
const save = () => fs.writeFileSync(reportPath, JSON.stringify(report,null,2));

async function main() {
  assert.equal(clips.length,100);
  assert.equal(manifest.final_edition.complete,true);
  const browser = await chromium.launch({executablePath:process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless:true,args:['--disk-cache-size=1','--media-cache-size=1']});
  try {
    const context = await browser.newContext({viewport:{width:1280,height:900},reducedMotion:'reduce'});
    const page = await context.newPage();
    page.on('pageerror',e=>report.errors.push(e.message));
    await page.goto(base+'/?audit=final');
    assert.equal(await page.locator('article').count(),100);
    const counts = clips.reduce((all,r)=>(all[r.film]=(all[r.film]||0)+1,all),{});
    for (const [film,expected] of Object.entries(counts)) {
      await page.locator('#film').selectOption(film);
      const actual = await page.locator('article').evaluateAll(nodes=>nodes.filter(n=>!n.hidden).map(n=>n.dataset.film));
      assert.equal(actual.length,expected,film);
      assert.ok(actual.every(v=>v===film));
      report.filters.push({film,count:actual.length,passed:true});
    }
    await page.locator('#film').selectOption('');
    await page.locator('#search').fill(clips[0].title);
    assert.equal(await page.locator('article').evaluateAll(nodes=>nodes.filter(n=>!n.hidden).length),1);
    await page.locator('#search').fill('');
    await page.locator('video').evaluate(v=>{v.muted=true});
    for (const record of clips) {
      const filename = path.basename(record.path);
      const response = await context.request.get(base+'/'+encodeURIComponent(filename),{headers:{Range:'bytes=100-199'}});
      assert.equal(response.status(),206,filename+' byte-range status');
      assert.equal(response.headers()['content-range'],`bytes 100-199/${fs.statSync(record.path).size}`);
      const actual = await response.body();
      const expected = Buffer.alloc(100), descriptor = fs.openSync(record.path,'r');
      try {fs.readSync(descriptor,expected,0,100,100)} finally {fs.closeSync(descriptor)}
      assert.deepEqual(actual,expected,filename+' byte-range content');
      await page.locator('article .poster').nth(record.number-1).click();
      await page.waitForFunction(()=>{const v=document.querySelector('video');return v.readyState>=2&&v.videoWidth>0},{},{timeout:15000});
      const metadata = await page.locator('video').evaluate(v=>({width:v.videoWidth,height:v.videoHeight,duration:v.duration}));
      assert.equal(metadata.width,1080,filename);
      assert.equal(metadata.height,1920,filename);
      assert.ok(Math.abs(metadata.duration-60)<.2,filename+' duration');
      const samples=[];
      for (const time of [.25,30,58.5]) {
        const frame = await page.locator('video').evaluate((v,target)=>new Promise((resolve,reject)=>{
          const timer=setTimeout(()=>reject(Error('Decoded video frame timed out at '+target)),15000);
          v.pause();
          v.addEventListener('seeked',async()=>{
            try {
              const decoded = new Promise(done=>v.requestVideoFrameCallback((_,m)=>done(m)));
              await v.play();
              const result=await decoded;
              v.pause();clearTimeout(timer);
              resolve({time:result.mediaTime,presentedFrames:result.presentedFrames,error:v.error?.message||null});
            } catch(e) {clearTimeout(timer);reject(e)}
          },{once:true});
          v.currentTime=target;
        }),time);
        assert.equal(frame.error,null,filename);
        assert.ok(Math.abs(frame.time-time)<.5,filename+' seek '+time);
        samples.push(frame);
      }
      await page.getByRole('button',{name:'Close player'}).click();
      await page.locator('video:not([src])').waitFor({state:'attached'});
      report.clips.push({number:record.number,file:filename,...metadata,range_bytes_verified:true,decoded_frame_samples:samples,passed:true});
      save();
      if(report.clips.length%10===0)console.log(`Browser playback verified ${report.clips.length}/100`);
    }
    assert.deepEqual(report.errors,[]);
    report.summary={clips:100,film_filters:14,decoded_frame_samples:300,passed:true};
    save();console.log(JSON.stringify(report.summary));
  } finally {await browser.close()}
}
main().catch(e=>{report.errors.push(e.stack||String(e));save();console.error(e);process.exitCode=1});
