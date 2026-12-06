"use strict";
// This controller belongs to the shell, not to any disposable route.
window.ClipFarmMotion=(()=>{
  const preferenceKey='clipfarm-motion',featureKey='clipfarm-ambient-enabled';
  const query=new URLSearchParams(location.search),sessionDisabled=query.get('ambient')==='off'||query.has('classic');
  const reduced=matchMedia('(prefers-reduced-motion: reduce)'),forced=matchMedia('(forced-colors: active)'),fine=matchMedia('(pointer: fine)');
  const activities=new Set(),listeners=new Set();
  let preference=read(preferenceKey,'auto'),enabled=read(featureKey,'true')!=='false';
  if(!['auto','reduced','off'].includes(preference))preference='auto';
  let route=location.hash,host,control,scene=null,modulePromise=null,status='static',fallbackReason=null;
  let moduleLoads=0,rendererInitCount=0,loadToken=0,idle=null,windowInactive=false,booted=false,destroyed=false,lastScene=null;
  function read(key,fallback){try{return localStorage.getItem(key)??fallback;}catch{return fallback;}}
  function write(key,value){try{localStorage.setItem(key,value);}catch{}}
  function effectiveMode(){return preference==='off'||forced.matches?'off':preference==='reduced'||reduced.matches?'reduced':'auto';}
  function desktop(){return innerWidth>=900&&fine.matches&&(document.body?.clientWidth||innerWidth)>=800;}
  function reasons(){
    const all=[...activities];
    if(document.hidden)all.push('hidden');
    if(windowInactive)all.push('inactive-window');
    if([...document.querySelectorAll('dialog[open],[aria-modal="true"]:not([hidden])')].some(node=>node.getClientRects().length))all.push('dialog');
    if(document.querySelector('#theme-picker:not([hidden])'))all.push('appearance-menu');
    if([...document.querySelectorAll('video')].some(v=>!v.paused&&!v.ended))all.push('video-playback');
    const focus=document.activeElement;
    if(focus?.matches('input,textarea,select,[contenteditable="true"]')&&!focus.closest('.header-actions'))all.push('form-editing');
    if(/(?:^|\/)publishing\/(?:compose|batch)/.test(route.replace(/^#/,'').replace(/^\//,'')))all.push('post-editing');
    return [...new Set(all)];
  }
  function eligible(){return enabled&&!sessionDisabled&&effectiveMode()==='auto'&&desktop()&&!fallbackReason&&!destroyed;}
  function snapshot(){return Object.freeze({preference,effectiveMode:effectiveMode(),ambientEnabled:enabled&&!sessionDisabled,desktop:desktop(),reasons:reasons(),route,
    status,fallbackReason,moduleLoads,rendererInitCount,canvasCount:document.querySelectorAll('#ambient-background canvas').length,
    running:!!scene?.snapshot().actual.running,scene:scene?.snapshot()||lastScene});}
  function announce(){const value=snapshot();listeners.forEach(fn=>fn(value));document.dispatchEvent(new CustomEvent('clipfarm:motionchange',{detail:value}));}
  function releaseScene(){if(scene){scene.pause();lastScene=scene.snapshot();scene.dispose();lastScene.actual.initialized=false;scene=null;}if(host)host.dataset.renderer='static';}
  function fail(reason){fallbackReason=reason;status='fallback';loadToken++;releaseScene();announce();}
  async function mount(){
    idle=null;if(!eligible()||reasons().length||scene)return;
    const token=++loadToken;status='loading';announce();
    try{
      if(!modulePromise)modulePromise=import('/ambient.bundle.js').then(module=>{moduleLoads++;return module;});
      const module=await modulePromise;
      if(token!==loadToken)return;
      if(!eligible()||reasons().length||scene){status=scene?'ready':'static';announce();return;}
      scene=module.createAmbientScene(host,{onFailure:fail});rendererInitCount++;host.dataset.renderer='webgl';status='ready';
      reconcile();
    }catch(error){if(token===loadToken)fail(error?.message==='webgl-unavailable'?'webgl-unavailable':'module-or-renderer');}
  }
  function cancelIdle(){if(idle!==null){if('cancelIdleCallback'in window)cancelIdleCallback(idle);else clearTimeout(idle);idle=null;}}
  function reconcile(){
    if(!booted||destroyed)return;
    const mode=effectiveMode();document.documentElement.dataset.motion=mode;
    if(control)control.value=preference;
    if(!eligible()){
      cancelIdle();loadToken++;releaseScene();status=fallbackReason?'fallback':'static';
    }else if(reasons().length){cancelIdle();if(status==='loading')loadToken++;scene?.pause();status=scene?'ready':'static';}
    else if(scene){scene.start();status='ready';}
    else if(idle===null&&status!=='loading'){
      idle='requestIdleCallback'in window?requestIdleCallback(mount,{timeout:1800}):setTimeout(mount,250);
    }
    announce();
  }
  function finishDecorations(){if(effectiveMode()!=='auto')for(const animation of document.getAnimations())try{animation.finish();}catch{animation.cancel();}}
  function setPreference(value){if(!['auto','reduced','off'].includes(value))return;preference=value;write(preferenceKey,value);finishDecorations();reconcile();}
  function setActivity(key,value){key=String(key);const had=activities.has(key);if(value)activities.add(key);else activities.delete(key);if(had!==activities.has(key))reconcile();}
  function setRoute(value){const next=String(value||'');if(next!==route){route=next;reconcile();}}
  function setAmbientEnabled(value){enabled=Boolean(value);write(featureKey,String(enabled));if(enabled)fallbackReason=null;reconcile();}
  const observer=new MutationObserver(()=>reconcile());
  const themeObserver=new MutationObserver(()=>{scene?.setTheme();});
  function onVisibility(){reconcile();}
  function onFocus(){windowInactive=false;reconcile();}
  function onBlur(){windowInactive=true;reconcile();}
  function onMedia(){reconcile();}
  function onFocusOut(){queueMicrotask(onMedia);}
  function onPreference(){finishDecorations();reconcile();}
  function onHash(){setRoute(location.hash);}
  function onStorage(event){if(event.key===preferenceKey){const value=read(preferenceKey,'auto');preference=['auto','reduced','off'].includes(value)?value:'auto';onPreference();}if(event.key===featureKey){enabled=read(featureKey,'true')!=='false';reconcile();}}
  function boot(){
    if(booted||destroyed)return;booted=true;
    host=document.getElementById('ambient-background');
    if(!host){host=document.createElement('div');host.id='ambient-background';host.setAttribute('aria-hidden','true');document.body.prepend(host);}
    host.dataset.renderer='static';
    if(query.has('classic'))host.hidden=true;
    const actions=document.querySelector('.header-actions');
    if(actions&&!document.getElementById('motion-select')){
      const label=document.createElement('label');label.className='motion-control';
      const name=document.createElement('span');name.className='sr-only';name.textContent='Motion preference';
      control=document.createElement('select');control.id='motion-select';control.setAttribute('aria-label','Motion preference');
      for(const [value,text] of [['auto','Motion: Auto'],['reduced','Motion: Reduced'],['off','Motion: Off']]){const option=document.createElement('option');option.value=value;option.textContent=text;control.append(option);}
      control.value=preference;control.addEventListener('change',()=>setPreference(control.value));label.append(name,control);actions.insertBefore(label,document.getElementById('theme-button'));
    }
    observer.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['open','aria-modal','hidden']});
    themeObserver.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
    document.addEventListener('visibilitychange',onVisibility);document.addEventListener('focusin',onMedia);document.addEventListener('focusout',onFocusOut);
    for(const event of ['play','pause','ended','emptied'])document.addEventListener(event,onMedia,true);
    addEventListener('focus',onFocus);addEventListener('blur',onBlur);addEventListener('resize',onMedia,{passive:true});addEventListener('hashchange',onHash);addEventListener('storage',onStorage);
    for(const query of [reduced,forced,fine])query.addEventListener('change',onPreference);
    reconcile();
  }
  const api={setPreference,setActivity,setRoute,setAmbientEnabled,snapshot,
    allowsEffects:()=>effectiveMode()==='auto'&&!document.hidden,
    subscribe(fn){listeners.add(fn);fn(snapshot());return()=>listeners.delete(fn);},
    dispose(){destroyed=true;loadToken++;cancelIdle();releaseScene();observer.disconnect();themeObserver.disconnect();listeners.clear();
      document.removeEventListener('visibilitychange',onVisibility);document.removeEventListener('focusin',onMedia);document.removeEventListener('focusout',onFocusOut);
      for(const event of ['play','pause','ended','emptied'])document.removeEventListener(event,onMedia,true);
      removeEventListener('focus',onFocus);removeEventListener('blur',onBlur);removeEventListener('resize',onMedia);removeEventListener('hashchange',onHash);removeEventListener('storage',onStorage);
      for(const query of [reduced,forced,fine])query.removeEventListener('change',onPreference);
    }};
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot,{once:true});else boot();
  return Object.freeze(api);
})();
