"""Add credited CC BY music while keeping the existing video bitstream intact."""
import argparse
import concurrent.futures
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import uuid

import numpy as np

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO))
from framefold import media
from framefold.storage import ROOT,db,encode
from render_cartoon_batch import OUT,SOURCES,source_file

LIB=ROOT/'music-library'
BACKUP=OUT/'.before-music'
LOCK=threading.RLock()
MIX_VERSION='music-mix-1'
PALETTES={
 'big-buck-bunny':['Monkeys Spinning Monkeys','Fluffing a Duck','Sneaky Snitch','Scheming Weasel (faster version)','The Builder','Merry Go','Carefree'],
 'sintel':['Dream Culture','At Rest','Heartbreaking','Chase Pulse','Volatile Reaction'],
 'morevna-english':['Cipher','Pixelland','Investigations','Hidden Agenda','Chase Pulse','Marty Gots a Plan'],
 'spring':['Dream Culture','At Rest','Carefree','Life of Riley','Heartbreaking'],
 'elephants-dream':['Cipher','Investigations','Hidden Agenda','Chase Pulse','At Rest'],
 'cosmos-laundromat':['Local Forecast - Elevator','Carefree','Marty Gots a Plan','Dream Culture','Monkeys Spinning Monkeys'],
 'wing-it':['Monkeys Spinning Monkeys','Fluffing a Duck','Pixelland','The Builder','Merry Go'],
 'charge':['Cipher','Chase Pulse','Volatile Reaction','Hidden Agenda','Funkorama'],
 'agent-327':['Sneaky Snitch','Investigations','Marty Gots a Plan','Hidden Agenda'],
 'hero':['Pixelland','Volatile Reaction','Cipher','Chase Pulse'],
 'glass-half':['Local Forecast - Elevator','Sneaky Snitch','Scheming Weasel (faster version)'],
 'coffee-run':['Dream Culture','Heartbreaking','Life of Riley'],
 'caminandes-3':['Monkeys Spinning Monkeys','Carefree','Fluffing a Duck'],
 'caminandes-2':['Sneaky Adventure','Sneaky Snitch','Merry Go']}

def run(args,timeout=300):
    p=subprocess.run([str(a) for a in args],capture_output=True,timeout=timeout)
    if p.returncode:raise RuntimeError(p.stderr.decode(errors='replace')[-1600:])
    return p.stdout,p.stderr.decode(errors='replace')

def stamp(t):
    h,m,s,ms=map(int,re.split('[:,]',t));return h*3600+m*60+s+ms/1000

def voice_ranges(path):
    ranges=[]
    for block in path.read_text().strip().split('\n\n'):
        a,b=block.splitlines()[1].split(' --> ');a,b=stamp(a),stamp(b)
        if ranges and a-ranges[-1][1]<1.2:ranges[-1][1]=b
        else:ranges.append([a,b])
    return [(max(0,a-.25),min(60,b+.4)) for a,b in ranges]

