"use strict";
const Cinema = (() => {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let runState, sourceObserver, lensCleanup, detailOrigin, genie;
  const visible = el => {
    if (!el || document.hidden || !el.isConnected) return false;
    const r = el.getBoundingClientRect();
    return r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
  };
  const motion = el => !reduced.matches && visible(el);
  function dispose() {
    sourceObserver?.disconnect();
    genie?.remove();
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
    const canvas = element("canvas","crop-lens");
    canvas.setAttribute("aria-hidden","true");
    frame.append(canvas);
    const control = button("Compare framing", () => {
      locked = !locked;
      control.setAttribute("aria-pressed", String(locked));
      display(locked, .5, .5);
    });
    control.className = "compare-button";
    control.setAttribute("aria-pressed", "false");
    container.querySelector("figcaption").append(control);
    let locked = false, lastFrame = "";
    function draw() {
      const w = source.videoWidth || source.naturalWidth, h = source.videoHeight || source.naturalHeight;
      if (!w || !h) return;
      const [a,b] = getRatio().split(":").map(Number);
      const sw = Math.min(w,h*a/b), sh = sw*b/a;
      const width = Math.min(frame.clientWidth * .66,frame.clientHeight * .88 * a/b);
      canvas.style.width = width+"px";
      canvas.style.height = width*b/a+"px";
      const pixelWidth = Math.max(1,Math.round(width * Math.min(2,devicePixelRatio)));
      const pixelHeight = Math.max(1,Math.round(pixelWidth*b/a));
      const key = [pixelWidth,pixelHeight,source.currentTime || 0].join("/");
      if (lastFrame === key) return;
      lastFrame = key;
      canvas.width = pixelWidth;
      canvas.height = pixelHeight;
      canvas.getContext("2d").drawImage(source,(w-sw)/2,(h-sh)/2,sw,sh,0,0,canvas.width,canvas.height);
    }
    function display(on,x,y) {
      canvas.classList.toggle("shown",on);
      if (!on) return;
      draw();
      const mx=canvas.offsetWidth/2, my=canvas.offsetHeight/2;
      canvas.style.left = Math.max(mx,Math.min(frame.clientWidth-mx,frame.clientWidth*x))+"px";
      canvas.style.top = Math.max(my,Math.min(frame.clientHeight-my,frame.clientHeight*y))+"px";
    }
    frame.onpointermove = e => {
      if (locked || e.pointerType === "touch" || reduced.matches) return;
      const r=frame.getBoundingClientRect();
      display(true,(e.clientX-r.left)/r.width,(e.clientY-r.top)/r.height);
    };
    frame.onpointerleave = () => display(locked,.5,.5);
    const redraw = () => { if (canvas.classList.contains("shown") && visible(canvas)) draw(); };
    if (source.tagName === "VIDEO") source.addEventListener("timeupdate",redraw);
    source.addEventListener("load",redraw);
    document.querySelector("#ratio")?.addEventListener("change",redraw);
    lensCleanup=() => {
      source.removeEventListener("timeupdate",redraw);
      source.removeEventListener("load",redraw);
      document.querySelector("#ratio")?.removeEventListener("change",redraw);
      lensCleanup=null;
    };
  }

  function history(list,jobs) {
    const recent=jobs.filter(j => j.ready).slice(0,12);
    if (!recent.length) return;
    const section=element("section","history-feature");
    const header=element("div","heading-row");
    header.append(element("h2","","Recent footage"));
    const strip=element("div","history-strip");
    const slide=dir => strip.scrollBy({left:dir*(strip.firstElementChild.offsetWidth+16),behavior:reduced.matches?"instant":"smooth"});
    const controls=element("div","actions");
    for (const [dir,label,arrow] of [[-1,"Previous runs","←"],[1,"Next runs","→"]]) {
      const b=button(arrow,()=>slide(dir));
      b.setAttribute("aria-label",label);
      controls.append(b);
    }
    header.append(controls);
    for (const job of recent) {
      const a=element("a","history-poster");
      a.href=runPath(job.id);
      a.draggable=false;
      a.append(poster("/api/jobs/"+job.id+"/preview"),element("strong","",job.name),element("small","",job.ready+" clips"));
      strip.append(a);
    }
    section.append(header,strip);
    list.before(section);
    let drag, suppress=false;
    strip.onpointerdown=e=>{
      if (e.pointerType==="touch" || e.button!==0) return;
      suppress=false;
      drag={x:e.clientX,left:strip.scrollLeft,last:e.clientX,time:e.timeStamp,speed:0};
    };
    strip.onpointermove=e=>{
      if (!drag || !e.buttons) return;
      const dx=e.clientX-drag.x;
      if (!suppress && Math.abs(dx)<5) return;
      suppress=true;
      strip.setPointerCapture(e.pointerId);
      strip.classList.add("dragging");
      strip.scrollLeft=drag.left-dx;
      drag.speed=(drag.last-e.clientX)/Math.max(1,e.timeStamp-drag.time);
      drag.time=e.timeStamp; drag.last=e.clientX;
    };
    strip.onpointerup=e=>{
      if (drag && suppress) {
        const speed=e.timeStamp-drag.time<120 ? drag.speed : 0;
        const step=strip.firstElementChild.offsetWidth+16;
        const end=Math.round((strip.scrollLeft+(reduced.matches?0:speed*180))/step)*step;
        strip.classList.remove("dragging");
        strip.scrollTo({left:end,behavior:reduced.matches?"instant":"smooth"});
      }
      drag=null;
    };
    strip.onpointercancel=()=>{drag=null; strip.classList.remove("dragging");};
    strip.onclick=e=>{if(suppress){e.preventDefault();suppress=false;}};
  }

  function tunnel() {
    if (reduced.matches || document.hidden) return;
    const fx=element("div","tunnel");
    fx.setAttribute("aria-hidden","true");
    for (let i=0;i<5;i++) {
      const ring=element("i","");
      ring.style.animationDelay=(i*48)+"ms";
      fx.append(ring);
    }
    document.body.append(fx);
    setTimeout(()=>fx.remove(),650);
  }
  let particleDeadline=0;
  function particles(card) {
    if (!motion(card) || performance.now()<particleDeadline) return;
    particleDeadline=performance.now()+450;
    const art=card.querySelector(".card-art");
    if (!art) return;
    const field=element("span","particle-field");
    field.setAttribute("aria-hidden","true");
    for (let i=0;i<24;i++) {
      const bit=element("i","");
      bit.style.left=(i%6*17)+"%";
      bit.style.top=Math.floor(i/6)*25+"%";
      field.append(bit);
      bit.animate([{opacity:.9,transform:"translateY(0) scale(1)"},{opacity:0,transform:"translate("+((i%5)-2)*15+"px,-40px) scale(.08) rotate(16deg)"}],{duration:350+i%4*40,fill:"forwards"});
    }
    art.append(field);
    setTimeout(()=>field.remove(),500);
  }
  function reveal(video) {
    if (!video || !motion(video)) return;
    const r=video.getBoundingClientRect();
    const x=detailOrigin ? Math.min(r.width,Math.max(0,detailOrigin.x-r.left)) : r.width/2;
    const y=detailOrigin ? Math.min(r.height,Math.max(0,detailOrigin.y-r.top)) : r.height/2;
    detailOrigin=null;
    // Animate the poster above the native player, retaining immediate access to its controls.
    if (!video.poster) return;
    const img=poster(video.poster);
    img.className="reveal-still";
    img.style.left=video.offsetLeft+"px";
    img.style.top=video.offsetTop+"px";
    img.style.width=r.width+"px";
    img.style.height=r.height+"px";
    video.after(img);
    const anim=img.animate([{clipPath:"circle(0 at "+x+"px "+y+"px)",filter:"brightness(1.3)"},{clipPath:"circle(150% at "+x+"px "+y+"px)",filter:"none"}],{duration:320,easing:"ease-out"});
    anim.onfinish=()=>img.remove();
  }

  function drawBuild(job) {
    const box=document.querySelector("#build-canvas");
    if (!box.querySelector(".build-stage")) {
      box.hidden=false;
      box.innerHTML='<div class="build-stage"><div class="build-source"></div><div class="build-track"><h2>Run timeline</h2><p class="build-readout"></p><div class="time-ruler" aria-hidden="true"></div><div class="range-track"></div><div class="timeline-scale"><span>0:00</span><span></span></div></div></div>';
    }
    const imageSlot=box.querySelector(".build-source");
    if(job.stage>=2 && !imageSlot.firstChild) {
      const img=poster("/api/jobs/"+job.id+"/preview","Source frame");
      imageSlot.append(img);
      const mini=document.querySelector("#mini-source");
      mini.src=img.src;
      sourceObserver=new IntersectionObserver(([entry])=>{
        const out=!entry.isIntersecting && entry.boundingClientRect.bottom<document.querySelector(".top").offsetHeight;
        if ((!mini.hidden)===out) return;
        mini.hidden=false;
        genie?.remove();
        const rect=img.getBoundingClientRect(), head=mini.getBoundingClientRect();
        if (!reduced.matches && !document.hidden && head.width && rect.width) {
          const clone=poster(img.src);
          clone.setAttribute("aria-hidden","true");
          clone.className="genie-frame";
          clone.style.width=rect.width+"px";
          clone.style.height=rect.height+"px";
          const startY=Math.max(document.querySelector(".top").getBoundingClientRect().bottom-rect.height/2,rect.top);
          const from="translate("+rect.left+"px,"+startY+"px)";
          const to="translate("+head.left+"px,"+head.top+"px) scale("+head.width/rect.width+","+head.height/rect.height+")";
          const frames=[{transform:from,clipPath:"inset(0 round 6px)",opacity:.85},
            {transform:to,clipPath:"inset(2% 4% round 22%)",opacity:.45}];
          genie=clone;document.body.append(clone);
          const animation=clone.animate(out?frames:frames.reverse(),{duration:330,easing:"cubic-bezier(.2,.8,.25,1)"});
          animation.onfinish=()=>clone.remove();
        }
        mini.hidden=!out;
      },{rootMargin:"-68px 0px 0px 0px"});
      sourceObserver.observe(imageSlot);
    }
    const ready=job.clips.filter(c=>c.state==="ready");
    const time=Number.isFinite(job.analyzed_ms)?sourceDuration(job.analyzed_ms)+" analyzed":labels[job.state];
    box.querySelector(".build-readout").textContent=time+" · "+job.clips.length+" selected · "+ready.length+" ready";
    box.querySelector(".timeline-scale span:last-child").textContent=sourceDuration(job.metadata.duration_ms);
    if (ready.length && !box.querySelector(".build-play")) {
      const link=element("a","build-play","Open first playable clip ↗");
      link.href=runPath(job.id)+"/"+ready[0].id;
      box.querySelector(".build-track").append(link);
    }
    const track=box.querySelector(".range-track");
    track.style.setProperty("--analyzed",((job.stage>=3?1:(job.analyzed_ms||0)/job.metadata.duration_ms)*100)+"%");
    for(const c of job.clips) {
      let bar=track.querySelector('[data-range="'+c.id+'"]');
      if(!bar) {
        bar=element("a","range-bar");
        bar.dataset.range=c.id;
        bar.style.left=(100*c.start_ms/job.metadata.duration_ms)+"%";
        bar.style.width=(100*(c.end_ms-c.start_ms)/job.metadata.duration_ms)+"%";
        track.append(bar);
      }
      if(c.state==="ready") bar.href=runPath(job.id)+"/"+c.id;
      bar.dataset.state=c.state;
      bar.title="Pick "+c.rank+" · "+c.range_label+" · "+c.state;
      bar.setAttribute("aria-label",bar.title);
    }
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
    function paint() {
      const job=runState.job;
      stage.replaceChildren();
      const title=["Source frame","Selected moments","Verified clips"][index];
      stage.append(element("h3","",title));
      if(!index) {
        if(job.stage>=2) stage.append(poster("/api/jobs/"+job.id+"/preview",job.name));
        stage.append(element("p","",job.name));
      } else {
        const clips=job.clips.filter(c=>index===1 || c.state==="ready");
        if(!clips.length) stage.append(element("p","",index===1?"Waiting for highlight selection.":"Waiting for the first export."));
        const moments=element("div","flight-picks");
        for(const c of clips) {
          const item=element(c.state==="ready"?"a":"span","flight-pick");
          if(c.state==="ready") item.href=runPath(job.id)+"/"+c.id;
          if(c.artifact?.poster) item.append(poster("/api/clips/"+c.id+"/poster"));
          item.append(element("strong","","Pick "+c.rank),element("small","",c.range_label));
          moments.append(item);
        }
        stage.append(moments);
      }
      nav.replaceChildren();
      const prev=button("← Previous",()=>{index--;paint();});
      prev.disabled=index===0;
      const next=button(index===2?"Back to run":"Next →",()=>{if(index===2)dialog.close();else{index++;paint();}});
      nav.append(prev,element("span","meta",(index+1)+" / 3"),next);
      if (dialog.open) next.focus({preventScroll:true});
      if(motion(stage)) stage.animate([{transform:"perspective(650px) translateZ(-190px) rotateY(-9deg)",opacity:.45},{transform:"none",opacity:1}],{duration:400,easing:"ease-out"});
    }
    dialog.onclose=()=>{dialog.remove(); document.querySelector("#overview")?.focus();};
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
      reel.innerHTML='<div class="cylinder-stage"></div><div class="reel-controls"><button type="button" aria-label="Previous clip">←</button><span class="meta"></span><button type="button" aria-label="Next clip">→</button></div>';
      grid.before(reel);
      const step=d=>{runState.index+=d;drawReel();};
      reel.querySelector("button").onclick=()=>step(-1);
      reel.querySelector("button:last-child").onclick=()=>step(1);
      reel.onkeydown=e=>{if(["ArrowLeft","ArrowRight"].includes(e.key)){e.preventDefault();step(e.key==="ArrowLeft"?-1:1);reel.querySelector('[data-center]')?.focus();}};
      let start;
      const stage=reel.firstElementChild;
      stage.onpointerdown=e=>{start=e.clientX;};
      stage.onpointerup=e=>{if(start!=null && Math.abs(e.clientX-start)>28){step(e.clientX<start?1:-1);stage.onclick=ev=>ev.preventDefault();setTimeout(()=>stage.onclick=null,0);} start=null;};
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
        if(c.artifact.poster)link.append(poster("/api/clips/"+c.id+"/poster"));
        link.append(element("span","","Pick "+c.rank));
        stage.append(link);
      }
      frames.delete(c.id);
      link.style.setProperty("--slot",offset);
      link.style.setProperty("--depth",Math.abs(offset));
      link.style.zIndex=String(5-Math.abs(offset));
      link.tabIndex=offset===0?0:-1;
      link.toggleAttribute("data-center",offset===0);
    }
    frames.forEach(link=>link.remove());
    if(!n)stage.textContent="No ready clips match this filter.";
    reel.querySelector(".meta").textContent=n?(index+1)+" / "+n:"0 clips";
    reel.querySelectorAll("button").forEach(b=>b.disabled=n<2);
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
    const link=e.target.closest('a[href*="#/runs/"]');
    if(link){const r=link.closest(".card")?.querySelector(".card-art")?.getBoundingClientRect()||link.getBoundingClientRect();detailOrigin={x:r.left+r.width/2,y:r.top+r.height/2};}
    const btn=e.target.closest(".poster-play,.flip");
    if(!btn)return;
    const card=btn.closest(".card"), art=card.querySelector(".card-art");
    const back=art.querySelector(".flip-back");
    if(btn.classList.contains("flip")){
      const open=back.hidden;
      back.hidden=!open;
      card.classList.toggle("flipped",open);
      btn.setAttribute("aria-pressed",String(open));
      if(motion(art) && !art.querySelector("video")) art.animate([{transform:"perspective(800px) rotateY(-80deg)"},{transform:"none"}],{duration:230});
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
