"use strict";
const MusicAssistant = (() => {
  const state = {offset:0, gain:24, original:100};
  const presets = [
    ["Voice first",24,100], ["Balanced",55,80], ["Music only",100,0]
  ];
  let busy = false;

  function syncPreset() {
    presets.forEach(([,gain,original],index)=>{
      el("preset-"+index).setAttribute("aria-pressed", gain===Number(state.gain) && original===Number(state.original));
    });
  }

  // Keep the time ruler for long files, videos, and unsupported browser codecs.
  // Audio playback and export never wait for waveform decoding.
  function waveform(samples) {
    const bars=95, peak=[];
    for (let i=0;i<bars;i++) {
      if (!samples) {
        peak.push(i%5===0 ? 18 : 7);
        continue;
      }
      let max=0;
      const end=Math.floor((i+1)*samples.length/bars);
      for(let j=Math.floor(i*samples.length/bars); j<end; j++)max=Math.max(max,Math.abs(samples[j]));
      peak.push(max);
    }
    const scale=samples?40/Math.max(.01,...peak):1;
    return peak.map((v,i)=>{
      const h=Math.max(2,Math.round(v*scale));
      return `M${i*5+2} ${24-h/2}v${h}`;
    }).join("");
  }
  async function drawTrack(track,item) {
    const valid=()=>item===state.track && track===el("track");
    if (!item || !valid()) return;
    const path=el("peaks");
    path.setAttribute("d",item.peaks || waveform());
    if (item.peaks || item.file.size>12*1024**2 || !item.file.type.startsWith("audio/") ||
        !Number.isFinite(track.duration) || track.duration>360 || !window.OfflineAudioContext) return;
    try {
      const context=new OfflineAudioContext(1,1,8000);
      const data=await context.decodeAudioData(await item.file.arrayBuffer());
      if (!valid()) return;
      item.peaks=waveform(data.getChannelData(0));
      path.setAttribute("d",item.peaks);
    } catch { /* The time ruler is usable even if Web Audio cannot decode the file. */ }
  }
  function keep(key, file) {
    if (state[key]) URL.revokeObjectURL(state[key].url);
    state[key] = file ? {file, url:URL.createObjectURL(file)} : null;
    if (key === "track") state.offset = 0;
    if (key !== "result") keep("result", null);
  }
  async function process(action, body, headers, key, name) {
    if (busy) return;
    busy = true;
    state.action=action;
    state.error = "";
    state.status = action === "mix" ? "Mixing and checking the MP4…" : "Downloading and checking media…";
    setMotionActivity("music-transfer", true);
    update();
    try {
      const response = await fetch("/api/assistant/"+action, {method:"POST",headers,body});
      if (!response.ok) throw new Error((await response.json()).error);
      const blob = await response.blob();
      keep(key, new File([blob], name, {type:blob.type}));
      state.status = name+" is ready to preview and save.";
    } catch (e) {
      state.error = e.message || "Transfer failed. Try again.";
      state.status = "";
    } finally {
      busy = false;
      setMotionActivity("music-transfer", false);
      update();
    }
  }
  const el = id => document.getElementById("ma-"+id);
  function syncLevel(key) {
    const slider = el(key+"-range");
    slider.value = el(key).value || slider.min;
    slider.style.setProperty("--level", (slider.value-slider.min)/(slider.max-slider.min)*100+"%");
    slider.setAttribute("aria-valuetext",slider.value+"%");
  }
  function update() {
    if (!el("panel")) return;
    el("panel").disabled = busy;
    // Keep feedback next to the action, including in the single-column layout.
    const target = state.action==="import" ? el("import") : el("export");
    if (target.nextElementSibling!==el("status")) target.after(el("status"),el("error"));
    el("status").textContent = state.status || "";
    el("error").textContent = state.error || "";
    el("panel").setAttribute("aria-busy",String(busy));
    for (const key of ["track","video","result"]) {
      const item = state[key], player = el(key);
      player.parentElement.hidden = !item;
      if (key !== "result") {
        el(key+"-name").textContent=item?.file.name || (key==="track" ? "Audio or video with sound" : "Video to edit");
        el(key+"-remove").hidden=!item;
      }
      if (!item) {
        if (player.hasAttribute("src")) {
          player.pause();
          player.removeAttribute("src");
          player.load();
        }
        continue;
      }
      if (player.src !== item.url) player.src = item.url;
      const save = el(key+"-save");
      save.href = item.url;
      save.download = item.file.name;
      save.textContent = key==="result" ? "Save "+item.file.name : "Save "+(key==="track"?"soundtrack":"video");
    }
    for (const k of ["offset","gain","original"]) el(k).value = state[k];
    for (const key of ["gain","original"]) syncLevel(key);
    syncPreset();
    el("now").textContent=state.track?.file.name || "No soundtrack loaded";
    el("deck").classList.toggle("has-track",!!state.track);
    el("play").hidden=!state.track;
    if (!state.track) {
      el("seek").hidden=true;
      el("peaks").setAttribute("d",el("peaks").dataset.idle);
      el("position").hidden=true;
      el("wave").style.setProperty("--played","0%");
    }
    el("cue").hidden=!state.track;
    el("mix").disabled = !(state.video && state.track);
    el("send").hidden = !state.track;
  }
  function source(key,id,label,accept) {
    return `<div class="ma-source ma-source-${key}"><label class="ma-file"><i>${studioIcon(key==="track"?"music":"video",21)}</i>
      <span><strong>${label}</strong><small id="ma-${key}-name"></small></span>${studioIcon("plus")}
      <input type="file" id="ma-${id}-file" accept="${accept}"></label>
      <button type="button" aria-label="Remove ${label}" id="ma-${key}-remove" hidden>${studioIcon("close")}</button></div>`;
  }
  function level(key,title,icon,min) {
    return `<div class="ma-level"><label for="ma-${key}">${studioIcon(icon)}${title}</label>
      <input type="range" id="ma-${key}-range" min="${min}" max="100" aria-label="${title} slider">
      <span class="ma-unit"><input id="ma-${key}" type="number" min="${min}" max="100" required><span>%</span></span></div>`;
  }
  function mount() {
    const player = (id, tag) => '<div class="ma-player" hidden><'+tag+' controls preload="metadata" id="ma-'+id+'" aria-label="'+id+' preview"></'+tag+'><a id="ma-'+id+'-save"></a></div>';
    const bars = Array.from({length:95},(_,i)=>{
      const h=4+Math.round((.5+.5*Math.sin(i*.25))*(15+13*Math.cos(i*.45))+10*Math.sin(i*7)**2);
      return `M${i*5+2} ${24-h/2}v${h}`;
    }).join("");
    main.innerHTML = `<div class="studio-title studio-hero">${studioRibbon("music")}<div><p class="studio-eyebrow">Soundtrack studio</p><h1>Music <em>Assistant</em></h1>
      <p class="lede">Mix a soundtrack into a new MP4 and keep the original intact.</p></div></div>
      <fieldset id="ma-panel" aria-label="Music Assistant">
      <div class="ma-grid"><section><h2><span class="section-index">01</span> Source media</h2>
      <form id="ma-import">
      <label for="ma-url">YouTube or YouTube Music link</label>
      <div class="studio-input">${studioIcon("link")}<input type="text" inputmode="url" id="ma-url" placeholder="Paste a video or song link…" required></div>
      <div class="ma-format"><label class="sr-only" for="ma-mode">Download format</label>
      <select id="ma-mode"><option value="audio">Soundtrack · M4A</option><option value="video">Video with sound · MP4</option></select>
      <button class="button primary" type="submit">${studioIcon("download")} Import link</button></div>
      <label class="check"><input type="checkbox" id="ma-rights" required> I have permission to download and use this media.</label></form>
      <h3>Or add local files</h3>
      ${source("track","audio","Soundtrack","audio/*,video/*")}
      ${player("track","audio")}<button type="button" id="ma-send">Use soundtrack in Generator ${studioIcon("arrow")}</button>
      ${source("video","video","Video","video/*")}${player("video","video")}
      </section>
      <section><h2><span class="section-index">02</span> Mix &amp; export</h2>
      <div id="ma-deck"><div class="ma-vinyl" aria-hidden="true"></div>
      <button id="ma-play" type="button" aria-label="Play soundtrack" hidden><svg width="20" height="20" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path d="M5 3L17 10 5 17Z"/></svg></button>
      <div class="ma-display">
      <p>${studioIcon("wave",16)} Soundtrack</p><strong id="ma-now"></strong>
      <div id="ma-wave">
        <svg viewBox="0 0 475 48" preserveAspectRatio="none" aria-hidden="true" class="ma-bars" stroke-width="2.8" stroke-linecap="round">
          <path id="ma-peaks" d="${bars}" data-idle="${bars}" stroke="currentColor"/>
          <use href="#ma-peaks" class="ma-progress"/>
        </svg>
        <input type="range" min="0" max="1" step="0.01" id="ma-seek" aria-label="Seek soundtrack" hidden>
      </div>
      <div id="ma-position" hidden><span id="ma-time"></span><span id="ma-length"></span></div>
      </div></div>
      <form id="ma-export">
      <div class="ma-presets" role="group" aria-label="Mix presets">${presets.map(([name],index)=>`<button id="ma-preset-${index}" type="button">${name}</button>`).join("")}</div>
      <div class="ma-level"><label for="ma-offset">${studioIcon("history")} Music start</label><span class="ma-unit"><input type="number" min="0" step="0.01" id="ma-offset" required><span>sec</span></span></div>
      <button type="button" id="ma-cue" hidden>Use playhead as start</button>
      ${level("gain","Music volume","music",1)}${level("original","Original audio","sound",0)}
      <p>Music loops to fit and softens under the original audio. Set the original to 0% to replace it.</p>
      <button class="button primary" id="ma-mix">${studioIcon("mix")} Create mixed MP4</button></form>
      <p role="status" class="ma-feedback" id="ma-status"></p><p role="alert" class="ma-feedback" id="ma-error"></p>${player("result","video")}
      <p class="ma-note">Save your files before refreshing or closing this tab.</p></section></div></fieldset>`;
    const track=el("track"), seek=el("seek");
    const clock=s=>Math.floor(s/60)+":"+String(Math.floor(s%60)).padStart(2,"0");
    track.ondurationchange=track.onemptied=()=>{
      el("cue").disabled=seek.hidden=el("position").hidden=!Number.isFinite(track.duration);
      if (el("position").hidden) return;
      seek.max=track.duration;
      el("length").textContent=clock(track.duration);
      track.ontimeupdate();
    };
    track.onloadedmetadata=()=>drawTrack(track,state.track);
    const play=el("play"), wave=el("wave");
    play.onclick=async()=>{
      if (!track.paused) return track.pause();
      try { await track.play(); }
      catch { if (track===el("track") && state.track) {
        state.action="mix";
        state.error="This browser could not play the soundtrack.";
        state.status="";
        update();
      } }
    };
    track.onplay=track.onpause=track.onended=()=>{
      const paused=track.paused||track.ended;
      play.setAttribute("aria-label",paused?"Play soundtrack":"Pause soundtrack");
      play.querySelector("path").setAttribute("d",paused?"M5 3L17 10 5 17Z":"M4 3h4v14H4zM12 3h4v14h-4z");
    };
    track.ontimeupdate=()=>{
      if(track!==el("track")) return;
      seek.value=track.currentTime;
      wave.style.setProperty("--played",track.duration ? track.currentTime/track.duration*100+"%" : "0%");
      el("time").textContent=clock(track.currentTime);
      seek.setAttribute("aria-valuetext",el("time").textContent);
    };
    el("cue").onclick=()=>{
      el("offset").value=track.currentTime.toFixed(2);
      el("offset").dispatchEvent(new Event("input"));
    };
    seek.oninput=()=>{track.currentTime=Number(seek.value);};
    for(const key of ["gain","original"]) {
      el(key+"-range").oninput=e=>{
        el(key).value=e.target.value;
        el(key).dispatchEvent(new Event("input"));
      };
    }
    presets.forEach(([,gain,original],index)=>{
      el("preset-"+index).onclick=()=>{
        el("gain").value=gain;
        el("original").value=original;
        for (const key of ["gain","original"]) el(key).dispatchEvent(new Event("input"));
      };
    });
    el("import").onsubmit = e => {
      e.preventDefault();
      const mode=el("mode").value, url=el("url").value.trim();
      const key=mode==="audio"?"track":"video";
      const id=url.match(/(?:[?&]v=|youtu\.be\/|shorts\/|live\/|embed\/)([\w-]{11})/)?.[1] || "import";
      process("import",JSON.stringify({url,mode,authorized:el("rights").checked}),
        {"Content-Type":"application/json"},key,id+(key==="track"?".m4a":".mp4"));
    };
    for (const [key,id] of [["track","audio-file"],["video","video-file"]]) {
      el(key+"-remove").onclick=()=>{
        keep(key,null);
        state.status=state.error="";
        update();
        el(id).focus();
      };
      el(id).onchange = e => {
        if (!e.target.files.length) return;
        keep(key,e.target.files[0]);
        e.target.value="";
        state.status=state.error="";
        update();
      };
    }
    for (const key of ["gain","offset","original"]) el(key).oninput = e => {
      state[key]=e.target.value;
      keep("result",null);
      if(key!=="offset") {syncLevel(key);syncPreset();}
      const result=el("result");
      if (!result.parentElement.hidden) {
        result.pause();
        result.removeAttribute("src");
        result.load();
        result.parentElement.hidden=true;
      }
      state.status=el("status").textContent="";
    };
    el("offset").onchange=()=>{if(state.track && el("track").readyState) el("track").currentTime=Number(state.offset);};
    el("send").onclick=()=> {
      Object.assign(draft,{music:state.track.file,musicId:null,key:null});
      location.hash="#/";
    };
    el("export").onsubmit=e=>{
      e.preventDefault();
      if (!state.video || !state.track) return;
      const video=state.video.file, track=state.track.file;
      process("mix",new Blob([video,track]),{"X-Video-Bytes":String(video.size),
        "X-Offset":state.offset,"X-Gain":state.gain,"X-Original":state.original},
        "result",video.name.replace(/\.[^.]+$/,"")+"-mixed.mp4");
    };
    update();
  }
  function dispose() {
    for (const key of ["track","video","result"]) {
      const player=el(key);
      if (!player) continue;
      player.ontimeupdate=player.ondurationchange=player.onloadedmetadata=player.onemptied=null;
      player.pause();
    }
  }
  return {mount,dispose};
})();
