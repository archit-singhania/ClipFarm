"use strict";

// The publishing workspace deliberately has its own lifecycle: leaving this route
// stops its refreshes without touching an armed queue in the local publisher.
window.Publishing = (() => {
  const state = { root:null, generation:0, timer:null, connectionTimer:null, status:{}, assets:[], accounts:[],
    batches:[], selected:new Set(), draft:{}, preview:[], previewKey:"", section:"library", batch:null, notice:"",
    previewAsset:null, previewPlatform:"instagram", queueView:"list", queueItems:[], queueLimit:120, uploads:0 };
  const E = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const list = (value, key) => Array.isArray(value) ? value : value?.[key] || [];
  const json = value => ({method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(value)});
  const request = async (path, options) => {
    let response;
    try { response = await fetch(`/api/publishing/${path}`, options); }
    catch { throw new Error("Could not reach the local publishing service. Check that ClipFarm is running."); }
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || `Publishing request failed (${response.status}).`);
    return result;
  };
  const post = (path, value={}) => request(path, json(value));
  const current = generation => state.root && generation === state.generation;
  const platformName = value => value === "youtube" ? "YouTube Shorts" : value === "instagram" ? "Instagram Reels" : value || "Account";
  const words = value => String(value || "unknown").replace(/_/g," ");
  const badge = value => `<span class="pub-badge" data-state="${E(value)}">${E(words(value))}</span>`;
  const link = value => { try { const u=new URL(value); return u.protocol === "https:" ? E(u.href) : ""; } catch { return ""; } };
  const dateLabel = (value, timezone) => {
    if (!value) return "Unscheduled";
    const date = new Date(typeof value === "number" ? value*1000 : value);
    if (!Number.isFinite(date.getTime())) return String(value);
    try { return new Intl.DateTimeFormat(undefined,{dateStyle:"medium",timeStyle:"short",timeZone:timezone || undefined}).format(date); }
    catch { return date.toLocaleString(); }
  };
  const connected = account => ["connected","ready"].includes(account.state || account.status);
  const accountLabel = account => account.name || account.display_name || account.username || platformName(account.platform);
  const assetLabel = asset => asset.name || asset.title || "Untitled video";
  const selectedAssets = () => [...state.selected].map(id=>state.assets.find(asset=>asset.id===id)).filter(Boolean);
  const metadata = asset => { try { return typeof asset.metadata === "string" ? JSON.parse(asset.metadata) : asset.metadata || {}; } catch { return {}; } };
  const duration = asset => {
    const m=metadata(asset), sec=Math.round((m.duration_ms || asset.duration_ms || (m.duration || asset.duration || 0)*1000)/1000);
    return sec ? `${Math.floor(sec/60)}:${String(sec%60).padStart(2,"0")}` : "Video";
  };
  const field = (name,label,type="text",value="",extra="") => `<label class="pub-field">${label}<input type="${type}" name="${name}" aria-label="${E(label.replace(/<[^>]*>/g,""))}" value="${E(value)}" ${extra}></label>`;
  const area = (name,label,value="",extra="") => `<label class="pub-field">${label}<textarea name="${name}" aria-label="${E(label)}" rows="4" ${extra}>${E(value)}</textarea></label>`;
  const select = (name,label,options,value="",extra="") => `<label class="pub-field">${label}<select name="${name}" aria-label="${E(label)}" ${extra}>${options.map(([key,text])=>`<option value="${E(key)}"${String(key)===String(value)?" selected":""}>${E(text)}</option>`).join("")}</select></label>`;
  const empty = (title,text,action="") => `<div class="pub-empty"><span class="pub-empty-mark" aria-hidden="true">${studioIcon(state.section,27)}</span><h3>${E(title)}</h3><p>${E(text)}</p>${action}</div>`;
  const error = value => { const target=state.root?.querySelector("#pub-error"); if(target){target.textContent=value?.message || String(value);target.scrollIntoView({block:"nearest"});} };
  const notice = value => {state.notice=value; const target=state.root?.querySelector("#pub-notice");if(target) target.textContent=value;};
  const activity = (key,value) => window.ClipFarmMotion?.setActivity(`publishing-${key}`,value);
  function workflow(step) {
    return `<ol class="pub-workflow" aria-label="Publishing steps">${["Choose videos","Write posts","Schedule","Review","Arm queue"].map((label,index)=>`<li${index===step?' aria-current="step"':""} data-complete="${index<step}"><span aria-hidden="true">${index<step?"✓":index+1}</span><strong>${label}</strong></li>`).join("")}</ol>`;
  }
  function showWorkflow(step) {const target=state.root?.querySelector("#pub-workflow");if(target)target.innerHTML=workflow(step);}
  async function busy(button, action) {
    if (button?.disabled) return;
    if(button){button.disabled=true;button.setAttribute("aria-busy","true");}
    const target=state.root?.querySelector("#pub-error"); if(target)target.textContent="";
    try {return await action();} catch(exc){error(exc);}
    finally {if(button?.isConnected){button.disabled=false;button.removeAttribute("aria-busy");}}
  }
  function dispose() {state.generation++;clearTimeout(state.timer);clearTimeout(state.connectionTimer);activity("review",false);activity("compose",false);activity("auth",false);state.root?.classList.remove("publishing-workspace");state.root?.removeAttribute("data-selected-count");state.root=null;}
  async function mount(root, section="library", batchId) {
    state.root=root;state.section=["library","compose","queue","accounts","history"].includes(section)?section:"library";
    const generation=++state.generation;
    root.classList.add("publishing-workspace");
    shell();
    try {
      const [status,assets]=await Promise.all([request("status"),request("assets")]);
      if(!current(generation))return;
      state.status=status;state.assets=list(assets,"assets");state.accounts=list(status,"accounts");
      state.selected=new Set([...state.selected].filter(id=>state.assets.some(a=>a.id===id)));
      shell();
      await renderSection(batchId,generation);
    } catch(exc) {if(current(generation)){error(exc);state.root.querySelector("#pub-content").innerHTML=empty("Publishing is unavailable", "Start the local ClipFarm service, then reload this workspace.",'<button type="button" id="pub-retry">Try again</button>');state.root.querySelector("#pub-retry").onclick=()=>mount(root,section,batchId);}}
  }
  function shell() {
    const counts=state.status.counts || {}, worker=state.status.worker || {}, live=state.accounts.filter(connected).length;
    const total=keys=>keys.reduce((n,key)=>n+Number(counts[key]||0),0);
    const stats=[
      ["video",state.assets.length,"Library videos","library"],
      ["accounts",live,"Connected accounts","accounts"],
      ["queue",total(["queued","prepared","preparing","publishing"]),"Scheduled deliveries","queue"],
      ["alert",total(["needs_reschedule","unknown_result","failed","blocked"]),"Need attention","queue"]
    ];
    state.root.innerHTML=`<div class="pub-heading studio-hero">${studioRibbon("publishing")}<div><p class="pub-eyebrow">Reels &amp; Shorts</p><h1>Publishing <em>Studio</em></h1><div class="pub-local"><span class="pub-dot${worker.online?" online":""}"></span><div><strong>${worker.online?"Publisher online":"Publisher offline"}</strong><span>Missed slots are held for review</span></div></div></div></div>
      <div class="pub-stats">${stats.map(([icon,n,label,route])=>`<div class="pub-stat-${icon}"><i>${studioIcon(icon,21)}</i><strong${icon==="video"?' id="pub-total-assets"':""}>${n}</strong><span><a href="#/publishing/${route}">${label}</a></span></div>`).join("")}</div>
      <nav class="pub-tabs" aria-label="Publishing workspace">${[["library","Video library"],["compose","Compose batch"],["queue","Queue"],["accounts","Accounts"],["history","History"]].map(([key,title])=>`<a href="#/publishing/${key}"${key===state.section?' aria-current="page"':""}>${studioIcon(key)}${title}${key==="compose"&&state.selected.size?`<span>${state.selected.size}</span>`:""}</a>`).join("")}</nav>
      <div id="pub-workflow">${["library","compose"].includes(state.section)?workflow(state.section==="library"?0:1):""}</div><p id="pub-error" class="error" role="alert"></p><p id="pub-notice" class="pub-notice" role="status">${E(state.notice)}</p><section id="pub-content" aria-label="${E(state.section)}"><p class="meta">Loading ${E(state.section)}…</p></section>`;
  }
  async function renderSection(batchId,generation=state.generation) {
    if(state.section==="library")library();
    else if(state.section==="compose")compose();
    else if(state.section==="accounts")accounts();
    else if(state.section==="history")await history(generation);
    else if(batchId)await batchDetail(batchId,generation);
    else await queue(generation);
  }
  const content = () => state.root.querySelector("#pub-content");
  function library() {
    activity("review",false);activity("compose",false);
    content().innerHTML=`<div class="pub-section-head"><div><h2>Video library</h2><p class="muted">Select the videos you want to publish together.</p></div><button type="button" class="primary" id="pub-add-videos">${studioIcon("plus")} Add videos</button></div>
      <div class="pub-import-panel">
        <label class="pub-upload">
          <span class="studio-art" aria-hidden="true"><i></i><i></i><i></i></span>
          <strong>Drop videos here or <u>browse files</u></strong><span>MP4, MOV, WebM and more</span>
          <input id="pub-upload" type="file" multiple accept="video/*,.mkv,.m4v,.avi" aria-label="Upload videos">
        </label>
        <div class="pub-import-actions">
          <button type="button" id="pub-import-runs">${studioIcon("layers",21)} Choose clips from my runs ${studioIcon("arrow")}</button>
          <button type="button" id="pub-import-batch">${studioIcon("library",21)} Import the 100-clip cartoon batch ${studioIcon("arrow")}</button>
          <p class="field-hint">Queued posts keep a separate copy of each video.</p>
        </div>
      </div>
      <div id="pub-import-status" class="pub-progress" role="status"></div><div id="pub-run-picker"></div>
      <div class="pub-library-tools"${state.assets.length?"":" hidden"}><label class="check"><input type="checkbox" id="pub-select-all">Select all <span id="pub-library-count">${state.assets.length}</span> videos</label><label class="pub-search">Find a video<input id="pub-search" type="search" placeholder="Search names…"></label></div>
      <div class="pub-library" id="pub-library"${state.assets.length?"":" hidden"}>${state.assets.map(assetCard).join("")}</div>
      <p class="pub-no-match" role="status" hidden>No videos match this search.</p><div class="pub-selection-bar"${state.selected.size?"":" hidden"}><p role="status"><strong id="pub-selected-count">${state.selected.size}</strong> videos selected</p><button type="button" id="pub-clear-selection">Clear</button><a class="button primary" id="pub-compose-selected" href="#/publishing/compose">Compose batch →</a></div>`;
    content().querySelector("#pub-add-videos").onclick=()=>content().querySelector("#pub-upload").click();
    const grid = content().querySelector("#pub-library");
    bindLibraryPreviews(grid);
    content().querySelector("#pub-clear-selection").onclick=()=>{state.selected.clear();content().querySelectorAll("[data-asset-select]").forEach(input=>input.checked=false);updateSelection();};
    content().querySelector("#pub-upload").onchange=event=>uploadFiles([...event.target.files]).catch(error);
    content().querySelector("#pub-import-batch").onclick=event=>busy(event.currentTarget,async()=>{const result=await post("assets/import",{export_batch:"cartoon-100"});await refreshAssets();for(const a of list(result,"assets"))state.selected.add(a.id);notice(`${list(result,"assets").length} videos imported. Choose a batch and review it before publishing.`);library();});
    content().querySelector("#pub-import-runs").onclick=event=>busy(event.currentTarget,showRuns);
    grid.onchange=event=>{
      const input=event.target;
      if(!input.matches("[data-asset-select]"))return;
      if(input.checked) state.selected.add(input.value);
      else state.selected.delete(input.value);
      input.closest(".pub-video-card").dataset.selected = String(input.checked);
      updateSelection(false);
    };
    const all=content().querySelector("#pub-select-all");if(all)all.onchange=()=>{state.selected=all.checked?new Set(state.assets.map(a=>a.id)):new Set();content().querySelectorAll("[data-asset-select]").forEach(i=>i.checked=all.checked);updateSelection();};
    const search = content().querySelector("#pub-search");
    if(search) search.oninput = () => {
      const term = search.value.toLowerCase();
      for(const card of grid.querySelectorAll(".pub-video-card")) {
        card.hidden = !card.dataset.name.includes(term);
        if(card.hidden) card.querySelector("video")?.pause();
      }
      content().querySelector(".pub-no-match").hidden=!term||!!grid.querySelector(".pub-video-card:not([hidden])");
    };
    updateSelection(false);
  }
  function bindLibraryPreviews(grid) {
    let activePlayer;
    let activeButton;
    grid.addEventListener("click", event => {
      const button = event.target.closest("[data-preview-url]");
      if(!button) return;
      if(activePlayer) {
        activePlayer.pause();
        // Reuse the reviewed frame without fetching previews for the whole library.
        if(activePlayer.readyState>=2 && activePlayer.videoWidth) {
          const still=document.createElement("canvas");
          still.setAttribute("aria-hidden","true");
          still.width=240;
          still.height=Math.min(480,Math.round(240*activePlayer.videoHeight/activePlayer.videoWidth));
          const ctx=still.getContext("2d");
          if(ctx) {
            ctx.drawImage(activePlayer,0,0,still.width,still.height);
            activeButton.querySelector("canvas")?.remove();
            activeButton.prepend(still);
          }
        }
        activePlayer.removeAttribute("src");
        activePlayer.load();
        activePlayer.replaceWith(activeButton);
      }
      const player = document.createElement("video");
      player.controls = true;
      player.playsInline = true;
      player.preload = "none";
      player.tabIndex = 0;
      player.src = button.dataset.previewUrl;
      player.setAttribute("aria-label", button.getAttribute("aria-label"));
      button.replaceWith(player);
      activePlayer = player;
      activeButton = button;
      player.focus({preventScroll:true});
      player.play().catch(() => {
        // Native controls allow retry when autoplay is unavailable.
      });
    });
  }
  function assetCard(asset) {
    const m=metadata(asset), frame=m.width&&m.height?`${m.width} × ${m.height}`:"";
    return `<article class="pub-video-card" data-selected="${state.selected.has(asset.id)}" data-name="${E(assetLabel(asset).toLowerCase())}"><div class="pub-video-frame"><button type="button" class="pub-preview-play" data-preview-url="/api/publishing/assets/${encodeURIComponent(asset.id)}/play" aria-label="Play preview of ${E(assetLabel(asset))}"><span aria-hidden="true"><svg width="20" height="20" viewBox="0 0 20 20" fill="currentColor"><path d="M5 3 17 10 5 17Z"/></svg></span></button><span>${duration(asset)}</span></div><label><input data-asset-select type="checkbox" value="${E(asset.id)}"${state.selected.has(asset.id)?" checked":""}><strong>${E(assetLabel(asset))}</strong></label><p class="meta">${E(frame || "Original video")}${asset.bytes?` · ${(asset.bytes/1048576).toFixed(1)} MB`:""}</p>${asset.attribution?'<p class="pub-credit-note">Source details attached to this asset</p>':""}</article>`;
  }
  function updateSelection(syncCards = true) {
    const bar=content().querySelector(".pub-selection-bar");if(bar)bar.hidden=!state.selected.size;
    const count=content().querySelector("#pub-selected-count");if(count)count.textContent=state.selected.size;
    state.root.dataset.selectedCount=state.selected.size;
    if(syncCards) content().querySelectorAll("[data-asset-select]").forEach(input=>input.closest(".pub-video-card").dataset.selected=input.checked);
    const all=content().querySelector("#pub-select-all");if(all){all.checked=state.selected.size===state.assets.length;all.indeterminate=state.selected.size>0&&state.selected.size<state.assets.length;}
    const tab=state.root.querySelector('.pub-tabs a[href$="/compose"]');if(tab)tab.innerHTML=`${studioIcon("compose")}Compose batch${state.selected.size?`<span>${state.selected.size}</span>`:""}`;
  }
  async function refreshAssets(){state.assets=list(await request("assets"),"assets");}
  function showUploadedAssets() {
    // Keep the active search, keyboard position and any playing preview intact.
    const grid=content().querySelector("#pub-library");
    const cards=new Map([...grid.querySelectorAll("[data-asset-select]")].map(input=>[input.value,input]));
    let next=null;
    for(const asset of [...state.assets].reverse()) {
      const input=cards.get(asset.id);
      if(input) {
        input.checked=state.selected.has(asset.id);
        next=input.closest(".pub-video-card");
        cards.delete(asset.id);
      } else if(next) {
        next.insertAdjacentHTML("beforebegin",assetCard(asset));
        next=next.previousElementSibling;
      } else {
        grid.insertAdjacentHTML("beforeend",assetCard(asset));
        next=grid.lastElementChild;
      }
    }
    for(const input of cards.values())input.closest(".pub-video-card").remove();
    state.root.querySelector("#pub-total-assets").textContent=state.assets.length;
    content().querySelector("#pub-library-count").textContent=state.assets.length;
    content().querySelector(".pub-library-tools").hidden=grid.hidden=false;
    content().querySelector("#pub-search").oninput();
    updateSelection();
  }
  async function uploadFiles(files) {
    if(!files.length)return;
    const target=content().querySelector("#pub-import-status");const input=content().querySelector("#pub-upload");
    const add=content().querySelector("#pub-add-videos");
    if(document.activeElement===input)add.focus({preventScroll:true});
    const keyboardUpload=add.matches(":focus-visible");
    input.disabled=true;
    state.root.querySelector("#pub-error").textContent="";
    notice("");
    const generation=state.generation;let successes=0;const failures=[];state.uploads++;activity("upload",true);
    try {
      for(const [index,file] of files.entries()) {
        if(!current(generation))return;
        target.textContent=`Uploading ${index+1} of ${files.length}: ${file.name}`;
        try {
          const result=await request("assets",{method:"POST",headers:{"Content-Type":"application/octet-stream","X-File-Name":encodeURIComponent(file.name)},body:file});
          if(!result.asset?.id)throw new Error("The upload ended without confirmation.");
          if(current(generation))state.selected.add(result.asset.id);
          successes++;
        } catch(exc){failures.push(`${file.name}: ${exc.message}`);}
      }
      if(!current(generation))return;
      if(failures.length)failures.push("Select the failed videos again to retry.");
      if(successes) {
        try {
          const assets=await request("assets");
          if(!current(generation))return;
          state.assets=list(assets,"assets");
          showUploadedAssets();
          if(keyboardUpload && document.activeElement===add)content().querySelector("#pub-select-all").focus();
        } catch(exc){failures.push(`${exc.message} Reload the library to see your uploads.`);}
        if(current(generation))notice(`${successes} video${successes===1?"":"s"} added to the library.`);
      }
      if(current(generation)&&failures.length)error(new Error(failures.join(" · ")));
    } finally {
      state.uploads--;activity("upload",state.uploads>0);
      target.textContent="";
      input.value="";
      input.disabled=false;
    }
  }
  async function showRuns() {
    const generation=state.generation;
    const response=await fetch("/api/jobs");const jobs=await response.json();if(!response.ok)throw new Error(jobs.error||"Could not load runs.");if(!current(generation))return;
    const picker=content().querySelector("#pub-run-picker");
    picker.innerHTML=`<div class="pub-panel"><div class="pub-section-head"><h3>Import generated clips</h3><button type="button" id="pub-close-runs">Close</button></div>${jobs.length?`<label class="pub-field">Run<select id="pub-run-choice"><option value="">Choose a run…</option>${jobs.map(j=>`<option value="${E(j.id)}">${E(j.name)} (${j.ready||0} ready)</option>`).join("")}</select></label><div id="pub-run-clips"></div>`:'<p class="muted">No runs yet. Upload a video above or generate clips first.</p>'}</div>`;
    picker.querySelector("#pub-close-runs").onclick=()=>picker.innerHTML="";
    const choice=picker.querySelector("#pub-run-choice");if(!choice)return;
    choice.onchange=async()=>{if(!choice.value)return;await busy(choice,async()=>{const response=await fetch(`/api/jobs/${encodeURIComponent(choice.value)}`),job=await response.json();if(!response.ok)throw new Error(job.error||"Could not load clips.");if(!current(generation))return;const clips=(job.clips||[]).filter(c=>c.state==="ready"&&c.artifact);picker.querySelector("#pub-run-clips").innerHTML=clips.length?`<form id="pub-run-import"><div class="pub-clip-picker">${clips.map((c,i)=>`<label class="check"><input type="checkbox" name="clip_id" value="${E(c.id)}" checked>Clip ${c.rank||i+1} · ${E(c.reason||"Ready clip")}</label>`).join("")}</div><button class="primary" type="submit">Import selected clips</button></form>`:'<p class="muted">This run has no finished clips yet.</p>';const form=picker.querySelector("#pub-run-import");if(form)form.onsubmit=event=>{event.preventDefault();busy(form.querySelector("button"),async()=>{const ids=new FormData(form).getAll("clip_id");if(!ids.length)throw new Error("Choose at least one finished clip.");const result=await post("assets/import",{clip_ids:ids});await refreshAssets();for(const a of list(result,"assets"))state.selected.add(a.id);notice(`${list(result,"assets").length} clips imported.`);library();});};});};
  }
  function defaultStart(){const d=new Date();d.setDate(d.getDate()+1);return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;}
  function scheduleFields(values={}) {
    const timezone=values.timezone||state.draft.timezone||Intl.DateTimeFormat().resolvedOptions().timeZone||"Asia/Kolkata";
    return `<div class="pub-fields three">${field("start_date","First posting date","date",values.start_date||defaultStart(),"required")}${field("start_time","Posting time","time",values.start_time||"","required")}${field("timezone","Time zone","text",timezone,'required placeholder="Asia/Kolkata"')}</div>
      <div class="pub-fields">${select("recurrence","One video per slot",[["daily","Every day"],["weekdays","Monday–Friday"],["weekends","Saturday–Sunday"],["weekly","Every week on the first date’s weekday"],["cron","Custom cron expression"]],values.recurrence||"daily")}${field("cron","Five-field cron","text",values.cron||"",'placeholder="0 18 * * *"')}</div><p class="field-hint">Choose the times for this batch. Cron uses minute, hour, day, month, weekday. If this Mac is offline or a delivery is not ready, its slot is held for rescheduling.</p>`;
  }
  function scheduleValue(form) {
    const f=new FormData(form), date=f.get("start_date"),time=f.get("start_time");
    if(!date||!time)throw new Error("Choose the first posting date and time.");
    const [hour,minute]=String(time).split(":").map(Number), mode=f.get("recurrence");
    const weekday=new Date(`${date}T12:00:00`).getDay();
    const cron=mode==="cron"?String(f.get("cron")||"").trim():`${minute} ${hour} * * ${mode==="weekdays"?"1-5":mode==="weekends"?"0,6":mode==="weekly"?weekday:"*"}`;
    if(!cron)throw new Error("Enter a five-field cron expression.");
    return {timezone:String(f.get("timezone")||"").trim(),cron,start_at:`${date}T${time}:00`};
  }
  function bindSchedule(form,count,onPreview) {
    const recurrence=form.elements.recurrence,cron=form.elements.cron;
    const change=()=>{cron.disabled=recurrence.value!=="cron";cron.closest("label").classList.toggle("pub-dim",cron.disabled);};change();recurrence.onchange=change;
    form.querySelector("[data-preview-schedule]").onclick=event=>busy(event.currentTarget,async()=>{const value=scheduleValue(form),result=await post("schedule/preview",{...value,count:typeof count==="function"?count():count});const times=result.times||[];form.querySelector("[data-schedule-preview]").innerHTML=times.length?`<div class="pub-time-list"><p><strong>${times.length} posting slots</strong> · ${E(value.timezone)}</p><ol>${times.map((t,i)=>`<li><span>${i+1}</span>${E(dateLabel(t,value.timezone))}</li>`).join("")}</ol></div>`:'<p class="muted">No posting slots found for this schedule.</p>';onPreview?.(value,times);});
  }
  function templates(){try{return JSON.parse(localStorage.getItem("clipfarm-publishing-templates")||"[]");}catch{return [];}}
  function composePreview(form) {
    const assets=selectedAssets(),asset=assets.find(a=>a.id===state.previewAsset)||assets[0];if(!asset)return;
    state.previewAsset=asset.id;
    const target=form.querySelector("#pub-composer-preview"),values=Object.fromEntries(new FormData(form)),index=assets.findIndex(a=>a.id===asset.id)+1;
    if(target.dataset.asset!==asset.id){
      target.querySelector("video")?.pause();target.dataset.asset=asset.id;
      target.innerHTML=`<p class="pub-preview-title">${E(assetLabel(asset))}</p><div class="pub-composer-video"><video controls playsinline preload="metadata" src="/api/publishing/assets/${encodeURIComponent(asset.id)}/play" aria-label="Selected video preview"></video></div><div class="pub-preview-meta"><span>Video ${index} of ${assets.length}</span><span>${duration(asset)}</span></div><p class="field-hint">Press play to review your selected video.</p>`;
    } else target.querySelector(".pub-preview-meta span").textContent=`Video ${index} of ${assets.length}`;
    const platform=state.previewPlatform,caption=values[platform==="youtube"?"yt_caption":"ig_caption"]||values.caption||"";
    const tags=String(values[platform==="youtube"?"yt_hashtags":"ig_hashtags"]||values.hashtags||"").split(/[,\s]+/).filter(Boolean).map(t=>"#"+t.replace(/^#+/,"")).join(" ");
    const expand=text=>String(text||"").replace(/\{(filename|title|index)\}/g,(_,key)=>({filename:assetLabel(asset),title:assetLabel(asset).replace(/\.[^.]+$/,""),index})[key]);
    const text=expand(caption);
    const postText=[text,tags,asset.attribution].filter(Boolean).join("\n\n");
    const preview=form.querySelector("#pub-live-post");
    const copy=[E(text),tags?`<span class="pub-tags">${E(tags)}</span>`:"",E(asset.attribution)].filter(Boolean);
    preview.innerHTML=`${platform==="youtube"?`<strong>${E(expand(values.title)||"Your video title")}</strong>`:""}<p>${copy.join("\n\n")||"Your post caption will appear here."}</p><small>${platformName(platform)} · ${postText.length} characters</small>`;
    form.querySelectorAll("[data-preview-platform]").forEach(button=>button.setAttribute("aria-pressed",button.dataset.previewPlatform===platform));
    form.querySelectorAll("[data-preview-asset]").forEach(button=>button.setAttribute("aria-pressed",button.dataset.previewAsset===asset.id));
  }
  function compose() {
    const assets=selectedAssets(),d=state.draft,accounts=state.accounts;
    activity("review",false);activity("compose",true);showWorkflow(1);
    content().innerHTML=`<div class="pub-section-head"><div><h2>Compose your posts</h2><p class="muted">Preview your video and the text viewers will read below it.</p></div><a class="button" href="#/publishing/library">Choose videos</a></div>
      ${assets.length?`<form id="pub-compose"><div class="pub-compose-layout"><div class="pub-form-stack"><section class="pub-panel"><p class="pub-step">${studioIcon("layers")} Batch details</p>${field("name","Batch name","text",d.name||"","required maxlength=160 placeholder=\"Give this batch a name\"")}<div class="pub-account-choices"><h3>Publish to</h3>${accounts.length?accounts.map(a=>`<label class="pub-account-choice"><input type="checkbox" name="account_id" value="${E(a.id)}"${(d.account_ids||[]).includes(a.id)?" checked":""}${connected(a)?"":" disabled"}><span><strong>${E(accountLabel(a))}</strong><small>${platformName(a.platform)}</small></span>${badge(a.state||a.status)}</label>`).join(""):"<p class=\"muted\">Connect an account before creating a publishing batch.</p>"}<a href="#/publishing/accounts">Manage accounts →</a></div></section>
      <section class="pub-panel"><p class="pub-step">${studioIcon("compose")} Post content</p><div class="pub-template-row">${select("template","Saved template",[["","Choose a template…"],...templates().map((t,i)=>[String(i),t.name])])}<button type="button" id="pub-save-template">Save this as a template</button></div>
      ${field("title","YouTube title","text",d.title||"","maxlength=100 placeholder=\"A strong title for {filename}\"")}${area("caption","Post caption / YouTube description",d.caption||"",'maxlength="5000" placeholder="Tell viewers why this moment matters…"')}${field("hashtags","Hashtags","text",d.hashtags||"",'placeholder="#animation #shorts"')}<p class="field-hint">Use {filename}, {index} or {title} to personalize each post. Platform limits are checked before review.</p>
      <details class="pub-details"><summary>Instagram caption override</summary>${area("ig_caption","Instagram caption",d.ig_caption||"",'maxlength="2200" placeholder="Leave blank to use the shared caption"')}${field("ig_hashtags","Instagram hashtags","text",d.ig_hashtags||"")}</details>
      <details class="pub-details"><summary>YouTube description and audience</summary>${area("yt_caption","YouTube description",d.yt_caption||"",'maxlength="5000" placeholder="Leave blank to use the shared caption"')}${field("yt_hashtags","YouTube hashtags","text",d.yt_hashtags||"")}<div class="pub-fields">${select("made_for_kids","YouTube audience",[["","Choose an audience…"],["true","Yes, made for kids"],["false","No, not made for kids"]],d.made_for_kids||"")}${select("privacy","YouTube visibility at the scheduled time",[["","Choose visibility…"],["public","Public"],["unlisted","Unlisted"],["private","Private"]],d.privacy||"")}</div><p class="field-hint">Choose the audience based on the video’s intended viewers. Animation alone does not determine this setting.</p></details></section>
      <section class="pub-panel"><p class="pub-step">${studioIcon("queue")} Schedule</p>${scheduleFields(d)}<div class="pub-actions"><button type="button" data-preview-schedule>Preview all posting times</button></div><div data-schedule-preview></div></section>
      <div class="pub-save-bar"><p>Creates a draft. You’ll review every post before arming the queue.</p><button type="submit" class="primary">Create draft batch →</button></div></div><aside class="pub-panel pub-order"><p class="pub-step">${studioIcon("layers")} Video order · ${assets.length}</p><p class="field-hint">One video goes into each slot, in this order.</p><ol id="pub-order">${assets.map((a,i)=>`<li data-id="${E(a.id)}"><span>${i+1}</span><strong>${E(assetLabel(a))}</strong><div><button type="button" data-order="up" aria-label="Move ${E(assetLabel(a))} up"${i===0?" disabled":""}>↑</button><button type="button" data-order="down" aria-label="Move ${E(assetLabel(a))} down"${i===assets.length-1?" disabled":""}>↓</button></div></li>`).join("")}</ol></aside></div></form>`:empty("Choose the videos for this batch","Select any videos from your library, then come back to write and schedule the posts.",'<a class="button primary" href="#/publishing/library">Open video library →</a>')}`;
    const form=content().querySelector("#pub-compose");if(!form)return;
    const order=form.querySelector(".pub-order"),items=order.querySelector("ol"),orderTitle=order.querySelector(".pub-step");
    form.querySelector(".pub-compose-layout").prepend(order);order.classList.add("pub-composer-preview-panel");
    orderTitle.remove();order.querySelector(".field-hint").remove();
    const orderDetails=document.createElement("details");orderDetails.className="pub-order-list";orderDetails.open=assets.length<=6;
    orderDetails.innerHTML=`<summary>Video order <span>${assets.length} videos</span></summary>`;orderDetails.append(items);order.append(orderDetails);
    order.insertAdjacentHTML("afterbegin",`<p class="pub-step">${studioIcon("video")} Post preview</p><div id="pub-composer-preview"></div><details class="pub-live-preview" open><summary>Caption &amp; hashtags</summary><div class="pub-preview-platforms" role="group" aria-label="Post preview platform"><button type="button" data-preview-platform="instagram" aria-pressed="true"><svg aria-hidden="true" viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r=".4"/></svg> Instagram</button><button type="button" data-preview-platform="youtube" aria-pressed="false">${studioIcon("video",17)} YouTube</button></div><div id="pub-live-post" tabindex="0" role="region" aria-label="Post text preview"></div></details>`);
    items.querySelectorAll("li").forEach(item=>{const title=item.querySelector("strong"),button=document.createElement("button");button.type="button";button.className="pub-order-preview";button.dataset.previewAsset=item.dataset.id;button.textContent=title.textContent;button.setAttribute("aria-label",`Preview ${title.textContent}`);title.replaceWith(button);button.onclick=()=>{state.previewAsset=item.dataset.id;composePreview(form);};});
    form.querySelectorAll("[data-preview-platform]").forEach(button=>button.onclick=()=>{state.previewPlatform=button.dataset.previewPlatform;composePreview(form);});
    form.querySelectorAll(".pub-form-stack>section")[2].dataset.composeSection="schedule";
    form.addEventListener("focusin",event=>showWorkflow(event.target.closest('[data-compose-section="schedule"]')?2:1));
    const keep=()=>{const f=new FormData(form);state.draft={...Object.fromEntries(f),account_ids:f.getAll("account_id")};composePreview(form);};
    form.oninput=keep;form.onchange=keep;
    composePreview(form);
    form.querySelectorAll("[data-order]").forEach(button=>button.onclick=()=>{
      const item=button.closest("li"),up=button.dataset.order==="up";
      const sibling=up?item.previousElementSibling:item.nextElementSibling;
      if(!sibling)return;
      // Only move the adjacent row. Rebuilding the whole form drops focus, preview and edits.
      if(up)item.after(sibling);else item.before(sibling);
      state.selected=new Set([...items.children].map(row=>row.dataset.id));
      for(const row of [item,sibling]) {
        row.querySelector("span").textContent=[...items.children].indexOf(row)+1;
        row.querySelector('[data-order="up"]').disabled=!row.previousElementSibling;
        row.querySelector('[data-order="down"]').disabled=!row.nextElementSibling;
      }
      keep();
      (button.disabled?item.querySelector(".pub-order-preview"):button).focus();
    });
    // Selection order is explicit; library sorting never silently changes it.
    bindSchedule(form,()=>state.selected.size,(value,times)=>{state.preview=times;state.previewKey=JSON.stringify(value);});
    form.elements.template.onchange=()=>{const t=templates()[Number(form.elements.template.value)];if(form.elements.template.value===""||!t)return;for(const [key,value]of Object.entries(t.values)){if(form.elements[key])form.elements[key].value=value;}keep();};
    form.querySelector("#pub-save-template").onclick=()=>{keep();const name=window.prompt("Name this caption template");if(!name?.trim())return;const keys=["title","caption","hashtags","ig_caption","ig_hashtags","yt_caption","yt_hashtags","made_for_kids","privacy"],values=Object.fromEntries(keys.map(k=>[k,state.draft[k]||""]));try{const all=templates().filter(t=>t.name!==name.trim());all.push({name:name.trim().slice(0,80),values});localStorage.setItem("clipfarm-publishing-templates",JSON.stringify(all));notice(`Saved template “${name.trim()}”.`);compose();}catch{error(new Error("Could not save the template in this browser."));}};
    form.onsubmit=event=>{event.preventDefault();busy(form.querySelector('[type="submit"]'),async()=>{keep();const value=scheduleValue(form),d=state.draft;if(!d.account_ids.length)throw new Error("Choose at least one connected account.");const yt=d.account_ids.some(id=>state.accounts.find(a=>a.id===id)?.platform==="youtube");if(yt&&(!d.made_for_kids||!d.privacy))throw new Error("Choose the YouTube audience and visibility under YouTube description and audience.");const platforms={instagram:{caption:d.ig_caption||d.caption,hashtags:d.ig_hashtags||d.hashtags},youtube:{title:d.title,caption:d.yt_caption||d.caption,hashtags:d.yt_hashtags||d.hashtags,made_for_kids:d.made_for_kids==="true",privacy:d.privacy}};const result=await post("batches",{name:d.name,asset_ids:[...state.selected],account_ids:d.account_ids,...value,title:d.title,caption:d.caption,hashtags:d.hashtags,platforms});notice("Draft created. Review its videos, captions and times, then arm it when you’re ready.");location.hash=`#/publishing/queue/${result.batch.id}`;});};
  }
  async function queue(generation=state.generation) {
    activity("review",false);activity("compose",false);
    state.batches=list(await request("batches"),"batches");if(!current(generation))return;
    state.batches.sort((a,b)=>(Number(b.attention_count||0)>0)-(Number(a.attention_count||0)>0)||(a.next_due_at?Date.parse(a.next_due_at):Infinity)-(b.next_due_at?Date.parse(b.next_due_at):Infinity));
    const attention=state.batches.reduce((n,b)=>n+Number(b.attention_count||0),0);
    content().innerHTML=`<div class="pub-section-head"><div><h2>Publishing <em>queue</em></h2><p class="muted">${attention?`${attention} posts need attention. `:""}Review drafts, follow the next delivery and resolve held slots.</p></div><a class="button primary" href="#/publishing/compose">New batch →</a></div><div class="pub-queue-views" role="group" aria-label="Queue view"><button type="button" data-queue-view="list" aria-pressed="${state.queueView==="list"}">${studioIcon("layers",16)} List view</button><button type="button" data-queue-view="calendar" aria-pressed="${state.queueView==="calendar"}">${studioIcon("queue",16)} Posting days</button></div><div id="pub-queue-view"></div>`;
    content().querySelectorAll('[data-queue-view]').forEach(button=>button.onclick=()=>{state.queueView=button.dataset.queueView;renderQueue(generation).catch(error);});
    await renderQueue(generation);if(current(generation))state.timer=setTimeout(()=>queue(generation).catch(error),15000);
  }
  async function renderQueue(generation) {
    const target=content().querySelector('#pub-queue-view');if(!target)return;
    content().querySelectorAll('[data-queue-view]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.queueView===state.queueView));
    if(!state.batches.length){target.innerHTML=empty("Your queue is empty","Create a batch from your library. Nothing publishes until you review and arm it.",'<a class="button" href="#/publishing/library">Choose videos →</a>');return;}
    if(state.queueView==='list'){
      target.innerHTML=`<div class="pub-batches">${state.batches.map(b=>`<a class="pub-batch-row" href="#/publishing/queue/${E(b.id)}"><div><strong>${E(b.name||"Untitled batch")}</strong><span class="meta">${b.next_due_at?`Next: ${E(dateLabel(b.next_due_at,b.timezone))} · `:""}${E(b.timezone||"")}${b.attention_count?` · ${b.attention_count} need attention`:""}</span></div>${badge(b.state)}<span class="pub-batch-count">${Number(b.count||0)} posts</span><span aria-hidden="true">→</span></a>`).join("")}</div>`;return;
    }
    target.innerHTML='<p class="meta" role="status">Loading posting days…</p>';
    const batches=await Promise.all(state.batches.slice(0,10).map(b=>request(`batches/${b.id}`)));if(!current(generation)||state.queueView!=='calendar')return;
    const rows=batches.flatMap(detail=>detail.posts.map(p=>({...p,batch:detail.batch}))).filter(p=>p.state!=='cancelled').sort((a,b)=>Date.parse(a.due_at)-Date.parse(b.due_at));
    if(!rows.length){target.innerHTML=empty("No posting days yet","This queue has no active posts. Choose List view to inspect closed batches.");return;}
    const groups=new Map();for(const p of rows.slice(0,state.queueLimit)){
      const day=new Intl.DateTimeFormat(undefined,{dateStyle:'full',timeZone:p.batch.timezone}).format(new Date(p.due_at));
      const key=day+' · '+p.batch.timezone;if(!groups.has(key))groups.set(key,[]);groups.get(key).push(p);
    }
    target.innerHTML=[...groups].map(([day,posts])=>`<section class="pub-calendar-day"><h3>${studioIcon("queue",17)}${E(day)}</h3><ol>${posts.map(p=>`<li><a href="#/publishing/queue/${E(p.batch.id)}"><time datetime="${E(p.due_at)}">${E(new Intl.DateTimeFormat(undefined,{timeStyle:'short',timeZone:p.batch.timezone}).format(new Date(p.due_at)))}</time><span><strong>${E(p.content?.title||p.asset?.name||'Video post')}</strong><small>${E(p.batch.name)}</small></span>${badge(p.state)}</a></li>`).join('')}</ol></section>`).join('')+(rows.length>state.queueLimit?'<button type="button" id="pub-more-days">Show more posts</button>':'')+(state.batches.length>10?'<p class="field-hint">Posting days shows the first ten batches. Use List view for all batches.</p>':'');
    target.querySelector('#pub-more-days')?.addEventListener('click',()=>{state.queueLimit+=120;renderQueue(generation).catch(error);});
  }
  async function batchDetail(id,generation=state.generation) {
    const data=await request(`batches/${encodeURIComponent(id)}`);if(!current(generation))return;
    state.batch=data;const b=data.batch,posts=data.posts||[],destinationIds=new Set(posts.flatMap(p=>(p.deliveries||[]).map(d=>d.account_id))),accounts=(data.accounts||state.accounts).filter(a=>destinationIds.has(a.id));
    const reviewed=b.state==="reviewed",armed=["armed","active","running"].includes(b.state),paused=b.state==="paused",finished=["cancelled","completed","complete"].includes(b.state);
    activity("compose",false);activity("review",!finished);
    if(finished)state.root.querySelector("#pub-workflow").innerHTML="";
    else showWorkflow(reviewed||armed||paused?4:3);
    content().innerHTML=`<a class="pub-back" href="#/publishing/queue">← All batches</a><div class="pub-section-head"><div><p class="pub-eyebrow">${E(b.timezone)} · ${E(b.cron||"Scheduled batch")}</p><h2>${E(b.name||"Untitled batch")}</h2></div>${badge(b.state)}</div><div class="pub-actions pub-detail-tools"><button type="button" id="pub-detail-refresh">Refresh status</button><button type="button" id="pub-preflight">Check readiness</button></div><div id="pub-preflight-results" role="status"></div><div class="pub-batch-summary"><span>${posts.length} videos</span><span>${accounts.map(a=>E(accountLabel(a))).join(" · ")}</span><span>Missed slots require rescheduling</span></div>
      <section class="pub-review-panel"><div><strong tabindex="-1" id="pub-review-status">${armed?"This batch is armed":paused?"This batch is paused":reviewed?"Review saved. Ready to arm.":finished?"This batch is closed":"Review this draft"}</strong><p>${armed?"The local publisher prepares and delivers posts at their scheduled times.":paused?"Resume to allow future slots. Missed slots stay held.":reviewed?"Arming authorizes the local publisher to deliver this batch at the listed times.":finished?"Delivery history is retained below.":"Play the videos and check the post text, platform settings and each posting time."}</p></div><div class="pub-actions">${!finished?`${!armed&&!paused&&!reviewed?'<label class="check"><input id="pub-reviewed" type="checkbox">I reviewed the videos, post text and times.</label><button type="button" class="primary" data-batch-action="review" disabled>Mark reviewed</button>':""}${reviewed?'<button type="button" class="primary" data-batch-action="arm">Arm this batch</button>':""}${armed?'<button type="button" data-batch-action="pause">Pause batch</button>':""}${paused?'<button type="button" class="primary" data-batch-action="resume">Resume future slots</button>':""}<button type="button" data-batch-action="cancel">Cancel remaining posts</button>`:""}</div></section>
      ${!finished?`<details class="pub-details pub-panel"><summary>Reschedule this batch</summary><p class="field-hint">New times return the batch to draft so you can review them.</p><form id="pub-reschedule">${scheduleFields({timezone:b.timezone,recurrence:"cron",cron:b.cron})}<div class="pub-actions"><button type="button" data-preview-schedule>Preview new times</button><button type="submit">Save new schedule</button></div><div data-schedule-preview></div></form></details>`:""}
      <div class="pub-posts">${posts.map((p,i)=>postCard(p,i,posts.length,b)).join("")}</div>`;
    content().querySelector("#pub-detail-refresh").onclick=event=>busy(event.currentTarget,()=>batchDetail(id,generation));
    content().querySelector("#pub-preflight").onclick=event=>busy(event.currentTarget,async()=>{const result=await request(`batches/${id}/preflight`);content().querySelector("#pub-preflight-results").innerHTML=result.errors?.length?`<div class="pub-preflight"><strong>Resolve these before arming:</strong><ul>${result.errors.map(text=>`<li>${E(text)}</li>`).join("")}</ul></div>`:'<p class="pub-notice">Media, post text, accounts and times passed the publishing checks.</p>';});
    bindReconcile(()=>batchDetail(id,generation));
    const checkbox=content().querySelector("#pub-reviewed");if(checkbox)checkbox.onchange=()=>content().querySelector('[data-batch-action="review"]').disabled=!checkbox.checked;
    content().querySelectorAll("[data-batch-action]").forEach(button=>button.onclick=event=>{
      const keyboard=event.detail===0;
      return busy(button,async()=>{
        const action=button.dataset.batchAction;
        if(action==="cancel"&&!window.confirm("Cancel all remaining posts in this batch? Published posts stay published."))return;
        await post(`batches/${id}/${action}`);
        if(!current(generation))return;
        notice(action==="arm"?"Batch armed. Keep the Mac awake and the publisher running for scheduled deliveries.":`Batch ${action==="review"?"reviewed":action==="cancel"?"cancelled":action==="resume"?"resumed":"paused"}.`);
        await batchDetail(id,generation);
        // Repeated Enter should never arm a freshly reviewed batch.
        if(keyboard&&current(generation)&&document.activeElement===document.body)content().querySelector("#pub-review-status")?.focus();
      });
    });
    const schedule=content().querySelector("#pub-reschedule");if(schedule){bindSchedule(schedule,posts.length);schedule.onsubmit=event=>{event.preventDefault();busy(schedule.querySelector('[type="submit"]'),async()=>{await post(`batches/${id}/reschedule`,scheduleValue(schedule));notice("New schedule saved. Review and arm this batch again.");await batchDetail(id,generation);});};}
    content().querySelectorAll("[data-post-order]").forEach(button=>button.onclick=()=>busy(button,async()=>{const ids=posts.filter(p=>!["published","cancelled"].includes(p.state)).map(p=>p.id),index=ids.indexOf(button.dataset.postId),other=index+(button.dataset.postOrder==="up"?-1:1);[ids[index],ids[other]]=[ids[other],ids[index]];await post(`batches/${id}/reorder`,{post_ids:ids});notice("Video order updated. Review the batch again.");await batchDetail(id,generation);}));
    content().querySelectorAll("[data-edit-post]").forEach(button=>button.onclick=()=>editPost(posts.find(p=>p.id===button.dataset.editPost),b));
    content().querySelectorAll("[data-cancel-post]").forEach(button=>button.onclick=()=>busy(button,async()=>{await post(`posts/${button.dataset.cancelPost}/cancel`);notice("Post cancelled.");await batchDetail(id,generation);}));
  }
  function postCard(p,index,total,batch) {
    const pending=(state.batch?.posts||[]).filter(item=>!["published","cancelled"].includes(item.state)),orderIndex=pending.findIndex(item=>item.id===p.id),orderTotal=pending.length;
    const asset=p.asset||state.assets.find(a=>a.id===p.asset_id),value=p.content||{},deliveries=p.deliveries||[],mutable=!["published","cancelled"].includes(p.state)&&!["armed","active","running","cancelled","completed","complete"].includes(batch.state);
    return `<article class="pub-post"><div class="pub-post-video"><video controls preload="none" playsinline src="/api/publishing/assets/${encodeURIComponent(p.asset_id)}/play" aria-label="Preview post ${index+1}"></video></div><div class="pub-post-body"><div class="pub-post-head"><span class="pub-post-number">${String(index+1).padStart(2,"0")}</span><div><strong>${E(p.title||value.title||assetLabel(asset||{}))}</strong><p class="meta">${E(dateLabel(p.due_at,batch.timezone))} · ${E(batch.timezone)}</p></div></div><p class="pub-post-caption">${E(value.caption||p.caption||"")}</p>${value.hashtags?`<p class="pub-post-tags">${E(Array.isArray(value.hashtags)?value.hashtags.join(" "):value.hashtags)}</p>`:""}${postPreviews(value,asset,deliveries)}<div class="pub-deliveries">${deliveries.map(d=>deliveryRow(d)).join("")}</div><div class="pub-actions">${mutable?`<button type="button" data-edit-post="${E(p.id)}">Edit post</button><button type="button" data-post-order="up" data-post-id="${E(p.id)}" aria-label="Move post ${index+1} up"${orderIndex===0?" disabled":""}>↑</button><button type="button" data-post-order="down" data-post-id="${E(p.id)}" aria-label="Move post ${index+1} down"${orderIndex===orderTotal-1?" disabled":""}>↓</button>`:""}${!["published","cancelled"].includes(p.state)&&!["cancelled","completed","complete"].includes(batch.state)?`<button type="button" data-cancel-post="${E(p.id)}">Cancel post</button>`:""}</div><div data-post-editor="${E(p.id)}"></div></div></article>`;
  }
  function postPreviews(value,asset,deliveries) {
    return [...new Set(deliveries.map(d=>d.platform))].map(platform=>{
      const p=value.platforms?.[platform]||value;
      const tags=Array.isArray(p.hashtags)?p.hashtags.join(" "):p.hashtags||"";
      const text=[p.caption,tags,asset?.attribution].filter(Boolean).join("\n\n");
      return `<details class="pub-platform-preview"><summary>${platformName(platform)} · full post text (${text.length} characters)</summary>${platform==="youtube"?`<p><strong>${E(p.title||value.title)}</strong></p><p class="meta">${p.made_for_kids===true?"Made for kids":p.made_for_kids===false?"Not made for kids":"Audience not selected"} · ${E(p.privacy||"Visibility not selected")}</p>`:""}<p class="pub-post-caption">${E(text||"No caption")}</p></details>`;
    }).join("");
  }
  function deliveryRow(d) {
    const url=link(d.permalink||d.url||d.remote_url),name=d.account_name||platformName(d.platform);
    return `<div class="pub-delivery"><span>${E(name)}</span>${badge(d.state||d.status)}${url?`<a href="${url}" target="_blank" rel="noopener noreferrer">View post ↗</a>`:""}${d.state==="unknown_result"?`<button type="button" data-reconcile="${E(d.id)}">Check remote result</button>`:""}${d.error?`<p class="error">${E(d.error)}</p>`:""}${d.remote_id?`<small class="meta">ID ${E(d.remote_id)}</small>`:""}</div>`;
  }
  function localDateTime(value,timezone) {
    const parts=new Intl.DateTimeFormat("en-CA",{timeZone:timezone,year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).formatToParts(new Date(value));
    const fields=Object.fromEntries(parts.map(p=>[p.type,p.value]));return `${fields.year}-${fields.month}-${fields.day}T${fields.hour}:${fields.minute}`;
  }
  function editPost(p,batch) {
    const target=content().querySelector(`[data-post-editor="${CSS.escape(p.id)}"]`),c=p.content||{};
    if(target.children.length){target.innerHTML="";return;}
    const platforms=c.platforms||{};
    target.innerHTML=`<form class="pub-inline-editor">${field("title","YouTube title","text",c.title||p.title||"","maxlength=100")}${area("caption","Post caption / YouTube description",c.caption||p.caption||"")}${field("hashtags","Hashtags","text",Array.isArray(c.hashtags)?c.hashtags.join(" "):c.hashtags||"")}${area("ig_caption","Instagram caption override",platforms.instagram?.caption||"")}${field("ig_hashtags","Instagram hashtags","text",Array.isArray(platforms.instagram?.hashtags)?platforms.instagram.hashtags.join(" "):platforms.instagram?.hashtags||"")}${area("yt_caption","YouTube description override",platforms.youtube?.caption||"")}${field("yt_hashtags","YouTube hashtags","text",Array.isArray(platforms.youtube?.hashtags)?platforms.youtube.hashtags.join(" "):platforms.youtube?.hashtags||"")}${field("due_at",`Posting time (${E(batch.timezone)})`,"datetime-local",localDateTime(p.due_at,batch.timezone),"required")}<div class="pub-fields">${select("made_for_kids","YouTube audience",[["","Choose audience…"],["true","Made for kids"],["false","Not made for kids"]],platforms.youtube?.made_for_kids===undefined?"":String(platforms.youtube.made_for_kids))}${select("privacy","YouTube visibility",[["","Choose visibility…"],["public","Public"],["unlisted","Unlisted"],["private","Private"]],platforms.youtube?.privacy||"")}</div><p class="field-hint">Saving returns this batch to draft for another review.</p><button type="submit">Save post changes</button></form>`;
    const form=target.querySelector("form");form.onsubmit=event=>{event.preventDefault();busy(form.querySelector("button"),async()=>{const v=Object.fromEntries(new FormData(form));const updates={title:v.title,caption:v.caption,hashtags:v.hashtags,due_at:v.due_at,platforms:{...platforms,instagram:{...platforms.instagram,caption:v.ig_caption||v.caption,hashtags:v.ig_hashtags||v.hashtags},youtube:{...platforms.youtube,title:v.title,caption:v.yt_caption||v.caption,hashtags:v.yt_hashtags||v.hashtags,...(v.made_for_kids?{made_for_kids:v.made_for_kids==="true"}:{}),...(v.privacy?{privacy:v.privacy}:{})}}};await post(`posts/${p.id}/update`,updates);notice("Post updated. Review and arm the batch again.");await batchDetail(batch.id);});};
  }
  function accounts() {
    content().innerHTML=`<div class="pub-section-head"><div><h2>Channel <em>accounts</em></h2><p class="muted">Authorize your own accounts once. Uploads, tokens and the schedule stay on this Mac.</p></div><a class="button" href="/publishing-setup" target="_blank" rel="noopener noreferrer">Full setup guide ↗</a></div><div class="pub-accounts">${state.accounts.map(a=>`<article class="pub-panel pub-account-card"><div class="pub-account-top"><span class="pub-platform-icon" aria-hidden="true">${a.platform==="youtube"?"▶":"◎"}</span>${badge(a.state||a.status)}</div><h3>${E(accountLabel(a))}</h3><p>${platformName(a.platform)}</p>${a.username?`<p class="meta">${E(a.username)}</p>`:""}${a.expires_at?`<p class="field-hint">Authorization expires ${E(dateLabel(a.expires_at))}</p>`:""}${a.error?`<p class="error">${E(a.error)}</p>`:""}<div class="pub-actions"><button type="button" class="${connected(a)?"":"primary"}" data-connect-account="${E(a.id)}">${connected(a)?"Reconnect":"Connect account"}</button><button type="button" data-edit-account="${E(a.id)}">Edit setup</button>${connected(a)?`<button type="button" data-disconnect-account="${E(a.id)}">Disconnect</button>`:""}</div><p class="pub-connection-note" data-connection-for="${E(a.id)}" role="status"></p></article>`).join("")}</div>
      <section class="pub-panel pub-setup-panel"><div><p class="pub-step">${studioIcon("link")} Guided connection</p><h3 id="pub-setup-title">Add an account</h3><p class="field-hint">App credentials are sent to the local service and stored in macOS Keychain. They are never saved in this browser.</p></div><form id="pub-account-setup" autocomplete="off">${select("platform","Platform",[["youtube","YouTube Shorts"],["instagram","Instagram Reels"]],"youtube")}${field("name","Account label","text","",'placeholder="My animation channel" maxlength=120')}<div id="pub-provider-fields"></div><div class="pub-actions"><button type="submit" class="primary">Save local setup</button><button type="button" id="pub-reset-setup" hidden>Cancel edit</button></div></form></section><section class="pub-panel"><h3>Keeping the schedule running</h3><p class="muted">The publisher runs independently of video rendering. The Mac needs to be awake and online at posting time. A missed slot is held; it does not create a burst of late posts.</p><p class="field-hint">Install the local background service or use the generated cron launcher described in the publishing setup guide. The status at the top of this page reports the publisher’s heartbeat.</p></section>`;
    const scheduler=state.status.scheduler||{};
    content().insertAdjacentHTML("beforeend",`<details class="pub-panel pub-details"><summary>Publisher and cron commands for this Mac</summary><p class="field-hint">Run the daemon in a terminal, or add the cron entry once. Both use this workspace’s absolute paths. Keep only one scheduler configuration.</p><div class="pub-command"><strong>Run the publisher</strong><code>${E(scheduler.command||"Publisher command unavailable")}</code><button type="button" data-copy-command="command">Copy command</button></div><div class="pub-command"><strong>Cron entry · every minute</strong><code>${E(scheduler.cron||"Cron entry unavailable")}</code><button type="button" data-copy-command="cron">Copy cron entry</button></div></details>`);
    content().querySelectorAll("[data-copy-command]").forEach(button=>button.onclick=()=>busy(button,async()=>{const command=scheduler[button.dataset.copyCommand];if(!command)throw new Error("The publisher command is unavailable.");await navigator.clipboard.writeText(command);notice("Copied to clipboard.");}));
    const form=content().querySelector("#pub-account-setup");let editing=null;
    const fields=()=>{const yt=form.elements.platform.value==="youtube";form.querySelector("#pub-provider-fields").innerHTML=yt?`<div class="pub-guide"><ol><li>Create or choose a Google Cloud project and enable the YouTube Data API v3.</li><li>Configure its OAuth consent screen for your account, then create an OAuth client with application type <strong>Desktop app</strong>.</li><li>Copy the client ID and client secret below. Save, then choose Connect account to approve access in Google.</li></ol><a href="https://console.cloud.google.com/apis/credentials" target="_blank" rel="noopener noreferrer">Open Google Cloud credentials ↗</a></div>${field("client_id","Google desktop client ID","text","",'required autocomplete="off" spellcheck="false"')}${field("client_secret","Google client secret (if supplied)","password","",'autocomplete="new-password"')}`:`<div class="pub-guide"><ol><li>Use an Instagram Business or Creator account and a Meta app configured for Instagram Unified Login.</li><li>Deploy the Cloudflare HTTPS callback/webhook helper from the publishing setup guide. Enter its HTTPS URL and shared secret below.</li><li>Set the callback URL from that guide in Meta, copy the app and login configuration IDs, then save and connect.</li></ol><a href="https://developers.facebook.com/apps/" target="_blank" rel="noopener noreferrer">Open Meta apps ↗</a><p>The helper relays the login result. Media, account tokens and scheduling remain local.</p></div>${field("app_id","Meta app ID","text","",'required autocomplete="off" spellcheck="false"')}${field("app_secret","Meta app secret","password","",'required autocomplete="new-password"')}${field("config_id","Unified Login configuration ID","text","",'required autocomplete="off" spellcheck="false"')}${field("helper_url","Cloudflare HTTPS helper URL","url","",'required placeholder="https://your-helper.workers.dev"')}${field("helper_secret","Helper shared secret","password","",'required autocomplete="new-password"')}`;};
    fields();form.elements.platform.onchange=fields;
    form.querySelector("#pub-reset-setup").onclick=()=>{editing=null;form.reset();form.elements.platform.disabled=false;fields();form.querySelector("#pub-reset-setup").hidden=true;content().querySelector("#pub-setup-title").textContent="Add an account";};
    form.onsubmit=event=>{event.preventDefault();busy(form.querySelector('[type="submit"]'),async()=>{const f=Object.fromEntries(new FormData(form)),platform=form.elements.platform.value;delete f.platform;const result=await post(editing?`accounts/${editing}/setup`:"accounts/setup",{platform,payload:f});form.reset();notice("Account setup saved locally. Choose Connect account to authorize it.");state.accounts=list(await request("accounts"),"accounts");accounts();});};
    content().querySelectorAll("[data-edit-account]").forEach(button=>button.onclick=()=>{const a=state.accounts.find(a=>a.id===button.dataset.editAccount);editing=a.id;form.elements.platform.value=a.platform;form.elements.platform.disabled=true;fields();for(const input of form.querySelectorAll('input[type="password"]')){input.required=false;input.placeholder="Leave blank to keep the saved secret";}form.elements.name.value=a.name||"";const safe=a.config||a.configuration||{};for(const [key,value]of Object.entries(safe)){if(form.elements[key]&&form.elements[key].type!=="password")form.elements[key].value=value;}form.querySelector("#pub-reset-setup").hidden=false;content().querySelector("#pub-setup-title").textContent=`Edit ${accountLabel(a)}`;form.scrollIntoView({block:"center",behavior:"smooth"});});
    content().querySelectorAll("[data-connect-account]").forEach(button=>button.onclick=()=>connectAccount(button.dataset.connectAccount,button));
    content().querySelectorAll("[data-disconnect-account]").forEach(button=>button.onclick=()=>busy(button,async()=>{if(!window.confirm("Disconnect this account? Pending deliveries will need a connected account before they can publish."))return;await post(`accounts/${button.dataset.disconnectAccount}/disconnect`);state.accounts=list(await request("accounts"),"accounts");notice("Account disconnected.");accounts();}));
  }
  async function connectAccount(id,button) {
    const popup=window.open("about:blank","clipfarm-account-authorization","width=680,height=800");if(popup)popup.opener=null;
    await busy(button,async()=>{let result;try{result=await post(`accounts/${id}/connect`);}catch(exc){popup?.close();throw exc;}const url=link(result.authorization_url);if(!url){popup?.close();throw new Error("The provider did not return a valid authorization link.");}if(popup)popup.location.href=result.authorization_url;
      const target=content().querySelector(`[data-connection-for="${CSS.escape(id)}"]`);target.innerHTML=`Finish connecting in the provider window. <a href="${url}" target="_blank" rel="noopener noreferrer">Open sign-in ↗</a>`;const generation=state.generation;
      const poll=async()=>{try{const result2=await request(`accounts/${id}/connection?connection_id=${encodeURIComponent(result.connection_id)}`);if(!current(generation))return;const value=result2.state||result2.status;if(value==="connected"){state.accounts=list(await request("accounts"),"accounts");notice("Account connected successfully.");accounts();}else if(["failed","expired","cancelled"].includes(value)){target.textContent=result2.error||"Authorization did not finish. Connect the account again.";}else state.connectionTimer=setTimeout(poll,2500);}catch(exc){if(current(generation))target.textContent=exc.message;}};state.connectionTimer=setTimeout(poll,2000);
    });
  }
  async function history(generation=state.generation) {
    const response=await request("history");if(!current(generation))return;const deliveries=list(response,"deliveries");
    content().innerHTML=`<div class="pub-section-head"><div><h2>Delivery <em>history</em></h2><p class="muted">Published links, held slots and attempts, independently for each platform.</p></div><button type="button" id="pub-history-refresh">Refresh history</button></div><div class="pub-history-tools">${select("history_filter","Show status",[["","All deliveries"],["published","Published"],["needs_reschedule","Needs rescheduling"],["unknown_result","Needs remote check"],["failed","Failed"],["queued","Queued"],["prepared","Prepared"]])}</div><div id="pub-history-list">${deliveries.length?deliveries.map(d=>`<article class="pub-history-item" data-state="${E(d.state||d.status)}"><div><h3>${E(d.title||d.asset_name||d.batch_name||"Video delivery")}</h3><p class="meta">${E(dateLabel(d.published_at||d.due_at||d.created))}${d.batch_id?` · <a href="#/publishing/queue/${E(d.batch_id)}">Open batch</a>`:""}</p></div>${deliveryRow(d)}${d.attempts?.length?`<details><summary>${d.attempts.length} attempt${d.attempts.length===1?"":"s"}</summary><ol class="pub-attempts">${d.attempts.map(a=>`<li><span class="meta">${E(dateLabel(a.created||a.started_at||a.started))}</span> ${E(words(a.state||a.status||a.stage))}${a.error?`<p class="error">${E(a.error)}</p>`:""}</li>`).join("")}</ol></details>`:""}</article>`).join(""):empty("No deliveries yet","Your publishing history will appear here after a batch is armed.")}</div>`;
    bindReconcile(()=>history(generation));
    content().querySelector("#pub-history-refresh").onclick=event=>busy(event.currentTarget,()=>history(generation));content().querySelector('[name="history_filter"]').onchange=event=>content().querySelectorAll(".pub-history-item").forEach(row=>row.hidden=!!event.target.value&&row.dataset.state!==event.target.value);
  }
  function bindReconcile(refresh) {
    content().querySelectorAll("[data-reconcile]").forEach(button=>button.onclick=()=>busy(button,async()=>{await post(`deliveries/${button.dataset.reconcile}/reconcile`);notice("Remote result checked. Review the updated delivery status.");await refresh();}));
  }
  return {mount,dispose};
})();
