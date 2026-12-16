"""Render and validate local, owner-independent GTA VI review files. No posting APIs."""
import concurrent.futures, csv, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from functools import lru_cache
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from framefold import captions
from gta_score import SCORES

WORK=ROOT/'data/gta-work'
OUT=ROOT/'data/exports/gta-100'
OUT.mkdir(exist_ok=True,parents=True)
SOURCES={r['id']:r for f in WORK.glob('*.jsonl') for s in f.read_text().splitlines() if (r:=json.loads(s)).get('upload_date')}
OFFSETS={'0a8s4R9Nltg':1200,'0a8s4R9Nltg-b':1920,'0a8s4R9Nltg-c':2670,'k-nWwr9U9hU':2110,'k-nWwr9U9hU-b':2830,'k-nWwr9U9hU-c':3550}
OFFSETS.update({'0a8s4R9Nltg-d':385,'0a8s4R9Nltg-e':2010,'0a8s4R9Nltg-f':2790,'k-nWwr9U9hU-d':260,'k-nWwr9U9hU-e':3690})
OFFSETS['ZUkweRGaoxA']=2610
PALETTE=['#FFD54C','#4FF4F0','#FF86BB','#B6FF59']
def command(cmd,**kwargs):
    r=subprocess.run([str(x) for x in cmd],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=700,**kwargs)
    if r.returncode: raise RuntimeError(r.stderr.decode(errors='replace')[-1100:])
    return r.stdout

@lru_cache(None)
def words(slug):
    events=json.loads((WORK/(slug+'.en-orig.json3')).read_text())['events']
    result=[]
    for event in events:
        base=event['tStartMs']
        parts=event.get('segs',[])
        for idx,seg in enumerate(parts):
            ts=base+seg.get('tOffsetMs',0)
            clean=re.sub(r'\[\s*_+\s*\]','•••',seg['utf8']).replace('>>','').strip()
            clean=re.sub(r'\[.*?\]','',clean).strip()
            if not clean:continue
            duration=parts[idx+1].get('tOffsetMs',0)-seg.get('tOffsetMs',0) if idx+1<len(parts) else 350
            for i,word in enumerate(clean.split()):
                result.append((ts+int(i*max(0,min(200,duration/len(clean.split())))),word))
    return sorted(result,key=lambda w:w[0])

def subtitles(slug,offset):
    tokens=[(t-offset,w) for t,w in words(slug) if offset<=t<offset+59850]
    groups=[];group=[]
    for t,w in tokens:
        if group and (t-group[-1][0]>490 or len(group)>=5 or sum(len(j[1])+1 for j in group)+len(w)>25 or group[-1][1].endswith(('.','!','?',','))):
            groups.append(group);group=[]
        group.append((t,w))
    if group:groups.append(group)
    result=[]
    for i,g in enumerate(groups):
        end=min(60000,groups[i+1][0][0] if i+1<len(groups) else 60000,max(g[0][0]+660,g[-1][0]+510))
        text=' '.join(w for _,w in g)
        if end-g[0][0]<110:continue
        result.append((g[0][0],end,text,g))
    return result

def cues(item,offset):
    if item['src'] in OFFSETS:
        return subtitles(item['src'][:11],round(offset*1000))
    return [(t,t+3350,s,[]) for s,t in zip(item['lines'],[160,12500,26500,39800,53100])]
def overlays(lines):
    result=[]
    for start,end,text,tokens in lines:
        if not tokens:
            result.append((start,end,text.upper(),max(text.upper().split(),key=lambda s:len(s.strip('?!.,')))))
        else:
            for i,(a,w) in enumerate(tokens):
                b=tokens[i+1][0] if i<len(tokens)-1 else end
                if b>a:result.append((a,b,text.upper(),w.upper()))
    return result
def clock(ms):
    return f"00:{ms//60000:02}:{ms//1000%60:02},{ms%1000:03}"

