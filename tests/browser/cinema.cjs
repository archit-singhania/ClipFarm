/* Production-CSP interaction checks. CLIPFARM_LIVE_LINK adds a real public recording import. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {spawn, execFileSync} = require("node:child_process");
const {once} = require("node:events");
const {chromium} = require("playwright-core");

const root = path.resolve(__dirname,"../..");
const dir = fs.mkdtempSync(path.join(os.tmpdir(),"clipfarm-cinema-"));
const python = process.env.PYTHON || "python3";
const env = {...process.env, CLIPFARM_DATA:dir, FRAMEFOLD_DATA:dir, PYTHONUTF8:"1"};
const delay = ms => new Promise(resolve=>setTimeout(resolve,ms));
const children = [];
function launch(args) {
  const child = spawn(python,args,{cwd:root,env,stdio:["ignore","pipe","pipe"]});
  children.push(child);
  child.stderr.resume();
  return child;
}
async function ready(request,base,id) {
  for(let n=0;n<240;n++) {
    const job=await (await request.get(base+"/api/jobs/"+id)).json();
    if(job.state==="ready") return job;
    assert.ok(["queued","running"].includes(job.state),JSON.stringify(job));
    await delay(500);
  }
  throw Error("Render timed out");
}
async function main() {
  let browser;
  try {
    const server=launch(["-u","-m","framefold.server","--port","0","--no-worker"]);
    const base=(await once(server.stdout,"data"))[0].toString().match(/http:\/\/127\.0\.0\.1:\d+/)[0];
    const file=path.join(dir,"Motion.mp4");
    execFileSync("ffmpeg",["-v","error","-f","lavfi","-i","life=size=320x180:rate=15:random_seed=4","-t","12","-c:v","libx264","-pix_fmt","yuv420p",file]);
    browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});
    const context=await browser.newContext({viewport:{width:1360,height:900}});
    await require("./effects.cjs")(context,base);
    await require("./effects.cjs").checkTouch(browser,base);
    await context.addInitScript(()=>{
      window.policyErrors=[];
      document.addEventListener("securitypolicyviolation",e=>window.policyErrors.push(e.violatedDirective));
      window.effects=new Set();
      new MutationObserver(records=>{for(const record of records)for(const node of record.addedNodes){
        if(node.nodeType===1 && node.className)window.effects.add(String(node.className));
      }}).observe(document,{childList:true,subtree:true});
    });
    const page=await context.newPage();
    const errors=[];
    page.on("pageerror",e=>errors.push(e.message));
    const response=await page.goto(base);
    assert.match(response.headers()["content-security-policy"],/default-src 'self'/);
    await page.getByRole("button",{name:"Compare framing"}).click();
    assert.ok(await page.locator(".crop-lens.shown").isVisible());
    await page.getByRole("button",{name:"Compare framing"}).click();
    await page.locator(".monitor-image").hover();
    assert.ok(await page.locator(".crop-lens.shown").isVisible());
    await page.mouse.move(0,0);
    if(process.env.CLIPFARM_VISUAL_DIR)await page.screenshot({path:path.join(process.env.CLIPFARM_VISUAL_DIR,"generator.png")});
    let id,job;
    for(const mode of (process.env.CLIPFARM_LIVE_LINK?["file","link"]:["file"])) {
      await page.goto(base+"/#/");
      if(mode==="file") {
        await page.getByRole("button",{name:"Upload file"}).click();
        await page.getByLabel("Choose a video").setInputFiles(file);
        await page.getByRole("button",{name:"Compare framing"}).click();
        await page.waitForFunction(()=>{
          const lens=document.querySelector(".crop-lens.shown");
          return lens && lens.getContext("2d").getImageData(Math.floor(lens.width/2),Math.floor(lens.height/2),1,1).data[3]>0;
        });
      } else {
        await page.getByRole("button",{name:"Video link"}).click();
        await page.getByLabel("Public video link").fill(process.env.CLIPFARM_LIVE_LINK);
      }
      await page.getByRole("button",{name:/Generate clips/}).click();
      await page.waitForURL(/#\/runs\/[a-f0-9]{32}$/, {timeout:180000});
      id=page.url().split("/").pop();
      await page.waitForFunction(()=>ClipFarmMotion.snapshot().reasons.includes("run-rendering"));
      if(mode==="file") {
        await page.waitForFunction(()=>window.effects.has("tunnel"));
        launch(["-m","framefold.worker"]);
      }
      job=await ready(context.request,base,id);
      await page.locator(".poster-play").first().click();
      await page.waitForFunction(()=>document.querySelector(".card-art video")?.currentTime>.05);
      await page.locator(".flip").first().click();
      assert.ok(await page.locator(".flip-back").first().isVisible());
      await page.locator(".flip").first().click();
      await page.locator(".card a[href^='#/runs/']").first().click();
      await page.locator("#revision").waitFor();
      assert.ok(await page.evaluate(()=>window.effects.has("reveal-still")));
      assert.equal(await page.locator("#edit-status").textContent(),"No unsaved changes");
      await page.getByRole("button",{name:"Source preview",exact:true}).click();
      await page.waitForFunction(()=>document.querySelector(".detail-video")?.readyState>=1);
      const source=await page.locator(".detail-video").evaluate(v=>({url:v.currentSrc,width:v.videoWidth,height:v.videoHeight}));
      assert.ok(source.url.endsWith(`/api/jobs/${id}/source`));
      assert.equal(source.width,320);assert.equal(source.height,180);
      assert.ok((await page.locator(".detail-video").getAttribute("poster")).endsWith(`/api/jobs/${id}/preview`));
      await page.locator("#start").fill(String((job.clips[0].start_ms+500)/1000));
      await page.locator("#end").fill(String((job.clips[0].start_ms+2000)/1000));
      await page.locator(".detail-video").evaluate(async v=>{v.muted=true;await v.play();});
      await page.waitForFunction(()=>{const v=document.querySelector(".detail-video");return v?.paused&&v.currentTime>=Number(document.querySelector("#end").value);});
      await page.getByRole("button",{name:"Export preview",exact:true}).click();
      await page.waitForFunction(()=>document.querySelector(".detail-video")?.readyState>=1);
      assert.ok((await page.locator(".detail-video").getAttribute("src")).endsWith(`/api/clips/${job.clips[0].id}/play`));
      assert.match(await page.locator("#edit-status").textContent(),/Unsaved changes/);
      await page.getByLabel("Framing",{exact:true}).selectOption("split");
      await page.getByLabel("Split layout").selectOption("equal");
      await page.getByText("Caption style",{exact:true}).click();
      await page.getByLabel("Caption preset").selectOption("contrast");
      await page.getByLabel("Caption position").selectOption("top");
      const guides=page.getByRole("button",{name:"Caption safe areas",exact:true});
      await guides.click();assert.equal(await guides.getAttribute("aria-pressed"),"true");
      assert.ok(await page.locator(".caption-safe-guides").isVisible());
      await guides.click();assert.ok(await page.locator(".caption-safe-guides").isHidden());
      assert.equal(await page.locator(".layout-preview").getAttribute("data-framing"),"split");
      const revisionUrl=base+`/api/clips/${job.clips[0].id}/revisions`;
      await page.route(revisionUrl,route=>route.fulfill({status:503,json:{error:"Local test: save unavailable"}}));
      await page.getByRole("button",{name:"Save edited copy"}).click();
      await page.waitForFunction(()=>document.querySelector("#edit-status")?.textContent.includes("Copy was not saved"));
      assert.equal(await page.getByLabel("Caption position").inputValue(),"top");
      assert.ok(await page.getByRole("button",{name:"Save edited copy"}).isEnabled());
      await page.unroute(revisionUrl);
      await page.getByRole("button",{name:"Save edited copy"}).click();
      const originalUrl=base+"/#/runs/"+id+"/"+job.clips[0].id;
      await page.waitForURL(url=>url.href!==originalUrl);
      await page.locator("#revision").waitFor({timeout:90000});
      assert.equal(await page.getByLabel("Framing",{exact:true}).inputValue(),"split");
      assert.equal(await page.getByLabel("Caption position").inputValue(),"top");
      assert.equal(await page.locator("#edit-status").textContent(),"No unsaved changes");
      const download=page.waitForEvent("download");
      await page.getByRole("link",{name:"Download clip"}).click();
      assert.ok((await download).suggestedFilename().endsWith(".mp4"));
      job=await ready(context.request,base,id);
      await page.goto(base+"/#/runs/"+id);
      const zip=page.waitForEvent("download");
      await page.getByRole("link",{name:"Download all"}).click();
      await (await zip).saveAs(path.join(dir,"fixture.zip"));
      console.log(mode+" → render → playback → revision → MP4 and ZIP passed");
    }
    const api=base+"/api/jobs/"+id;
    // Deterministic approaching-completion snapshot, followed by the same 100 ready cards.
    const first=job.clips[0];
    const clips=Array.from({length:100},(_,i)=>({...first,id:i<2?job.clips[i].id:i.toString(16).padStart(32,"0"),rank:i+1}));
    let active=true;
    await page.route(api,route=>route.fulfill({json:{...job,state:active?"running":"ready",clips:clips.map((c,i)=>
      i===1 && active?{...c,artifact:null,state:"queued"}:c)}}));
    await page.route("**/api/clips/*/poster",route=>route.fulfill({contentType:"image/jpeg",body:fs.readFileSync(path.join(dir,id,first.id+".jpg"))}));
    await page.reload();
    await page.waitForFunction(()=>document.querySelectorAll(".card").length===100);
    assert.equal(await page.locator("video").count(),0);
    await page.locator(".poster-play").first().click();
    await page.waitForFunction(()=>document.querySelector("video")?.currentTime>.05);
    await page.locator(".flip").first().focus();
    await page.evaluate(()=>window.playerBeforePoll=document.querySelector("video"));
    active=false;
    await page.waitForFunction(()=>document.querySelectorAll(".poster-play").length===99);
    assert.ok(await page.evaluate(()=>document.querySelector("video")===window.playerBeforePoll &&
      document.activeElement===document.querySelector(".flip") && window.playerBeforePoll.currentTime>.05));
    await page.locator(".card").nth(1).scrollIntoViewIfNeeded();
    await page.waitForFunction(()=>window.effects.has("particle-field"));
    await page.getByRole("button",{name:"Reel view"}).click();
    assert.ok(await page.locator(".cylinder").isVisible());
    const center=await page.locator("[data-center]").textContent();
    await page.getByRole("button",{name:"Next clip",exact:true}).click();
    assert.notEqual(await page.locator("[data-center]").textContent(),center);
    await page.locator("[data-center]").press("ArrowLeft");
    await page.getByRole("button",{name:"View run overview"}).click();
    await page.getByRole("button",{name:"Next →"}).click();
    await page.locator(".flight-pick").first().waitFor();
    await page.keyboard.press("Escape");
    await page.locator("dialog").waitFor({state:"detached"});
    await page.getByRole("button",{name:"Reel view"}).click();
    await page.evaluate(()=>window.scrollTo(0,document.body.scrollHeight));
    await page.locator("#mini-source:not([hidden])").waitFor();
    const history=await (await context.request.get(base+"/api/jobs")).json();
    await page.route(base+"/api/jobs",route=>route.fulfill({json:Array.from({length:8},()=>history[0])}));
    await page.goto(base+"/#/runs");
    await page.locator(".history-poster").first().waitFor();
    const strip=page.locator(".history-strip");
    const rect=await strip.boundingBox();
    const x=rect.x+Math.min(rect.width-20,500), y=rect.y+50;
    await page.mouse.move(x,y);await page.mouse.down();
    await page.mouse.move(x-295,y,{steps:6});await page.mouse.up();
    await page.waitForFunction(()=>document.querySelector(".history-strip")?.scrollLeft>200);
    const touch=await browser.newContext({isMobile:true,hasTouch:true,reducedMotion:"reduce",viewport:{width:390,height:844}});
    const mobile=await touch.newPage();await mobile.goto(base);
    await mobile.getByRole("button",{name:"Compare framing"}).tap();
    assert.ok(await mobile.locator(".crop-lens.shown").isVisible());
    assert.deepEqual(await page.evaluate(()=>window.policyErrors),[]);
    assert.deepEqual(errors,[]);
    const output=path.join(dir,"example");
    execFileSync(python,["-m","framefold.demo",path.join(dir,"fixture.zip"),output,"--name","Cinema smoke test"],{cwd:root,env});
    const staticServer=launch(["-u","-m","http.server","0","--bind","127.0.0.1","--directory",output]);
    const port=(await once(staticServer.stdout,"data"))[0].toString().match(/port (\d+)/)[1];
    await page.goto("http://127.0.0.1:"+port);
    await page.locator("video").first().evaluate(v=>v.play());
    await page.getByRole("button",{name:/Theme/}).click();
    assert.ok(await page.getByRole("radio").count()===10);
    console.log("Production policy, playback persistence, 100-result view, touch/reduced-motion, and static demo passed.");
  } finally {
    if(browser)await browser.close();
    for(const child of children.reverse())if(child.exitCode===null && child.signalCode===null){const done=once(child,"exit");child.kill();await done;}
    fs.rmSync(dir,{recursive:true,force:true});
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
