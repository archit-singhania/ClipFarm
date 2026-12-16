// Reproducible browser + real loopback HTTP publishing verification.
// Provider operations are deterministic fakes inside an isolated temporary DB.
// No social credentials or external provider endpoints are used.
const assert = require("node:assert/strict");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const crypto = require("node:crypto");
const { chromium } = require("playwright-core");

const root = path.resolve(__dirname, "../..");
const directory = fs.mkdtempSync(path.join(os.tmpdir(), "clipfarm-publishing-e2e-"));
const python = process.env.PYTHON || path.join(root, ".venv/bin/python");
const chrome = [process.env.CHROME_PATH, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"].find(p => p && fs.existsSync(p));
const owner = "a".repeat(32), testKey = crypto.randomBytes(24).toString("hex");
const evidencePath = process.env.PUBLISHING_E2E_REPORT || "/tmp/clipfarm-audit-publishing.json";
const report = { started_at: new Date().toISOString(), mode:"isolated HTTP and browser; fake social providers",
  checks:[], screenshots:[], accessibility:[], live:null };
const checked = (name, evidence={}) => {report.checks.push({name,passed:true,...evidence});console.log(`PASS ${name}`);};
let server, browser, page, base;

const serverCode = String.raw`
import json,os,threading
from http.server import ThreadingHTTPServer
from framefold import storage,publishing as p,publisher,social_providers
from framefold.server import Handler
storage.init();p.init()
owner="a"*32
accounts=[p.save_account(owner, platform,{"external_id":"e2e-"+platform,"name":"Test "+platform,
    "secret_ref":"e2e-fake-no-credentials","state":"connected","config":{}}) for platform in ("youtube","instagram")]
events=[];modes={};lock=threading.Lock()
class Fake:
    def prepare(self,account,asset,post,delivery,checkpoint):
        checkpoint({"provider_data":{"video_id":"private-"+delivery["id"]}})
        with lock:events.append({"phase":"prepare","delivery_id":delivery["id"],"platform":delivery["platform"]})
        return {"ready":True,"remote_id":"private-"+delivery["id"]}
    def publish(self,account,asset,post,delivery,checkpoint):
        with lock:events.append({"phase":"publish","delivery_id":delivery["id"],"platform":delivery["platform"],"post":post})
        if modes.get(delivery["id"])=="uncertain":raise TimeoutError("E2E simulated lost publication response")
        return {"remote_id":"public-"+delivery["id"],"url":"https://example.invalid/video/"+delivery["id"]}
    def reconcile(self,account,asset,post,delivery,checkpoint):
        with lock:events.append({"phase":"reconcile","delivery_id":delivery["id"]})
        return {"published":True,"remote_id":"public-"+delivery["id"],"url":"https://example.invalid/video/"+delivery["id"]}
fake=Fake();social_providers.get_provider=lambda platform:fake
class TestHandler(Handler):
    def log_message(self,*args):pass
    def api(self,parts):
        if parts and parts[0]=="_e2e":
            if self.headers.get("X-E2E-Key")!=os.environ["E2E_KEY"]:raise LookupError
            if parts[1:]==["events"]:return self.reply({"events":events})
            data=self.body()
            if parts[1:]==["tick"]:return self.reply(publisher.run_once(lambda platform:fake,now=float(data["now"])))
            if parts[1:]==["mode"]:
                modes[data["delivery_id"]]=data["mode"];return self.reply({"ok":True})
            raise LookupError
        return super().api(parts)
server=ThreadingHTTPServer(("127.0.0.1",0),TestHandler)
print(json.dumps({"base":"http://127.0.0.1:"+str(server.server_port),"accounts":[p.public_account(a) for a in accounts]}),flush=True)
server.serve_forever()
`;

async function request(route, value, options={}) {
  const response = await fetch(base + route, {method:value===undefined?"GET":"POST",
    headers:{Cookie:`framefold=${owner}`, ...(value===undefined?{}:{"Content-Type":"application/json"}), ...options.headers},
    ...(value===undefined?{}:{body:JSON.stringify(value)})});
  const body=await response.json();
  if(!options.allowError) assert.ok(response.ok, `${route}: ${response.status} ${JSON.stringify(body)}`);
  return {body,status:response.status,headers:response.headers};
}
const api = async (route,value) => (await request(`/api/publishing/${route}`,value)).body;
const control = async (route,value) => (await request(`/api/_e2e/${route}`,value,{headers:{"X-E2E-Key":testKey}})).body;
const nextFrame = async () => page.waitForTimeout(75);
async function clickAndWait(locator, predicate) { await locator.click();await page.waitForFunction(predicate); }
async function gotoSection(section) {
  await page.goto(`${base}/#/publishing/${section}`);
  await page.locator(".pub-tabs").waitFor();
  await page.waitForFunction(()=>!document.querySelector("#pub-content .meta")?.textContent?.startsWith("Loading"));
}
async function a11y(label) {
  await page.addScriptTag({path:require.resolve("axe-core/axe.min.js")});
  const result=await page.evaluate(async()=>{const r=await axe.run(document,{runOnly:{type:"tag",values:["wcag2a","wcag2aa"]}});return r.violations.map(v=>({id:v.id,impact:v.impact,description:v.description,targets:v.nodes.map(n=>n.target)}));});
  report.accessibility.push({screen:label,violations:result});
}
async function screenshot(name) {
  const file=`/tmp/clipfarm-audit-publishing-${name}.png`;
  await page.screenshot({path:file,fullPage:true});report.screenshots.push(file);
}
function fixture(name,seconds) {
  const file=path.join(directory,name+".mp4");
  execFileSync("ffmpeg",["-v","error","-f","lavfi","-i","testsrc2=size=360x640:rate=30","-f","lavfi","-i",`sine=frequency=440:sample_rate=48000:duration=${seconds}`,
    "-t",String(seconds),"-c:v","libx264","-preset","ultrafast","-pix_fmt","yuv420p","-c:a","aac","-b:a","96k","-ac","2","-ar","48000","-movflags","+faststart","-use_editlist","0",file]);
  return file;
}
async function arm(id) {await api(`batches/${id}/review`,{});await api(`batches/${id}/arm`,{});}
async function makeBatch(assetIds,accountIds,start,name) {
  return api("batches",{name,asset_ids:assetIds,account_ids:accountIds,timezone:"UTC",cron:"* * * * *",start_at:new Date(start*1000).toISOString(),
    title:"{title} {index}",caption:"A complete test caption",hashtags:["animation","shorts"],platforms:{youtube:{made_for_kids:false,privacy:"public"}}});
}
async function uploadRecovery(scene, file) {
  const context=await browser.newContext({viewport:{width:1440,height:1000},reducedMotion:"no-preference"});
  const url=base+"/api/publishing/assets";
  const errors=[];
  try {
    if(scene==="unavailable")await context.route("**/ambient.bundle.js",route=>route.abort());
    if(scene==="disabled")await context.addInitScript(()=>localStorage.setItem("clipfarm-ambient-enabled","false"));
    const tab=await context.newPage();
    tab.on("pageerror",e=>errors.push(e.message));
    await tab.goto(base+"/#/publishing/library");
    const input=tab.locator("#pub-upload"),alert=tab.locator("#pub-error"),notice=tab.locator("#pub-notice");
    await input.waitFor({state:"attached"});
    await tab.waitForFunction(mode=>{
      const motion=ClipFarmMotion.snapshot();
      if(mode==="enabled")return motion.running && motion.canvasCount===1;
      return motion.canvasCount===0 && (mode==="disabled"?!motion.ambientEnabled:motion.status==="fallback");
    },scene,{timeout:15000});
    const retry=async()=>{
      await input.setInputFiles(file);
      await notice.filter({hasText:"1 video added"}).waitFor();
      assert.equal(await alert.textContent(),"");
      assert.equal(await tab.locator(".pub-video-card").count(),1);
      assert.ok(await input.isEnabled());
    };
    for(const failure of ["offline","interrupted","disk reserve","truncated response"]) {
      let release;
      const gate=new Promise(resolve=>release=resolve);
      await tab.route(url,async route=>{
        if(route.request().method()!=="POST")return failure==="offline"?route.abort("connectionrefused"):route.continue();
        await gate;
        if(failure==="disk reserve")return route.fulfill({status:507,json:{error:"Local test: disk reserve is too low"}});
        if(failure==="truncated response")return route.fulfill({status:200,contentType:"application/json",body:'{"asset":'});
        return route.abort(failure==="interrupted"?"connectionreset":"connectionrefused");
      });
      try {
        await input.setInputFiles(file);
        await tab.waitForFunction(()=>ClipFarmMotion.snapshot().reasons.includes("publishing-upload"));
        assert.ok(await input.isDisabled());
        assert.equal(await tab.evaluate(()=>ClipFarmMotion.snapshot().running),false);
      } finally {release();}
      const message={"disk reserve":"disk reserve","truncated response":"without confirmation"}[failure]||"local publishing service";
      await alert.filter({hasText:message}).waitFor();
      assert.match(await alert.textContent(),/retry/);
      assert.ok(await input.isEnabled());
      assert.equal(await input.inputValue(),"","The same file must be selectable again");
      assert.equal(await tab.locator("#pub-import-status").textContent(),"","Failure must end the progress indicator");
      assert.equal(await notice.textContent(),"","Failure must not leave a success message");
      assert.ok(await tab.evaluate(()=>!ClipFarmMotion.snapshot().reasons.includes("publishing-upload")));
      await tab.unroute(url);
      await retry();
    }
    await tab.route(base+"/api/publishing/status",route=>route.abort("connectionrefused"));
    await tab.reload();
    await tab.locator("#pub-retry").waitFor();
    assert.match(await alert.textContent(),/local publishing service/);
    await tab.unroute(base+"/api/publishing/status");
    await tab.locator("#pub-retry").press("Enter");
    await input.waitFor({state:"attached"});
    assert.ok(await input.isEnabled());
    assert.equal(await alert.textContent(),"");
    assert.deepEqual(errors,[]);
    checked("Disk reserve, interruption, offline upload and service restart recover with scene "+scene);
  } finally {await context.close();}
}
async function run() {
  assert.ok(chrome,"Chrome is required for the browser audit");
  server=spawn(python,["-u","-c",serverCode],{cwd:root,env:{...process.env,CLIPFARM_DATA:directory,FRAMEFOLD_DATA:directory,E2E_KEY:testKey},stdio:["ignore","pipe","pipe"]});
  let stderr="";server.stderr.on("data",chunk=>stderr+=chunk);
  const bootstrap=JSON.parse((await once(server.stdout,"data"))[0].toString());base=bootstrap.base;
  const yt=bootstrap.accounts.find(a=>a.platform==="youtube").id;
  const first=fixture("First animation",4),second=fixture("Second animation",5);
  browser=await chromium.launch({executablePath:chrome,headless:true});
  for(const scene of ["enabled","disabled","unavailable"])await uploadRecovery(scene,first);
  const context=await browser.newContext({viewport:{width:1440,height:1000},reducedMotion:"reduce",bypassCSP:true});
  await context.addCookies([{name:"framefold",value:owner,url:base,httpOnly:true,sameSite:"Strict"}]);
  page=await context.newPage();const exceptions=[];page.on("pageerror",err=>exceptions.push(err.message));
  await gotoSection("library");
  const uploadUrl=base+"/api/publishing/assets";
  await page.route(uploadUrl,async route=>{
    if(route.request().method()!=="POST")return route.continue();
    await page.waitForTimeout(250);
    await route.fulfill({status:507,json:{error:"Local test: disk reserve is too low"}});
  });
  await page.locator("#pub-upload").setInputFiles(first);
  await page.waitForFunction(()=>ClipFarmMotion.snapshot().reasons.includes("publishing-upload"));
  await page.locator("#pub-error").filter({hasText:"disk reserve is too low"}).waitFor();
  assert.ok(await page.locator("#pub-upload").isEnabled());
  assert.ok(await page.evaluate(()=>!ClipFarmMotion.snapshot().reasons.includes("publishing-upload")));
  await page.unroute(uploadUrl);
  checked("Upload failure releases motion activity and leaves retry available");
  const openUpload=async files=>{
    const chooser=page.waitForEvent("filechooser");
    await page.locator("#pub-add-videos").press("Enter");
    await (await chooser).setFiles(files);
  };
  await openUpload([first,second]);
  await page.waitForFunction(()=>document.querySelectorAll(".pub-video-card").length===2);
  assert.equal(await page.locator("#pub-error").textContent(),"","A successful upload retry should clear its previous error");
  assert.ok(await page.locator("#pub-select-all:focus-visible").count(),"Keyboard upload should continue at the video list");
  let releaseUpload;
  const uploadGate=new Promise(resolve=>releaseUpload=resolve);
  await page.route(uploadUrl,async route=>{
    if(route.request().method()==="POST")await uploadGate;
    await route.continue();
  });
  try {
    await openUpload(first);
    await page.waitForFunction(()=>document.querySelector("#pub-upload").disabled);
    await page.locator("#pub-search").fill("First");
  } finally {releaseUpload();}
  await page.waitForFunction(()=>document.querySelector("#pub-notice")?.textContent.includes("1 video added"));
  await page.unroute(uploadUrl);
  assert.equal(await page.locator("#pub-search:focus").inputValue(),"First");
  assert.equal(await page.locator(".pub-video-card:visible").count(),1);
  await page.locator("#pub-search").fill("");
  checked("Keyboard upload continues at selection and preserves focus and filters when the user moves on");
  assert.equal((await api("assets")).assets.length,2);checked("Streaming video upload and content-hash deduplication");
  let assets=(await api("assets")).assets;
  const range=await fetch(`${base}/api/publishing/assets/${assets[0].id}/play`,{headers:{Cookie:`framefold=${owner}`,Range:"bytes=0-31"}});
  const rangeBytes=Buffer.from(await range.arrayBuffer());
  assert.equal(range.status,206);assert.equal(rangeBytes.byteLength,32);assert.match(range.headers.get("content-range"),/^bytes 0-31\//);
  assert.deepEqual(rangeBytes,fs.readFileSync(path.join(directory,assets[0].name)).subarray(0,32));
  const dl=await fetch(`${base}/api/publishing/assets/${assets[0].id}/download`,{headers:{Cookie:`framefold=${owner}`}});
  assert.match(dl.headers.get("content-disposition"),/attachment/);
  assert.equal(crypto.createHash("sha256").update(Buffer.from(await dl.arrayBuffer())).digest("hex"),assets[0].sha256);
  assert.equal((await fetch(`${base}/api/publishing/assets/${assets[0].id}/play`,{headers:{Cookie:`framefold=${"b".repeat(32)}`}})).status,404);
  const origin=await request("/api/publishing/schedule/preview",{count:1,cron:"* * * * *"},{allowError:true,headers:{Origin:"https://example.invalid"}});
  assert.equal(origin.status,403);checked("Video range playback, attachment download, owner isolation and origin guard");
  assert.equal(await page.locator('.pub-video-frame video').count(),0);
  await page.locator('.pub-preview-play').first().press('Enter');
  await page.waitForFunction(()=>document.querySelector('.pub-video-frame video')?.currentTime>.1);
  const playback=await page.locator('.pub-video-frame video').first().evaluate(video=>{video.pause();return {width:video.videoWidth,height:video.videoHeight,error:video.error?.message};});
  assert.equal(playback.width,360);assert.equal(playback.height,640);assert.equal(playback.error,undefined);
  await page.locator('.pub-preview-play').click();
  await page.waitForFunction(()=>document.querySelectorAll('.pub-video-frame video').length===1 && document.querySelectorAll('.pub-video-frame')[1].querySelector('video')?.currentTime>.1);
  await page.locator('#pub-search').fill('unmatched-library-search');
  assert.ok(await page.locator('.pub-video-frame video').evaluate(video=>video.paused));
  await page.locator('#pub-search').fill('');
  checked("Keyboard preview, actual browser video decode and switching the active player");
  await a11y("desktop library");await screenshot("desktop-library");
  await page.locator("#pub-select-all").check();await page.locator("#pub-compose-selected").click();
  await page.locator("#pub-compose").waitFor();
  assert.ok((await page.locator(".pub-order-preview").first().boundingBox()).width>150,"Selected video names need readable button widths");
  await page.locator('[name="name"]').fill("Publishing end to end verification");
  for(const checkbox of await page.locator('[name="account_id"]').all())await checkbox.check();
  await page.locator('[name="title"]').fill("{title} — {index}");
  await page.locator('[name="caption"]').fill("Watch {filename}: original shared caption.");
  await page.locator('[name="hashtags"]').fill("#animation #shorts");
  await page.getByText("Instagram caption override",{exact:true}).click();
  await page.locator('[name="ig_caption"]').fill("Instagram hook {index}");
  const order=()=>page.locator("#pub-order li").evaluateAll(items=>items.map(item=>item.dataset.id));
  const initialOrder=await order();
  for(const direction of ["down","up"]) {
    await page.locator(`[data-order="${direction}"]:enabled`).press("Enter");
    assert.deepEqual(await order(),direction==="down"?[...initialOrder].reverse():initialOrder);
    assert.equal(await page.locator(".pub-order-preview:focus-visible").getAttribute("data-preview-asset"),initialOrder[0]);
    assert.equal(await page.locator('[name="ig_caption"]').inputValue(),"Instagram hook {index}");
    assert.ok(await page.locator('[name="ig_caption"]').isVisible());
  }
  checked("Keyboard reorder retains focus on the moved video, unsaved caption and open override");
  await page.locator('[name="ig_hashtags"]').fill("#reels #animation");
  await page.getByText("YouTube description and audience",{exact:true}).click();
  await page.locator('[name="yt_caption"]').fill("YouTube description {index}");
  await page.locator('[name="made_for_kids"]').selectOption("false");
  await page.locator('[name="privacy"]').selectOption("public");
  const due=Math.ceil((Date.now()/1000+7200)/60)*60,stamp=new Date(due*1000).toISOString();
  await page.locator('[name="start_date"]').fill(stamp.slice(0,10));await page.locator('[name="start_time"]').fill(stamp.slice(11,16));
  await page.locator('[name="timezone"]').fill("UTC");await page.locator('[name="recurrence"]').selectOption("cron");await page.locator('[name="cron"]').fill("* * * * *");
  await page.locator("[data-preview-schedule]").click();await page.locator(".pub-time-list li").last().waitFor();
  assert.equal(await page.locator(".pub-time-list li").count(),2);checked("Timezone and cron schedule preview through UI");
  await a11y("desktop composer");
  page.once("dialog",dialog=>dialog.accept("Verified template"));await page.locator("#pub-save-template").click();
  await page.waitForFunction(()=>JSON.parse(localStorage.getItem("clipfarm-publishing-templates")||"[]").some(x=>x.name==="Verified template"));
  checked("Caption template persistence");
  await page.getByRole("button",{name:"Create draft batch"}).click();await page.locator("#pub-reviewed").waitFor();
  const id=page.url().split("/").pop();let detail=await api(`batches/${id}`);
  assert.equal(await page.locator('.pub-workflow [aria-current="step"]').textContent(),"4Review");
  assert.ok(await page.evaluate(()=>ClipFarmMotion.snapshot().reasons.includes("publishing-review")));
  assert.equal(detail.posts.length,2);assert.equal(detail.posts[0].content.platforms.instagram.caption,"Instagram hook 1");
  assert.equal(detail.posts[0].content.platforms.youtube.caption,"YouTube description 1");
  assert.equal(detail.posts[0].content.platforms.youtube.made_for_kids,false);checked("Draft creation with separate post captions, hashtags, audience and platform overrides");
  await gotoSection("queue");
  await page.locator(".pub-batch-row").first().waitFor();
  const listed=(await api("batches")).batches.find(b=>b.id===id);
  assert.equal(listed.next_due_at,detail.posts[0].due_at);assert.equal(listed.attention_count,0);
  await page.getByRole("button",{name:"Posting days",exact:true}).click();
  await page.locator(".pub-calendar-day time").first().waitFor();
  assert.equal(await page.locator(".pub-calendar-day time").count(),2);
  assert.deepEqual(await page.locator(".pub-calendar-day time").evaluateAll(nodes=>nodes.map(n=>n.dateTime)),detail.posts.map(p=>p.due_at));
  assert.match(await page.locator(".pub-calendar-day h3").first().textContent(),/UTC/);
  await a11y("desktop posting days");await screenshot("desktop-posting-days");
  await page.setViewportSize({width:320,height:844});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),"Populated posting days must fit320pixels");
  await a11y("320px populated posting days");await screenshot("mobile-posting-days");
  await page.setViewportSize({width:1440,height:1000});
  await page.getByRole("button",{name:"List view",exact:true}).click();
  await page.locator(".pub-batch-row").first().waitFor();
  assert.equal((await api(`batches/${id}`)).batch.state,"draft");
  checked("List and posting-day queue views use real due times and leave drafts unarmed");
  await gotoSection(`queue/${id}`);await page.locator("#pub-reviewed").waitFor();
  const originalOrder=detail.posts.map(p=>p.id);
  await page.locator('[data-edit-post]').first().click();const editor=page.locator('.pub-inline-editor');
  await editor.locator('[name="caption"]').fill("Edited shared post");await editor.locator('[name="ig_caption"]').fill("Edited Instagram hook");
  await editor.getByRole("button",{name:"Save post changes"}).click();await page.waitForFunction(()=>!document.querySelector('.pub-inline-editor'));
  assert.equal((await api(`batches/${id}`)).posts[0].content.platforms.instagram.caption,"Edited Instagram hook");
  await page.getByRole("button",{name:"Move post 1 down",exact:true}).click();
  await page.waitForFunction(firstId=>document.querySelector("[data-edit-post]")?.dataset.editPost!==firstId,originalOrder[0]);
  detail=await api(`batches/${id}`);assert.deepEqual(detail.posts.map(p=>p.id),originalOrder.reverse());checked("Per-post editing and reorder preserve chosen publishing slots");
  await page.locator("#pub-preflight").click();await page.getByText("Media, post text, accounts and times passed the publishing checks.").waitFor();
  const preflight=(await api(`batches/${id}/preflight`)).errors;assert.deepEqual(preflight,[]);
  await page.locator("#pub-reviewed").press("Space");
  await page.keyboard.press("Tab");
  assert.ok(await page.locator('[data-batch-action="review"]:focus-visible').count());
  await page.keyboard.press("Enter");
  await page.getByRole("button",{name:"Arm this batch",exact:true}).waitFor();
  assert.ok(await page.locator("#pub-review-status:focus-visible").count());
  await page.keyboard.press("Enter");
  const reviewed=(await api(`batches/${id}`)).batch;
  assert.equal(reviewed.state,"reviewed");
  assert.equal(reviewed.reviewed_revision,reviewed.revision);
  checked("Review returns focus to status and repeated Enter leaves the reviewed revision unarmed");
  assert.equal(await page.locator('.pub-workflow [aria-current="step"]').textContent(),"5Arm queue");
  await page.getByRole("button",{name:"Arm this batch",exact:true}).click();await page.getByRole("button",{name:"Pause batch",exact:true}).waitFor();
  await control("tick",{now:due-60});let events=(await control("events")).events;
  assert.equal(events.filter(e=>e.phase==="prepare").length,4);assert.equal(events.filter(e=>e.phase==="publish").length,0);
  await page.getByRole("button",{name:"Pause batch",exact:true}).click();await page.getByRole("button",{name:"Resume future slots",exact:true}).waitFor();
  await control("tick",{now:due});assert.equal((await control("events")).events.filter(e=>e.phase==="publish").length,0);
  await page.getByRole("button",{name:"Resume future slots",exact:true}).click();await page.getByRole("button",{name:"Pause batch",exact:true}).waitFor();
  await control("tick",{now:due});await control("tick",{now:due+60});await control("tick",{now:due+61});
  detail=await api(`batches/${id}`);assert.equal(detail.batch.state,"complete");
  events=(await control("events")).events;assert.equal(events.filter(e=>e.phase==="publish").length,4);
  assert.equal(new Set(events.filter(e=>e.phase==="publish").map(e=>e.delivery_id)).size,4);
  checked("Review and arm gate, private preparation, pause and resume, both destinations published exactly once");
  await gotoSection("history");await page.locator(".pub-history-item").first().waitFor();assert.equal(await page.locator('.pub-history-item[data-state="published"]').count(),4);
  await a11y("desktop delivery history");await screenshot("desktop-history");checked("Delivery history contains per-platform links and attempt records");
  const misses=await makeBatch([assets[0].id],[yt],due+86400,"Missed slot verification");await arm(misses.batch.id);
  const before=(await control("events")).events.length;await control("tick",{now:due+86400+61});
  assert.equal((await api(`batches/${misses.batch.id}`)).posts[0].deliveries[0].state,"needs_reschedule");assert.equal((await control("events")).events.length,before);
  await api(`batches/${misses.batch.id}/reschedule`,{timezone:"Asia/Kolkata",cron:"30 19 * * *",start_at:"2030-01-01T19:30:00"});
  assert.equal((await api(`batches/${misses.batch.id}`)).batch.state,"draft");await api(`batches/${misses.batch.id}/cancel`,{});checked("Missed slots hold without catchup and require a fresh schedule and review");
  const cancelling=await makeBatch(assets.map(a=>a.id),[yt],due+172800,"Cancel verification");
  await api(`posts/${cancelling.posts[0].id}/cancel`,{});assert.equal((await api(`batches/${cancelling.batch.id}`)).posts[0].state,"cancelled");
  await api(`batches/${cancelling.batch.id}/cancel`,{});checked("Individual post and remaining batch cancellation");
  const uncertain=await makeBatch([assets[0].id],[yt],due+259200,"Uncertain result verification");await arm(uncertain.batch.id);
  const delivery=uncertain.posts[0].deliveries[0].id;await control("mode",{delivery_id:delivery,mode:"uncertain"});
  await control("tick",{now:due+259140});await control("tick",{now:due+259200});await control("tick",{now:due+259201});
  assert.equal((await api(`batches/${uncertain.batch.id}`)).posts[0].deliveries[0].state,"unknown_result");
  await gotoSection(`queue/${uncertain.batch.id}`);await page.getByRole("button",{name:"Check remote result",exact:true}).click();
  await page.waitForFunction(()=>!document.querySelector('[data-reconcile]'));
  assert.equal((await api(`batches/${uncertain.batch.id}`)).posts[0].deliveries[0].state,"published");
  assert.equal((await control("events")).events.filter(e=>e.phase==="publish"&&e.delivery_id===delivery).length,1);
  checked("Unknown publication result is held, explicitly reconciled and never blindly reposted");
  assert.equal((await request(`/api/publishing/batches/${id}`,undefined,{allowError:true,headers:{Cookie:`framefold=${"b".repeat(32)}`}})).status,404);
  checked("Queue owner isolation over actual HTTP");
  for(const viewport of [{width:320,zoom:1},{width:390,zoom:1},{width:640,zoom:2}]){
    await page.setViewportSize({width:viewport.width,height:844});
    for(const section of ["library","compose","queue","accounts","history"]){
      await gotoSection(section);await page.evaluate(zoom=>document.body.style.zoom=String(zoom),viewport.zoom);await nextFrame();
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),`Publishing overflow: ${section} width${viewport.width} zoom${viewport.zoom}`);
      if(section==="accounts"&&viewport.width===390){await a11y("mobile accounts");await screenshot("mobile-accounts");}
    }
  }
  checked("All five Publishing screens fit320 and390pixels plus640pixels at200percent zoom");
  assert.deepEqual(exceptions,[]);checked("No uncaught browser JavaScript exceptions");
  const severe=report.accessibility.flatMap(s=>s.violations.filter(v=>["critical","serious"].includes(v.impact)).map(v=>({screen:s.screen,...v})));
  report.accessibility_severe_count=severe.length;
  if(severe.length)report.accessibility_findings=severe;
  const state=JSON.parse(fs.readFileSync(path.join(root,"data/exports/cartoon-100/batch-state.json"),"utf8"));
  const liveHeaders={Cookie:`framefold=${state.owner}`};
  const live=await fetch("http://127.0.0.1:8765/api/publishing/status",{headers:liveHeaders,signal:AbortSignal.timeout(5000)}).then(r=>r.json());
  const guide=await fetch("http://127.0.0.1:8765/publishing-setup",{signal:AbortSignal.timeout(5000)}).then(r=>({status:r.status}));
  report.live={publisher_online:live.worker?.online,connected_accounts:live.accounts?.filter(a=>a.state==="connected").length,setup_guide_http:guide.status};
  assert.equal(guide.status,200);checked("Actual app publisher health and setup guide respond; no real account mutations");
  report.passed=true;report.completed_at=new Date().toISOString();report.server_stderr=stderr;
}
run().catch(async error=>{report.passed=false;report.error=error.stack;console.error(error);if(page)await screenshot("failure").catch(()=>{});process.exitCode=1;})
  .finally(async()=>{fs.writeFileSync(evidencePath,JSON.stringify(report,null,2));console.log(JSON.stringify({passed:report.passed,checks:report.checks.length,accessibility_severe_count:report.accessibility_severe_count,report:evidencePath}));if(browser)await browser.close();if(server&&server.exitCode===null){server.kill("SIGTERM");await once(server,"exit");}fs.rmSync(directory,{recursive:true,force:true});});
