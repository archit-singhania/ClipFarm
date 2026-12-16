"""Build the local music edition, reusing every original H.264 packet."""
from pathlib import Path
import concurrent.futures, hashlib, json, shutil, subprocess, sys, tempfile
import numpy as np
from gta_batch import validate, WORK, OUT as MASTER

DEST=MASTER.with_name("gta-100-music")
ROOT=WORK.with_name('gta-remix')
LIB=WORK.with_name('music-library')
DEST.mkdir(exist_ok=True)
META=json.loads((MASTER/'Verification.json').read_text())['clips']
CAT=json.loads((ROOT/'catalog.json').read_text())
MAC=json.loads((LIB/'selected-tracks.json').read_text())
HOOK=json.loads((ROOT/'starts.json').read_text())
R=48000
N=60*R
SERIES=list(range(1,24))+list(range(64,88))+[90,91,93]
PLAYLIST="""LongNight Faster Cyberpunk feelsright MortalsHindi Phenomenon FAVELA Control
Lost MontagemToma Devil Desperate Enslaved Redemption FearlessFunk Dreams
royaltyfunk NoRival onandon feelgood dreamer Fearless2 mortals Royalty Stronger
Fearless2 feelsright NoRival Dreams FAVELA Cyberpunk Lost dreamer
Faster MortalsHindi Phenomenon Control LongNight FearlessFunk Enslaved
MontagemToma Desperate Devil Redemption onandon mortals Stronger
feelgood royaltyfunk Royalty""".split()
assert len(SERIES)==len(PLAYLIST)==50 and all(PLAYLIST.count(k)==2 for k in PLAYLIST)
MUSIC=dict(zip(SERIES,PLAYLIST))
# MacLeod catalog indices. B is Signal Vignal's Punjabi dhol instrumental.
CUES=dict(zip(sorted(set(range(1,101))-set(SERIES)),[
    1,16,3,10,2,16,17, 'B',14,16,13,6,18,11,16,18,10,
    5,11,16,18,14,1,3,5,14,0,9,2,5,1,'B',7,0,3,4,0,14,10,19,
    5,0,1,10,18,1,11,18,14,3],strict=True))
def run(args,pcm=None):
    p=subprocess.run(list(map(str,args)),input=pcm,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=200)
    if p.returncode:raise RuntimeError(p.stderr.decode(errors='replace')[-650:])
    return p.stdout
FF=['ffmpeg','-v','error','-nostdin','-xerror']
def read(f,at=0,d=60):
    raw=run(FF+['-ss',at,'-i',f,'-t',d,'-vn','-ar',R,'-ac',2,'-f','f32le','-'])
    a=np.frombuffer(raw,'<f4').reshape(-1,2)
    count=round(R*d)
    if len(a)<count-R*.1:raise ValueError((str(f),len(a)/R,d))
    return np.pad(a[:count],((0,max(0,count-len(a))),(0,0)))
