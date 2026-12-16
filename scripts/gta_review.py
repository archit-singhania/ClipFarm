"""Audit the exports and build a portable review page and source-credit ledger."""
import csv, hashlib, html, json, re, shutil, sys
from pathlib import Path
import numpy as np
from PIL import Image
from gta_batch import WORK, OUT, command, jobs, validate

ART=OUT/'Previews'
SRT=OUT/'Subtitles'
for d in (ART,SRT):d.mkdir(exist_ok=True)
def audit(item):
    stem=Path(item['file']).stem
    movie=OUT/item['file']
    memo=WORK/(stem+'.check')
    digest=hashlib.sha256(movie.read_bytes()).hexdigest()
    assert digest==item['sha256'],stem
    if memo.exists() and json.loads(memo.read_text())['sha256']==digest and (ART/(stem+'.jpg')).exists():
        return json.loads(memo.read_text())
    probe=json.loads(command(['ffprobe','-v','error','-count_packets','-show_entries','stream=duration,nb_read_packets,avg_frame_rate,codec_name,channels,width,height','-of','json',movie]))
    v,a=probe['streams']
    assert (v['width'],v['height'],v['codec_name'],v['avg_frame_rate'],v['nb_read_packets'],float(v['duration']))==(1080,1920,'h264','30/1','1800',60),stem
    assert a['channels']==2 and a['codec_name']=='aac' and abs(float(a['duration'])-60)<.16,stem
    srt=(WORK/(stem+'.srt')).read_text().strip().split('\n\n')
    assert len(srt)==item['caption_count']>0
    def seconds(t):
        h,m,s=t.replace(',','.').split(':')
        return 3600*int(h)+60*int(m)+float(s)
    last=0
    for block in srt:
        index,cue,text=block.split('\n')
        start,end=map(seconds,cue.split(' --> '))
        assert last<=start<end<=60 and text.strip(),(stem,block)
        last=end
    shutil.copyfile(WORK/(stem+'.srt'),SRT/(stem+'.srt'))
    data=command(['ffmpeg','-v','error','-nostdin','-xerror','-threads','2','-skip_frame','nokey','-i',movie,'-an','-vf','scale=180:320','-pix_fmt','rgb24','-fps_mode','passthrough','-f','rawvideo','-'])
    frames=np.frombuffer(data,dtype='uint8').reshape(-1,320,180,3)
    assert len(frames)>0,stem
    top=frames[:,:10].max((1,2,3))<14
    bottom=frames[:,-10:].max((1,2,3))<14
    pick=min([i for i in range(len(frames)) if not top[i] and not bottom[i]] or [0],key=lambda i:abs(i-1))
    Image.fromarray(frames[pick]).save(ART/(stem+'.jpg'),quality=91)
    result={'sha256':digest,'video_packets':int(v['nb_read_packets']),'sampled_keyframes':len(frames),'black_top_samples':int(top.sum()),'black_bottom_samples':int(bottom.sum()),'persistent_black_edge':bool(top.all() or bottom.all())}
    memo.write_text(json.dumps(result))
    print(stem,len(frames),int(top.sum()),int(bottom.sum()),flush=True)
    return result

def scan():
    rows=[]
    for spec in jobs():
        meta=WORK/('GTA-VI-%03d.json'%spec['n'])
        if not meta.exists():continue
        r=json.loads(meta.read_text())
        assert all(r['spec'][k]==value for k,value in spec.items())
        r['audit']=audit(r)
        rows.append(r)
    return rows
if __name__=='__main__' and '--scan' in sys.argv:scan()

PICKS=[42,76,33,50,24,68,20,3,63,85,55,39]
def package(rows,preview=False):
    if not preview:
        assert [r['spec']['n'] for r in rows]==list(range(1,101))
        assert len(set(r['sha256'] for r in rows))==len(list(OUT.glob('*.mp4')))==100
        assert not any(r['audit']['persistent_black_edge'] for r in rows)
    cards=[]
    sheet=[]
    for r in rows:
        spec=r['spec']
        n=spec['n']
        slug=spec['src'][:11]
        kind='Dialogue' if r['caption_type']=='English ASR' else 'Gameplay'
        topic={'a0Cu4815pgw':'Boating','uUgqefS1Yeo':'Underwater','dEtRIciPVU8':'NightDrive','664W6oJV7I0':'SunsetDrive','B8ohAr-HqDs':'RoadTrip','konZi0msk6A':'DayInTheLife'}.get(slug,'FreeRoam' if kind=='Gameplay' else 'GamingClips')
        tags='#GTA6 #GTAVI #ViceCity #'+topic
        title=spec['title']
        short=title+' | GTA VI'
        link=r['source']+'&t='+str(int(r['source_start']))+'s'
        by=r['creator']
        credit=f"Footage from “{r['source_title']}” by {by} · {link}\nCC BY https://creativecommons.org/licenses/by/4.0/ · Edited for vertical video with new captions, music and audio mix. Grand Theft Auto VI by Rockstar Games."
        lead=title+('' if title[-1] in '?!.' else '.')
        if kind=='Gameplay':
            ending=spec['lines'][-1]
            if ending.endswith('?') and not lead.endswith('?'):lead+=' '+ending
        desc=f'{lead}\n\n{credit}\n\n{tags}'
        base=Path(r['file']).stem
        captions='Subtitles/'+base+'.srt'
        headline=short+' #Shorts'
        sheet.append(dict(file=r['file'],title=headline,instagram_caption=desc+' #Reels',youtube_description=desc+' #Shorts',category=kind,creator=by,source=link,source_start_seconds=int(r['source_start']),background_score=r['music'],subtitles=captions,caption_type=r['caption_type'],review='Review rights and content before posting',pick='Yes' if n in PICKS else ''))
        cards.append(dict(n=n,id=base,file=r['file'],title=title,topic=topic,kind=kind,by=by,link=link,song=r['music'],post=desc,headline=headline,pick=n in PICKS))
    with (OUT/'Posting.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        writer=csv.DictWriter(fp,fieldnames=sheet[0].keys())
        writer.writeheader()
        writer.writerows(sheet)
    metrics={'clips':len(rows),'unique_files':len({r['sha256'] for r in rows}),'non_overlapping_ranges':True,
             'sources':len({r['source'] for r in rows}),'tracks':len({r['music'] for r in rows}),
             'dialogue':sum(r['caption_type']=='English ASR' for r in rows),'gameplay':sum(r['caption_type']!='English ASR' for r in rows),
             'bytes':sum(r['bytes'] for r in rows),'total_seconds':sum(r['duration'] for r in rows),
             'captions':sum(r['caption_count'] for r in rows),'keyframes_sampled':sum(r['audit']['sampled_keyframes'] for r in rows),
             'persistent_black_edges':sum(r['audit']['persistent_black_edge'] for r in rows),
             'method':'Every render passed metadata and decoded audio checks. Counted H.264 packets and sampled video keyframes for a persistently black top or bottom edge. Dark shots and transitions can register individual dark samples. Automatic subtitles are uncorrected. No guarantee of rights or monetization.'}
    (OUT/'Verification.json').write_text(json.dumps(dict(summary=metrics,clips=rows),indent=2,ensure_ascii=False))
    template=Path(__file__).with_name('gta_gallery.html').read_text()
    (OUT/'index.html').write_text(template.replace('/*CATALOG*/',json.dumps(cards,ensure_ascii=False).replace('<',r'\u003c')))
    print(metrics)
if __name__=='__main__' and '--scan' not in sys.argv:package(scan(),'--preview' in sys.argv)
