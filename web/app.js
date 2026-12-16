"use strict";
// Shared line icons inherit the active workspace palette.
const studioIcon = (() => {
  const paths = {
    music:"M8 17V5l13-3v13M8 9l13-3 M8 18a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0 M21 16a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0",
    video:"M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2ZM10 9l5 3-5 3Z",
    upload:"M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5",
    download:"M12 3v13m-5-5 5 5 5-5M4 16v5h16v-5",
    link:"M9 15l6-6m-5-2 2-2a5 5 0 1 1 7 7l-2 2m-3 3-2 2a5 5 0 0 1-7-7l2-2",
    mix:"M3 7h5m4 0h9M3 17h9m4 0h5M12 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M16 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
    wave:"M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4",
    arrow:"M5 12h14m-6-6 6 6-6 6",plus:"M4 12h16M12 4v16",close:"M6 6l12 12M6 18 18 6",
    history:"M3 10a9 9 0 1 1 2 8M3 4v6h6m3-3v5l4 2",
    queue:"M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2ZM3 10h18M8 3v4m8-4v4M7 15h3m4 0h3",
    accounts:"M14 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM3 20v-1a7 5 0 0 1 14 0v1M18 5a4 4 0 0 1 0 7m1 3q3 1 3 5",
    compose:"M14 5H5q-2 0-2 2v12q0 2 2 2h12q2 0 2-2v-5M9 15l1-4 9-9 3 3-9 9Z",
    library:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    alert:"M12 4 2 21h20ZM12 10v4m0 3v.2",
    layers:"M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
    search:"M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6",
    sound:"M3 9h4l5-4v14l-5-4H3zM16 9q3 3 0 6m3-9q6 6 0 12"
  };
  return (name, size=18) => `<svg class="studio-icon" aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
})();
// Curves are drawn once per view. Only the ambient scene needs a render loop.
function studioRibbon(view) {
  if (!document.body.classList.contains("premium-ui")) return "";
  const shapes = {
    music: t=>`M-10 103 C155 ${68+148*t} 184 ${235-295*t} 327 ${95+40*t} S511 ${-48+329*t} 657 ${99-12*t} S850 ${156-220*t} 950 ${90+88*t}`,
    publishing: t=>`M0 ${110+66*t} C152 ${148-117*t} 232 ${211-78*t} 396 ${130-13*t} S580 ${-65+194*t} 696 ${70+58*t} S850 ${195-143*t} 970 30`,
    generator: t=>`M0 123 C216 ${238-182*t} 260 ${92+91*t} 398 ${70+58*t} S573 ${205-217*t} 714 ${108-20*t} S806 ${-56+194*t} 980 156`,
    runs: t=>`M0 92 C146 ${33+138*t} 264 ${251-84*t} 427 ${88+33*t} S582 ${-42+118*t} 714 ${89+74*t} S900 ${75-80*t} 962 66`
  };
  const curve=shapes[view];
  const lines=Array.from({length:48},(_,i)=>`<path d="${curve(i/47)}"/>`).join("");
  return `<svg class="studio-ribbon" viewBox="${view==="music"?"0 -54 920 334":"0 -24 920 261"}" preserveAspectRatio="none" aria-hidden="true" focusable="false">
    <defs>
      <linearGradient id="silk-ink">
        <stop stop-color="var(--accent-text)" stop-opacity="0"/>
        <stop offset=".28" stop-color="var(--action)" stop-opacity=".36"/>
        <stop offset=".46" stop-color="var(--silk-edge)"/>
        <stop offset=".61" stop-color="var(--silk-hot)"/>
        <stop offset=".76" stop-color="var(--action)"/>
        <stop offset=".93" stop-color="var(--silk-edge)" stop-opacity=".5"/>
        <stop offset="1" stop-color="var(--action)" stop-opacity="0"/>
      </linearGradient>
    </defs>
    <g fill="none" stroke="url(#silk-ink)">
      <g stroke-width=".88" opacity=".72">${lines}</g>
      <path stroke-width="1.35" d="${curve(0)} ${curve(1)}"/>
      <path opacity=".34" stroke-dasharray="1 5" d="${curve(-.12)} ${curve(1.16)}"/>
    </g>
  </svg>`;
}
const main = document.querySelector("main");
const setMotionActivity = (key, active) => window.ClipFarmMotion?.setActivity(key, active);
if (new URLSearchParams(location.search).get("premium") === "classic" || new URLSearchParams(location.search).get("classic") === "1") document.body.classList.remove("premium-ui");
const announce = document.querySelector("#announce");
const draft = { mode: "link", url: "", file: null, preview: "", key: null, importLabel: "", importError: "", settings: {}, music: null, musicId: null };
const clipTargets = [3, 5, 10, 15, 20, 50, 100];
const activeStates = new Set(["queued", "running"]);
const stages = [
  ["Prepare source", "Check the video and audio tracks."],
  ["Find highlights", "Look for distinct moments in motion, audio and speech."],
  ["Assemble clips", "Choose source ranges and prepare framing and captions."],
  ["Render your clips", "Each verified file appears as soon as it’s ready."],
];
const labels = { queued: "Queued", running: "Processing", ready: "Ready", partial: "Some clips ready",
  failed: "Failed", cancelled: "Cancelled", no_matches: "No strong clips" };
const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, char =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
const seconds = ms => (ms / 1000).toFixed(3).replace(/\.?0+$/, "");
function sourceDuration(ms) {
  const total = Math.round(ms / 1000);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total / 60) % 60;
  const parts = [];
  if (hours) parts.push(hours + "h");
  if (minutes) parts.push(minutes + "m");
  if (total % 60 || !parts.length) parts.push(total % 60 + "s");
  return parts.join(" ");
}
function readySummary(ready, originals, requested) {
  const copies = ready - originals;
  const extra = copies ? ` · ${copies} edited ${copies === 1 ? "copy" : "copies"}` : "";
  return `${originals} of ${requested} requested clips ready${extra}`;
}
const uid = () => crypto.randomUUID();
const previewSources = new Map([
  ["preview-surf", {name:"Surf study", poster:"/surf-study.jpg"}],
  ["preview-studio", {name:"Studio study", poster:"/example.jpg"}],
]);
const previewStages = new Map();
const runPath = id => previewSources.has(id) ? `#/effects/${id}` : `#/runs/${id}`;
const sourcePoster = job => previewSources.get(job.id)?.poster || `/api/jobs/${job.id}/preview`;
const clipPoster = clip => previewSources.get(clip.job)?.poster || `/api/clips/${clip.id}/poster`;
const api = async (path, options) => {
  let response;
  try {
    response = await fetch(`/api/${path}`, options);
  } catch (error) {
    if (!(error instanceof TypeError)) throw error;
    throw new Error("Lost connection to ClipFarm. Check that the local server is running, then retry.");
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "This action failed. Try again.");
  return result;
};
const post = (path, body = {}) => api(path, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

document.querySelector(".skip").addEventListener("click", event => {
  event.preventDefault();
  main.focus();
});

let turn = 0;
let timer;
function online(value) {
  document.querySelector("#worker").classList.toggle("offline", !value);
  document.querySelector("#worker-label").textContent = value ? "Local worker" : "Worker offline";
}
function alertMessage(error, target = main.querySelector("[role=alert]")) {
  if (target) target.textContent = error.message;
}
function artwork(url, caption, note = "") {
  return `<figure class="preview"><div class="preview-frame">
    <img src="${url}" alt="${escapeHTML(caption)}"><span class="source-tag badge">${escapeHTML(note)}</span>
    </div><figcaption class="meta"><span>${escapeHTML(caption)}</span></figcaption></figure>`;
}
function monitor() {
  return `<figure class="monitor">
    <div class="monitor-top"><span class="monitor-title">Source monitor</span><span class="monitor-kind">Example still</span></div>
    <div class="monitor-image"><img src="/surf-study.jpg" alt="A surfer carves across the face of a breaking wave.">
      <div class="crop-guide" aria-hidden="true"><span></span><span></span><span></span><span></span></div>
    </div>
    <figcaption><span>Surf study</span><button type="button" class="guide-switch" aria-pressed="true">9:16 guide</button></figcaption>
  </figure>`;
}
const captionPresets = {
  bold: {font:"bold",size:6.5,color:"#ffffff",outline:3,shadow:2,background:false},
  clean: {font:"regular",size:5.5,color:"#ffffff",outline:2,shadow:0,background:false},
  contrast: {font:"bold",size:6.5,color:"#ffffff",outline:3,shadow:0,background:true},
};
function savedCaptions() {
  try { return JSON.parse(localStorage.getItem("clipfarm-caption-style")) || {}; }
  catch { return {}; }
}
function captionOptions(values) {
  const style = {...captionPresets.bold, highlight:"#ffbf55", position:"auto", x:50, y:83, emphasis:"word", ...values};
  const select = (key, label, choices) => `<label>${label}<select name="caption_${key}">${Object.entries(choices)
    .map(([value,name])=>`<option value="${value}"${(style[key] || "bold")===value?" selected":""}>${name}</option>`).join("")}</select></label>`;
  const slider = (key,label,min,max,step=1) => `<label>${label}<input name="caption_${key}" type="range" min="${min}" max="${max}" step="${step}" value="${escapeHTML(style[key])}"></label>`;
  return `<details class="settings caption-settings"><summary>Caption style</summary>
    <div class="options">
    ${select("preset","Caption preset",{bold:"Bold",clean:"Clean",contrast:"High contrast"})}
    ${select("font","Caption font",{bold:"Barlow Condensed",regular:"DM Sans",mono:"Monospace"})}
    ${select("position","Caption position",{auto:"Auto",top:"Top",middle:"Middle",bottom:"Bottom",custom:"Custom"})}
    ${select("emphasis","Caption emphasis",{line:"Line",word:"Timed words when available"})}
    ${slider("size","Text size",3,9,.5)}${slider("outline","Outline",0,6)}${slider("shadow","Shadow",0,6)}
    <label>Text color<input type="color" name="caption_color" value="${escapeHTML(style.color)}"></label>
    <label>Highlight color<input type="color" name="caption_highlight" value="${escapeHTML(style.highlight)}"></label>
    <label class="check"><input type="checkbox" name="caption_background"${style.background?" checked":""}>Dark caption background</label>
    ${slider("x","Horizontal position",10,90)}${slider("y","Vertical position",15,85)}
    </div><button type="button" class="caption-guide-button" aria-pressed="false">Caption safe areas</button>
    <div class="caption-preview" aria-hidden="true"><div class="layout-preview"></div><span>Sample caption</span><i class="caption-safe-guides" hidden></i></div></details>`;
}
function bindExportPreview(form, still="/surf-study.jpg") {
  const panel=form.querySelector(".caption-settings");
  const preview=panel.querySelector(".caption-preview");
  const layout=preview.querySelector(".layout-preview");
  const sample=preview.querySelector("span");
  const guideButton=panel.querySelector(".caption-guide-button");
  guideButton?.addEventListener("click",()=>{
    const on=guideButton.getAttribute("aria-pressed")!=="true";
    guideButton.setAttribute("aria-pressed",String(on));
    preview.querySelector(".caption-safe-guides").hidden=!on;
  });
  layout.style.setProperty("--preview-still",`url("${still}")`);
  const field=key=>form.elements["caption_"+key];
  function paint() {
    const position=field("position").value;
    const x=position==="custom"?field("x").value:50;
    const [w,h]=form.elements.ratio.value.split(":").map(Number);
    const framing=form.elements.framing.value;
    const y=position==="custom"?field("y").value:({top:19,middle:50,bottom:83,auto:framing==="split" && h>=w?30:83}[position]);
    const size=Number(field("size").value);
    preview.style.aspectRatio=form.elements.ratio.value.replace(":"," / ");
    layout.dataset.framing=framing;
    layout.dataset.stack=h>=w?"vertical":"horizontal";
    layout.style.setProperty("--primary-share",form.elements.split.value==="equal"?"50%":"70%");
    sample.style.left=`clamp(${size*2.9}%, ${x}%, ${100-size*2.9}%)`;
    sample.style.top=y+"%";
    sample.style.fontSize=size+"cqmin";
    sample.style.fontFamily={mono:"monospace",regular:"var(--body)",bold:"var(--display)"}[field("font").value];
    sample.style.fontWeight=field("font").value==="bold"?"600":"400";
    sample.style.color=field("color").value;
    sample.style.setProperty("--caption-highlight",field("highlight").value);
    sample.classList.toggle("word-emphasis",field("emphasis").value==="word");
    sample.style.background=field("background").checked?"#111016e8":"transparent";
    const stroke=field("outline").value*.08;
    sample.style.textShadow=[
      ...[[-1,-1],[-1,1],[1,-1],[1,1]].map(([x,y])=>`${x*stroke}cqmin ${y*stroke}cqmin 0 #111016`),
      `0 ${field("shadow").value*.1}cqmin .2cqmin #111016`
    ].join(",");
  }
  field("preset").addEventListener("change",()=>{
    for(const [key,value] of Object.entries(captionPresets[field("preset").value])) {
      if(key==="background") field(key).checked=value;
      else field(key).value=value;
    }
    panel.dispatchEvent(new Event("input",{bubbles:true}));
  });
  function place(event) {
    const box=preview.getBoundingClientRect();
    field("position").value="custom";
    field("x").value=Math.max(10,Math.min(90,Math.round((event.clientX-box.left)/box.width*100)));
    field("y").value=Math.max(15,Math.min(85,Math.round((event.clientY-box.top)/box.height*100)));
    panel.dispatchEvent(new Event("input",{bubbles:true}));
  }
  preview.onpointerdown=event=>{setMotionActivity("caption-drag",true);preview.setPointerCapture(event.pointerId);place(event);};
  preview.onpointermove=event=>{if(preview.hasPointerCapture(event.pointerId))place(event);};
  preview.addEventListener("lostpointercapture",()=>setMotionActivity("caption-drag",false));
  form.addEventListener("input",paint);
  paint();
}
function formatOptions(values = {}, selectedMusic = null) {
  const options = (items, selected) => items.map(s => `<option${s === selected ? " selected" : ""}>${s}</option>`).join("");
  return `<div class="options">
    <div class="field"><label for="ratio">Aspect ratio</label><select name="ratio" id="ratio">${options(["9:16","16:9","1:1","4:5","3:4"], values.ratio)}</select></div>
    <div class="field"><label for="quality">Resolution</label><select name="quality" id="quality">${options(["HD","UHD"], values.quality)}</select></div>
    <div class="field"><label for="framing">Framing</label><select name="framing" id="framing">
    ${Object.entries({auto:"Auto Frame",fit:"Fit entire frame",track:"Follow subject",crop:"Center crop",split:"Split"})
      .map(([value,label])=>`<option value="${value}"${(values.framing || "auto")===value?" selected":""}>${label}</option>`).join("")}</select></div>
    <div class="field"><label for="split">Split layout</label><select name="split" id="split"><option value="adaptive">Adaptive</option><option value="equal"${values.split==="equal"?" selected":""}>Equal</option></select></div>
    <label class="check"><input type="checkbox" name="captions"${values.captions !== false ? " checked" : ""}> Speech captions</label>
    ${captionOptions(values.caption_style)}
    <div class="field music-field"><label for="music">Background music <span>(optional)</span></label>
      <input id="music" name="music" type="file" accept="audio/*,.mp3,.wav,.m4a,.ogg,.flac">
      <span class="field-hint">Music lowers under the source audio.</span>
      ${selectedMusic ? `<button type="button" id="clear-music">Remove ${escapeHTML(selectedMusic.name)}</button>` : ""}
      ${values.music_id ? '<label class="check"><input type="checkbox" name="remove_music"> Remove existing soundtrack</label>' : ""}
    </div></div>`;
}
const lengths = [10,15,20,30,40,45,60,90,120,180,300];
function exportSize(settings) {
  const base = {"9:16":[1080,1920],"16:9":[1920,1080],"1:1":[1080,1080],"4:5":[1080,1350],"3:4":[1080,1440]};
  return base[settings.ratio].map(x => x * (settings.quality === "UHD" ? 2 : 1)).join(" × ");
}
function durationLabel(pref) {
  if (!pref) return "Auto length";
  if (pref.mode === "range") return `${pref.min_ms/1000}–${pref.max_ms/1000}s range`;
  return `${pref.target_ms/1000}s ${pref.mode}`;
}
function durationControls() {
  const state = draft.durationForm || {};
  const options = (items, value) => items.map(([id,name]) =>
    `<option value="${id}"${String(id) === String(value) ? " selected" : ""}>${name}</option>`).join("");
  const clock = (key,label,initial) => `<fieldset data-clock="${key}"><legend>${label}</legend>${["Minutes","Seconds"].map((unit,i) => {
    const name = key + unit;
    return `<label>${unit}<input type="number" name="${name}" min="0" max="${i ? 59 : 5}" required value="${Number(state[name] ?? (i ? initial : 0))}"></label>`;
  }).join("")}</fieldset>`;
  return `<fieldset class="duration-controls"><legend><span class="section-index" aria-hidden="true">02</span> Clip duration</legend><label>Length<select name="lengthPreset" aria-label="Length">${options([["auto","Auto"],...lengths.map(n=>[n,n>=120 && n%60===0 ? n/60+" min" : n+"s"]),["custom","Custom"]],state.lengthPreset)}</select></label>
    <label data-mode-field>Duration mode<select name="lengthMode" aria-label="Duration mode">${options([["target","Target"],["exact","Exact"],["range","Range"]],state.lengthMode)}</select></label>
    ${clock("target","Custom length",30)}${clock("min","Minimum",10)}${clock("max","Maximum",45)}</fieldset>`;
}
function readDuration(form) {
  const e = form.elements;
  const preset = e.lengthPreset.value, mode = e.lengthMode.value;
  const field = form.querySelector("[data-mode-field]");
  field.hidden = preset === "auto";
  e.lengthMode.disabled = field.hidden;
  for (const clock of form.querySelectorAll("[data-clock]")) {
    clock.hidden = preset === "auto" || (clock.dataset.clock === "target" ? preset !== "custom" || mode === "range" : mode !== "range");
    clock.disabled = clock.hidden;
  }
  const ms = key => (Number(e[key+"Minutes"].value)*60 + Number(e[key+"Seconds"].value))*1000;
  const duration = preset === "auto" ? null : mode === "range" ? {mode,min_ms:ms("min"),max_ms:ms("max")} :
    {mode,target_ms:preset === "custom" ? ms("target") : Number(preset)*1000};
  const rangeInvalid = duration && mode === "range" && (duration.min_ms < 1000 || duration.max_ms > 300000 || duration.min_ms > duration.max_ms);
  e.maxSeconds.setCustomValidity(rangeInvalid ? "Choose an ordered range from 1 to 300 seconds." : "");
  e.targetSeconds.setCustomValidity(duration && mode !== "range" && (duration.target_ms < 1000 || duration.target_ms > 300000) ? "Choose 1 to 300 seconds." : "");
  draft.durationForm = Object.fromEntries(Array.from(form.querySelectorAll(".duration-controls input, .duration-controls select"), control => [control.name, control.value]));
  return duration ? {duration} : {};
}

function formSettings(form) {
  const data = new FormData(form);
  return { ...(form.elements.lengthPreset ? readDuration(form) : {}), ...(data.has("count") ? { count: Number(data.get("count")) } : {}),
    ...(data.has("selector") ? { selector: data.get("selector") } : {}),
    ratio: data.get("ratio"), quality: data.get("quality"), framing: data.get("framing"), split:data.get("split"),
    captions: data.has("captions"), caption_style:Object.fromEntries(
      ["preset","font","size","color","highlight","outline","shadow","background","position","x","y","emphasis"].map(key=>{
        const name="caption_"+key;
        return [key,key==="background"?data.has(name):["size","outline","shadow","x","y"].includes(key)?Number(data.get(name)):data.get(name)];
      })) };
}
function importLabel(message) {
  draft.importLabel = message;
  setMotionActivity("source-transfer",Boolean(message));
  const form = main.querySelector("#generate");
  if (!form) return;
  form.querySelector(".generator-controls").disabled = Boolean(message);
  form.querySelector("[type=submit]").textContent = message || "Generate clips →";
  form.setAttribute("aria-busy", String(Boolean(message)));
  if (message && !message.endsWith("%")) announce.textContent = message;
}
function uploadVideo(file) {
  return new Promise((resolve, reject) => {
    const upload = new XMLHttpRequest();
    upload.open("POST", "/api/sources");
    upload.responseType = "json";
    upload.setRequestHeader("Content-Type", "application/octet-stream");
    upload.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
    upload.upload.onprogress = event => {
      if (event.lengthComputable) importLabel(`Uploading video · ${Math.floor(event.loaded * 100 / event.total)}%`);
    };
    upload.upload.onload = () => importLabel("Checking video…");
    upload.onload = () => {
      if (upload.status >= 200 && upload.status < 300 && upload.response?.id) resolve(upload.response);
      else reject(new Error(upload.response?.error || "The video upload failed. Try again."));
    };
    upload.onerror = () => reject(new Error("The upload was interrupted. Reconnect and try again."));
    upload.send(file);
  });
}
async function importLink(url) {
  const transfer = uid().replaceAll("-", "");
  let active = true;
  let timer;
  async function refresh() {
    try {
      const { message } = await api(`transfers/${transfer}`);
      if (active && message && message !== draft.importLabel) importLabel(message);
    } catch {
      // The source request reports any terminal connection error.
    } finally {
      if (active) timer = setTimeout(refresh, 1500);
    }
  }
  timer = setTimeout(refresh, 1000);
  try {
    return await post("sources", { url, transfer });
  } finally {
    active = false;
    clearTimeout(timer);
  }
}
async function soundtrack(file) {
  const uploaded = await api("music", { method: "POST", body: file, headers: {
    "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(file.name),
  } });
  return uploaded.id;
}
function generator() {
  main.innerHTML = `<div class="studio-title studio-hero">${studioRibbon("generator")}<div>
    <p class="studio-eyebrow">Editing studio</p><h1>Clip <em>Generator</em></h1>
    <p class="lede">Cut, reframe and caption your highlights. <a class="effects-link" href="#/effects">Preview the 10 effects ↗</a></p>
    </div></div>
    <section class="split generator"><div class="form-wrap">
    <form id="generate"><fieldset class="generator-controls"><legend class="sr-only">New clip run</legend>
      <p class="form-section-label"><span aria-hidden="true">01</span> Source footage</p>
      <div class="modes" role="group" aria-label="Source type">
        <button type="button" data-mode="link" aria-pressed="${draft.mode === "link"}">${studioIcon("link")} Video link</button>
        <button type="button" data-mode="upload" aria-pressed="${draft.mode === "upload"}">${studioIcon("upload")} Upload file</button>
      </div>
      <div class="field" ${draft.mode !== "link" ? "hidden" : ""}>
        <label for="link">Public video link</label>
        <div class="studio-input">${studioIcon("link")}<input id="link" type="text" inputmode="url" placeholder="Paste a public video URL…" value="${escapeHTML(draft.url)}" autocomplete="off" autocapitalize="none" spellcheck="false" aria-describedby="link-hint" required ${draft.mode !== "link" ? "disabled" : ""}></div>
        <span class="field-hint" id="link-hint">Paste a recording from YouTube, Twitch, Kick, Rumble or another supported site, or a direct HTTPS video link.</span>
      </div>
      <div class="field" ${draft.mode !== "upload" ? "hidden" : ""}><label for="upload">Choose a video</label>
        <input id="upload" type="file" accept="video/*,.mkv,.mov,.webm,.avi,.flv,.m4v,.ts,.m2ts,.mpeg,.mpg,.ogv" aria-describedby="upload-hint"><span class="meta wrap" id="file-name">${escapeHTML(draft.file?.name)}</span>
        <span class="field-hint" id="upload-hint">Choose a recording of any length. Keep this tab open until the upload finishes.</span>
      </div>
      ${durationControls()}
      <fieldset class="clip-target" aria-describedby="target-hint"><legend><span class="section-index" aria-hidden="true">03</span> Clip target</legend>
        <div class="target-choices">${clipTargets.map(count =>
          `<label><input type="radio" name="count" value="${count}"${count === (draft.settings.count || 3) ? " checked" : ""}><span>${count}</span></label>`).join("")}</div>
        <p class="field-hint" id="target-hint">ClipFarm exports up to your target, depending on how many distinct highlights it finds.</p>
      </fieldset>
      <details class="settings"><summary><span>Export settings</span><span class="meta" id="preset-label"></span></summary>${formatOptions({caption_style:savedCaptions(), ...draft.settings}, draft.music)}
        <div class="field"><label for="selector">Highlight selection</label>
        <select name="selector" id="selector"><option value="auto">General highlights</option>
          <option value="local"${draft.settings.selector === "local" ? " selected" : ""}>Local editorial AI</option>
          <option value="editorial"${draft.settings.selector === "editorial" ? " selected" : ""}>Experimental film-trailer model</option>
        </select></div></details>      <div class="actions generate-actions"><button class="primary" type="submit">Generate clips →</button>
      </div>

      <p class="form-assurance">Vertical-ready exports. Your original footage stays intact.</p>
      </fieldset><p role="alert" class="error">${escapeHTML(draft.importError)}</p>
    </form></div><aside><div id="generator-preview"></div><div class="config-summary"><h2>${studioIcon("mix",16)} Output settings</h2><p id="output-summary"></p></div></aside>
  </section><section class="section"><div class="heading-row"><h2>Recent clips</h2><a class="text-action" href="#/runs">View all runs <span aria-hidden="true">↗</span></a></div><div id="recent"></div></section>`;
  const form = main.querySelector("form");
  bindExportPreview(form);
  form.querySelector(".caption-settings").addEventListener("input",()=>{
    try { localStorage.setItem("clipfarm-caption-style",JSON.stringify(formSettings(form).caption_style)); } catch {}
  });
  form.querySelector("#clear-music")?.addEventListener("click", event => {
    draft.music = draft.musicId = draft.key = null;
    form.elements.music.value = "";
    event.currentTarget.remove();
    form.elements.music.focus();
  });
  const preview = main.querySelector("#generator-preview");
  let guideVisible = true;
  const updateGuide = () => {
    const guide = preview.querySelector(".crop-guide");
    const toggle = preview.querySelector(".guide-switch");
    if (!guide || !toggle) return;
    const ratio = form.elements.ratio.value;
    guide.dataset.ratio = ratio;
    guide.hidden = !guideVisible;
    toggle.setAttribute("aria-pressed", String(guideVisible));
    toggle.textContent = ratio + " guide";
  };
  const showPreview = () => {
    preview.innerHTML = draft.mode === "upload" && draft.preview
      ? `<figure class="monitor"><div class="monitor-top"><span class="monitor-title">Source monitor</span><span class="monitor-kind">Local file</span></div><div class="monitor-image"><video controls playsinline preload="auto" src="${draft.preview}" aria-label="Uploaded source preview"></video></div><figcaption><span class="filename wrap">${escapeHTML(draft.file.name)}</span></figcaption></figure>`
      : monitor();
    preview.querySelector(".guide-switch")?.addEventListener("click", () => {
      guideVisible = !guideVisible;
      updateGuide();
    });
    preview.querySelector("video")?.addEventListener("loadedmetadata", event => {
      const video = event.target;
      if (Number.isFinite(video.duration)) preview.querySelector(".filename").textContent =
        draft.file.name + " · " + sourceDuration(Math.round(video.duration*1000)) + " · " + video.videoWidth + " × " + video.videoHeight;
    });
    updateGuide();
    Cinema.compare(preview, () => form.elements.ratio.value);
  };
  const preset = () => {
    draft.settings = formSettings(form);
    main.querySelector("#output-summary").innerHTML = [["Clip target", draft.settings.count], ["Length", durationLabel(draft.settings.duration)], ["Frame", draft.settings.ratio], ["Export",draft.settings.quality]].map(([label, value]) => `<span><small>${label}</small><b>${escapeHTML(value)}</b></span>`).join("");
    updateGuide();
    main.querySelector("#preset-label").textContent = `${draft.settings.ratio} · ${draft.settings.quality === "HD" ? "1080p" : "UHD"}${draft.settings.captions ? " · Auto captions" : ""}`;
  };
  form.querySelector("#upload").disabled = draft.mode !== "upload";
  form.addEventListener("input", event => {
    if (event.target.name === "lengthMode" && event.target.value === "range") form.elements.lengthPreset.value = "custom";
    if (event.target.name === "lengthPreset" && event.target.value !== "custom" && form.elements.lengthMode.value === "range") form.elements.lengthMode.value = "target";
    draft.key = null;
    if (!draft.importLabel) preset();
  });
  showPreview();
  preset();
  importLabel(draft.importLabel);
  form.addEventListener("change", event => {
    if (event.target.id === "music") {
      draft.music = event.target.files[0] || null;
      draft.musicId = null;
      form.querySelector("#clear-music")?.remove();
    }
    if (event.target.id === "upload" && event.target.files.length) {
      if (draft.preview) URL.revokeObjectURL(draft.preview);
      draft.file = event.target.files[0];
      draft.preview = URL.createObjectURL(draft.file);
      main.querySelector("#file-name").textContent = draft.file.name;
      showPreview();
    }
    draft.key = null;
    preset();
  });
  form.querySelector("#link").addEventListener("input", event => {
    draft.url = event.target.value;
    draft.key = null;
  });
  form.querySelectorAll("[data-mode]").forEach(button => button.addEventListener("click", () => {
    if (draft.importLabel || draft.mode === button.dataset.mode) return;
    draft.mode = button.dataset.mode;
    draft.key = null;
    for (const mode of form.querySelectorAll("[data-mode]")) mode.setAttribute("aria-pressed", mode === button);
    for (const field of ["link", "upload"]) {
      const input = form.querySelector("#" + field);
      input.disabled = field !== draft.mode;
      input.closest(".field").hidden = input.disabled;
    }
    showPreview();
  }));
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (draft.importLabel) return;
    const error = form.querySelector("[role=alert]");
    error.textContent = "";
    if (draft.mode === "upload" && !draft.file) {
      alertMessage(new Error("Choose a video first."), error);
      form.querySelector("#upload").focus();
      return;
    }
    draft.importError = "";
    const key = draft.key ||= uid();
    const music = draft.music;
    const options = formSettings(form);
    importLabel(draft.mode === "link" ? "Finding and downloading video…" : "Uploading video…");
    try {
      const input = draft.mode === "link" ? draft.url.trim() : draft.file;
      let source = draft.imported?.input === input ? draft.imported.source : null;
      if (!source && draft.mode === "link") {
        const value = draft.url.trim();
        const url = /^[a-z][a-z\d+.-]*:/i.test(value) ? value : "https://" + value.replace(/^\/\//, "");
        source = await importLink(url);
      } else if (!source) {
        source = await uploadVideo(draft.file);
      }
      draft.imported = {input, source};
      if (music) {
        importLabel("Importing music…");
        options.music_id = draft.musicId || await soundtrack(music);
        if (music === draft.music) draft.musicId = options.music_id;
      }
      importLabel("Creating run…");
      const job = await post("jobs", { source: source.id, key, settings: options });
      if (draft.preview) URL.revokeObjectURL(draft.preview);
      Object.assign(draft, { url: "", file: null, preview: "", key: null, music: null, musicId: null, imported: null });
      location.hash = runPath(job.id);
      requestAnimationFrame(() => Cinema.tunnel());
    } catch (err) {
      draft.importError = err.message;
      alertMessage(err, main.querySelector("#generate [role=alert]"));
    } finally {
      importLabel("");
      if (draft.importError) main.querySelector("#generate [type=submit]")?.focus();
    }
  });
  const recent = main.querySelector("#recent");
  api("jobs").then(async jobs => {
    const groups = await Promise.all(jobs.filter(job => job.ready).slice(0, 3)
      .map(async job => ({ ...job, clips: await api(`jobs/${job.id}/clips`) })));
    const clips = groups.flatMap(job => job.clips.filter(clip => clip.state === "ready")
      .map(clip => ({ clip, job }))).slice(0, 3);
    recent.innerHTML = clips.length ? `<div class="grid">${clips.map(({ clip, job }) => card(clip, job.name)).join("")}</div>`
      : '<div class="empty"><span class="film-icon" aria-hidden="true"></span><div><strong>Your first clips will appear here</strong><p>Generate a run to play and download your picks.</p></div></div>';
  }).catch(err => { recent.textContent = err.message; });
}
function clipTitle(clip, source) {
  return `${source.replace(/\.[a-z0-9]{2,5}$/i, "")} · ${clip.parent ? "Copy" : "Pick"} ${String(clip.rank).padStart(2,"0")}`;
}
function card(clip, name) {
  const root = `/api/clips/${clip.id}`;
  const title = escapeHTML(clipTitle(clip, name));
  const ready = clip.state === "ready";
  const poster = clip.artifact?.poster ? clipPoster(clip) : "";
  const sample = previewSources.has(clip.job);
  const detailUrl = runPath(clip.job)+"/"+clip.id;
  const openPoster = sample ? `<a class="poster-play" href="${detailUrl}" aria-label="Open ${title}">`
    : `<button type="button" class="poster-play" data-src="${root}/play" aria-label="Play ${title}">`;
  return `<article class="card" data-ratio="${escapeHTML(clip.options.ratio)}" data-clip="${clip.id}">
    ${ready ? `<div class="card-art"><div class="poster-plane"><div class="poster-front">
      ${openPoster}${poster ? `<img loading="lazy" alt="" src="${poster}">` : ""}<span aria-hidden="true">${sample ? "↗" : "▶"}</span>${sample ? "</a>" : "</button>"}
      <span class="badge">${seconds(clip.artifact.duration_ms)} s</span></div>
      <div id="info-${clip.id}" class="flip-back" inert aria-hidden="true"><strong>Pick ${String(clip.rank).padStart(2,"0")}</strong><p>${escapeHTML(clip.reason)}</p><p class="meta">${clip.range_label} · ${clip.options.ratio} · ${escapeHTML(clip.options.quality)}${clip.artifact.captions ? " · Captioned" : ""}</p></div>
    </div></div>` : ""}
    <div class="card-body"><h3 class="wrap">${title}</h3>
    <p class="meta">${clip.range_label} · ${clip.options.ratio}
    ${ready ? ` · ${clip.artifact.width} × ${clip.artifact.height}${clip.artifact.captions ? " · Captioned" : ""}${clip.artifact.upscale ? " · Upscaled" : ""}` : ""}</p>
    ${ready ? "" : `<p>${escapeHTML(clip.reason)}</p>`}
    ${ready ? `<div class="actions">${sample ? "" : `<a class="button" href="${root}/download" aria-label="Download ${title}">↓ Download</a>`}
    <button type="button" class="flip" aria-expanded="false" aria-controls="info-${clip.id}">Clip info</button><a href="${detailUrl}">Details ↗</a></div>`
    : clip.state === "failed" ? `<p class="error">${escapeHTML(clip.error)}</p><button type="button" data-retry="${clip.id}">Retry clip</button>`
    : "<p>Waiting to render</p>"}</div></article>`;
}
function runSkeleton() {
  main.innerHTML = `<a class="back" href="#/runs">← My runs</a>
    <div class="heading-row"><div><h1 id="run-heading">Loading <em>run.</em></h1><p class="muted wrap" id="run-caption"></p></div>
    <div class="actions" id="run-actions"></div></div><p role="alert" class="error"></p>
    <section id="build-canvas" class="section" hidden></section>
    <section id="run-progress" class="section split" hidden><div id="source-preview"></div>
    <div><h2>Run progress</h2><ol class="progress"></ol></div></section>
    <section id="run-status" hidden class="status"></section>
    <section id="run-results" class="section" hidden><div class="heading-row"><div><h2 id="results-heading">Ranked picks</h2><p id="result-count" class="meta"></p></div><button type="button" id="reel-toggle" aria-pressed="false">Reel view</button><label>Show <select id="clip-filter"><option value="all">All clips</option><option value="ready">Ready</option><option value="processing">Processing</option><option value="failed">Failed</option><option value="copies">Edited copies</option></select></label></div><p class="results-empty" role="status" hidden>No clips match this filter.</p><div class="grid"></div></section>`;
}
function sync(container, html) {
  if (container.dataset.content !== html) {
    container.innerHTML = html;
    container.dataset.content = html;
  }
}
function runView(job) {
  const active = activeStates.has(job.state);
  if (!previewSources.has(job.id)) setMotionActivity("run-rendering",active);
  const readyClips = job.clips.filter(clip => clip.state === "ready");
  const ready = readyClips.length;
  const requested = job.settings.count ?? 3;
  const originals = readyClips.filter(clip => !clip.parent).length;
  const summary = readySummary(ready, originals, requested);
  const displayedState = active && !job.online ? "Waiting for the worker" : labels[job.state];
  const caption = `${job.name} · ${sourceDuration(job.metadata.duration_ms)} source · ${summary} · ${durationLabel(job.settings.duration)} · ${job.settings.ratio} ${job.settings.quality} · ${labels[job.state]}`;
  const title = active ? "Making your <em>clips.</em>" : ready ? "Your <em>clips.</em>" : "Run <em>summary.</em>";
  const sample = previewSources.has(job.id);
  sync(main.querySelector("#run-heading"), sample ? "Sample <em>run.</em>" : title);
  const filmSelection = job.settings.selector === "editorial" && job.stage >= 3 && job.clips.length;
  const selectedModel = filmSelection
    ? (job.selector.startsWith("rules-") ? " · General fallback" : " · Film-trailer model")
    : "";
  main.querySelector("#run-caption").textContent = caption + (job.selector === "qwen-transcript-1"
    ? " · Local editorial AI" : job.selector === "minilm-transcript-1"
      ? " · Transcript highlights" : job.settings.selector === "local" && job.stage >= 3
        ? " · Scene highlights" : selectedModel);
  const sampleAction = job.stage === 2 ? "Select sample moments" : job.stage === 3 ? "Reveal sample clips" : "Replay sample run";
  sync(main.querySelector("#run-actions"), `${sample ? `<button type="button" class="primary" id="advance-preview">${sampleAction}</button>`
    : active ? '<button type="button" id="cancel">Cancel run</button>' : '<a class="button" href="#/">New run</a>'}
    <button type="button" id="overview">View run overview</button>
    ${ready && !sample ? `<a class="button primary" href="/api/jobs/${job.id}/download">↓ Download all</a>` : ""}`);
  const progress = main.querySelector("#run-progress");
  progress.hidden = !active;
  if (active) {
    sync(main.querySelector("#source-preview"), job.stage >= 2
      ? artwork(sourcePoster(job), job.name, "SOURCE FRAME")
      : '<div class="preview-placeholder">Preparing source preview…</div>' );
    sync(progress.querySelector("ol"), stages.map(([name, text], index) => {
      const stage = index + 1;
      const detail = stage === 2 && job.stage === 2 && Number.isFinite(job.analyzed_ms)
        ? `${sourceDuration(job.analyzed_ms)} of ${sourceDuration(job.metadata.duration_ms)} analyzed`
        : text;
      return `<li${job.stage === stage ? ' aria-current="step"' : ""}><span class="step" aria-hidden="true">${job.stage > stage ? "✓" : stage}</span>
        <div><strong>${name}</strong><p>${job.stage > stage ? "Complete" : detail}</p></div></li>`;
    }).join(""));
  }
  const status = main.querySelector("#run-status");
  const message = {
    ready: originals < requested ? "The run finished with fewer distinct highlights than requested." : "",
    partial: "Verified clips are available. Retry a failed clip from its card.",
    failed: job.error || "The worker could not export these clips. Retry any failed clip below.",
    cancelled: "Generation stopped. Previously verified clips remain available.",
    no_matches: job.selector === "minilm-transcript-1"
      ? "No complete spoken passage matched this duration. Try Auto or a wider range."
      : "No strong clips found. Try footage with distinct actions or complete spoken moments.",
  }[job.state] || (active && !job.online ? "Waiting for the worker. This run resumes when the worker restarts." : "");
  status.hidden = !message && !job.notice;
  sync(status, `${message ? `<p>${escapeHTML(message)}</p>` : ""}${job.notice ? `<p class="muted">${escapeHTML(job.notice)}</p>` : ""}`);
  const results = main.querySelector("#run-results");
  results.hidden = !job.clips.length;
  const grid = results.querySelector(".grid");
  const wasRunning = grid.dataset.active === "true";
  grid.dataset.active = String(active);
  // Preserve playing videos and keyboard focus when adjacent clips become ready.
  for (const clip of job.clips) {
    const existing = grid.querySelector(`[data-clip="${clip.id}"]`);
    if (existing?.dataset.renderState === clip.state) continue;
    const template = document.createElement("template");
    template.innerHTML = card(clip, job.name);
    const node = template.content.firstElementChild;
    node.dataset.renderState = clip.state;
    if (existing) existing.replaceWith(node);
    else grid.append(node);
    if (clip.state === "ready" && (existing || wasRunning)) Cinema.particles(node);
  }
  const filter = results.querySelector("#clip-filter");
  const applyFilter = () => {
    let visible=0;
    for (const clip of job.clips) {
      const hidden=filter.value !== "all" && (filter.value === "copies" ? !clip.parent
        : filter.value === "processing" ? !["queued","rendering","running"].includes(clip.state) : clip.state !== filter.value);
      grid.querySelector(`[data-clip="${clip.id}"]`).hidden=hidden;
      if(!hidden)visible++;
    }
    results.querySelector(".results-empty").hidden=visible>0;
    results.querySelector("#result-count").textContent=`${visible} shown · ${ready} ready · ${job.clips.length} total`;
  };
  filter.onchange = () => { applyFilter(); Cinema.run(job); };
  applyFilter();
  Cinema.run(job);
  const messageKey = `${job.id}:${displayedState}:${job.stage}:${ready}`;
  if (announce.dataset.last !== messageKey) {
    announce.dataset.last = messageKey;
    announce.textContent = `${displayedState}.${active && job.stage ? " " + stages[job.stage-1][0] + "." : ""} ${summary}.`;
  }
}
function reviewForm(job, clip) {
  if (clip.parent) return "";
  return `<details class="settings"><summary>Rate this pick</summary>
    <form id="rating">
      <fieldset class="options"><legend>Training feedback</legend>
        <div class="field"><label for="grade">Would you post this clip?</label>
        <select id="grade" name="label" required><option value="">Choose rating</option>
        <option value="0">0 · Unusable</option><option value="1">1 · Missing context</option>
        <option value="2">2 · Usable</option><option value="3">3 · Strong pick</option></select></div>
        <div class="field"><label for="family">Source genre</label><select name="family" id="family" required>
          <option value="">Choose genre</option>${["animation","gaming","interview","music","silent","sports","tutorial","vlog"]
            .map(family => `<option value="${family}">${family[0].toUpperCase()+family.slice(1)}</option>`).join("")}
        </select></div>
      </fieldset>
      <div class="field"><label for="rights">License or permission to train on this video</label>
        <input id="rights" name="rights" maxlength="250" required placeholder="e.g. My original recording"></div>
      <div class="actions"><button type="submit">Save rating</button>
        <a class="button" href="/api/jobs/${job.id}/ratings" download>Export run ratings (.jsonl)</a></div>
      <p class="muted" role="status"></p>
    </form></details>`;
}

function bindRating(clip) {
  const form = main.querySelector("#rating");
  if (!form) return;
  const disclosure = form.closest("details");
  const touched = new Set();
  const status = form.querySelector("[role=status]");
  const submit = form.querySelector("button");
  let loading = false;
  let edits = 0;
  form.addEventListener("input", event => {
    touched.add(event.target.name);
    edits++;
    status.textContent = "Unsaved changes.";
  });
  disclosure.addEventListener("toggle", async function readRating() {
    if (!disclosure.open || loading) return;
    loading = true;
    try {
      const { record } = await api(`clips/${clip.id}/rating`);
      for (const name of ["label", "family", "rights"]) {
        if (record && !touched.has(name)) form.elements[name].value = record[name];
      }
      disclosure.removeEventListener("toggle", readRating);
    } catch (error) { status.textContent = error.message; }
    finally { loading = false; }
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled) return;
    const submittedVersion = edits;
    submit.disabled = true;
    status.textContent = "Saving rating…";
    try {
      await post(`clips/${clip.id}/rating`, { label: Number(form.elements.label.value),
        family: form.elements.family.value, rights: form.elements.rights.value });
      if (submittedVersion === edits) status.textContent = "Rating saved locally.";
    } catch (error) { status.textContent = error.message; }
    finally { submit.disabled = false; }
  });
}
function detail(job, clip) {
  const title = escapeHTML(clipTitle(clip, job.name));
  const ready = clip.state === "ready";
  const framing = clip.artifact?.framing_applied || clip.options.framing;
  const framingLabel = { auto:"Auto Frame",fit: "Full frame", crop: "Center crop", track: "Subject tracking",split:"Split framing" }[framing];
  main.innerHTML = `<a class="back" href="${runPath(job.id)}">← Back to clips</a>
    <div class="heading-row"><div><h1 class="wrap">${title}</h1><p class="meta">${clip.range_label} · ${seconds(clip.end_ms - clip.start_ms)}s${ready ? ` · ${framingLabel}${clip.artifact.soundtrack ? " · Music mixed" : ""}` : ""}</p></div>
    ${ready ? `<a class="button primary" href="/api/clips/${clip.id}/download">↓ Download clip</a>` : ""}</div>
    <p role="alert" class="error"></p>
    ${ready ? `<section class="section split detail">
      <div class="editor-monitor"><div class="editor-preview-tabs" role="group" aria-label="Preview version"><button type="button" data-preview-version="export" aria-pressed="true">Export preview</button><button type="button" data-preview-version="source" aria-pressed="false">Source preview</button></div>
      <figure class="detail-screen" data-ratio="${escapeHTML(clip.options.ratio)}"><video class="detail-video" controls playsinline preload="metadata" src="/api/clips/${clip.id}/play"${clip.artifact.poster ? ` poster="/api/clips/${clip.id}/poster"` : ""} aria-label="${title}"></video></figure><p id="preview-status" class="field-hint" role="status">Showing the saved export. Edits render when you save a copy.</p></div>
      <div><h2>Why this clip</h2><p>${escapeHTML(clip.reason)}</p>
      ${clip.artifact.captions ? `<div class="actions"><a class="button" href="/api/clips/${clip.id}/srt">↓ SRT</a><a class="button" href="/api/clips/${clip.id}/vtt">↓ VTT</a></div>` : ""}
      ${clip.options.captions && !clip.artifact.captions ? '<p class="field-hint">No speech captions were generated for this range. Check the source audio and local speech model, then try a different range.</p>' : ""}
      <p class="field-hint">The player shows the verified export. Save a copy to render your changes.</p>
      <div class="section"><h2>Edit a copy</h2><form id="revision">
      <fieldset class="options"><legend>Source range</legend>
      <svg class="trim-strip" viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true"><rect width="100" height="4"/><rect id="trim-span" height="4"/></svg>
      <output id="trim-length" for="start end"></output>
      <div class="field"><label for="start">Start (seconds)</label><input id="start" type="number" name="start" min="0" max="${seconds(job.metadata.duration_ms)}" step="0.001" value="${seconds(clip.start_ms)}" required></div>
      <div class="field"><label for="end">End (seconds)</label><input id="end" type="number" name="end" min="0" max="${seconds(job.metadata.duration_ms)}" step="0.001" value="${seconds(clip.end_ms)}" required></div></fieldset>
      <fieldset><legend>Export</legend>${formatOptions(clip.options)}</fieldset>
      <div class="editor-save"><p id="edit-status" role="status">No unsaved changes</p><button class="primary" type="submit">Save edited copy</button></div></form></div>${reviewForm(job, clip)}</div></section>`
      : `<div class="status">${escapeHTML(clip.error || "This copy is waiting to render.")}
      ${clip.state === "failed" ? `<button type="button" data-retry="${clip.id}">Retry clip</button>` : ""}</div>`}`;
  Cinema.reveal(main.querySelector(".detail-video"));
  const editor = main.querySelector("#revision");
  if (editor) {
    const video=main.querySelector(".detail-video"),screen=main.querySelector(".detail-screen"),status=main.querySelector("#preview-status");
    let version="export";
    const sourceBounds=()=>({start:Number(editor.elements.start.value),end:Number(editor.elements.end.value)});
    main.querySelectorAll("[data-preview-version]").forEach(button=>button.onclick=()=>{
      if(button.dataset.previewVersion===version)return;
      version=button.dataset.previewVersion;video.pause();
      main.querySelector(".reveal-still")?.remove();
      main.querySelectorAll("[data-preview-version]").forEach(b=>b.setAttribute("aria-pressed",b===button));
      screen.dataset.ratio=version==="export"?clip.options.ratio:"source";
      screen.style.setProperty("--picture-ratio",version==="source"?job.metadata.width/job.metadata.height:clip.options.ratio.split(":").reduce((a,b)=>a/b));
      if(version==="source")video.poster=sourcePoster(job);
      else if(clip.artifact.poster)video.poster=`/api/clips/${clip.id}/poster`;
      else video.removeAttribute("poster");
      video.src=version==="source"?`/api/jobs/${job.id}/source`:`/api/clips/${clip.id}/play`;
      status.textContent=version==="source"?"Full source footage. Playback starts at your selected trim.":"Showing the saved export. Edits render when you save a copy.";
      video.addEventListener("loadedmetadata",()=>{if(version==="source")video.currentTime=sourceBounds().start;},{once:true});
      video.load();
    });
    video.addEventListener("timeupdate",()=>{
      if(version==="source"&&!video.paused&&video.currentTime>=sourceBounds().end)video.pause();
    });
    video.addEventListener("play",()=>{if(version==="source"&&(video.currentTime<sourceBounds().start||video.currentTime>=sourceBounds().end))video.currentTime=sourceBounds().start;});
    video.addEventListener("error",()=>{if(version==="source")status.textContent="This browser cannot preview the original format. Switch to Export preview to play the saved clip.";});
    bindExportPreview(editor, sourcePoster(job));
    const updateTrim = () => {
      const start = Math.round(editor.elements.start.valueAsNumber*1000);
      const end = Math.round(editor.elements.end.valueAsNumber*1000);
      const total = job.metadata.duration_ms;
      const valid = start >= 0 && end <= total && end-start >= 1000 && end-start <= 300000;
      editor.elements.end.setCustomValidity(valid ? "" : "Choose 1 to 300 seconds inside the source.");
      const strip = editor.querySelector("#trim-span");
      strip.setAttribute("x", valid ? 100*start/total : 0);
      strip.setAttribute("width", valid ? 100*(end-start)/total : 0);
      editor.querySelector("#trim-length").textContent = valid ? seconds(end-start)+" seconds selected" : "Check the source range";
    };
    editor.addEventListener("input",()=>{
      updateTrim();editor.dataset.dirty="true";editor.querySelector("#edit-status").textContent="Unsaved changes · save a new copy to export";
      if(version==="source"&&Number.isFinite(sourceBounds().start)&&video.readyState>=1)video.currentTime=sourceBounds().start;
    });
    updateTrim();
  }
  bindRating(clip);
  main.querySelector("#revision")?.addEventListener("submit", async event => {
    event.preventDefault();
    const form = event.target;
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    form.querySelector("#edit-status").textContent="Saving your edited copy…";
    setMotionActivity("revision-save",true);
    try {
      const values = new FormData(form);
      const settings = formSettings(form);
      const music = form.elements.music.files[0];
      if (music) settings.music_id = await soundtrack(music);
      else if (values.has("remove_music")) settings.music_id = null;
      const result = await post(`clips/${clip.id}/revisions`, {
        start_ms: Math.round(Number(values.get("start")) * 1000),
        end_ms: Math.round(Number(values.get("end")) * 1000),
        settings,
      });
      location.hash = `${runPath(job.id)}/${result.id}`;
    } catch (error) { alertMessage(error);form.querySelector("#edit-status").textContent="Copy was not saved · your edits are still here"; }
    finally { submit.disabled = false;setMotionActivity("revision-save",false); }
  });
}
async function poll(id, clipId, token, signature = "") {
  let next = true;
  try {
    const job = await api(`jobs/${id}`);
    if (token !== turn) return;
    main.querySelector("[role=alert]").textContent = "";
    online(job.online);
    if (clipId) {
      const clip = job.clips.find(item => item.id === clipId);
      if (!clip) throw new Error("This clip could not be found.");
      if (signature !== clip.state) detail(job, clip);
      signature = clip.state;
      next = clip.state === "queued" || activeStates.has(job.state);
    } else {
      runView(job);
      next = activeStates.has(job.state);
    }
  } catch (error) {
    if (token !== turn) return;
    alertMessage(new Error(`${error.message} Checking connection again…`));
  }
  if (next && token === turn) timer = setTimeout(() => poll(id, clipId, token, signature), 1050);
}
main.addEventListener("click", async event => {
  const button = event.target.closest("button");
  if (!button || (!button.dataset.retry && button.id !== "cancel")) return;
  const [, , id, clipId] = location.hash.split("/");
  button.disabled = true;
  try {
    if (button.dataset.retry) await post(`clips/${button.dataset.retry}/retry`);
    else await post(`jobs/${id}/cancel`);
    clearTimeout(timer);
    await poll(id, clipId, ++turn);
  } catch (error) { alertMessage(error); }
  finally { button.disabled = false; }
});
function effectsHome() {
  main.innerHTML = `<div class="studio-title"><h1>Effects <em>preview.</em></h1>
    <p class="lede">Try the editing controls with sample stills. Everything here runs in this tab.</p></div>
    <section class="split effects-intro"><div id="sample-monitor">${monitor()}</div><div>
      <h2>Try a sample run</h2>
      <p>Move across the source to inspect the crop, or select Compare framing. Then start the run to step through selection and export.</p>
      <p class="field-hint motion-note" hidden>Your device has reduced motion enabled. Each control shows its end state immediately.</p>
      <a class="button primary" id="sample-launch" href="${runPath("preview-surf")}">Start sample run →</a>
    </div></section><div id="preview-history"></div>`;
  const container=main.querySelector("#sample-monitor");
  const guide=container.querySelector(".guide-switch");
  guide.onclick=()=>{
    const on=guide.getAttribute("aria-pressed")!=="true";
    guide.setAttribute("aria-pressed",String(on));
    container.querySelector(".crop-guide").hidden=!on;
  };
  main.querySelector(".motion-note").hidden=!matchMedia("(prefers-reduced-motion: reduce)").matches;
  Cinema.compare(container,()=>"9:16");
  Cinema.history(main.querySelector("#preview-history"),
    Array.from(previewSources,([id,source])=>({id,name:source.name,ready:3})));
  main.querySelector("#sample-launch").onclick = () => {
    previewStages.set("preview-surf",2);
    Cinema.tunnel();
  };
}
function previewRun(id, pick) {
  const source=previewSources.get(id);
  const options={count:3, ratio:"9:16", quality:"HD", framing:"crop"};
  const reasons=["The opening shot establishes the scene.","The middle passage isolates the action.","The final passage gives the sequence a clear ending."];
  const clips=reasons.map((reason,index)=>({
    id:"pick-"+(index+1),job:id,rank:index+1,options,reason,
    range_label:["00:03–00:11","00:19–00:27","00:37–00:45"][index],
    start_ms:[3000,19000,37000][index],end_ms:[11000,27000,45000][index],
    state:"ready",artifact:{poster:true,duration_ms:8000,width:1080,height:1920},
  }));
  const clip=clips.find(c=>c.id===pick);
  if(clip) {
    previewStages.set(id,4);
    main.innerHTML=`<a class="back" href="${runPath(id)}">← Back to sample run</a>
      <div class="heading-row"><h1>Sample pick <em>${clip.rank}.</em></h1></div>
      <section class="split section detail"><figure class="detail-screen" data-ratio="9:16"><img class="detail-video" src="${source.poster}" alt="${source.name} sample still"></figure>
      <div><h2>Clip details</h2><p>${clip.reason}</p><p class="meta">${clip.range_label} · 8 seconds · 9:16</p>
      <p>This preview uses a still. Open a generated clip to play, trim, and download your footage.</p><a class="button" href="#/">Open generator</a></div></section>`;
    Cinema.reveal(main.querySelector(".detail-video"));
    return;
  }
  let stage=previewStages.get(id) ?? 2;
  function layout() {
    runSkeleton();
    const back=main.querySelector(".back");
    back.href="#/effects";
    back.textContent="← All effects";
    const hint=document.createElement("p");
    hint.className="field-hint";
    hint.textContent="Advance the sample stages yourself. Scroll past the source to fold it into the header.";
    main.querySelector("#build-canvas").before(hint);
  }
  function render() {
    previewStages.set(id,stage);
    runView({id,name:source.name,state:stage<4?"running":"ready",stage,settings:options,
      selector:"sample",metadata:{duration_ms:48000},analyzed_ms:stage===2?16000:48000,online:true,
      clips:stage===2?[]:stage===3?clips.map(c=>({...c,state:"queued",artifact:null})):clips});
    const advance=main.querySelector("#advance-preview");
    advance.onclick=()=>{
      if(stage===4) {Cinema.dispose(); layout(); stage=2; Cinema.tunnel();}
      else stage++;
      render();
      if(stage===4) main.querySelector("#run-results").scrollIntoView({block:"start"});
      else main.querySelector("#advance-preview").focus({preventScroll:true});
    };
  }
  layout();
  render();
}
async function route(navigate = false) {
  Cinema.dispose();
  Publishing.dispose();
  MusicAssistant.dispose();
  setMotionActivity("editor",false);
  setMotionActivity("run-rendering",false);
  setMotionActivity("caption-drag",false);
  if (navigate) window.scrollTo(0,0);
  const token = ++turn;
  clearTimeout(timer);
  const [, section, id, clip] = location.hash.split("/");
  window.ClipFarmMotion?.setRoute(section || "generator");
  setMotionActivity("editor",Boolean(clip));
  main.classList.toggle("effects-preview",section==="effects");
  document.querySelector("#nav-generate").toggleAttribute("aria-current", section !== "music" && section !== "runs" && section !== "effects" && section !== "publishing");
  document.querySelector("#nav-music").toggleAttribute("aria-current", section === "music");
  document.querySelector("#nav-runs").toggleAttribute("aria-current", section === "runs");
  document.querySelector("#nav-publishing").toggleAttribute("aria-current", section === "publishing");
  document.querySelectorAll("nav [aria-current]").forEach(link => link.setAttribute("aria-current", "page"));
  refreshWorkspaceHealth();
  document.title = "ClipFarm — " + (section === "music" ? "Music Assistant" : section === "publishing" ? "Publishing" : section === "effects" ? "Effects preview" : section !== "runs" ? "Clip generator" : clip ? "Clip details" : id ? "Run" : "My runs");
  document.querySelector("#context").textContent = document.title.split(" — ")[1];
  if (section === "music") MusicAssistant.mount();
  else if (section === "publishing") {
    Publishing.mount(main, id || "library", clip);
  }
  else if (section === "effects") {
    if(previewSources.has(id)) previewRun(id,clip);
    else effectsHome();
  }
  else if (section !== "runs") generator();
  else if (id) {
    runSkeleton();
    poll(id, clip, token);
  } else {
    main.innerHTML = `<div class="heading-row archive-heading studio-hero">${studioRibbon("runs")}<div><p class="studio-eyebrow">Workspace library</p><h1>My <em>Runs</em></h1></div><a class="button primary" href="#/">${studioIcon("plus")} New run</a></div>
      <p role="alert" class="error"></p>
      <div class="history-tools archive-tools" hidden>
        <div class="studio-input">${studioIcon("search")}<input type="search" id="history-search" placeholder="Search runs…" aria-label="Search runs by name"></div>
        <select id="history-filter" aria-label="Filter runs"><option value="all">All runs</option><option value="active">Processing</option><option value="ready">Ready</option><option value="attention">Needs attention</option></select>
        <p id="history-count" class="meta" role="status"></p>
      </div>
      <section id="history" aria-label="Run list">Loading runs…</section>`;
    api("jobs").then(jobs => {
      if (token !== turn) return;
      Cinema.history(main.querySelector("#history"), jobs);
      const tools=main.querySelector(".archive-tools");
      const history=main.querySelector("#history");
      if (!jobs.length) {
        history.innerHTML=`<div class="empty archive-empty">
          <span class="studio-art" aria-hidden="true"><i></i><i></i><i></i></span>
          <h2>No runs yet</h2><p>Start a run to track progress, review clips and download your edits here.</p>
          <div class="actions"><a class="button primary" href="#/">Generate your first clips ${studioIcon("arrow")}</a>
          <a class="button" href="#/effects">Preview the 10 effects</a></div></div>`;
        return;
      }
      tools.hidden=false;
      history.before(tools);
      history.innerHTML = jobs.map(job =>
        `<div class="run-row" data-state="${escapeHTML(job.state)}"><a href="${runPath(job.id)}">${studioIcon("video",20)}${escapeHTML(job.name)}</a><span class="run-meta"><span class="run-state">${labels[job.state]}</span><span class="meta">${readySummary(job.ready, job.ready_originals, job.requested)} · ${durationLabel(JSON.parse(job.duration_json || "null"))}</span></span></div>`
      ).join("") + '<div class="results-empty" hidden>No runs match your search and filter. <button type="button">Clear filters</button></div>';
      const filter=main.querySelector("#history-filter");
      const search=main.querySelector("#history-search");
      const empty=history.querySelector(".results-empty");
      const rows=history.querySelectorAll(".run-row");
      function filterRuns() {
        const query=search.value.trim().toLowerCase();
        let count=0;
        rows.forEach((row,i)=>{
          const status=row.dataset.state;
          const match=filter.value==="all"||(filter.value==="active"?activeStates.has(status):filter.value==="attention"?["failed","partial","cancelled","no_matches"].includes(status):status==="ready");
          row.hidden=!match||!String(jobs[i].name).toLowerCase().includes(query);
          if(!row.hidden)count++;
        });
        empty.hidden=count!==0;
        main.querySelector("#history-count").textContent=`${count} of ${jobs.length} ${jobs.length===1?"run":"runs"}`;
      }
      filter.onchange=search.oninput=filterRuns;
      empty.querySelector("button").onclick=()=>{
        search.value="";filter.value="all";filterRuns();search.focus();
      };
      filterRuns();
    }).catch(error => { if (token === turn) alertMessage(error); });
  }
  if (navigate) main.focus({preventScroll:true});
}
addEventListener("hashchange", () => route(true));
function refreshWorkspaceHealth() {
  if(document.hidden)return;
  api("health").then(status=>{online(status.online);setMotionActivity("rendering",Boolean(status.rendering));}).catch(()=>online(false));
}
const workspaceHealthTimer=setInterval(refreshWorkspaceHealth,5000);
addEventListener("pagehide",()=>clearInterval(workspaceHealthTimer),{once:true});
document.addEventListener("visibilitychange",()=>{if(!document.hidden)refreshWorkspaceHealth();});
route();