def rms(a):return np.sqrt(np.mean(a*a,dtype=np.float64))
def level(a,target):return a*(10**(target/20)/max(.0001,rms(a)))
def envelope(size,seconds):
    n=min(size//2,round(R*seconds))
    ramp=np.sin(np.linspace(0,np.pi/2,n,dtype='float32'))**2
    out=np.ones(size,dtype='float32')
    out[:n]=ramp
    out[-n:]=ramp[::-1]
    return out[:,None]
def stemhash(f,which):
    return run(FF+['-i',f,'-map','0:'+which+':0','-c','copy','-f','hash','-hash','sha256','-']).decode().strip()
def dialogue(file):
    mask=np.zeros(6000,dtype=np.float32)
    def tick(t):
        h,m,s=t.replace(',','.').split(':')
        return round((int(m)*60+float(s))*100)
    for line in (MASTER/'Subtitles'/(file.stem+'.srt')).read_text().splitlines():
        if ' --> ' not in line:continue
        a,b=map(tick,line.split(' --> '))
        mask[max(a-8,0):b+16]=1
    return np.convolve(mask,np.ones(21)/21,'same')
def impact(a,at,n):
    # Low impact and a short, wide sweep at each music transition.
    rng=np.random.default_rng(n+round(at*23))
    t=np.arange(round(.61*R))/R
    l=round(at*R)
    th=2*np.pi*((48+n%8)*t+2.8*(1-np.exp(-39*t)))
    thump=.16*np.sin(th)*np.exp(-8*t)
    a[l:l+len(t)]+=thump[:,None]
    if at>.4:
        t=np.linspace(0,1,round(.36*R))
        noise=rng.normal(0,.12,(len(t),2))
        sweep=np.cumsum(noise,axis=0)
        sweep[12:]-=sweep[:-12].copy()
        a[l-len(t):l]+=sweep*(.12*t**3*np.minimum(1,(1-t)*14))[:,None]
def build(row):
    n=row['spec']['n']
    f=MASTER/row['file']
    target=DEST/f.name
    stamp=ROOT/(f.stem+'.json')
    if stamp.exists() and json.loads(stamp.read_text()).get('revision')==2 and target.exists() and json.loads(stamp.read_text())['sha256']==hashlib.sha256(target.read_bytes()).hexdigest():return
    if shutil.disk_usage(DEST).free<800*1024**2:raise RuntimeError('Low disk space')
    assert hashlib.sha256(f.read_bytes()).hexdigest()==row['sha256']
    if n in MUSIC:
        code=MUSIC[n]
        start=HOOK[code][int(n>65)]
        song=CAT[code]
        source=row['spec']['src']
        base=WORK/'sources'/(source+'.mp4')
        if not base.is_file():base=WORK/(source+'.m4a')
        game=read(base,row['source_start'])
        if rms(game)<.0001:raise ValueError('No game audio')
        music=read(ROOT/'tracks'/(code+'.mp3'),start)
        # Restore the isolated game track, keeping the engine and ambience under a single song.
        mix=level(music,-15.6)+level(game,-22.8)
        info=dict(group='Label release',artist=song['artist'],track=song['title'],link='https://ncs.io'+song['path'],credit='Music by '+song['artist']+' · '+song['title']+'\n@nocopyrightsounds #ncs · https://ncs.io'+song['path'],genre=song['genre'],offset=start,insert=0,seconds=60)
    else:
        idx=CUES[n]
        speech=row['caption_type']=='English ASR'
        mix=read(f)
        if idx=='B':
            path=ROOT/'tracks/Bhangra.m4a'
            artist='Signal Vignal'
            title='Punjab Bhangra Instrumental'
            link='https://www.youtube.com/watch?v=iwc-kMUKTvU'
            credit=artist+' · '+title+' · '+link
            genre='Bhangra'
            bpm=100
        else:
            tune=MAC[idx]
            artist,title=tune['artist'],tune['title']
            link=tune['source_url']
            path=LIB/tune['filename']
            bpm=int(tune['bpm'])
            credit=title+' by '+artist+' · Edited excerpt · '+link+' · CC BY 4.0 '+tune['license_url']
            genre='Instrumental'
        start=round(240/bpm*((3*n)%12),3)
        duration=round(240/bpm*max(3,round((11 if speech else 17)*bpm/240)),2)
        if speech:
            mask=dialogue(f)
            candidates=np.arange(20,5900-round(duration*100),50)
            cut=min(candidates,key=lambda i:np.mean(mask[i:i+round(duration*100)])+.06*mask[i])
            at=cut/100
        else:at={0:.1,1:12.4,2:26.4,3:39.65}[n%4]
        piece=read(path,start,duration)
        i=round(at*R)
        end=i+len(piece)
        blend=envelope(len(piece),.38)
        if speech:
            voiced=np.repeat(mask[cut:cut+round(duration*100)].astype('float32'),480)[:,None]
            blend*=1-.84*voiced
        mix[i:end]*=1-blend*.91
        mix[i:end]+=level(piece,-16.5 if speech else -15.7)*blend
        impact(mix,at,n)
        impact(mix,at+duration,n)
        info=dict(group='Short-form mix',artist=artist,track=title,link=link,credit=credit,genre=genre,offset=start,insert=at,seconds=duration,original=row['music'])
    mix=level(mix,-16.5 if row['caption_type']=='English ASR' else -16.0)
    mix*=envelope(len(mix),.10)
    mix[-int(.7*R):]*=np.linspace(1,0,int(.7*R),dtype=np.float32)[:,None]
    # Smooth down only extreme samples before the final limiter.
    with tempfile.TemporaryDirectory(dir=ROOT) as d:
        tmp=Path(d)/f.name
        run(FF+['-i',f,'-f','f32le','-ar',R,'-ac',2,'-i','pipe:0','-map','0:v:0','-map','1:a:0','-c:v','copy','-af','alimiter=limit=0.55:level=false:latency=true','-c:a','aac','-b:a','192k','-movflags','+faststart','-metadata','title='+row['spec']['title'],tmp],mix.astype('<f4',copy=False).tobytes())
        checks=validate(tmp)
        assert stemhash(tmp,'v')==stemhash(f,'v')
        assert stemhash(tmp,'a')!=stemhash(f,'a')
        assert -21<checks['rms_db']<-11
        checks.update(info,revision=2,file=f.name,n=n,video_identical=True,new_audio=True,sha256=hashlib.sha256(tmp.read_bytes()).hexdigest(),bytes=tmp.stat().st_size)
        tmp.replace(target)
    stamp.write_text(json.dumps(checks,ensure_ascii=False,indent=2))
    print(f.name,info['track'],checks['rms_db'],checks['peak'],flush=True)
if __name__=='__main__':
    selected=set(map(int,sys.argv[1:]))
    errors=[]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        calls={pool.submit(build,row):i for i,row in enumerate(META,1) if not selected or i in selected}
        for task in concurrent.futures.as_completed(calls):
            try:task.result()
            except Exception as e:print('FAILED',calls[task],repr(e),flush=True);errors.append(calls[task])
    if errors:sys.exit(str(errors))