def validate(file):
    probe=json.loads(command(['ffprobe','-v','error','-show_entries','stream=codec_name,width,height,duration,nb_frames,channels','-of','json',file]))
    video,audio=probe['streams']
    assert (video['width'],video['height'],video['codec_name'],int(video['nb_frames']))==(1080,1920,'h264',1800),probe
    assert audio['codec_name']=='aac' and audio['channels']==2 and abs(float(audio['duration'])-60)<.16,probe
    raw=command(['ffmpeg','-v','error','-xerror','-nostdin','-i',file,'-vn','-ar','16000','-ac','1','-f','f32le','-'])
    mono=np.frombuffer(raw,dtype='<f4')
    powers=np.sqrt(np.mean(mono[:59*16000].reshape(-1,16000)**2,axis=1))
    assert min(powers)>.0005 and np.max(np.abs(mono))<1.001,(min(powers),max(abs(mono)))
    return dict(duration=round(float(video['duration']),3),dimensions=[1080,1920],frames=1800,peak=round(float(np.max(np.abs(mono))),4),rms_db=round(float(10*np.log10((mono**2).mean())),2),audio='AAC stereo')
def render(item):
    n,slug,ss,song=item['n'],item['src'],item['start'],item['song']
    # These shots switch into an in-game widescreen view partway through.
    # Reframe the whole shot before compositing text to avoid a visible zoom.
    if n in {19,20,21,22,46,50,55,63,88}:
        item=dict(item,reframe='cinematic')
    original=SOURCES[slug[:11]]
    if 'Creative Commons Attribution' not in str(original.get('license')):raise ValueError(slug)
    path=WORK/'sources'/(slug+'.mp4')
    offset=ss+OFFSETS.get(slug,0)
    base='GTA-VI-'+str(n).zfill(3)
    out=OUT/(base+'.mp4')
    marker=WORK/(base+'.json')
    if out.is_file() and marker.is_file() and json.loads(marker.read_text())['spec']==item:return
    if shutil.disk_usage(OUT).free<2900*1024**2:raise RuntimeError('Insufficient free working space')
    # Some YouTube sections have a truncated audio stream. Seek the independent track
    # in the original recording's timebase and require audio through the full cut.
    def duration(p,stream):
        return float(command(['ffprobe','-v','error','-select_streams',stream,'-show_entries','stream=duration','-of','csv=p=0',p]))
    separate=[]
    if not path.is_file():
        path=next((WORK/'sources').glob(slug+'.f399.mp4*'))
        # A growing progressive MP4 announces the final duration before it has arrived.
        # Require a frame past the planned cut before starting.
        if not command(['ffmpeg','-v','error','-threads',2,'-ss',ss+60.1,'-i',path,'-frames:v',1,'-vf','scale=2:2','-f','rawvideo','-']):
            raise ValueError('Source still arriving '+slug)
        separate=True
    source_duration=duration(path,'v:0')
    if separate or duration(path,'a:0')<ss+59.98:
        soundtrack=WORK/(slug[:11]+'.m4a')
        if duration(soundtrack,'a:0')<offset+59.98:raise ValueError('Incomplete original audio')
        separate=['-ss',offset,'-t',60.1,'-i',soundtrack]
    if ss+60>source_duration+.01:raise ValueError((slug,ss,source_duration))
    lines=cues(item,offset)
    if not lines:raise ValueError('No subtitles '+base)
    music,bpm,*_=SCORES[song]
    score=WORK/'scores'/(music+'.wav')
    start=time.time()
    speech=slug in OFFSETS
    style=captions.caption_style({'preset':'bold','size':6.8 if speech else 7.5,'outline':5,'shadow':3,'position':'middle','highlight_colors':PALETTE[n%4:]+PALETTE[:n%4]})
    with tempfile.TemporaryDirectory(dir=WORK) as td:
        dest=Path(td)/'output.mp4'
        args=captions.overlay_inputs(overlays(lines),Path(td),1080,1920,60,style)
        # Position the captions just above the action. Keep the full-height game image edge-to-edge.
        video='[0:v]fps=30,crop=trunc(ih*9/32)*2:ih:(iw-ow)/2:0,scale=1080:1920:flags=bicubic,setsar=1,format=yuv420p[game];[game][1:v]overlay=0:870-h/2:eof_action=pass,format=yuv420p[v]'
        if item.get('reframe'):
            video=video.replace('trunc(ih*9/32)*2:ih:(iw-ow)/2:0','trunc(ih*0.87*9/32)*2:trunc(ih*0.87/2)*2:(iw-ow)/2:(ih-oh)/2')
        if slug=='ZUkweRGaoxA':
            # Recover shadow detail in this night stream without lifting the caption layer.
            video=video.replace('setsar=1,','setsar=1,eq=gamma=1.23:gamma_weight=0.85,')
        trackgain=0.16 if speech else 0.36
        gamegain=1.0 if speech else 0.55
        audio=f'[0:a]atrim=duration=60,asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,highpass=f=55,dynaudnorm=f=180:g=9:p=0.85:m=10:r=0.155:b=1,volume={gamegain},apad=whole_dur=60,asplit=2[gameaudio][key];[2:a]aresample=48000,volume={trackgain},atrim=duration=60,asetpts=PTS-STARTPTS[bed];[bed][key]sidechaincompress=threshold=0.06:ratio=3:attack=14:release=380[ducked];[gameaudio][ducked]amix=inputs=2:normalize=0:duration=first,volume=1.55,alimiter=limit=0.53:level=false:latency=true,afade=t=in:d=0.12,afade=t=out:st=59.25:d=0.75[a]'
        if separate:audio=audio.replace('[0:a]','[3:a]')
        command(['ffmpeg','-v','error','-nostdin','-hwaccel','videotoolbox','-threads','3','-ss',ss,'-t',60.1,'-i',path,*args,'-ss',round(240/bpm*(n%6),4),'-i',score,*separate,'-filter_complex_threads','2','-filter_complex',video+';'+audio,'-map','[v]','-map','[a]','-t','60','-c:v','h264_videotoolbox','-b:v','4200k','-maxrate','6100k','-bufsize','8500k','-pix_fmt','yuv420p','-c:a','aac_at','-b:a','160k','-ar','48000','-ac','2','-movflags','+faststart','-metadata','title='+item['title'],dest])
        info=validate(dest)
        digest=hashlib.sha256(dest.read_bytes()).hexdigest()
        dest.replace(out)
    (WORK/(base+'.srt')).write_text('\n'.join(f'{idx}\n{clock(a)} --> {clock(b)}\n{text}\n' for idx,(a,b,text,_) in enumerate(lines,1)))
    info.update(spec=item,music=music,sha256=digest,file=out.name,bytes=out.stat().st_size,caption_count=len(lines),source=original['webpage_url'],creator=original['channel'],source_title=original['title'],source_start=offset,license=original['license'],caption_type='English ASR' if speech else 'original editorial',render_seconds=round(time.time()-start,1))
    marker.write_text(json.dumps(info,indent=2,ensure_ascii=False))
    print(base,slug,music,info['caption_count'],info['rms_db'],info['render_seconds'],flush=True)

