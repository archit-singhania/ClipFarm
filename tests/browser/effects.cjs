const assert = require("node:assert/strict");

// Drive the public effects preview exactly as a visitor can, including its real renderers.
module.exports = async function checkEffects(context, base) {
  const page = await context.newPage();
  const errors = [], requests = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", req => { if (req.url().includes("/api/")) requests.push(req.url()); });
  await page.addInitScript(() => {
    window.painted = {};
    window.policyFailures = [];
    document.addEventListener("securitypolicyviolation", e => window.policyFailures.push(e.violatedDirective));
    const scratch = document.createElement("canvas");
    scratch.width = 31; scratch.height = 23;
    const ctx = scratch.getContext("2d", {willReadFrequently:true});
    window.pixelSignature = source => {
      ctx.clearRect(0,0,31,23);
      ctx.drawImage(source,0,0,31,23);
      const pixels = ctx.getImageData(0,0,31,23).data;
      return pixels.reduce((hash, channel) => (hash*31+channel)>>>0,0);
    };
    new MutationObserver(records => {
      for (const record of records) for (const node of record.addedNodes) {
        if (!(node instanceof HTMLCanvasElement) || !node.matches(".tunnel,.genie-frame,.particle-field")) continue;
        const frames = window.painted[node.className] ||= [];
        function sample() {
          if (!node.isConnected) return;
          const hash=window.pixelSignature(node);
          if(hash && !frames.includes(hash)) frames.push(hash);
          requestAnimationFrame(sample);
        }
        // paintEffect draws once synchronously. Capture it before the next RAF
        // replaces it; otherwise two real paints can look like a single frame.
        sample();
      }
    }).observe(document,{childList:true,subtree:true});
  });
  const painted = name => page.waitForFunction(n => window.painted[n]?.length>=2,name,{timeout:5000});
  try {
    await page.goto(base+"/#/effects");
    const image = page.locator(".monitor-image");
    await image.locator("img").evaluate(el=>el.decode());
    const area = await image.boundingBox();
    await page.mouse.move(area.x+area.width*.24,area.y+area.height*.45);
    const lens = page.locator(".crop-lens.shown");
    await page.waitForFunction(()=>window.pixelSignature(document.querySelector(".crop-lens"))!==0);
    const original = await lens.evaluate(el=>window.pixelSignature(el));
    await page.mouse.move(area.x+area.width*.77,area.y+area.height*.48,{steps:6});
    await page.waitForFunction(hash=>window.pixelSignature(document.querySelector(".crop-lens"))!==hash,original);
    await page.mouse.move(0,0);
    await page.getByRole("button",{name:"Compare framing"}).press("Enter");
    assert.equal(await lens.count(),1);

    const strip = page.locator(".history-strip");
    await strip.scrollIntoViewIfNeeded();
    const rect = await strip.boundingBox();
    const x=rect.x+rect.width*.65, y=rect.y+60;
    await page.mouse.move(x,y); await page.mouse.down();
    await page.mouse.move(x-240,y,{steps:4}); await page.mouse.up();
    await page.waitForFunction(()=>{
      const reel=document.querySelector(".history-strip");
      return reel.scrollLeft>(reel.scrollWidth-reel.clientWidth)*.95;
    });
    assert.ok(page.url().endsWith("#/effects"));
    await page.getByRole("link",{name:"Start sample run"}).click();
    await painted("tunnel");
    assert.equal(await page.locator(".build-stage").getAttribute("data-phase"),"2");
    await page.getByRole("button",{name:"Select sample moments"}).click();
    assert.equal(await page.locator(".range-bar[data-state=queued]").count(),3);
    await page.getByRole("button",{name:"Reveal sample clips"}).click();
    await painted("particle-field");
    await page.evaluate(()=>window.scrollTo(0,document.body.scrollHeight));
    await page.locator("#mini-source:not([hidden])").waitFor();
    await painted("genie-frame");
    await page.evaluate(()=>window.scrollTo(0,0));
    await page.waitForFunction(()=>document.querySelector("#mini-source").hidden);
    assert.equal(await page.locator(".range-bar[data-state=ready][href]").count(),3);

    const overview=page.getByRole("button",{name:"View run overview"});
    await overview.click();
    await page.getByRole("button",{name:"Next →"}).click();
    const stage=page.locator(".flight-stage");
    assert.equal(await stage.getAttribute("data-step"),"2");
    assert.ok(await stage.locator(".flight-plane:not([inert])").evaluate(el=>el.getAnimations().some(a=>a.effect.getKeyframes().length>1)));
    await page.getByRole("button",{name:"Next →"}).click();
    assert.equal(await stage.getAttribute("data-step"),"3");
    await page.keyboard.press("Escape");
    assert.ok(await overview.evaluate(b=>b===document.activeElement));

    const card=page.locator(".grid .card").first();
    const flip=card.getByRole("button",{name:"Clip info"});
    await flip.click();
    await page.waitForFunction(()=>getComputedStyle(document.querySelector(".poster-plane")).transform.startsWith("matrix3d("));
    await page.waitForFunction(()=>document.querySelector(".flipped .poster-plane").getAnimations().length===0);
    assert.ok(await card.locator(".flip-back").evaluate(el=>!el.inert && el.getBoundingClientRect().width>100));
    await flip.click();
    await page.getByRole("button",{name:"Reel view"}).click();
    const center=page.locator("[data-center]");
    const first=await center.getAttribute("href");
    const box=await center.boundingBox();
    const cx=box.x+box.width/2, cy=box.y+box.height/2;
    await page.mouse.move(cx,cy); await page.mouse.down(); await page.mouse.move(cx-110,cy,{steps:8});
    assert.ok(await page.locator(".cylinder-stage.dragging").count());
    await page.mouse.up();
    assert.notEqual(await center.getAttribute("href"),first);
    await center.press("ArrowLeft");
    assert.equal(await center.getAttribute("href"),first);
    await center.click();
    const expanding = page.locator(".reveal-still img");
    await expanding.waitFor({state:"attached"});
    assert.ok(await expanding.evaluate(img=>img.getAnimations().some(a=>a.effect.getKeyframes().every(f=>f.clipPath?.includes("circle(")))));
    await page.getByRole("link",{name:/Back to sample run/}).click();
    assert.equal(await page.locator(".build-stage").getAttribute("data-phase"),"ready");
    await page.getByRole("button",{name:"Replay sample run"}).click();
    assert.equal(await page.locator(".range-bar[data-state=ready]").count(),0);
    assert.deepEqual(await page.evaluate(()=>window.policyFailures),[]);
    assert.deepEqual(errors,[]);
    assert.ok(requests.every(url=>url.endsWith("/api/health")),requests.join("\n"));
    console.log("All ten effects passed on the preview route with mouse, keyboard, rendered pixels and production CSP.");
  } finally { await page.close(); }
};

