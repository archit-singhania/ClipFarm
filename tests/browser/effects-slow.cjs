// The real effects must be observable when RAF callbacks arrive only twice/sec.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {chromium} = require('playwright-core');

const root = path.resolve(__dirname,'../..');
const directory = fs.mkdtempSync(path.join(os.tmpdir(),'clipfarm-effects-slow-'));
let server,browser;
async function main() {
  const python=process.env.PYTHON || path.join(root,'.venv/bin/python');
  server=spawn(python,['-u','-m','framefold.server','--port','0','--no-worker','--no-publisher'],{
    cwd:root,env:{...process.env,CLIPFARM_DATA:directory,FRAMEFOLD_DATA:directory},stdio:['ignore','pipe','pipe']});
  server.stderr.resume();
  const first=(await once(server.stdout,'data'))[0].toString();
  const base=first.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
  assert.ok(base,first);
  browser=await chromium.launch({executablePath:process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
  const context=await browser.newContext({viewport:{width:1360,height:900},reducedMotion:'no-preference'});
  await context.addInitScript(()=>{
    const native=requestAnimationFrame;
    window.requestAnimationFrame=callback=>document.querySelector('.particle-field')
      ?setTimeout(()=>callback(performance.now()),500):native(callback);
  });
  await require('./effects.cjs')(context,base);
  console.log('Slow-frame regression passed: actual effects rendered and observed at 500 ms RAF cadence.');
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{
  if(browser)await browser.close();
  if(server&&server.exitCode===null){const stopped=once(server,'exit');server.kill('SIGTERM');await stopped;}
  fs.rmSync(directory,{recursive:true,force:true});
});