def audio_stats(path,ranges):
    raw,_=run(['ffmpeg','-v','error','-nostdin','-threads','1','-i',path,
        '-vn','-ac','2','-ar','48000','-f','f32le','-'],90)
    stereo=np.frombuffer(raw,dtype=np.float32).reshape(-1,2)
    a=stereo.mean(axis=1)
    mask=np.zeros(len(a),dtype=bool)
    for lo,hi in ranges:mask[int(lo*48000):int(hi*48000)]=True
    def rms(x):return round(20*math.log10(max(1e-9,float(np.sqrt(np.mean(x*x))))),2) if len(x) else None
    blocks=a[:len(a)//48000*48000].reshape(-1,48000)
    silent=int(np.sum(np.sqrt(np.mean(blocks*blocks,axis=1))<10**(-55/20)))
    return {'overall_rms_dbfs':rms(a),'commentary_rms_dbfs':rms(a[mask]),
        'between_commentary_rms_dbfs':rms(a[~mask]),'silent_one_second_blocks':silent,
        'peak_dbfs':round(20*math.log10(max(1e-9,float(np.max(np.abs(stereo))))),2)}

def video_hash(path):
    raw,_=run(['ffmpeg','-v','error','-nostdin','-i',path,'-map','0:v:0',
        '-c:v','copy','-f','hash','-hash','sha256','-'],90)
    return raw.decode().strip()

def save(state):
    with LOCK:
        p=OUT/'batch-state.tmp.json';p.write_text(json.dumps(state,indent=2));p.replace(OUT/'batch-state.json')

def remix(number,state,original,tracks,assignment):
    current=state['clips'][str(number)]
    if current.get('artifact',{}).get('music_mix_version')==MIX_VERSION:return
    if shutil.disk_usage(OUT).free<3*1024**3:raise RuntimeError('Preserve 3 GiB free disk reserve')
    record=original['clips'][str(number)]
    file=Path(record['path']);base=BACKUP/file.name
    if not base.exists():os.link(file,base)
    ranges=voice_ranges(file.with_suffix('.srt'))
    before=audio_stats(base,ranges)
    track=tracks[assignment[str(number)]]
    length=sum(int(t)*60**i for i,t in enumerate(reversed(track['length'].split(':'))))
    offset=min((number%4)*8,max(0,length-61))
    speaking='+'.join(f'clip((t-{a:.3f})/0.2,0,1)*clip(({b:.3f}-t)/0.2,0,1)' for a,b in ranges)
    # Source sound returns clearly between commentary; during speech it stays
    # low. The added music ducks under the complete foreground, not vice versa.
    graph=[
      '[0:a:0]aresample=48000,aformat=channel_layouts=stereo[base]',
      f"[1:a:0]atrim=0:60,asetpts=PTS-STARTPTS,loudnorm=I=-18:TP=-2:LRA=11,aresample=48000,aformat=channel_layouts=stereo,volume='0.8-0.72*min(1,{speaking})':eval=frame[original]",
      '[base][original]amix=inputs=2:normalize=0,asplit=2[foreground][key]',
      '[2:a:0]atrim=0:60,asetpts=PTS-STARTPTS,loudnorm=I=-19:TP=-2:LRA=7,aresample=48000,aformat=channel_layouts=stereo,volume=0.65,afade=t=in:st=0:d=0.25,afade=t=out:st=58.7:d=1.3[music]',
      '[music][key]sidechaincompress=threshold=0.15:ratio=4:attack=20:release=450:makeup=1[ducked]',
      '[foreground][ducked]amix=inputs=2:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=9:print_format=json,aresample=48000[out]']
    temp=file.with_suffix('.'+uuid.uuid4().hex+'.music.tmp.mp4')
    _,log=run(['ffmpeg','-hide_banner','-loglevel','info','-nostdin','-y','-threads','1','-i',base,
      '-threads','1','-ss',str(record['start']),'-i',source_file(record['film']),
      '-stream_loop','-1','-ss',str(offset),'-i',track['path'],
      '-filter_complex_threads','2','-filter_complex',';'.join(graph),'-map','0:v:0','-map','[out]',
      '-c:v','copy','-c:a','aac','-b:a','192k','-ar','48000','-ac','2','-t','60','-movflags','+faststart',
      '-metadata',f'title={record["title"]}',
      '-metadata',f'comment=Music: {track["title"]} by Kevin MacLeod (incompetech.com), CC BY 4.0; music edited and ducked. {track["source_url"]}',temp],300)
    info=media.probe(temp)
    if (info['width'],info['height'],info['codec'])!=(1080,1920,'h264') or abs(info['duration_ms']-60000)>100 or not info['audio']:
        raise RuntimeError('Invalid mixed export '+file.name)
    if video_hash(base)!=video_hash(temp):raise RuntimeError('Video bitstream changed '+file.name)
    after=audio_stats(temp,ranges)
    if after['silent_one_second_blocks']>0 or after['peak_dbfs']>-.25:
        raise RuntimeError('Audio level verification failed '+file.name+' '+str(after))
    loudness=re.findall(r'\{\s*"input_i".*?\}',log,re.S)
    loudness=json.loads(loudness[-1]) if loudness else {}
    music={'title':track['title'],'artist':track['artist'],'license':track['license'],
      'license_url':track['license_url'],'source_url':track['source_url'],'offset_seconds':offset,
      'changes':'Excerpt/loop, fades, normalization and foreground-dependent ducking.'}
    credit=(f'\nMusic: "{track["title"]}" — Kevin MacLeod (incompetech.com)\n'
      f'Licensed under Creative Commons Attribution 4.0: {track["license_url"]}\n'
      f'Music source: {track["source_url"]}\nChanges: excerpt/loop, fades, loudness normalization and ducking.\n')
    digest=hashlib.file_digest(temp.open('rb'),'sha256').hexdigest()
    artifact=record['artifact']|info|{'sha256':digest,'bytes':temp.stat().st_size,
      'soundtrack':True,'music_mix_version':MIX_VERSION,'music':music,'audio_before':before,
      'audio_after':after,'mix_loudness':loudness,'video_stream_copy_verified':True,
      'audio_full_decode_verified':True,'full_decode_verified':True,'verified':True}
    temp.replace(file)
    job=state['films'][record['film']]['job_id']
    appfile=ROOT/job/(record['clip_id']+'.mp4');appfile.unlink(missing_ok=True);os.link(file,appfile)
    description=record['description']+credit
    file.with_suffix('.txt').write_text(description)
    with db() as c:
        c.execute('UPDATE clips SET artifact=? WHERE id=?',(encode(artifact),record['clip_id']))
    with LOCK:
        state['clips'][str(number)]=record|{'artifact':artifact,'description':description,'music':music}
        save(state)
    print(f'MIXED {number:03d}/100 | {track["title"]} | gap RMS {before["between_commentary_rms_dbfs"]} → {after["between_commentary_rms_dbfs"]} dBFS',flush=True)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--limit',type=int,default=100)
    args=parser.parse_args()
    state=json.loads((OUT/'batch-state.json').read_text());BACKUP.mkdir(exist_ok=True)
    old=BACKUP/'original-state.json'
    if not old.exists():old.write_text(json.dumps(state,indent=2))
    original=json.loads(old.read_text())
    tracks={t['title']:t for t in json.loads((LIB/'selected-tracks.json').read_text())}
    indices={};assignment={}
    for key,r in sorted(original['clips'].items(),key=lambda x:int(x[0])):
        film=r['film'];j=indices.get(film,0);palette=PALETTES[film]
        assignment[key]=palette[j%len(palette)];indices[film]=j+1
    (LIB/'clip-music-assignment.json').write_text(json.dumps(assignment,indent=2))
    errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        tasks={pool.submit(remix,n,state,original,tracks,assignment):n for n in range(1,args.limit+1)}
        for f in concurrent.futures.as_completed(tasks):
            try:f.result()
            except Exception as exc:errors.append({'number':tasks[f],'error':str(exc)})
    state['music_mix']={'version':MIX_VERSION,'artist':'Kevin MacLeod',
       'track_count':len(set(assignment.values())),'assignment':assignment,'errors':errors}
    save(state)
    print(json.dumps({'mixed':sum(r.get('artifact',{}).get('music_mix_version')==MIX_VERSION for r in state['clips'].values()),'errors':errors}),flush=True)
    if errors:sys.exit(1)

if __name__=='__main__':main()
