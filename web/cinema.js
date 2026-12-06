"use strict";
const Cinema = (() => {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const reducedMotion = () => window.ClipFarmMotion ? !window.ClipFarmMotion.allowsEffects() : reduced.matches;
  let runState, sourceObserver, lensCleanup, detailOrigin, genie, particleObserver;
  const visible = el => {
    if (!el || document.hidden || !el.isConnected) return false;
    const r = el.getBoundingClientRect();
    return r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
  };
  const motion = el => !reducedMotion() && visible(el);
  function dispose() {
    for(const name of ['genie-frame','particle-field'])window.ClipFarmMotion?.setActivity('cinema-'+name,false);
    sourceObserver?.disconnect();
    particleObserver?.disconnect();
    particleObserver = null;
    genie?.remove();
    document.querySelectorAll(".particle-field").forEach(field=>field.remove());
    lensCleanup?.();
    document.querySelector(".overview-dialog")?.remove();
    document.querySelector("#mini-source").hidden = true;
    runState = null;
  }
  function element(tag, className, text) {
    const el = document.createElement(tag);
    el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function poster(url, alt = "") {
    const image = element("img", "film-still");
    image.src = url;
    image.alt = alt;
    image.loading = "lazy";
    image.draggable = false;
    return image;
  }
  function button(label, fn) {
    const el = element("button", "", label);
    el.type = "button";
    el.onclick = fn;
    return el;
  }

  function compare(container, getRatio) {
    lensCleanup?.();
    const frame = container.querySelector(".monitor-image");
    const source = frame?.querySelector("img,video");
    if (!source) return;

    const canvas = element("canvas", "crop-lens");
    const context = canvas.getContext("2d");
    if (!context) return;
    canvas.setAttribute("aria-hidden", "true");
    const badge = element("span", "lens-readout");
    badge.setAttribute("aria-hidden", "true");
    const hint = element("span", "lens-hint");
    hint.textContent = matchMedia("(hover: hover) and (pointer: fine)").matches && !reducedMotion()
      ? "Move across the frame to inspect a crop" : "Compare to preview the selected crop";
    hint.id = "framing-hint";
    frame.append(canvas, badge, hint);
    const control = button("Compare framing", () => {
      pinned = !pinned;
      control.setAttribute("aria-pressed", String(pinned));
      show(pinned, .5, .5, true);
    });
    control.className = "compare-button";
    control.setAttribute("aria-pressed", "false");
    control.setAttribute("aria-describedby", hint.id);
    container.querySelector("figcaption").append(control);

    const ratio = document.querySelector("#ratio");
    let pinned = false, active = false, x = .5, y = .5, targetX = .5, targetY = .5, tick = 0;
    let lastPaint = "";
    function paint() {
      tick = 0;
      if (!active || !frame.isConnected || document.hidden) return;
      const w = source.videoWidth || source.naturalWidth, h = source.videoHeight || source.naturalHeight;
      const fw = frame.clientWidth, fh = frame.clientHeight;
      if (!w || !h || !fw || !fh || (source.tagName === "VIDEO" && source.readyState < 2)) return;
      const value = getRatio();
      const [a,b] = value.split(":").map(Number);
      const aspect = a / b;
      x += (targetX - x) * .28;
      y += (targetY - y) * .28;
      const lensW = Math.min(fw * .7, fh * .84 * aspect);
      const lensH = lensW / aspect;
      const left = Math.max(lensW/2, Math.min(fw - lensW/2, fw*x));
      const top = Math.max(lensH/2, Math.min(fh - lensH/2, fh*y));
      canvas.style.width = lensW + "px";
      canvas.style.height = lensH + "px";
      canvas.style.left = left + "px";
      canvas.style.top = top + "px";
      const dpr = Math.min(2, devicePixelRatio);
      const pw = Math.max(1, Math.round(lensW*dpr)), ph = Math.max(1, Math.round(lensH*dpr));
      if (pw !== canvas.width || ph !== canvas.height) { canvas.width = pw; canvas.height = ph; lastPaint = ""; }
      // Convert the pointer from the contained preview into source pixel coordinates.
      const scale = Math.min(fw/w, fh/h);
      const sampleW = Math.min(w, h*aspect), sampleH = sampleW/aspect;
      const cx = (x*fw - (fw-w*scale)/2)/scale, cy = (y*fh - (fh-h*scale)/2)/scale;
      const sx = Math.round(Math.max(0,Math.min(w-sampleW,cx-sampleW/2)));
      const sy = Math.round(Math.max(0,Math.min(h-sampleH,cy-sampleH/2)));
      const key = [sx, sy, value, source.currentTime || 0].join("/");
      if (key !== lastPaint) {
        context.drawImage(source, sx, sy, sampleW, sampleH, 0, 0, pw, ph);
        lastPaint = key;
      }
      const stretch = Math.min(10, Math.abs(targetX-x)*40 + Math.abs(targetY-y)*25);
      canvas.style.borderRadius = (14+stretch)+"% "+(9+stretch)+"% "+(15+stretch)+"% "+(10+stretch)+"% / 9% 12% 8% 11%";
      badge.textContent = value+" crop";
      if (Math.abs(x-targetX)+Math.abs(y-targetY) > .002) tick = requestAnimationFrame(paint);
    }
    function redraw() { if (active && !tick) tick = requestAnimationFrame(paint); }
    function show(on, nextX, nextY, instant = false) {
      active = on;
      targetX = nextX; targetY = nextY;
      if (instant || reducedMotion()) { x = targetX; y = targetY; }
      frame.classList.toggle("comparing", on);
      canvas.classList.toggle("shown", on);
      if (on) redraw();
    }
    frame.onpointermove = event => {
      if (pinned || reducedMotion() || event.pointerType === "touch") return;
      const r = frame.getBoundingClientRect();
      show(true, (event.clientX-r.left)/r.width, (event.clientY-r.top)/r.height, !active);
    };
    frame.onpointerleave = () => show(pinned, .5, .5, true);
    const resize = new ResizeObserver(redraw);
    resize.observe(frame);
    const events = source.tagName === "VIDEO" ? ["loadeddata", "timeupdate", "seeked"] : ["load"];
    for (const name of events) source.addEventListener(name, redraw);
    ratio?.addEventListener("change", redraw);
    lensCleanup = () => {
      resize.disconnect();
      cancelAnimationFrame(tick);
      for (const name of events) source.removeEventListener(name, redraw);
      ratio?.removeEventListener("change", redraw);
      lensCleanup = null;
    };
  }

  function history(list, jobs) {
    const recent = jobs.filter(j => j.ready).slice(0, 12);
    if (!recent.length) return;
    const section = element("section", "history-feature");
    const header = element("div", "heading-row");
    header.append(element("h2", "", "Recent footage"));
    const strip = element("div", "history-strip");
    strip.setAttribute("aria-label", "Recent footage");
    strip.setAttribute("role", "region");
    for (const job of recent) {
      const link = element("a", "history-poster");
      link.href = runPath(job.id);
      link.draggable = false;
      link.append(poster(sourcePoster(job)), element("strong", "", job.name),
        element("small", "", job.ready + (job.ready === 1 ? " clip" : " clips")));
      strip.append(link);
    }
    const tools = element("div", "actions history-tools");
    const hint = element("span", "history-hint", recent.length > 1 ? "Drag to browse" : "Open run to view clips");
    tools.append(hint);
    const gap = () => strip.firstElementChild.getBoundingClientRect().width + (parseFloat(getComputedStyle(strip).columnGap) || 0);
    const limit = () => Math.max(0, strip.scrollWidth - strip.clientWidth);
    const clamp = left => Math.max(0, Math.min(limit(), left));
    let drag = null, fling = 0, suppressPointerClick = false;

    function stop() {
      cancelAnimationFrame(fling);
      fling = 0;
      strip.classList.remove("coasting");
    }
    function release(offset) {
      strip.style.removeProperty("--pull");
      if (!offset || !motion(strip)) return;
      // A contact sheet that already fits can still be pulled and released at either edge.
      for (const card of strip.children) card.animate([
        { transform: "translateX("+offset+"px)" },
        { transform: "translateX("+(-offset*.15)+"px)", offset:.68 },
        { transform: "translateX(0)" }
      ], {duration:340, easing:"ease-out"});
    }
    function coast(destination, velocity) {
      stop();
      const origin = strip.scrollLeft, end = clamp(destination);
      if (reducedMotion() || Math.abs(end-origin) < 1) {strip.scrollLeft = end; return;}
      strip.classList.add("coasting");
      const start = performance.now();
      const duration = Math.max(220, Math.min(560, Math.abs(end-origin)/Math.max(.8, Math.abs(velocity))));
      function step(time) {
        if (!motion(strip)) {stop();return;}
        const t = Math.min(1,(time-start)/duration);
        strip.scrollLeft = origin+(end-origin)*(1-(1-t)**3);
        if (t<1) fling=requestAnimationFrame(step);
        else stop();
      }
      fling=requestAnimationFrame(step);
    }
    function slide(dir) {
      const left = strip.scrollLeft + dir * gap();
      if (Math.abs(clamp(left)-strip.scrollLeft)<1) release(dir * -12);
      else coast(left,.9);
    }
    if (recent.length > 1) {
      for (const [dir,label,arrow] of [[-1,"Previous runs","←"],[1,"Next runs","→"]]) {
        const control = button(arrow, () => slide(dir));
        control.setAttribute("aria-label", label);
        tools.append(control);
      }
    }
    header.append(tools);
    section.append(header,strip);
    list.before(section);
    strip.onpointerdown = event => {
      stop();
      suppressPointerClick = false;
      if (event.pointerType === "touch" || event.button !== 0) return;
      drag = {id:event.pointerId, x:event.clientX, origin:strip.scrollLeft, last:event.clientX, time:event.timeStamp, speed:0, pull:0, moved:false};
    };
    strip.onpointermove = event => {
      if (drag?.id !== event.pointerId || !event.buttons) return;
      const dx = event.clientX-drag.x;
      if (!drag.moved && Math.abs(dx)<5) return;
      if (!drag.moved) {
        drag.moved = true;
        strip.setPointerCapture(event.pointerId);
        strip.classList.add("dragging");
      }
      const next = drag.origin-dx;
      strip.scrollLeft = clamp(next);
      drag.pull = reducedMotion() ? 0 : Math.sign(clamp(next)-next)*Math.min(26, Math.abs(clamp(next)-next)*.23);
      strip.style.setProperty("--pull",drag.pull+"px");
      const dt = Math.max(1,event.timeStamp-drag.time);
      drag.speed = .35*drag.speed + .65*Math.max(-3,Math.min(3,(drag.last-event.clientX)/dt));
      drag.time=event.timeStamp; drag.last=event.clientX;
    };
    function finish(event) {
      if (drag?.id !== event.pointerId) return;
      if (drag.moved) {
        suppressPointerClick = true;
        const speed = event.type === "pointerup" && event.timeStamp-drag.time < 100 ? drag.speed : 0;
        // Read position before restoring native snapping, which otherwise jumps backwards.
        const projected = strip.scrollLeft + (reducedMotion() ? 0 : speed*190);
        const spacing = gap();
        const start = Math.round(drag.origin/spacing);
        let target = Math.round(projected/spacing);
        if (target === start && Math.abs(speed) > .12 && Math.abs(drag.x-drag.last) > 48) {
          target += Math.sign(drag.x-drag.last);
        }
        coast(target*spacing,speed);
        release(drag.pull);
      }
      strip.classList.remove("dragging");
      drag = null;
    }
    strip.onpointerup = finish;
    strip.onpointercancel = finish;
    strip.onlostpointercapture = finish;
    strip.addEventListener("wheel",stop,{passive:true});
    strip.onclick = event => {
      if (suppressPointerClick && event.detail) event.preventDefault();
      suppressPointerClick=false;
    };
  }

  function paintEffect(parent, name, width, height, duration, paint) {
    if (reducedMotion() || document.hidden || !width || !height) return;
    const canvas = element("canvas", name);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    canvas.width = width;
    canvas.height = height;
    canvas.setAttribute("aria-hidden","true");
    parent.append(canvas);
    window.ClipFarmMotion?.setActivity('cinema-'+name,true);
    function finish(){canvas.remove();window.ClipFarmMotion?.setActivity('cinema-'+name,false);}
    const start = performance.now();
    function frame(now) {
      const progress = Math.min(1, (now-start)/duration);
      if (progress >= 1 || !motion(canvas)) { finish(); return; }
      ctx.clearRect(0,0,width,height);
      paint(ctx,progress);
      requestAnimationFrame(frame);
    }
    frame(start);
    return canvas;
  }
  function tunnel() {
    const w = innerWidth, h = innerHeight;
    const colors = getComputedStyle(document.body);
    const accent = colors.getPropertyValue("--action").trim();
    const ink = colors.getPropertyValue("--nav").trim();
    const x = w*.5, y = h*.46;
    document.querySelector(".tunnel")?.remove();
    paintEffect(document.body,"tunnel",w,h,870,(ctx,p)=>{
      const envelope = Math.min(1,p*8+.12,(1-p)*4);
      ctx.globalAlpha = envelope*.48;
      ctx.fillStyle = ink;
      ctx.fillRect(0,0,w,h);
      ctx.save();
      ctx.translate(x,y);
      ctx.strokeStyle=accent;
      for(let i=0;i<42;i++) {
        const angle=i*2.39996;
        const depth=(p*.98+i*.173)%1;
        const far=.026+depth**3*1.25, near=far*(.64+depth*.16);
        ctx.globalAlpha=envelope*(.18+.8*depth);
        ctx.lineWidth=.55+depth*2;
        ctx.beginPath();
        ctx.moveTo(Math.cos(angle)*w*near,Math.sin(angle)*h*near);
        ctx.lineTo(Math.cos(angle)*w*far,Math.sin(angle)*h*far);
        ctx.stroke();
      }
      for(let i=0;i<5;i++) {
        const depth=(p+i*.2)%1, k=.05+depth**3*1.3;
        ctx.globalAlpha=envelope*depth*.8;
        ctx.strokeRect(-w*k/2,-h*k/2,w*k,h*k);
      }
      ctx.restore();
      ctx.globalAlpha=1;
    });
  }

  let particleDeadline=0;
  function particles(card) {
    if (reducedMotion() || !card.querySelector(".card-art") || card.dataset.particles) return;
    card.dataset.particles="waiting";
    if (!particleObserver) particleObserver=new IntersectionObserver(entries=>{
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const art=entry.target, item=art.closest(".card");
        particleObserver.unobserve(art);
        if (!item || art.querySelector("video") || !motion(art) || performance.now()<particleDeadline) continue;
        particleDeadline=performance.now()+760;
        item.dataset.particles="played";
        const image=art.querySelector("img");
        const w=art.clientWidth,h=art.clientHeight;
        const accent=getComputedStyle(art).getPropertyValue("--accent-text").trim();
        const neutral=getComputedStyle(art).getPropertyValue("--surface").trim();
        const size=Math.max(9,Math.ceil(Math.max(w,h)/19));
        paintEffect(art,"particle-field",w,h,760,(ctx,p)=>{
          for(let row=0;row<h/size;row++) for(let col=0;col<w/size;col++) {
            const x=col*size,y=row*size,noise=((row*37+col*13)%29)/29;
            const t=Math.min(1,Math.max(0,(p-col*size/w*.28-noise*.1)/.6));
            if(t===1) continue;
            const k=1-t, px=x+t*(16+noise*47),py=y-(12+noise*42)*t*t;
            ctx.globalAlpha=.86*k;
            ctx.fillStyle=noise>.81?accent:neutral;
            ctx.fillRect(px,py,size*k+1,size*k+1);
            if(image?.naturalWidth) {
              ctx.globalAlpha=.5*k;
              ctx.drawImage(image,x/w*image.naturalWidth,y/h*image.naturalHeight,
                size/w*image.naturalWidth,size/h*image.naturalHeight,px,py,size*k,size*k);
            }
          }
          ctx.globalAlpha=1;
        });
      }
    },{threshold:.06});
    particleObserver.observe(card.querySelector(".card-art"));
  }
  function reveal(video) {
    const origin = detailOrigin;
    detailOrigin = null;
    const still=video?.poster || (video?.tagName==="IMG" && video.src);
    if (!still || !motion(video)) return;
    const r=video.getBoundingClientRect();
    const x=origin ? Math.min(r.width,Math.max(0,origin.x-r.left)) : r.width/2;
    const y=origin ? Math.min(r.height,Math.max(0,origin.y-r.top)) : r.height/2;
    const field=element("div","reveal-still");
    field.setAttribute("aria-hidden","true");
    const img=poster(still);
    img.loading="eager";
    field.append(img);
    video.after(field);
    const clear=()=>field.remove();
    video.addEventListener("play",clear,{once:true});
    const radius=Math.hypot(Math.max(x,r.width-x),Math.max(y,r.height-y));
    const anim=img.animate([
      {clipPath:`circle(0px at ${x}px ${y}px)`},
      {clipPath:`circle(${radius}px at ${x}px ${y}px)`}
    ],{duration:480,easing:"cubic-bezier(.18,.7,.2,1)"});
    anim.onfinish=anim.oncancel=()=>{clear();video.removeEventListener("play",clear);};
  }

  function foldSource(img, mini, out) {
    genie?.remove();
    const source=img.getBoundingClientRect(), dest=mini.getBoundingClientRect();
    if (!img.naturalWidth || !dest.width || !source.width || reducedMotion() || document.hidden) return;
    // Fold the trailing scanlines later so the thumbnail visibly narrows into the header.
    const startY=Math.max(document.querySelector(".top").getBoundingClientRect().bottom-source.height*.3,source.top);
    const n=30;
    const aspect=img.naturalWidth/img.naturalHeight;
    const drawW=Math.min(source.width,source.height*aspect), drawH=drawW/aspect;
    const sx=source.x+(source.width-drawW)/2, sy=startY+(source.height-drawH)/2;
    const dw=Math.min(dest.width,dest.height*aspect), dh=dw/aspect;
    const dx=dest.x+(dest.width-dw)/2, dy=dest.y+(dest.height-dh)/2;
    genie=paintEffect(document.body,"genie-frame",innerWidth,innerHeight,650,(ctx,fraction)=>{
      const t=out?fraction:1-fraction;
      function edge(row) {
        const q=Math.min(1,Math.max(0,(t-row*.27)/.73));
        const progress=q*q*(3-2*q), narrow=1-(1-q)**2;
        return {x:sx+(dx-sx)*narrow, y:(sy+drawH*row)*(1-progress)+(dy+dh*row)*progress,
          w:drawW+(dw-drawW)*narrow};
      }
      ctx.globalAlpha=.95;
      for(let i=0;i<n;i++) {
        const a=edge(i/n),b=edge((i+1)/n);
        const height=b.y-a.y;
        if(height>0) ctx.drawImage(img,0,i*img.naturalHeight/n,img.naturalWidth,img.naturalHeight/n,
          a.x,a.y,a.w,height+.6);
      }
    });
  }

  function drawBuild(job) {
    const box=document.querySelector("#build-canvas");
    if (!box.querySelector(".build-stage")) {
      box.hidden=false;
      box.innerHTML='<div class="build-stage"><div class="build-source"></div><div class="build-track"><h2>Run timeline</h2><p class="build-readout"></p><div class="build-steps"><div><strong>Source</strong><small></small></div><div><strong>Analysis</strong><small></small></div><div><strong>Selection</strong><small></small></div><div><strong>Export</strong><small></small></div></div><div class="time-ruler" aria-hidden="true"></div><div class="range-track" role="group" aria-label="Selected clip intervals"></div><div class="timeline-scale"><span>0:00</span><span></span></div></div></div>';
    }
    const imageSlot=box.querySelector(".build-source");
    if(job.stage>=2 && !imageSlot.firstChild) {
      const img=poster(sourcePoster(job),"Source frame");
      img.loading="eager";
      imageSlot.append(img);
      const mini=document.querySelector("#mini-source");
      mini.src=img.src;
      sourceObserver=new IntersectionObserver(([entry])=>{
        if(!entry.target.isConnected) return;
        const out=!entry.isIntersecting && entry.boundingClientRect.bottom<=document.querySelector(".top").getBoundingClientRect().bottom+1;
        if ((!mini.hidden)===out) return;
        mini.hidden=false;
        foldSource(img,mini,out);
        mini.hidden=!out;
      },{rootMargin:"-"+Math.ceil(document.querySelector(".top").getBoundingClientRect().height)+"px 0px 0px 0px"});
      sourceObserver.observe(imageSlot);
    }
    const ready=job.clips.filter(c=>c.state==="ready");
    const pending=job.state==="queued" || job.state==="running";
    const phase=job.stage || 0;
    const root=box.querySelector(".build-stage");
    root.dataset.phase=pending?String(phase):job.state;
    const primary=job.clips.filter(c=>!c.parent).length;
    const copied=job.clips.length-primary;
    const details=[phase>=2?"Prepared":phase===1?"Preparing":"Waiting",
      phase>=3?"Scanned":Number.isFinite(job.analyzed_ms)?sourceDuration(job.analyzed_ms)+" scanned":phase===2?"Scanning":"Waiting",
      primary+" picks"+(copied?" + "+copied+" edits":""),ready.length+" ready"];
    box.querySelectorAll(".build-steps>div").forEach((item,i)=>{
      const complete=i===3 ? job.state==="ready" : phase>i+1;
      const state=complete?"complete":pending && phase===i+1?"active":"pending";
      item.dataset.state=state;
      const small=item.querySelector("small");
      if(small.textContent!==details[i])small.textContent=details[i];
    });
    box.querySelector(".build-readout").textContent=sourceDuration(job.metadata.duration_ms)+" · "+labels[job.state];
    box.querySelector(".timeline-scale span:last-child").textContent=sourceDuration(job.metadata.duration_ms);
    if (ready.length && !box.querySelector(".build-play")) {
      const link=element("a","build-play",previewSources.has(job.id)?"Open first sample pick ↗":"Open first playable clip ↗");
      link.href=runPath(job.id)+"/"+ready[0].id;
      box.querySelector(".build-track").append(link);
    }
    const track=box.querySelector(".range-track");
    track.style.setProperty("--analyzed",((phase>=3?1:(job.analyzed_ms||0)/job.metadata.duration_ms)*100)+"%");
    for(const c of job.clips) {
      let bar=track.querySelector('[data-range="'+c.id+'"]');
      if(!bar) {
        bar=element("a","range-bar");
        bar.dataset.range=c.id;
        bar.style.left=(100*c.start_ms/job.metadata.duration_ms)+"%";
        bar.style.width=(100*(c.end_ms-c.start_ms)/job.metadata.duration_ms)+"%";
        track.append(bar);
      }
      if(c.state==="ready") {
        bar.href=runPath(job.id)+"/"+c.id;
        bar.removeAttribute("role");
      } else {
        bar.removeAttribute("href");
        bar.setAttribute("role","img");
      }
      bar.dataset.state=c.state;
      bar.title=(c.parent?"Copy ":"Pick ")+c.rank+" · "+c.range_label+" · "+c.state;
      bar.setAttribute("aria-label",bar.title);
    }
    runState.refreshOverview?.();
  }

  function overview() {
    const dialog=element("dialog","overview-dialog");
    dialog.setAttribute("aria-label","Run overview");
    const toolbar=element("div","heading-row");
    const heading=element("h2","","Run overview");
    toolbar.append(heading,button("Close",()=>dialog.close()));
    const stage=element("div","flight-stage");
    const nav=element("div","actions");
    dialog.append(toolbar,stage,nav);
    document.body.append(dialog);
    let index=0;
    let signature="";
    const previous=button("← Previous",()=>move(-1));
    const next=button("Next →",()=>index===2?dialog.close():move(1));
    const counter=element("span","meta");
    nav.append(previous,counter,next);
    function move(direction) {
      index+=direction;
      paint(direction);
      (index===0?next:direction<0?previous:next).focus({preventScroll:true});
    }
    function paint(direction=0) {
      const job=runState.job;
      const clips=job.clips.filter(c=>index===1 || c.state==="ready");
      const change=index===0 ? Number(job.stage>=2) : clips.map(c=>c.id+c.state).join();
      const key=index+"/"+change;
      if(key===signature)return;
      signature=key;
      const old=stage.querySelector(".flight-plane:not([inert])");
      const focused=document.activeElement.closest(".flight-pick")?.dataset.pick;
      for(const leaving of stage.querySelectorAll("[inert]")) leaving.remove();
      const plane=element("div","flight-plane");
      stage.dataset.step=String(index+1);
      const title=["Source frame","Selected moments","Verified clips"][index];
      plane.append(element("h3","",title));
      if(!index) {
        if(job.stage>=2) plane.append(poster(sourcePoster(job),job.name));
        plane.append(element("p","",job.name));
      } else {
        if(!clips.length) plane.append(element("p","",index===1?"Waiting for highlight selection.":"Waiting for the first export."));
        const moments=element("div","flight-picks");
        for(const c of clips) {
          const item=element(c.state==="ready"?"a":"span","flight-pick");
          item.dataset.pick=c.id;
          if(c.state==="ready") item.href=runPath(job.id)+"/"+c.id;
          if(c.artifact?.poster) item.append(poster(clipPoster(c)));
          item.append(element("strong","","Pick "+c.rank),element("small","",c.range_label));
          moments.append(item);
        }
        plane.append(moments);
      }
      previous.disabled=index===0;
      next.textContent=index===2?"Back to run":"Next →";
      counter.textContent=(index+1)+" / 3";
      stage.append(plane);
      if(direction) stage.scrollTop=0;
      if(old && direction && motion(stage)) {
        const timing={duration:520,easing:"cubic-bezier(.22,.72,.2,1)"};
        old.inert=true;
        old.setAttribute("aria-hidden","true");
        const out=old.animate([{transform:"none",opacity:1},
          {transform:"translateZ("+direction*280+"px) rotateY("+direction*13+"deg)",opacity:0}],timing);
        out.onfinish=out.oncancel=()=>old.remove();
        plane.animate([{transform:"translateZ("+direction*-380+"px) rotateY("+direction*-16+"deg)",opacity:0},
          {transform:"none",opacity:1}],timing);
      } else old?.remove();
      if(focused && !direction)plane.querySelector('[data-pick="'+focused+'"]')?.focus({preventScroll:true});
    }
    runState.refreshOverview=paint;
    dialog.onclose=()=>{
      if(runState?.refreshOverview===paint) runState.refreshOverview=null;
      dialog.remove(); document.querySelector("#overview")?.focus();
    };
    dialog.showModal(); paint();
  }

  function drawReel() {
    const section=document.querySelector("#run-results");
    const grid=section.querySelector(".grid");
    const filter=section.querySelector("#clip-filter").value;
    const clips=runState.job.clips.filter(c=>c.state==="ready" && (["all","ready"].includes(filter) || filter==="copies" && c.parent));
    let reel=section.querySelector(".cylinder");
    if(!reel){
      reel=element("div","cylinder");
      reel.setAttribute("role","region");
      reel.setAttribute("aria-label","Clip reel");
      reel.setAttribute("aria-roledescription","carousel");
      reel.innerHTML='<div class="cylinder-stage"></div><div class="reel-controls"><button type="button" aria-label="Previous clip">←</button><span class="meta" role="status"></span><button type="button" aria-label="Next clip">→</button></div>';
      grid.before(reel);
      const step=d=>{runState.index+=d;drawReel();};
      reel.querySelector("button").onclick=()=>step(-1);
      reel.querySelector("button:last-child").onclick=()=>step(1);
      reel.onkeydown=e=>{if(["ArrowLeft","ArrowRight"].includes(e.key)){e.preventDefault();step(e.key==="ArrowLeft"?-1:1);reel.querySelector('[data-center]')?.focus();}};
      let drag, suppressClick=false;
      const stage=reel.firstElementChild;
      stage.onpointerdown=e=>{
        if (!e.isPrimary || e.button!==0) return;
        suppressClick=false;
        drag={id:e.pointerId,x:e.clientX,y:e.clientY,poster:e.target.closest(".reel-frame"),active:false};
      };
      stage.onpointermove=e=>{
        if (!drag || e.pointerId!==drag.id) return;
        const dx=e.clientX-drag.x, dy=e.clientY-drag.y;
        if (!drag.active) {
          if (Math.abs(dx)<7 || Math.abs(dx)<Math.abs(dy)) return;
          drag.active=true;
          stage.setPointerCapture(e.pointerId);
          stage.classList.add("dragging");
        }
        const width=stage.querySelector("[data-center]")?.offsetWidth || 180;
        for(const frame of stage.querySelectorAll(".reel-frame")) {
          positionFrame(frame,Number(frame.dataset.slot)+Math.max(-1,Math.min(1,dx/width)));
        }
      };
      function finishDrag(e) {
        if (!drag || e.pointerId!==drag.id) return;
        const dx=e.clientX-drag.x;
        const move=drag.active && e.type==="pointerup" && Math.abs(dx)>28;
        // Chromium can consume the compatibility click on the first tap after a swipe.
        const tap=e.pointerType==="touch" && e.type==="pointerup" && !drag.active &&
          Math.hypot(dx,e.clientY-drag.y)<7 ? drag.poster : null;
        suppressClick=drag.active || Boolean(tap);
        stage.classList.remove("dragging");
        if(stage.hasPointerCapture(e.pointerId)) stage.releasePointerCapture(e.pointerId);
        drag=null;
        if(move) step(dx<0?1:-1);
        else if(tap) { e.preventDefault(); tap.click(); }
        else for(const frame of stage.querySelectorAll(".reel-frame")) positionFrame(frame,Number(frame.dataset.slot));
      }
      stage.onpointerup=stage.onpointercancel=finishDrag;
      stage.addEventListener("click",e=>{
        if(suppressClick && e.detail!==0){e.preventDefault();e.stopPropagation();suppressClick=false;}
      },true);
    }
    grid.hidden=runState.reel;
    reel.hidden=!runState.reel;
    section.querySelector("#reel-toggle").setAttribute("aria-pressed",String(runState.reel));
    if(!runState.reel) return;
    const n=clips.length;
    runState.index=n?(runState.index%n+n)%n:0;
    const key=clips.map(c=>c.id).join()+"/"+runState.index;
    if(reel.dataset.key===key) return;
    reel.dataset.key=key;
    const stage=reel.firstElementChild;
    const frames = new Map(Array.from(stage.querySelectorAll(".reel-frame"),link=>[link.dataset.clipId,link]));
    if (n && !frames.size) stage.replaceChildren();
    const index=runState.index;
    const max=Math.min(5,n), left=Math.floor((max-1)/2);
    for(let j=0;j<max;j++){
      const offset=j-left;
      const c=clips[(index+offset+n)%n];
      let link=frames.get(c.id);
      if (!link) {
        link=element("a","reel-frame");
        link.dataset.clipId=c.id;
        link.href=runPath(c.job)+"/"+c.id;
        link.draggable=false;
        if(c.artifact.poster)link.append(poster(clipPoster(c)));
        link.append(element("span","","Pick "+c.rank));
        stage.append(link);
      }
      frames.delete(c.id);
      link.dataset.slot=String(offset);
      positionFrame(link,offset);
      link.tabIndex=offset===0?0:-1;
      link.toggleAttribute("data-center",offset===0);
    }
    frames.forEach(link=>link.remove());
    if(!n)stage.textContent="No ready clips match this filter.";
    reel.querySelector(".meta").textContent=n?(index+1)+" / "+n:"0 clips";
    reel.querySelectorAll("button").forEach(b=>b.disabled=n<2);
  }
  function positionFrame(frame,slot) {
    const radians=slot*Math.PI/6;
    frame.style.transform=`translateX(-50%) translateX(${Math.sin(radians)*198}%) translateZ(${(Math.cos(radians)-1)*230}px) rotateY(${-slot*30}deg)`;
    frame.style.zIndex=String(100-Math.round(Math.abs(slot)*10));
  }
  function run(job) {
    if(!runState || runState.job.id!==job.id)runState={job,index:0,reel:false};
    runState.job=job;
    document.querySelector("#overview").onclick=overview;
    document.querySelector("#reel-toggle").onclick=()=>{runState.reel=!runState.reel;drawReel();};
    drawBuild(job);
    drawReel();
  }
  document.addEventListener("click",e=>{
    const link=e.target.closest('a[href^="#/runs/"],a[href^="#/effects/"]');
    if(link){const r=link.closest(".card")?.querySelector(".card-art")?.getBoundingClientRect()||link.getBoundingClientRect();detailOrigin={x:r.left+r.width/2,y:r.top+r.height/2};}
    const btn=e.target.closest("button.poster-play,.flip");
    if(!btn)return;
    const card=btn.closest(".card"), art=card.querySelector(".card-art");
    const back=card.querySelector(".flip-back");
    if(btn.classList.contains("flip")){
      const open=btn.getAttribute("aria-expanded")!=="true";
      // During playback use an inline disclosure; the native player stays visible.
      if(art.querySelector("video")) {
        btn.closest(".actions").before(back);
        back.hidden=!open;
      } else {
        art.querySelector(".poster-front").inert=open;
        card.classList.toggle("flipped",open);
      }
      back.inert=!open;
      back.setAttribute("aria-hidden",String(!open));
      btn.setAttribute("aria-expanded",String(open));
      return;
    }
    const video=element("video","");
    video.controls=true;video.playsInline=true;
    video.src=btn.dataset.src;video.setAttribute("aria-label",btn.getAttribute("aria-label"));
    const img=btn.querySelector("img");
    if(img)video.poster=img.src;
    btn.replaceWith(video);video.focus();video.play().catch(()=>{});
  });
  document.addEventListener("visibilitychange",()=>{if(document.hidden)document.getAnimations().forEach(a=>{if(a.playState==="running")a.finish();});});
  return {dispose,compare,history,tunnel,particles,reveal,run};
})();
