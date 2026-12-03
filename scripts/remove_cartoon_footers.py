"""Restore original picture behind the burned credit footer; preserve mixed audio."""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import uuid

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO))
from framefold import media
from framefold.storage import ROOT,db,encode
from render_cartoon_batch import OUT,source_file

LOCK=threading.RLock()

def run(args,timeout=900):
    p=subprocess.run([str(a) for a in args],capture_output=True,timeout=timeout)
    if p.returncode:raise RuntimeError(p.stderr.decode(errors='replace')[-2000:])
    return p.stdout

def audio_hash(path):
    return run(['ffmpeg','-v','error','-nostdin','-i',path,'-map','0:a:0',
        '-c:a','copy','-f','hash','-hash','sha256','-'],120).decode().strip()

def save(state):
    with LOCK:
        p=OUT/'batch-state.footer.tmp.json';p.write_text(json.dumps(state,indent=2));p.replace(OUT/'batch-state.json')

def remove(number,state):
    record=state['clips'][str(number)]
    if record['artifact'].get('footer_removed'):return
    if shutil.disk_usage(OUT).free<3*1024**3:raise RuntimeError('Preserve 3 GiB free disk reserve')
    assert record['artifact']['framing_applied']=='crop','Reconstruct tracking before editing this source'
    file=Path(record['path']);temp=file.with_suffix('.'+uuid.uuid4().hex+'.footer.tmp.mp4')
    film=state['films'][record['film']]
    w,h,x,y=film['active_crop'];cw=2*int(min(w,h*9/16)/2)
    # Match the original render's crop, scaling, FPS, and seek exactly. Only
    # y=1736..1864 is restored; the lowest subtitle is well above this band.
    clean=f'crop={w}:{h}:{x}:{y},crop={cw}:{h}:(iw-ow)/2:0,scale=1080:1920,fps=30,setsar=1,crop=1080:128:0:1736'
    graph=f'[1:v]{clean}[clean];[0:v][clean]overlay=0:1736,format=yuv420p[out]'
    run(['ffmpeg','-v','error','-nostdin','-y','-threads','2','-i',file,
        '-threads','2','-ss',str(record['start']),'-i',source_file(record['film']),
        '-filter_complex_threads','2','-filter_complex',graph,'-map','[out]','-map','0:a:0',
        '-t','60','-c:v','h264_videotoolbox','-b:v','3500k','-maxrate','5000k','-bufsize','7000k',
        '-pix_fmt','yuv420p','-c:a','copy','-movflags','+faststart',temp])
    info=media.probe(temp)
    assert (info['width'],info['height'],info['codec'])==(1080,1920,'h264')
    assert abs(info['duration_ms']-60000)<=100 and info['audio']
    before=audio_hash(file);after=audio_hash(temp)
    assert before==after,'Mixed audio changed'
    run(['ffmpeg','-v','error','-xerror','-nostdin','-threads','2','-i',temp,
        '-map','0:v:0','-map','0:a:0','-f','null','-'],300)
    artifact=record['artifact']|info|{'sha256':hashlib.file_digest(temp.open('rb'),'sha256').hexdigest(),
        'bytes':temp.stat().st_size,'footer_removed':True,'footer_restore_band':[0,1736,1080,128],
        'audio_stream_copy_verified':True,'audio_stream_sha256':after,'video_stream_copy_verified':False,
        'full_decode_verified':True}
    temp.replace(file)
    appfile=ROOT/film['job_id']/(record['clip_id']+'.mp4');appfile.unlink(missing_ok=True);os.link(file,appfile)
    poster=file.with_suffix('.jpg')
    run(['ffmpeg','-v','error','-nostdin','-y','-ss','26','-i',file,'-frames:v','1',
        '-vf','scale=270:480',poster],60)
    appposter=appfile.with_suffix('.jpg');appposter.unlink(missing_ok=True);os.link(poster,appposter)
    with db() as c:c.execute('UPDATE clips SET artifact=? WHERE id=?',(encode(artifact),record['clip_id']))
    with LOCK:
        state['clips'][str(number)]=record|{'artifact':artifact}
        save(state)
    print(f'CLEAN {number:03d}/100 | footer removed | audio bit-identical',flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument('--limit',type=int,default=100);p.add_argument('--workers',type=int,default=2);args=p.parse_args()
    state=json.loads((OUT/'batch-state.json').read_text());errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks={pool.submit(remove,n,state):n for n in range(1,args.limit+1)}
        for task in concurrent.futures.as_completed(tasks):
            try:task.result()
            except Exception as exc:
                errors.append({'number':tasks[task],'error':str(exc)});print('FAILED '+str(errors[-1]),flush=True)
    state['footer_edit']={'removed':sum(r['artifact'].get('footer_removed',False) for r in state['clips'].values()),'errors':errors}
    save(state);print(json.dumps(state['footer_edit']),flush=True)
    if errors:sys.exit(1)

if __name__=='__main__':main()
