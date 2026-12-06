import {AmbientLight, BoxGeometry, Color, DirectionalLight, Euler, Group, InstancedMesh, Matrix4,
  MeshBasicMaterial, MeshStandardMaterial, PerspectiveCamera, PlaneGeometry, PointLight, Quaternion,
  Scene, Vector2, Vector3, WebGLRenderer} from 'three';

// One procedural scene. It never samples user footage or participates in exports.
export function createAmbientScene(host, {onFailure=()=>{}}={}) {
  const canvas=document.createElement('canvas');
  canvas.className='ambient-canvas';canvas.setAttribute('aria-hidden','true');
  let renderer;
  try {renderer=new WebGLRenderer({canvas,alpha:true,antialias:true,powerPreference:'low-power',stencil:false,depth:true});}
  catch {throw new Error('webgl-unavailable');}
  host.append(canvas);
  const scene=new Scene(),camera=new PerspectiveCamera(32,1,.1,80),strip=new Group();
  camera.position.set(0,0,21);scene.add(strip);
  renderer.setClearColor(0,0);
  const box=new BoxGeometry(1,1,1),plane=new PlaneGeometry(1,1);
  const metal=new MeshStandardMaterial({color:0xfabb47,metalness:.65,roughness:.44,transparent:true,opacity:.17,depthWrite:false});
  const glass=new MeshStandardMaterial({color:0x454546,metalness:.1,roughness:.72,transparent:true,opacity:.20,depthWrite:false});
  const holes=new MeshBasicMaterial({color:0x171819,transparent:true,opacity:.86,depthWrite:false});
  const bars=[],panes=[],perforations=[];
  const identity=new Quaternion();
  function part(target,frame,x,y,z,w,h,d=1) {
    const local=new Matrix4().compose(new Vector3(x,y,z),identity,new Vector3(w,h,d));
    target.push(new Matrix4().multiplyMatrices(frame,local));
  }
  function frame(x,y,z,w,h,rotation,perforated=true) {
    const matrix=new Matrix4().compose(new Vector3(x,y,z),new Quaternion().setFromEuler(rotation),new Vector3(1,1,1));
    part(bars,matrix,0,h/2,0,w+.12,.075,.045);
    part(bars,matrix,0,-h/2,0,w+.12,.075,.045);
    part(bars,matrix,-w/2,0,0,.13,h,.045);
    part(bars,matrix,w/2,0,0,.13,h,.045);
    part(panes,matrix,0,0,-.03,w-.15,h-.12);
    if(perforated)for(const side of [-1,1])for(const row of [-.34,-.11,.11,.34])
      part(perforations,matrix,side*w/2,row*h,.028,.065,.12,.012);
  }
  for(let i=0;i<18;i++) {
    const u=i/17;
    frame((u-.5)*22,2.65+Math.sin(u*Math.PI)*1.15,-.7-Math.cos(u*Math.PI)*1.2,1.0,1.55,
      new Euler(-.43,(u-.5)*.7,.09*Math.cos(u*Math.PI)));
  }
  frame(-7.4,-1.9,-3,2.35,1.35,new Euler(.18,.42,-.25),false);
  frame(7.6,-2.3,-4,2.7,1.55,new Euler(-.18,-.4,.24),false);
  function instances(geometry,material,matrices) {
    const mesh=new InstancedMesh(geometry,material,matrices.length);
    matrices.forEach((matrix,index)=>mesh.setMatrixAt(index,matrix));
    mesh.instanceMatrix.needsUpdate=true;mesh.computeBoundingSphere();strip.add(mesh);return mesh;
  }
  const meshes=[instances(box,metal,bars),instances(plane,glass,panes),instances(box,holes,perforations)];
  const ambient=new AmbientLight(0xffffff,1.4),key=new DirectionalLight(0xffd183,2.3);
  key.position.set(-3,7,8);
  const rim=new PointLight(0xffffff,15,35,2);rim.position.set(8,3,8);
  scene.add(ambient,key,rim);
  let disposed=false,running=false,raf=0,last=0,elapsed=0,lastPaint=0,frames=0,dpr=1;
  let quality=1,fps=30,slow=0,qualityStep=0,lost=false,pointer={x:0,y:0},target={x:0,y:0};
  const sizes=new Vector2(),cpu=[];
  const fine=matchMedia('(hover: hover) and (pointer: fine)');
  function render() {
    if(disposed||lost)return;
    const start=performance.now();renderer.render(scene,camera);frames++;lastPaint=performance.now();
    const duration=lastPaint-start;
    if(frames>5){cpu.push(duration);if(cpu.length>10000)cpu.shift();}
    slow=duration>8?slow+1:Math.max(0,slow-2);
    if(slow>60) {
      slow=0;
      if(qualityStep===0){qualityStep=1;quality=.7;fps=24;resize();}
      else onFailure('performance');
    }
  }
  function resize() {
    if(disposed)return;
    const width=Math.max(1,innerWidth),height=Math.max(1,innerHeight);
    dpr=Math.min(devicePixelRatio||1,1.25,Math.sqrt(1000000/(width*height)))*quality;
    renderer.setPixelRatio(dpr);renderer.setSize(width,height,false);
    camera.aspect=width/height;camera.updateProjectionMatrix();
    if(!running)render();
  }
  function tick(now) {
    raf=0;if(!running||disposed)return;
    if(!last)last=now;
    const delta=now-last;
    if(delta>=1000/fps-.5) {
      elapsed+=Math.min(delta,100)/1000;last=now;
      pointer.x+=(target.x-pointer.x)*.04;pointer.y+=(target.y-pointer.y)*.04;
      strip.rotation.set(.025*Math.sin(elapsed*.16)+pointer.y*.008,.04*Math.sin(elapsed*.14)+pointer.x*.012,-.19+.012*Math.sin(elapsed*.19));
      strip.position.x=pointer.x*.06;
      render();
    }
    if(running&&!disposed)raf=requestAnimationFrame(tick);
  }
  function pause() {running=false;if(raf)cancelAnimationFrame(raf);raf=0;last=0;}
  function start() {if(disposed||lost||running)return;running=true;last=0;raf=requestAnimationFrame(tick);}
  function theme() {
    const css=getComputedStyle(document.body);
    const color=(name,fallback)=>{try{return new Color(css.getPropertyValue(name).trim()||fallback);}catch{return new Color(fallback);}};
    metal.color.copy(color('--action','#fabb47'));
    glass.color.copy(color('--strong','#454546'));
    holes.color.copy(color('--canvas','#171819'));
    key.color.copy(color('--accent-text','#ffd183'));
    if(!running)render();
  }
  function move(event) {if(fine.matches){target.x=Math.max(-1,Math.min(1,event.clientX/innerWidth*2-1));target.y=Math.max(-1,Math.min(1,event.clientY/innerHeight*2-1));}}
  function leave(event) {if(!event.relatedTarget)target={x:0,y:0};}
  function contextLost(event) {event.preventDefault();lost=true;pause();onFailure('context-lost');}
  canvas.addEventListener('webglcontextlost',contextLost);
  addEventListener('resize',resize,{passive:true});addEventListener('pointermove',move,{passive:true});document.addEventListener('pointerout',leave,{passive:true});
  strip.rotation.z=-.19;
  resize();theme();
  return {
    start,pause,setTheme:theme,
    snapshot() {
      renderer.getDrawingBufferSize(sizes);
      const sorted=[...cpu].sort((a,b)=>a-b);
      return {actual:{renderedFrames:frames,running,initialized:!disposed&&!lost,drawCalls:renderer.info.render.calls,
        triangles:renderer.info.render.triangles,width:sizes.x,height:sizes.y,dpr,pixels:sizes.x*sizes.y,
        cpuP95Ms:sorted.length?sorted[Math.min(sorted.length-1,Math.floor(sorted.length*.95))]:0,
        cpuSamples:cpu.length,lastFrameAt:lastPaint,frameRateLimit:fps,quality}};
    },
    dispose() {
      if(disposed)return;pause();disposed=true;
      canvas.removeEventListener('webglcontextlost',contextLost);
      removeEventListener('resize',resize);removeEventListener('pointermove',move);document.removeEventListener('pointerout',leave);
      meshes.forEach(mesh=>mesh.dispose());box.dispose();plane.dispose();metal.dispose();glass.dispose();holes.dispose();
      renderer.dispose();if(!lost)renderer.forceContextLoss();canvas.remove();
    }
  };
}