module.exports.checkTouch = async function checkTouch(browser,base) {
  const context=await browser.newContext({isMobile:true,hasTouch:true,reducedMotion:"reduce",viewport:{width:390,height:844}});
  try {
    const page=await context.newPage();
    await page.goto(base+"/#/effects");
    assert.ok(await page.locator(".motion-note").isVisible());
    await page.getByRole("button",{name:"Compare framing"}).tap();
    assert.ok(await page.locator(".crop-lens.shown").isVisible());
    await page.getByRole("link",{name:"Start sample run"}).tap();
    await page.getByRole("button",{name:"Select sample moments"}).tap();
    await page.getByRole("button",{name:"Reveal sample clips"}).tap();
    assert.equal(await page.locator(".tunnel,.particle-field,.genie-frame").count(),0);
    await page.getByRole("button",{name:"Reel view"}).tap();
    const target=page.locator(".reel-frame[data-center]");
    await target.scrollIntoViewIfNeeded();
    const before=await target.getAttribute("href"), bounds=await target.boundingBox();
    const x=Math.round(bounds.x+bounds.width/2), y=Math.round(bounds.y+bounds.height/2);
    const cdp=await context.newCDPSession(page);
    await cdp.send("Input.dispatchTouchEvent",{type:"touchStart",touchPoints:[{x,y}]});
    for(const dx of [12,32,60,95]) await cdp.send("Input.dispatchTouchEvent",{type:"touchMove",touchPoints:[{x:x-dx,y}]});
    await cdp.send("Input.dispatchTouchEvent",{type:"touchEnd",touchPoints:[]});
    assert.notEqual(await target.getAttribute("href"),before);
    await target.tap();
    await page.getByRole("heading",{name:/Sample pick/i}).waitFor({timeout:5000});
    assert.equal(await page.locator(".reveal-still").count(),0);
    console.log("Touch swipe, tap, and reduced-motion end states passed.");
  } finally { await context.close(); }
};