def jobs():
    records=[]
    for s in (WORK/'plan.txt').read_text().splitlines():
        if not s.strip() or s.startswith('#'):continue
        key,*lines=s.split('|')
        n,slug,ss,song=key.split()
        if slug not in OFFSETS:assert len(lines)==5,s
        records.append(dict(n=int(n),src=slug,start=float(ss),song=int(song),title=lines[0],lines=lines))
    assert len(records)==len({r['n'] for r in records})
    for i,x in enumerate(records):
        for y in records[i+1:]:
            if x['src'][:11]==y['src'][:11]:
                assert abs(x['start']+OFFSETS.get(x['src'],0)-y['start']-OFFSETS.get(y['src'],0))>=59.99,(x,y)
    return records
if __name__=='__main__':
    records=jobs()
    targets=[r for r in records if not sys.argv[1:] or str(r['n']) in sys.argv or r['src'] in sys.argv]
    failures=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=int(os.environ.get('GTA_PARALLEL','2'))) as pool:
        tasks={pool.submit(render,r):r for r in targets}
        for task in concurrent.futures.as_completed(tasks):
            try:task.result()
            except Exception as e:failures.append(tasks[task]['n']);print('FAILED',failures[-1],str(e)[:750],flush=True)
    if failures:sys.exit('Failed clips '+str(failures))
